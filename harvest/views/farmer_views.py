"""Farmer harvest booking: submit, edit one crop, view / update / cancel a day."""
from django.utils.translation import gettext as _
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from harvest.models import Harvest, HarvestCrop
from harvest.serializers import HarvestCropDetailSerializer
from harvest.services import booking_rules
from datetime import datetime, timedelta
from accounts.utils import get_effective_farmer
from harvest.services import booking_rules, booking_service
from .base import _booking_error, _farmer_acts, _farmer_crop_rows, _truthy
from .realtime import _push_harvest_update


class FarmerHarvestSubmitView(APIView):
    permission_classes = [IsAuthenticated]

    # ============================================
    # ✅ GET → Fetch harvest list (optionally by date)
    # ============================================
    # Optional (Phase 2): ?include_cancelled=true  ?booking_status=booked|cancelled|received
    #                     ?from=YYYY-MM-DD  ?to=YYYY-MM-DD  ?upcoming=true (today and later)
    #                     ?filter=upcoming (today and tomorrow, only crops still booked: not the ones
    #                     already received at the SunValley) | future (after tomorrow)
    # Without them the response is exactly as before (cancelled bookings are hidden,
    # so older app versions never see them).
    DATE_FILTERS = ("upcoming", "future")

    def get(self, request):
        params = request.query_params
        date_param = params.get("date")  # optional filter
        date_filter = (params.get("filter") or "").strip().lower()
        if date_filter and date_filter not in self.DATE_FILTERS:
            return Response({"error": _("filter must be 'upcoming' or 'future'")}, status=400)
        farmer = get_effective_farmer(request)  # supports admin acting as farmer

        booking_status = params.get("booking_status")
        include_cancelled = _truthy(params.get("include_cancelled")) or booking_status == HarvestCrop.CANCELLED

        harvests = Harvest.objects.filter(farmer=farmer).order_by("-harvest_date", "-id")
        if not include_cancelled:
            harvests = harvests.exclude(status="cancelled")
        if date_param:
            harvests = harvests.filter(harvest_date=date_param)
        if params.get("from"):
            harvests = harvests.filter(harvest_date__gte=params.get("from"))
        if params.get("to"):
            harvests = harvests.filter(harvest_date__lte=params.get("to"))
        if _truthy(params.get("upcoming")):
            harvests = harvests.filter(harvest_date__gte=booking_rules.local_now().date())
        if date_filter:
            today = booking_rules.local_now().date()
            tomorrow = today + timedelta(days=1)
            if date_filter == "upcoming":
                harvests = harvests.filter(harvest_date__gte=today, harvest_date__lte=tomorrow)
            else:  # future
                harvests = harvests.filter(harvest_date__gt=tomorrow)

        context = {"request": request}
        response = []
        for harvest in harvests.select_related("sunvalley"):
            rows = _farmer_crop_rows(harvest, include_cancelled)
            if booking_status:
                rows = rows.filter(booking_status=booking_status)
                if not rows.exists():
                    continue
            elif date_filter == "upcoming" and rows.exists():
                # Upcoming = crops the farmer still has to bring: not the ones the SunValley already
                # weighed (received, incl. the secretary's offline entry). A harvest with crops
                # but none still booked is left out.
                rows = rows.filter(booking_status=HarvestCrop.BOOKED)
                if not rows.exists():
                    continue
            response.append({
                "harvest_id": harvest.id,
                "harvest_date": harvest.harvest_date,
                "status": harvest.status,
                "crops": HarvestCropDetailSerializer(rows, many=True, context=context).data
            })

        # If no data found
        if not response:
            return Response(
                {"message": _("No harvest found for this date")},
                status=200
            )

        return Response(response)

    # ============================================
    # ✅ POST → Create harvest / add crops
    # ============================================
    def post(self, request):
        user = request.user
        farmer = get_effective_farmer(request)

        # -----------------------------------
        # 📅 Validate harvest date
        # -----------------------------------
        harvest_date_str = request.data.get("harvest_date")
        if not harvest_date_str:
            return Response({"error": _("harvest_date required")}, status=400)
        try:
            harvest_date = datetime.strptime(str(harvest_date_str), "%Y-%m-%d").date()
        except ValueError:
            return Response(
                {"error": _("Invalid date format. Use YYYY-MM-DD")},
                status=400
            )

        # -----------------------------------
        # 🔄 SUPPORT: single crop OR multiple crops
        # -----------------------------------
        if "crops" in request.data:
            crops_data = request.data.get("crops")
        else:
            if not request.data.get("crop") and request.data.get("sunvalley_crop") in (None, ""):
                return Response({"error": _("crop is required")}, status=400)
            crops_data = [{
                "sunvalley_crop": request.data.get("sunvalley_crop"),  # new app: SunValley list crop id
                "crop": request.data.get("crop"),
                "crop_variety": request.data.get("crop_variety"),
                "expected_quantity": request.data.get("expected_quantity"),
                "bunch_count": request.data.get("bunch_count"),  # was dropped before (banana)
                "grade": request.data.get("grade"),
            }]

        try:
            harvest = booking_service.create_bookings(
                farmer, user, harvest_date, crops_data, enforce_cutoff=_farmer_acts(request)
            )
        except booking_service.BookingError as exc:
            return _booking_error(exc)

        # -----------------------------------
        # 🔔 WEBSOCKET NOTIFICATION
        # -----------------------------------
        _push_harvest_update(farmer, harvest)

        from notifications.harvest_triggers import notify_admins_harvest_submitted
        notify_admins_harvest_submitted(harvest)

        return Response({
            "message": _("Crops added successfully"),
            "harvest_id": harvest.id,
            "harvest_date": harvest.harvest_date,
            "status": harvest.status,
            "crops": HarvestCropDetailSerializer(
                _farmer_crop_rows(harvest, include_cancelled=False),
                many=True,
                context={"request": request}
            ).data
        })


class FarmerHarvestCropEditView(APIView):
    """
    PUT farmer/submit/crop/<harvest_crop_id>/   {"bunch_count": 55, "grade": "A"}
    Edit one booked crop by its own id (the "id" of a row in "crops"), without the harvest id.
    Same fields and rules as the harvest PUT: grade, expected_quantity, bunch_count, crop_variety.
    To edit several crops, call it once per crop, or use PUT farmer/submit/<harvest_id>/.
    """

    permission_classes = [IsAuthenticated]

    def put(self, request, harvest_crop_id):
        farmer = get_effective_farmer(request)
        hc = (
            HarvestCrop.all_objects.filter(id=harvest_crop_id, harvest__farmer=farmer)
            .select_related("harvest", "harvest__sunvalley")
            .first()
        )
        if hc is None:
            return Response({"error": _("Crop not found")}, status=404)

        fields = ("grade", "expected_quantity", "bunch_count", "crop_variety")
        item = {key: request.data[key] for key in fields if key in request.data}
        item["harvest_crop_id"] = hc.id
        try:
            harvest = booking_service.update_bookings(
                farmer, request.user, hc.harvest, [item], enforce_cutoff=_farmer_acts(request)
            )
        except booking_service.BookingError as exc:
            return _booking_error(exc)

        rows = _farmer_crop_rows(harvest, include_cancelled=False)
        return Response({
            "message": _("Crop updated successfully"),
            "harvest_id": harvest.id,
            "harvest_date": harvest.harvest_date,
            "status": harvest.status,
            "crop": HarvestCropDetailSerializer(rows.get(id=hc.id), context={"request": request}).data,
        })


class FarmerHarvestDetailView(APIView):
    permission_classes = [IsAuthenticated]

    # -----------------------------------------
    # 🔍 Helper → Get harvest with access control
    # -----------------------------------------
    def get_object(self, request, harvest_id):
        farmer = get_effective_farmer(request)  # handles admin-as-farmer
        return Harvest.objects.filter(id=harvest_id, farmer=farmer).select_related("sunvalley").first()

    # =========================================
    # ✅ GET → View harvest details
    # =========================================
    # Optional (Phase 2): ?include_cancelled=true
    def get(self, request, harvest_id):
        harvest = self.get_object(request, harvest_id)
        include_cancelled = _truthy(request.query_params.get("include_cancelled"))

        if not harvest or (harvest.status == "cancelled" and not include_cancelled):
            return Response({"error": _("Harvest not found")}, status=404)

        return Response({
            "harvest_id": harvest.id,
            "harvest_date": harvest.harvest_date,
            "status": harvest.status,
            "crops": HarvestCropDetailSerializer(
                _farmer_crop_rows(harvest, include_cancelled),
                many=True,
                context={"request": request}
            ).data
        })

    # =========================================
    # ✅ PUT → Update crops in harvest
    # =========================================
    # Body: {"crops": [{"harvest_crop_id": 51, "grade": "B", "expected_quantity": 120}]}
    # or by crop: {"crops": [{"crop": 1, "crop_variety": 4, "bunch_count": 45}]}
    def put(self, request, harvest_id):
        harvest = self.get_object(request, harvest_id)
        if not harvest:
            return Response({"error": _("Harvest not found")}, status=404)

        try:
            harvest = booking_service.update_bookings(
                get_effective_farmer(request),
                request.user,
                harvest,
                request.data.get("crops"),
                enforce_cutoff=_farmer_acts(request),
            )
        except booking_service.BookingError as exc:
            return _booking_error(exc)

        return Response({
            "message": _("Crops updated successfully"),
            "harvest_id": harvest.id,
            "harvest_date": harvest.harvest_date,
            "status": harvest.status,
            "crops": HarvestCropDetailSerializer(
                _farmer_crop_rows(harvest, include_cancelled=False),
                many=True,
                context={"request": request}
            ).data
        })

    # =========================================
    # ✅ DELETE → now CANCELS a crop or the whole day (nothing is erased)
    # =========================================
    # Kept for older app versions. New app: POST farmer/submit/<harvest_id>/cancel/
    def delete(self, request, harvest_id):
        harvest = self.get_object(request, harvest_id)
        if not harvest or harvest.status == "cancelled":
            return Response({"error": _("Harvest not found")}, status=404)

        crop_id = request.data.get("harvest_crop_id") or request.query_params.get("harvest_crop_id")
        try:
            booking_service.cancel_bookings(
                get_effective_farmer(request),
                request.user,
                harvest,
                harvest_crop_id=crop_id,
                reason=request.data.get("reason", ""),
                enforce_cutoff=_farmer_acts(request),
            )
        except booking_service.BookingError as exc:
            return _booking_error(exc)
        harvest.refresh_from_db(fields=["status"])
        _push_harvest_update(harvest.farmer, harvest)

        if crop_id:
            if harvest.status == "cancelled":
                return Response({
                    "message": _("Last crop cancelled. Harvest also cancelled"),
                    "harvest_id": harvest.id,
                })
            return Response({
                "message": _("Crop cancelled successfully"),
                "harvest_id": harvest.id,
                "remaining_crops": HarvestCropDetailSerializer(
                    _farmer_crop_rows(harvest, include_cancelled=False),
                    many=True,
                    context={"request": request}
                ).data
            })

        return Response({
            "message": _("Harvest cancelled successfully"),
            "harvest_id": harvest.id
        })
