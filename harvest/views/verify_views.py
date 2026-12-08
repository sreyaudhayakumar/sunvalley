"""Secretary verifies a harvest (weights, grades, lots)."""
from django.utils.translation import gettext as _
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from harvest.models import Harvest
from django.db import transaction
from decimal import Decimal
from inventory.models import StockEntry, Lot
from harvest.services.access import get_admin_harvest_queryset
from harvest.services.quantity_modes import BUNCH, EITHER, ListCrops
from crops.services.local_names import LocalNames


class VerifyHarvestView(APIView):
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request, harvest_id):

        try:
            harvest = get_admin_harvest_queryset(
                request.user
            ).filter(
                id=harvest_id
            ).first()

            if not harvest:
                return Response({"error": _("Harvest not found")}, status=404)
        except Harvest.DoesNotExist:
            return Response({"error": _("Harvest not found")}, status=404)

        # Lock the harvest so two verify requests at once (double tap / resend) run one after
        # the other: the second sees "already verified" instead of creating a second lot.
        harvest = Harvest.objects.select_for_update().get(id=harvest.id)

        crops_data = request.data.get("crops", [])

        if not crops_data:
            return Response({"error": _("crops required")}, status=400)
        
        # if harvest.status == "verified":
        #    return Response({"error": "Already verified"})

        response = []
        list_crops = ListCrops()  # "Counted by" of each SunValley list crop
        names = LocalNames()

        for crop in crops_data:
            # (cancelled crops are not in harvest.crops, so they come back as "not found")

            hc = harvest.crops.filter(id=crop.get("harvest_crop_id")).first()
            if not hc:
                return Response(
                    {"error": _("Crop %(harvest_crop_id)s not found") % {"harvest_crop_id": crop.get('harvest_crop_id')}},
                    status=404
                )
            if hc.submitted_quantity is not None:
                return Response(
                    {"error": _("Crop %(hc_id)s already verified") % {"hc_id": hc.id}},
                    status=400
                )
            # ✅ Update grade if admin sends it
            if crop.get("grade") is not None:
                hc.grade = str(crop.get("grade"))

            # Bunches (cut-off) or weight, by the list crop's "Counted by" (old rule when not set:
            # Banana -> bunches). "either" (e.g. Nendrapazham): bunches when bunch_count is sent.
            mode = list_crops.mode(hc)
            by_bunches = mode == BUNCH or (mode == EITHER and crop.get("bunch_count") not in (None, ""))
            local_name = names.get(harvest.sunvalley_id, hc.crop.master_crop_id, hc.crop_variety_id)

            if by_bunches:

                actual_val = crop.get("actual_quantity")
                bunch_val = crop.get("bunch_count")
                cut_val = crop.get("cut_type")

                if actual_val in [None, ""]:
                    return Response({"error": _("actual_quantity required for crop %(hc_id)s") % {"hc_id": hc.id}}, status=400)

                if bunch_val in [None, ""]:
                    return Response({"error": _("bunch_count required for crop %(hc_id)s") % {"hc_id": hc.id}}, status=400)

                if cut_val in [None, ""]:
                    return Response({"error": _("cut_type required for crop %(hc_id)s") % {"hc_id": hc.id}}, status=400)

                actual = Decimal(str(actual_val))
                bunch = Decimal(str(bunch_val))
                cut = Decimal(str(cut_val))

                cut_loss = bunch * cut
                final = actual - cut_loss

                if final < 0:
                    final = Decimal("0")
                if crop.get("grade") is not None:
                    hc.grade = str(crop.get("grade"))
                hc.bunch_count = bunch
                hc.cut_type = cut
                hc.actual_quantity = actual
                hc.submitted_quantity = final
                hc.calculated_kg = final

                response.append({
                    "harvest_crop_id": hc.id,
                    "crop_name": hc.crop.master_crop.translated_name,
                    "type": "banana",
                    "grade": hc.grade,
                    "bunch_count": float(bunch),
                    "cut_type": str(cut),
                    "actual_quantity": float(actual),
                    "cut_loss": float(cut_loss),
                    "calculated_kg": float(final),
                    "counted_by": "bunch",
                    "local_name": local_name,
                })
            # 🌾 Normal
            else:
                    if crop.get("submitted_quantity") in (None, ""):
                        if mode == EITHER:
                            message = _(
                                "Crop %(id)s (%(name)s): send submitted_quantity (kg) when it came loose, "
                                "or bunch_count, cut_type and actual_quantity when it came in bunches"
                            ) % {"id": hc.id, "name": local_name or hc.crop.master_crop.translated_name}
                        else:
                            message = _("submitted_quantity required for crop %(id)s") % {"id": hc.id}
                        transaction.set_rollback(True)
                        return Response({"error": message}, status=400)
                    qty = Decimal(str(crop.get("submitted_quantity")))
                    hc.submitted_quantity = qty
                    hc.calculated_kg = qty

                    response.append({
                    "harvest_crop_id": hc.id,
                    "crop_name": hc.crop.master_crop.translated_name,
                    "type": "normal",
                    "grade": hc.grade,

                    "actual_quantity": float(qty),
                    "cut_loss": 0,
                    "calculated_kg": float(qty),
                    "counted_by": "weight",
                    "local_name": local_name,
                })
            hc.save()

        # ✅ AUTO VERIFY ONLY WHEN ALL DONE
        if all(c.submitted_quantity is not None for c in harvest.crops.all()):
            harvest.status = "verified"
            harvest.verified_by = request.user
            harvest.save()
            from notifications.harvest_triggers import notify_farmer_harvest_verified
            notify_farmer_harvest_verified(harvest)
        # Organization harvests don't maintain inventory
        if harvest.organization:
            return Response({
                "message": _("Crops verified successfully"),
                "harvest_id": harvest.id,
                "status": harvest.status,
                "crops": response,
            })
        for crop in crops_data:

            harvest_crop = harvest.crops.filter(
                id=crop.get("harvest_crop_id")
            ).first()

            if not harvest_crop or not harvest_crop.submitted_quantity:
                continue

            exists = StockEntry.objects.filter(
                reference_id=f"HARVEST_{harvest_crop.id}",
                entry_type="IN"
            ).exists()

            if exists:
                continue

            # qty = harvest_crop.submitted_quantity or harvest_crop.expected_quantity or 0
            # if harvest_crop.crop.master_crop.name.lower() == "banana":
            #     qty = harvest_crop.calculated_kg or 0
            # else:
            #     qty = harvest_crop.submitted_quantity or harvest_crop.expected_quantity or 0
            qty = (
                harvest_crop.calculated_kg
                or harvest_crop.submitted_quantity
                or harvest_crop.expected_quantity
                or 0
            )
            # ✅ PREVENT DUPLICATE STOCK
            exists = StockEntry.objects.filter(
                reference_id=f"HARVEST_{harvest_crop.id}",
                entry_type="IN"
            ).exists()

            if not exists:

                # 🔥 STOCK ENTRY
                StockEntry.objects.create(
                    sunvalley=harvest.sunvalley,
                    crop=harvest_crop.crop.master_crop,
                    variety=harvest_crop.crop_variety, 
                    grade=harvest_crop.grade,
                    farmer=harvest.farmer,
                    quantity=qty,
                    entry_type="IN",
                    reference_id=f"HARVEST_{harvest_crop.id}",
                    date=harvest.harvest_date
                )

                # 🔥 CREATE LOT (THIS IS MISSING PART)
                Lot.objects.create(
                    sunvalley=harvest.sunvalley,
                    farmer=harvest.farmer,
                    crop=harvest_crop.crop.master_crop,
                    variety=harvest_crop.crop_variety, 
                    grade=harvest_crop.grade,
                    total_quantity=qty,
                    remaining_quantity=qty,
                    arrival_date=harvest.harvest_date,
                    harvest_crop=harvest_crop
                )
                    

        return Response({
            "message": _("Crops verified successfully"),
            "harvest_id": harvest.id,
            "status": harvest.status,
            "crops": response
        })
