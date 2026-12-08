"""Stock dashboard, filters, date-wise stock and carry-forward stock."""
from django.utils.translation import gettext as _
from rest_framework.views import APIView
from rest_framework.response import Response
from django.db.models import Sum, Case, When, F
from sympy.ntheory import qs
from inventory.models import StockEntry, Lot
from rest_framework.permissions import IsAuthenticated
from django.utils import timezone
from decimal import Decimal
import datetime
from crops.services.local_names import LocalNames
from inventory.services.sunvalley_crops import SunValleyCrops, sunvalley_crop_filter
from inventory.services import stock_summary


class StockDashboardView(APIView):
    """
    Stock grouped by  date → crop → variety → grade.
    Each group lists farmers (merged, one row per farmer) with their
    received / sold / trashed / available quantities.

    Group totals:
        received_stock   what arrived
        sold_stock       sold from it (on any later day)
        trashed_stock    thrown away
        total_stock      stock left = received - sold - trashed (same as available_stock)
    Farmer rows: received, sold, trashed, quantity (left) and available (left).
    Day-, week-, month- and year-wise movement: GET inventory/stock-summary/.

    Built from Lot (not StockEntry) so a sale is always counted against the
    day the stock ARRIVED, even if it was sold on a later date.

    Query params (all optional):
        date=YYYY-MM-DD      single arrival date
        date_from / date_to  arrival date range
        crop_id, variety_id, grade
        only_available=true  hide groups with nothing left
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        admin = getattr(request.user, "sunvalleyadmin", None)
        names = LocalNames()
        list_crops = SunValleyCrops()
        if not admin:
            return Response({"error": _("Only SunValley admin allowed")}, status=403)

        p = request.query_params
        for name in ("date", "date_from", "date_to"):
            if p.get(name):
                try:
                    datetime.date.fromisoformat(p[name].strip())
                except ValueError:
                    return Response({"error": _("Dates must be in YYYY-MM-DD format.")}, status=400)

        qs = Lot.objects.filter(sunvalley=admin.sunvalley).select_related(
            "crop", "variety", "farmer"
        )

        if p.get("date"):
            qs = qs.filter(arrival_date=p["date"].strip())
        if p.get("date_from"):
            qs = qs.filter(arrival_date__gte=p["date_from"].strip())
        if p.get("date_to"):
            qs = qs.filter(arrival_date__lte=p["date_to"].strip())
        if p.get("crop_id"):
            qs = qs.filter(crop_id=p["crop_id"])
        if p.get("variety_id"):
            qs = qs.filter(variety_id=p["variety_id"])
        if p.get("grade"):
            qs = qs.filter(grade=str(p["grade"]).strip())
        qs = qs.filter(**sunvalley_crop_filter(admin.sunvalley, p))

        zero = Decimal("0")
        groups = {}

        for lot in qs:
            grade = str(lot.grade).strip() if lot.grade is not None else None
            key = (lot.arrival_date, lot.crop_id, lot.variety_id, grade)

            g = groups.get(key)
            if g is None:
                g = groups[key] = {
                    "stock_date": lot.arrival_date,
                    "crop": {"id": lot.crop.id, "name": lot.crop.name},
                    "variety": (
                        {"id": lot.variety.id, "name": lot.variety.translated_name}
                        if lot.variety else None
                    ),
                    "grade": grade,
                    "local_name": names.get(lot.sunvalley_id, lot.crop_id, lot.variety_id),
                    "sunvalley_crop": list_crops.id(lot.sunvalley_id, lot.crop_id, lot.variety_id),
                    "total_stock": zero,
                    "received_stock": zero,
                    "sold_stock": zero,
                    "trashed_stock": zero,
                    "available_stock": zero,
                    "lot_count": 0,
                    "_farmers": {},
                }

            total = lot.total_quantity or zero
            remaining = lot.remaining_quantity or zero
            sold = total - remaining
            trashed = remaining if lot.is_trashed else zero
            available = zero if lot.is_trashed else remaining

            g["total_stock"] += available
            g["received_stock"] += total
            g["sold_stock"] += sold
            g["trashed_stock"] += trashed
            g["available_stock"] += available
            g["lot_count"] += 1

            f = g["_farmers"].get(lot.farmer_id)
            if f is None:
                f = g["_farmers"][lot.farmer_id] = {
                    "farmer_id": lot.farmer_id,
                    "farmer_name": lot.farmer.name if lot.farmer else "Unknown",
                    "quantity": zero,
                    "received": zero,
                    "sold": zero,
                    "trashed": zero,
                    "available": zero,
                    "lot_ids": [],
                }
            f["quantity"] += available
            f["received"] += total
            f["sold"] += sold
            f["trashed"] += trashed
            f["available"] += available
            f["lot_ids"].append(lot.id)

        results = []
        for g in groups.values():
            g["farmers"] = sorted(
                g.pop("_farmers").values(), key=lambda x: x["farmer_name"]
            )
            if p.get("only_available") == "true" and g["available_stock"] <= 0:
                continue
            results.append(g)

        # newest date first, then crop, variety, grade
        results.sort(key=lambda r: (
            -r["stock_date"].toordinal(),
            r["crop"]["name"],
            r["variety"]["name"] if r["variety"] else "",
            r["grade"] or "",
        ))

        return Response({"count": len(results), "results": results})


class StockFilterView(APIView):

    def get(self, request):

        admin = request.user.sunvalleyadmin

        crop_id = request.query_params.get("crop_id")
        date = request.query_params.get("date")

        qs = StockEntry.objects.filter(sunvalley=admin.sunvalley)

        if crop_id:
            qs = qs.filter(crop_id=crop_id)

        if date:
            qs = qs.filter(date=date)

        qs = qs.filter(**sunvalley_crop_filter(admin.sunvalley, request.query_params))

        total_in = qs.filter(entry_type="IN").aggregate(total=Sum("quantity"))["total"] or 0
        total_out = qs.filter(entry_type="OUT").aggregate(total=Sum("quantity"))["total"] or 0

        return Response({
            "total": total_in,
            "sold": total_out,
            "available": total_in - total_out
        })


class DateWiseStockView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        admin = request.user.sunvalleyadmin
        names = LocalNames()
        list_crops = SunValleyCrops()

        crop_id = request.query_params.get("crop_id")
        stock_date = request.query_params.get("date")

        qs = StockEntry.objects.filter(
            sunvalley=admin.sunvalley
        )

        if stock_date:
            qs = qs.filter(date=stock_date)

        if crop_id:
            qs = qs.filter(crop_id=crop_id)

        qs = qs.filter(**sunvalley_crop_filter(admin.sunvalley, request.query_params))

        grouped = qs.values(
            "date",
            "crop",
            "crop__name",
            "variety",
            "variety__name",
            "grade"
        ).annotate(
            total_in=Sum(
                Case(
                    When(
                        entry_type="IN",
                        then=F("quantity")
                    )
                )
            ),
            total_out=Sum(
                Case(
                    When(
                        entry_type="OUT",
                        then=F("quantity")
                    )
                )
            )
        ).order_by(
            "-date",
            "crop__name"
        )

        results = []

        for item in grouped:

            total_in = item["total_in"] or 0
            total_out = item["total_out"] or 0

            results.append({
                "stock_date": item["date"],

                "crop": {
                    "id": item["crop"],
                    "name": item["crop__name"]
                },

                "variety": {
                    "id": item["variety"],
                    "name": item["variety__name"]
                } if item["variety"] else None,

                "grade": item["grade"],
                "local_name": names.get(admin.sunvalley_id, item["crop"], item["variety"]),
                "sunvalley_crop": list_crops.id(admin.sunvalley_id, item["crop"], item["variety"]),

                "total_stock": total_in,

                "sold_stock": total_out,

                "available_stock": total_in - total_out
            })

        return Response({
            "count": len(results),
            "results": results
        })


class CarryForwardStockView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        admin = request.user.sunvalleyadmin
        names = LocalNames()
        list_crops = SunValleyCrops()

        today = timezone.now().date()

        # ✅ FILTERS
        date = request.query_params.get("date")

        crop_id = request.query_params.get("crop_id")

        grade = request.query_params.get("grade")

        variety_id = request.query_params.get("variety_id")

        # =====================================
        # BASE QUERY
        # =====================================

        qs = Lot.objects.filter(
            sunvalley=admin.sunvalley,
            remaining_quantity__gt=0,is_trashed=False

        ).select_related(
            "crop",
            "variety",
            "farmer"
        )

        # =====================================
        # DATE FILTER LOGIC
        # =====================================

        # ✅ IF DATE GIVEN
        # show carry forward before that date
        if date:

            qs = qs.filter(
                arrival_date__lt=date
            )

        # ✅ DEFAULT
        # show previous unsold lots
        else:

            qs = qs.filter(
                arrival_date__lt=today
            )

        # =====================================
        # OPTIONAL FILTERS
        # =====================================

        if crop_id:
            qs = qs.filter(crop_id=crop_id)

        if grade:
            qs = qs.filter(grade=grade)

        if variety_id:
            qs = qs.filter(variety_id=variety_id)

        qs = qs.filter(**sunvalley_crop_filter(admin.sunvalley, request.query_params))

        # FIFO ORDER
        qs = qs.order_by(
            "arrival_date",
            "arrival_time"
        )

        data = []

        for lot in qs:

            compare_date = date if date else today

            data.append({

                "lot_id": lot.id,

                "farmer": {
                    "id": lot.farmer.id,
                    "name": lot.farmer.name
                },

                "crop": {
                    "id": lot.crop.id,
                    "name": lot.crop.name
                },

                "variety": {
                    "id": lot.variety.id if lot.variety else None,
                    "name": lot.variety.translated_name if lot.variety else None
                },

                "grade": lot.grade,
                "local_name": names.get(admin.sunvalley_id, lot.crop_id, lot.variety_id),
                "sunvalley_crop": list_crops.id(admin.sunvalley_id, lot.crop_id, lot.variety_id),

                "total_quantity": lot.total_quantity,

                "remaining_quantity": lot.remaining_quantity,

                "arrival_date": lot.arrival_date,

                "arrival_time": lot.arrival_time,

                # ✅ DAYS CARRY FORWARD
                "carry_forward_days": (
                    compare_date - lot.arrival_date
                ).days if hasattr(compare_date, "day") else None
            })

        return Response({

            "filter_date": date if date else today,

            "count": qs.count(),

            "results": data
        })


class StockSummaryView(APIView):
    """
    GET inventory/stock-summary/?period=daily|weekly|monthly|yearly (default daily)
        &date_from=YYYY-MM-DD &date_to=YYYY-MM-DD &crop_id= &variety_id= &grade= &sunvalley_crop=

    Per period (newest first) and per crop + variety + grade: opening, received, sold, trashed and
    closing stock, with period totals. Sales count on the day they were sold.
    Default range: 30 days / 12 weeks / 12 months / every year with stock.
    The numbers are built in inventory/services/stock_summary.py.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        admin = getattr(request.user, "sunvalleyadmin", None)
        if not admin:
            return Response({"error": _("Only SunValley admin allowed")}, status=403)

        p = request.query_params
        period = (p.get("period") or "daily").strip().lower()
        if period not in stock_summary.PERIODS:
            return Response(
                {"error": _("period must be one of: %(periods)s.") % {"periods": ", ".join(stock_summary.PERIODS)}},
                status=400,
            )
        try:
            date_from = datetime.date.fromisoformat(p["date_from"]) if p.get("date_from") else None
            date_to = datetime.date.fromisoformat(p["date_to"]) if p.get("date_to") else None
        except ValueError:
            return Response({"error": _("Dates must be in YYYY-MM-DD format.")}, status=400)
        today = timezone.localdate()
        if date_from and date_to is None and date_from > today:
            date_to = date_from
        if date_from and date_to and date_from > date_to:
            return Response({"error": _("date_from must be on or before date_to.")}, status=400)

        filters = {}
        if p.get("crop_id"):
            filters["crop_id"] = p["crop_id"]
        if p.get("variety_id"):
            filters["variety_id"] = p["variety_id"]
        if p.get("grade"):
            filters["grade"] = str(p["grade"]).strip()
        filters.update(sunvalley_crop_filter(admin.sunvalley, p))

        body = stock_summary.build_summary(
            admin.sunvalley, period, date_from, date_to, filters, LocalNames(), SunValleyCrops(), today,
        )
        if body is None:
            return Response(
                {"error": _("Choose a shorter range: at most %(max)s periods.") % {"max": stock_summary.MAX_PERIODS}},
                status=400,
            )
        return Response(body)
