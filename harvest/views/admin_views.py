"""Secretary (admin) side: view / edit a farmer's harvest and offline harvest entry."""
from django.utils.translation import gettext as _
from datetime import date
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from accounts.models import CustomUser
from harvest.models import Harvest, HarvestCrop
from harvest.serializers import HarvestCropDetailSerializer
from crops.models import Crop, CropVariety
from rest_framework import serializers
from crops.models import Crop
from datetime import datetime
from django.db import transaction
from django.db.models import Q
from decimal import Decimal, InvalidOperation
from crops.models import CropVariety
from inventory.models import StockEntry, Lot, LotAllocation
from harvest.services.access import get_admin_harvest_queryset
from crops.services.local_names import LocalNames
from harvest.services import booking_service, quick_entry_crops
from harvest.services.quantity_modes import BUNCH, EITHER, ListCrops


def _admin_apply_crop_edit(harvest_crop, data):
    """
    Secretary edit of one harvest crop (AdminHarvestDetailView.put, flat body or "crops" list).
    Banana: bunch_count / cut_type / actual_quantity, kg = actual - bunch * cut.
    Other crops: submitted_quantity. Then the stock entry and lot follow the new kg.
    """
    if data.get("grade") is not None:
        harvest_crop.grade = data.get("grade")

    if data.get("crop_variety") is not None:
        harvest_crop.crop_variety = CropVariety.objects.filter(id=data.get("crop_variety")).first()

    # Bunches or weight by the SunValley list crop's "Counted by" (not set: Banana -> bunches, as before).
    # "either" rows use bunches when bunches are sent or the row was weighed with a cut type.
    mode = ListCrops().mode(harvest_crop)
    by_bunches = mode == BUNCH or (
        mode == EITHER and (data.get("bunch_count") is not None or harvest_crop.cut_type not in (None, ""))
    )
    if by_bunches:
        if data.get("bunch_count") is not None:
            harvest_crop.bunch_count = Decimal(str(data.get("bunch_count")))
        if data.get("cut_type") is not None:
            harvest_crop.cut_type = str(data.get("cut_type"))
        if data.get("actual_quantity") is not None:
            harvest_crop.actual_quantity = Decimal(str(data.get("actual_quantity")))

        if harvest_crop.actual_quantity is not None:
            # weighed: recalculate the kg
            actual = Decimal(str(harvest_crop.actual_quantity))
            bunch = Decimal(str(harvest_crop.bunch_count or 0))
            cut = Decimal(str(harvest_crop.cut_type or 0))
            qty = max(actual - (bunch * cut), Decimal("0"))
            harvest_crop.submitted_quantity = qty
            harvest_crop.calculated_kg = qty
        else:
            # not weighed yet (still a booking): keep it unverified
            qty = harvest_crop.submitted_quantity or Decimal("0")
    else:
        if data.get("submitted_quantity") is not None:
            qty = Decimal(str(data.get("submitted_quantity")))
            harvest_crop.submitted_quantity = qty
            harvest_crop.calculated_kg = qty
        else:
            qty = harvest_crop.submitted_quantity or Decimal("0")

    harvest_crop.save()

    if harvest_crop.submitted_quantity is None:
        return  # no stock / lot exists before verification

    StockEntry.objects.filter(
        reference_id__in=[f"HARVEST_{harvest_crop.id}", f"OFFLINE_{harvest_crop.id}"]
    ).update(quantity=qty, grade=harvest_crop.grade, variety=harvest_crop.crop_variety)

    lot = Lot.objects.filter(harvest_crop=harvest_crop).first()
    if lot:
        sold_qty = lot.total_quantity - lot.remaining_quantity
        lot.total_quantity = qty
        lot.remaining_quantity = max(qty - sold_qty, Decimal("0"))
        lot.grade = harvest_crop.grade
        lot.variety = harvest_crop.crop_variety
        lot.save()


class AdminHarvestDetailView(APIView):
    permission_classes = [IsAuthenticated]

    # -----------------------------------------
    # 🔍 Helper → Get harvest under admin's SunValley
    # -----------------------------------------
    def get_object(self, request, harvest_id):
        # Get admin instance from user
        # admin = getattr(request.user, "sunvalleyadmin", None)

        # # If user is not admin → no access
        # if not admin:
        #     return None

        # # Fetch harvest belonging to same SunValley
        # return Harvest.objects.filter(
        #     id=harvest_id,
        #     sunvalley=admin.sunvalley
        # ).first()
        qs = get_admin_harvest_queryset(request.user)

        return qs.filter(id=harvest_id).first()

    # =====================================
    # ✅ GET → View harvest details (admin)
    # =====================================
    def get(self, request, harvest_id):

        harvest = self.get_object(request, harvest_id)

        if not harvest:
            return Response({"error": _("Harvest not found")}, status=404)

        # Return harvest details with farmer info
        return Response({
            "harvest_id": harvest.id,
            "harvest_date": harvest.harvest_date,
            "farmer_id": harvest.farmer.id,
            "farmer_name": harvest.farmer.name,
            "status": harvest.status,
            "crops": HarvestCropDetailSerializer(
                harvest.crops.all(),
                many=True,
                context={"request": request}
            ).data
        })

    # =====================================
    # ✅ PUT → Update / Add crops (admin)
    # =====================================
    @transaction.atomic
    def put(self, request, harvest_id):

        harvest = self.get_object(request, harvest_id)

        if not harvest:
            return Response({"error": _("Harvest not found")}, status=404)

        # ----------------------------------
        # 1️⃣ SINGLE CROP UPDATE   {"harvest_crop_id": 51, "grade": "B", ...}
        # ----------------------------------
        harvest_crop_id = request.data.get("harvest_crop_id")

        if harvest_crop_id:

            harvest_crop = HarvestCrop.objects.filter(
                id=harvest_crop_id,
                harvest=harvest
            ).first()

            if not harvest_crop:
                return Response(
                    {"error": _("Harvest crop not found")},
                    status=404
                )

            _admin_apply_crop_edit(harvest_crop, request.data)

        # ----------------------------------
        # 2️⃣ BULK UPDATE   {"crops": [{"harvest_crop_id": 51, ...same fields...}]}
        # ----------------------------------
        if request.data.get("crops"):

            for crop in request.data.get("crops"):

                harvest_crop_id = crop.get("harvest_crop_id")

                if harvest_crop_id:
                    harvest_crop_id = int(harvest_crop_id)

                # Fetch crop entry
                harvest_crop = HarvestCrop.objects.filter(
                    id=harvest_crop_id,
                    harvest=harvest
                ).first()

                if not harvest_crop:
                    return Response(
                        {"error": _("Harvest crop %(harvest_crop_id)s not found") % {"harvest_crop_id": harvest_crop_id}},
                        status=404
                    )

                _admin_apply_crop_edit(harvest_crop, crop)

        # ----------------------------------
        # 3️⃣ ADD NEW CROPS
        # ----------------------------------
        if request.data.get("new_crops"):

            for crop in request.data.get("new_crops"):

                master_crop_id = crop.get("crop_id")

                # Convert master crop → farmer crop
                user_crop = Crop.objects.filter(
                    master_crop_id=master_crop_id,
                    created_by=harvest.farmer
                ).first()

                if not user_crop:
                    return Response(
                        {"error": _("Crop %(master_crop_id)s not registered by farmer") % {"master_crop_id": master_crop_id}},
                        status=400
                    )

                # Prevent duplicate crop in same harvest
                already_exists = HarvestCrop.objects.filter(
                    harvest=harvest,
                    crop=user_crop
                ).exists()

                if already_exists:
                    return Response(
                        {"error": _("Crop already exists in harvest")},
                        status=400
                    )
                variety_id = crop.get("crop_variety")

                variety_obj = None
                if variety_id:
                    variety_obj = CropVariety.objects.filter(id=variety_id).first()

                # Create new crop entry
                HarvestCrop.objects.create(
                    harvest=harvest,
                    crop=user_crop,
                    crop_variety=variety_obj,
                    grade=crop.get("grade"),
                    expected_quantity=crop.get("submitted_quantity", 0),
                    bunch_count=crop.get("bunch_count"),
                    cut_type=crop.get("cut_type"),
                    submitted_quantity=crop.get("submitted_quantity", 0),
                )

        # ----------------------------------
        # 📦 RESPONSE
        # ----------------------------------
        return Response({
            "message": _("Harvest updated successfully"),
            "harvest_id": harvest.id,
            "harvest_date": harvest.harvest_date,
            "farmer_id": harvest.farmer.id,
            "farmer_name": harvest.farmer.name,
            "status": harvest.status,
            "crops": HarvestCropDetailSerializer(
                harvest.crops.all(),
                many=True,
                context={"request": request}
            ).data
        })

    # =====================================
    # ✅ DELETE → Delete crop or entire harvest
    # =====================================
    @transaction.atomic
    def delete(self, request, harvest_id):

        harvest = self.get_object(request, harvest_id)

        if not harvest:
            return Response({"error": _("Harvest not found")}, status=404)

        harvest_crop_id = request.data.get("harvest_crop_id")

        if harvest_crop_id:
            harvest_crop_id = int(harvest_crop_id)

        # ----------------------------------
        # 1️⃣ Delete specific crop
        # ----------------------------------
        if harvest_crop_id:
            deleted = HarvestCrop.objects.filter(
                id=harvest_crop_id,
                harvest=harvest
            ).delete()

            # If nothing deleted → invalid ID
            if deleted[0] == 0:
                return Response(
                    {"error": _("Harvest crop not found")},
                    status=404
                )

            return Response({
                "message": _("Crop deleted successfully"),
                "remaining_crops": HarvestCropDetailSerializer(
                    harvest.crops.all(),
                    many=True,
                    context={"request": request}
                ).data
            })

        # ----------------------------------
        # 2️⃣ Delete entire harvest
        # ----------------------------------
        harvest.delete()

        return Response({"message": _("Harvest deleted successfully")})


class AdminHarvestSubmitView(APIView):
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request):
        """
        POST offline-submit/ {farmer_id, harvest_date, crops: [...]}: the secretary records crops a farmer
        brought in. Each crop is saved as received at once; with a SunValley, also a stock entry and a lot.
        Secretary: every crop must be on the SunValley's crop list, else nothing is saved; a list crop the farmer
        does not have yet is added to the farmer's crops (harvest.services.quick_entry_crops).
        Organization admin: an error on a later crop returns early; the crops before it stay saved.
        """
        farmer_id = request.data.get("farmer_id")
        harvest_date = request.data.get("harvest_date")
        crops_data = request.data.get("crops", [])

        if not farmer_id or not harvest_date:
            return Response({"error": _("farmer_id & harvest_date required")}, status=400)

        if not crops_data:
            return Response({"error": _("crops list required")}, status=400)

        try:
            farmer = CustomUser.objects.get(id=farmer_id)
        except CustomUser.DoesNotExist:
            return Response({"error": _("Invalid farmer")}, status=404)

        defaults, denied = self._harvest_defaults(request)
        if denied:
            return denied

        denied = self._check_farmer_sunvalley(request, farmer)
        if denied:
            return denied

        # Secretary: check all the crops against the SunValley's list before anything is saved
        by_secretary = request.user.user_type == CustomUser.SUNVALLEY_ADMIN
        if by_secretary:
            try:
                lines = quick_entry_crops.check_lines(farmer, defaults["sunvalley"], crops_data)
            except booking_service.BookingError as exc:
                return Response({"error": exc.message}, status=exc.status)
        else:
            lines = [(crop, None) for crop in crops_data]

        # Create or reuse the farmer's harvest for that day
        harvest, created = Harvest.objects.get_or_create(
            farmer=farmer,
            harvest_date=harvest_date,
            defaults=defaults
        )
        if not created:
            denied = self._check_reused_harvest(request, harvest)
            if denied:
                return denied

        response_crops = []
        names = LocalNames()
        list_crops = ListCrops()
        for crop, list_item in lines:
            auto_registered = False
            if by_secretary:
                user_crop, auto_registered = quick_entry_crops.farmer_crop(farmer, crop, list_item)
            else:
                crop, user_crop, error = self._resolve_crop(farmer, crop)
                if error:
                    return error

            # Bunches (cut-off) or weight by the SunValley list crop's "Counted by"
            # (not set: Banana -> bunches, as before). "either": bunches when bunch_count is sent.
            mode = self._quantity_mode(list_crops, harvest, user_crop, crop.get("crop_variety"))
            if mode == BUNCH or (mode == EITHER and crop.get("bunch_count") not in (None, "")):
                row, error = self._save_banana(harvest, user_crop, crop, names)
                if error:
                    return error
            else:
                row = self._save_normal(harvest, user_crop, crop, names)
            response_crops.append({**row, "farmer_crop_id": user_crop.id, "crop_auto_registered": auto_registered})

        return Response({
            "message": _("Harvest saved successfully"),
            "harvest_id": harvest.id,
            "status": harvest.status,
            "crops": response_crops
        })

    # ---- POST helpers -------------------------------------------------------
    @staticmethod
    def _harvest_defaults(request):
        """(defaults for a new Harvest, None) for a secretary / organization admin, else (None, 403)."""
        defaults = {
            "status": "submitted",
            "source": "sunvalley_offline",
            "created_by": request.user,
        }

        if request.user.user_type == CustomUser.SUNVALLEY_ADMIN:
            defaults["sunvalley"] = request.user.sunvalleyadmin.sunvalley
        elif request.user.user_type == CustomUser.ORGANIZATION_ADMIN:
            defaults["organization"] = request.user.organization_profile.organization
        else:
            return None, Response(
                {"error": _("Unauthorized")},
                status=403
            )
        return defaults, None

    @staticmethod
    def _check_farmer_sunvalley(request, farmer):
        """
        A secretary enters crops only for farmers of their own SunValley (None if allowed, else 400).
        A farmer without a profile or without a SunValley is allowed, as before.
        """
        if request.user.user_type != CustomUser.SUNVALLEY_ADMIN:
            return None
        sunvalley = request.user.sunvalleyadmin.sunvalley
        profile = getattr(farmer, "farmer_profile", None)
        if profile is None or profile.sunvalley_id is None or profile.sunvalley_id == sunvalley.id:
            return None
        return Response(
            {"error": _("%(farmer_name)s is a farmer of %(profile_sunvalley_name)s, not of your SunValley. Nothing was saved.") % {"farmer_name": farmer.name, "profile_sunvalley_name": profile.sunvalley.name}},
            status=400
        )

    @staticmethod
    def _check_reused_harvest(request, harvest):
        """
        The farmer already has a harvest on that day and the secretary's crops are added to it.
        Its stock and lots must go to the secretary's own SunValley:
        no SunValley and no organization -> it gets the secretary's SunValley; another SunValley or an
        organization -> 400 and the harvest is not changed (None if allowed).
        """
        if request.user.user_type != CustomUser.SUNVALLEY_ADMIN:
            return None
        sunvalley = request.user.sunvalleyadmin.sunvalley
        if harvest.sunvalley_id is None and harvest.organization_id is None:
            harvest.sunvalley = sunvalley
            harvest.save(update_fields=["sunvalley"])
            return None
        if harvest.sunvalley_id == sunvalley.id and harvest.organization_id is None:
            return None
        owner = harvest.sunvalley.name if harvest.sunvalley_id else harvest.organization.name
        return Response(
            {"error": _("%(harvest_farmer_name)s's harvest on %(harvest_harvest_date)s (harvest %(harvest_id)s) belongs to %(owner)s, not to your SunValley. Nothing was saved.") % {"harvest_farmer_name": harvest.farmer.name, "harvest_harvest_date": harvest.harvest_date, "harvest_id": harvest.id, "owner": owner}},
            status=400
        )

    @staticmethod
    def _resolve_crop(farmer, crop):
        """Organization admin: (crop dict, the farmer's Crop, None), or (crop, None, error response)."""
        # Phase 2: quick entry can send the SunValley list crop id (local name) instead of crop + crop_variety
        if crop.get("sunvalley_crop") not in (None, ""):
            try:
                list_master_id, list_variety_id = booking_service.sunvalley_crop_ids(farmer, crop.get("sunvalley_crop"))
            except booking_service.BookingError as exc:
                return crop, None, Response({"error": exc.message}, status=exc.status)
            crop = {**crop, "crop": list_master_id, "crop_variety": list_variety_id}

        master_crop_id = crop.get("crop")

        if not master_crop_id:
            return crop, None, Response({"error": _("crop required")}, status=400)

        farmer_crops = Crop.objects.filter(
            master_crop_id=master_crop_id,
            created_by=farmer
        )
        # Phase 2: prefer the farmer's crop with the same variety (two banana varieties)
        user_crop = (
            farmer_crops.filter(variety_id=crop.get("crop_variety")).first() if crop.get("crop_variety") else None
        )
        if user_crop is None and str(crop.get("crop_variety") or "").isdigit() and str(master_crop_id).isdigit():
            # a type (e.g. Nendran idiv) goes on the farmer's main crop (Nendran) with the type's variety
            item = booking_service.list_item(farmer, int(master_crop_id), int(crop.get("crop_variety")))
            if item is not None and item.parent_id:
                try:
                    user_crop, _created = booking_service.resolve_farmer_crop(farmer, master_crop_id, crop.get("crop_variety"))
                except booking_service.BookingError as exc:
                    return crop, None, Response({"error": exc.message}, status=exc.status)
        user_crop = user_crop or farmer_crops.first()

        if not user_crop:
            return crop, None, Response(
                {"error": _("Crop %(master_crop_id)s not registered") % {"master_crop_id": master_crop_id}},
                status=400
            )
        return crop, user_crop, None

    @staticmethod
    def _quantity_mode(list_crops, harvest, user_crop, variety_id):
        from harvest.services.quantity_modes import mode_for

        try:
            variety_id = int(variety_id) if variety_id not in (None, "") else None
        except (TypeError, ValueError):
            variety_id = None
        item = list_crops.item(harvest.sunvalley_id, user_crop.master_crop_id, variety_id)
        return mode_for(user_crop.master_crop, item)

    @staticmethod
    def _find_variety(user_crop, variety_id):
        return CropVariety.objects.filter(
            id=variety_id,
            crop_master=user_crop.master_crop
        ).first()

    @staticmethod
    def _add_stock_and_lot(harvest, user_crop, variety_obj, grade, stock_quantity, lot_quantity, hc):
        """Stock IN entry and a lot for a SunValley harvest crop (organization harvests have neither)."""
        if harvest.sunvalley:
            StockEntry.objects.create(
                sunvalley=harvest.sunvalley,
                crop=user_crop.master_crop,
                variety=variety_obj,
                grade=grade,
                farmer=harvest.farmer,
                quantity=stock_quantity,
                entry_type="IN",
                reference_id=f"OFFLINE_{hc.id}",
                date=harvest.harvest_date
            )
            Lot.objects.create(
                sunvalley=harvest.sunvalley,
                farmer=harvest.farmer,
                crop=user_crop.master_crop,
                variety=variety_obj,
                grade=grade,
                total_quantity=lot_quantity,
                remaining_quantity=lot_quantity,
                arrival_date=harvest.harvest_date,
                harvest_crop=hc
            )

    def _save_banana(self, harvest, user_crop, crop, names):
        """Banana: weight minus cut loss (bunches x cut type). Returns (row, None) or (None, 400)."""
        bunch = Decimal(str(crop.get("bunch_count", 0)))
        cut = Decimal(str(crop.get("cut_type", 0)))
        actual = Decimal(str(crop.get("submitted_quantity", 0)))

        cut_loss = bunch * cut
        final = actual - cut_loss

        if final < 0:
            final = Decimal("0")

        variety_id = crop.get("crop_variety")

        variety_obj = None
        if variety_id:
            variety_obj = self._find_variety(user_crop, variety_id)

            if not variety_obj:
                return None, Response(
                    {"error": _("Invalid variety %(variety_id)s for Banana") % {"variety_id": variety_id}},
                    status=400
                )
        qty = final
        hc = HarvestCrop.objects.create(
            harvest=harvest,
            crop=user_crop,
            crop_variety=variety_obj,
            grade=crop.get("grade"),
            bunch_count=bunch,
            cut_type=cut,
            actual_quantity=actual,
            submitted_quantity=final,
            calculated_kg=final
        )
        self._add_stock_and_lot(harvest, user_crop, variety_obj, crop.get("grade"), qty, qty, hc)

        return {
            "harvest_crop_id": hc.id,
            "crop_name": user_crop.master_crop.translated_name,
            "crop_variety": hc.crop_variety.translated_name if hc.crop_variety else None,
            "local_name": names.get(harvest.sunvalley_id, user_crop.master_crop_id, hc.crop_variety_id),
            "type": "banana",
            "grade": hc.grade,
            "bunch_count": float(bunch),
            "cut_type": str(cut),
            "actual_quantity": float(actual),
            "cut_loss": float(cut_loss),
            "calculated_kg": float(final),
            "counted_by": "bunch",
        }, None

    def _save_normal(self, harvest, user_crop, crop, names):
        """Any other crop: the weighed quantity as is. An unknown variety raises a 400 ValidationError."""
        qty = Decimal(str(crop.get("submitted_quantity", 0)))
        variety_id = crop.get("crop_variety")

        variety_obj = None
        if variety_id:
            variety_obj = self._find_variety(user_crop, variety_id)

            if not variety_obj:
                raise serializers.ValidationError(
                    _("Invalid variety %(variety_id)s for selected crop") % {"variety_id": variety_id}
                )
        hc = HarvestCrop.objects.create(
            harvest=harvest,
            crop=user_crop,
            crop_variety=variety_obj,
            grade=crop.get("grade"),
            submitted_quantity=qty,
            calculated_kg=qty
        )
        self._add_stock_and_lot(
            harvest, user_crop, variety_obj, crop.get("grade"),
            crop.get("submitted_quantity") or crop.get("expected_quantity") or 0, qty, hc,
        )

        return {
            "harvest_crop_id": hc.id,
            "crop_name": user_crop.master_crop.translated_name,
            "crop_variety": hc.crop_variety.translated_name if hc.crop_variety else None,
            "local_name": names.get(harvest.sunvalley_id, user_crop.master_crop_id, hc.crop_variety_id),
            "type": "normal",
            "grade": hc.grade,
            "calculated_kg": float(qty),
            "counted_by": "weight",
        }

    # =====================================
    # GET → quick entries of the secretary's SunValley
    #   ?date=YYYY-MM-DD (default today)  ?farmer_id=
    # =====================================
    def get(self, request):
        # A quick entry may land in a day the farmer already booked from the app
        # (POST reuses that harvest), so a crop counts as a quick entry when its harvest is
        # an offline one OR it has an OFFLINE_<id> stock entry. Only those crops are listed.
        raw_date = request.query_params.get("date")
        try:
            day = datetime.strptime(raw_date, "%Y-%m-%d").date() if raw_date else date.today()
        except ValueError:
            return Response({"error": _("Invalid date format. Use YYYY-MM-DD")}, status=400)
        harvests = get_admin_harvest_queryset(request.user).filter(harvest_date=day)
        if str(request.query_params.get("farmer_id", "")).isdigit():
            harvests = harvests.filter(farmer_id=request.query_params["farmer_id"])

        offline_ids = [
            int(ref.split("_", 1)[1])
            for ref in StockEntry.objects.filter(date=day, reference_id__startswith="OFFLINE_").values_list("reference_id", flat=True)
            if ref.split("_", 1)[1].isdigit()
        ]
        crops = (
            HarvestCrop.objects.filter(harvest__in=harvests)
            .filter(Q(harvest__source="sunvalley_offline") | Q(id__in=offline_ids))
            .select_related("harvest", "harvest__farmer", "harvest__sunvalley", "crop", "crop__master_crop", "crop_variety")
            .order_by("harvest__farmer__name", "harvest_id", "id")
        )

        grouped = {}
        for hc in crops:
            grouped.setdefault(hc.harvest, []).append(hc)
        results = [
            {
                "harvest_id": harvest.id,
                "harvest_date": harvest.harvest_date,
                "farmer_id": harvest.farmer_id,
                "farmer_name": harvest.farmer.name,
                "status": harvest.status,
                "source": harvest.source,  # farmer_app = added to a day the farmer had booked
                "crops": HarvestCropDetailSerializer(rows, many=True, context={"request": request}).data,
            }
            for harvest, rows in grouped.items()
        ]
        return Response({"date": day, "count": len(results), "results": results})

    def _received_crop(self, request, harvest_crop_id):
        """A weighed crop of this secretary's SunValley, or an error Response."""
        if not str(harvest_crop_id or "").isdigit():
            return None, Response({"error": _("harvest_crop_id required")}, status=400)
        hc = (
            HarvestCrop.objects.filter(id=harvest_crop_id, harvest__in=get_admin_harvest_queryset(request.user))
            .select_related("harvest", "crop__master_crop")
            .first()
        )
        if hc is None:
            return None, Response({"error": _("Harvest crop %(harvest_crop_id)s not found") % {"harvest_crop_id": harvest_crop_id}}, status=404)
        if hc.submitted_quantity is None:
            return None, Response(
                {"error": _("Crop %(hc_id)s is a booking that is not weighed yet. Use harvest/admin/verify/ for it.") % {"hc_id": hc.id}},
                status=400,
            )
        return hc, None

    # =====================================
    # PUT → edit a quick entry crop (same fields as POST)
    #   {"harvest_crop_id": 51, "grade": "B", "bunch_count": 20, "cut_type": "1.5", "submitted_quantity": 260}
    #   or {"crops": [ {...same...}, ... ]}
    #   Banana: submitted_quantity is the weighed (gross) kg, as in POST; kg = gross - bunch * cut.
    # =====================================
    @transaction.atomic
    def put(self, request):
        items = request.data.get("crops") if "crops" in request.data else [request.data]
        if not isinstance(items, list) or not items:
            return Response({"error": _("crops list required")}, status=400)

        edited = []
        for item in items:
            if not isinstance(item, dict):
                return Response({"error": _("each crop must be an object")}, status=400)
            hc, error = self._received_crop(request, item.get("harvest_crop_id"))
            if error:
                transaction.set_rollback(True)
                return error
            data = {key: item[key] for key in ("grade", "crop_variety", "bunch_count", "cut_type") if key in item}
            if item.get("submitted_quantity") is not None:
                mode = ListCrops().mode(hc)
                by_bunches = mode == BUNCH or (
                    mode == EITHER and ("bunch_count" in item or hc.cut_type not in (None, ""))
                )
                key = "actual_quantity" if by_bunches else "submitted_quantity"
                data[key] = item["submitted_quantity"]
            try:
                _admin_apply_crop_edit(hc, data)
            except (InvalidOperation, ValueError):
                transaction.set_rollback(True)
                return Response({"error": _("Invalid number for crop %(hc_id)s") % {"hc_id": hc.id}}, status=400)
            edited.append(hc.id)

        rows = HarvestCrop.objects.filter(id__in=edited).select_related(
            "harvest", "harvest__sunvalley", "crop", "crop__master_crop", "crop_variety"
        ).order_by("id")
        return Response({
            "message": _("Harvest updated successfully"),
            "crops": HarvestCropDetailSerializer(rows, many=True, context={"request": request}).data,
        })

    # =====================================
    # DELETE → remove a wrong quick entry crop  {"harvest_crop_id": 51}
    #   Its stock entry and lot are removed too. Refused once any of the lot is sold.
    # =====================================
    @transaction.atomic
    def delete(self, request):
        hc, error = self._received_crop(request, request.data.get("harvest_crop_id"))
        if error:
            return error

        lots = Lot.objects.filter(harvest_crop=hc)
        sold = any(lot.remaining_quantity < lot.total_quantity for lot in lots) or LotAllocation.objects.filter(lot__in=lots).exists()
        if sold:
            return Response({"error": _("Crop %(hc_id)s is already (partly) sold, so it cannot be deleted") % {"hc_id": hc.id}}, status=400)

        harvest = hc.harvest
        StockEntry.objects.filter(reference_id__in=[f"OFFLINE_{hc.id}", f"HARVEST_{hc.id}"]).delete()
        lots.delete()
        hc.delete()

        harvest_deleted = not HarvestCrop.all_objects.filter(harvest=harvest).exists()
        if harvest_deleted:
            harvest.delete()
        return Response({
            "message": _("Crop deleted successfully"),
            "harvest_crop_id": int(request.data.get("harvest_crop_id")),
            "harvest_deleted": harvest_deleted,
        })
