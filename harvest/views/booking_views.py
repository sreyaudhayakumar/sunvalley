"""Phase 2 farmer app: booking options, cancel, sales and payments."""
from django.utils.translation import gettext as _
import datetime
from decimal import Decimal
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from accounts.models import CustomUser
from accounts.utils import get_effective_farmer
from crops.models import Crop
from crops.services.local_names import LocalNames, crop_label
from harvest.models import Harvest, HarvestCrop
from harvest.serializers import HarvestCropDetailSerializer
from harvest.services import booking_rules, booking_service
from harvest.services import quantity_modes as qm
from harvest.services.farmer_ledger import FarmerLedger
from .realtime import _push_harvest_update


SALE_STATUSES = ("paid", "partial", "incomplete", "not_sold")


ZERO = Decimal("0.00")


def _image_url(request, image):
    if not image:
        return None
    try:
        return request.build_absolute_uri(image.url)
    except ValueError:
        return None


def _parse_date(value, field):
    if not value:
        return None
    try:
        return datetime.datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise booking_service.BookingError(_("%(field)s must be YYYY-MM-DD") % {"field": field})


class FarmerBookingOptionsView(APIView):
    """
    Everything the booking screen needs in one call:
    the farmer's own crops (local name, crop master id, variety id, banana or normal),
    the grade list, today / tomorrow, the cutoff time and whether each day is still open.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        farmer = get_effective_farmer(request)
        sunvalley = booking_service.farmer_sunvalley(farmer)
        cutoff = booking_rules.cutoff_time_for(sunvalley)
        now = booking_rules.local_now()
        today = now.date()
        tomorrow = today + datetime.timedelta(days=1)
        names = LocalNames()

        crops, seen = [], set()
        farmer_crops = (
            Crop.objects.filter(created_by=farmer, master_crop__isnull=False)
            .select_related("master_crop", "variety", "sunvalley_crop__crop_master", "sunvalley_crop__variety")
            .order_by("id")
        )
        list_ids, list_items, types_of = {}, {}, {}
        if sunvalley:
            from sunvalley_secretary.models import SunValleyCrop

            for item in SunValleyCrop.objects.filter(sunvalley=sunvalley).select_related("crop_master", "variety", "parent"):
                list_ids[(item.crop_master_id, item.variety_id)] = item.id
                list_items[(item.crop_master_id, item.variety_id)] = item
                if item.parent_id and item.is_active:
                    types_of.setdefault(item.parent_id, []).append(item)

        def amount(mode):
            fields = qm.quantity_fields(mode)
            return {
                "type": "banana" if mode in (qm.BUNCH, qm.EITHER) else "normal",
                "quantity_field": fields[0],
                # Nendran idiv / Nendrapazham: bunch / weight / either, and every field the app may show
                "quantity_mode": mode,
                "quantity_fields": fields,
            }
        for crop in farmer_crops:
            key = (crop.master_crop_id, crop.variety_id)
            if key in seen:  # same crop registered twice -> show once
                continue
            seen.add(key)
            item = list_items.get(key)
            mode = qm.mode_for(crop.master_crop, item)
            local = names.get(sunvalley.id if sunvalley else None, crop.master_crop_id, crop.variety_id)
            # Types of this crop (e.g. Nendran -> Normal, Nendran idiv, Nendrapazham): the farmer picks one
            # when booking and sends its "sunvalley_crop". Empty list = no choice to show.
            types = []
            if item is not None and types_of.get(item.id):
                for entry in [item] + sorted(types_of[item.id], key=lambda t: t.translated_display_name):
                    types.append({
                        "sunvalley_crop": entry.id,
                        "local_name": entry.translated_display_name,
                        "crop_variety": entry.variety_id,
                        "is_main": entry.id == item.id,
                        **amount(qm.mode_for(crop.master_crop, entry)),
                    })
            crops.append({
                "farmer_crop_id": crop.id,
                # SunValley list crop id (crops/farmer/sunvalley-crops/ "id"): send as "sunvalley_crop" when booking
                "sunvalley_crop": list_ids.get(key),
                "crop": crop.master_crop_id,         # send as "crop" when booking
                "crop_variety": crop.variety_id,     # send as "crop_variety" (null: leave it out)
                "display_name": local or crop_label(crop),
                "local_name": local,
                "crop_name": crop.master_crop.translated_name,
                "variety_name": crop.variety.translated_name if crop.variety else None,
                "crop_image": _image_url(request, crop.image or crop.master_crop.image),
                **amount(mode),
                "types": types,
            })

        def day(d, label):
            ok, message = booking_rules.can_book(d, cutoff, now)
            return {
                "label": label,
                "date": d,
                "open": ok,
                "closes_at": booking_rules.new_booking_deadline(d, cutoff, now),
                "message": message,
            }

        open_date = booking_rules.open_booking_date(cutoff, now)
        return Response({
            "sunvalley": {"id": sunvalley.id, "name": sunvalley.name} if sunvalley else None,
            "server_time": now,
            "cutoff_time": cutoff.strftime("%H:%M"),
            "rule": (
                f"Book the next harvest day or any later date. Book, edit or cancel until "
                f"{cutoff.strftime('%I:%M %p')} on the harvest day itself."
            ),
            "days": [day(today, "today"), day(tomorrow, "tomorrow")],
            # the earliest date open for booking now; later dates are open too (key name kept for the app)
            "earliest_future_date": open_date,
            "booking_date": open_date,
            "booking_closes_at": booking_rules.new_booking_deadline(open_date, cutoff, now),
            "grades": booking_rules.grade_choices(sunvalley),
            "crops": crops,
        })


class FarmerBookingCancelView(APIView):
    """
    POST farmer/submit/<harvest_id>/cancel/
    {"harvest_crop_id": 51, "reason": "Not ready"}   cancel one crop
    {"reason": "..."}                                cancel every open crop of that day
    Nothing is deleted; the rows stay with booking_status "cancelled".
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, harvest_id):
        farmer = get_effective_farmer(request)
        harvest = Harvest.objects.filter(id=harvest_id, farmer=farmer).select_related("sunvalley").first()
        if harvest is None:
            return Response({"error": _("Harvest not found")}, status=404)
        try:
            cancelled = booking_service.cancel_bookings(
                farmer,
                request.user,
                harvest,
                harvest_crop_id=request.data.get("harvest_crop_id"),
                reason=request.data.get("reason", ""),
                enforce_cutoff=request.user.user_type == CustomUser.FARMER,
            )
        except booking_service.BookingError as exc:
            return Response({"error": exc.message}, status=exc.status)
        harvest.refresh_from_db(fields=["status"])

        from harvest.views import _push_harvest_update
        _push_harvest_update(farmer, harvest)

        context = {"request": request}
        rows = HarvestCrop.all_objects.filter(harvest=harvest).select_related(
            "harvest", "harvest__sunvalley", "crop", "crop__master_crop", "crop_variety"
        ).order_by("id")
        return Response({
            "message": _("Booking cancelled"),
            "harvest_id": harvest.id,
            "harvest_date": harvest.harvest_date,
            "status": harvest.status,
            "cancelled_ids": [hc.id for hc in cancelled],
            "crops": HarvestCropDetailSerializer(rows, many=True, context=context).data,
        })


class FarmerSalesView(APIView):
    """
    GET farmer/sales/?from=&to=&crop=<crop master id>&status=paid|partial|incomplete|not_sold&line_type=sale|unsold|settlement

    One line per lot sale: lot, date, crop, variety, local name, actual grade, bunches,
    SunValley weight, kg sold, price/kg, gross, commission % and amount, payable, paid, balance,
    status and the payments applied. Lots not sold yet come as line_type "unsold".
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        farmer = get_effective_farmer(request)
        params = request.query_params
        try:
            date_from = _parse_date(params.get("from"), "from")
            date_to = _parse_date(params.get("to"), "to")
        except booking_service.BookingError as exc:
            return Response({"error": exc.message}, status=exc.status)
        status_filter = params.get("status")
        if status_filter and status_filter not in SALE_STATUSES:
            return Response({"error": _("status must be one of %(sale_statuses)s") % {"sale_statuses": ', '.join(SALE_STATUSES)}}, status=400)

        lines = FarmerLedger(farmer, request).sales_lines()

        def keep(line):
            day = line["date"] or line["arrival_date"]
            if date_from and (day is None or day < date_from):
                return False
            if date_to and (day is None or day > date_to):
                return False
            if params.get("crop") and str(line["crop_id"]) != params.get("crop"):
                return False
            if status_filter and line["status"] != status_filter:
                return False
            if params.get("line_type") and line["line_type"] != params.get("line_type"):
                return False
            return True

        lines = [l for l in lines if keep(l)]
        sold = [l for l in lines if l["line_type"] != "unsold"]
        totals = {
            "quantity_sold": sum((l["quantity_sold"] or ZERO for l in sold), ZERO),
            "gross_amount": sum((l["gross_amount"] or ZERO for l in sold), ZERO),
            "commission_amount": sum((l["commission_amount"] or ZERO for l in sold), ZERO),
            "amount_payable": sum((l["amount_payable"] or ZERO for l in sold), ZERO),
            "paid_amount": sum((l["paid_amount"] or ZERO for l in sold), ZERO),
            "balance": sum((l["balance"] or ZERO for l in sold), ZERO),
            "unsold_quantity": sum((l["remaining_quantity"] or ZERO for l in lines if l["line_type"] == "unsold"), ZERO),
        }
        return Response({"count": len(lines), "totals": totals, "results": lines})


class FarmerPaymentSummaryView(APIView):
    """GET farmer/payments/summary/ -> total payable, received, pending, received by UPI / cash / bank."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        farmer = get_effective_farmer(request)
        return Response(FarmerLedger(farmer, request).summary())


class FarmerPaymentHistoryView(APIView):
    """GET farmer/payments/?method=upi|cash|bank&from=&to= -> each payment, newest first, with the lots it paid."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        farmer = get_effective_farmer(request)
        params = request.query_params
        try:
            date_from = _parse_date(params.get("from"), "from")
            date_to = _parse_date(params.get("to"), "to")
        except booking_service.BookingError as exc:
            return Response({"error": exc.message}, status=exc.status)

        history = FarmerLedger(farmer, request).payment_history()
        if params.get("method"):
            history = [h for h in history if h["payment_method"] == params.get("method")]
        if date_from:
            history = [h for h in history if h["paid_date"] and h["paid_date"] >= date_from]
        if date_to:
            history = [h for h in history if h["paid_date"] and h["paid_date"] <= date_to]
        total = sum((h["amount"] for h in history), ZERO)
        return Response({"count": len(history), "total_amount": total, "results": history})
