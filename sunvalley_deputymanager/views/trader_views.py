"""Traders: list, sales, purchase + payment summary / detail, payment history.

Each trader line shows quantity, value, SunValley's commission, and how much of it
the trader has paid SunValley (TraderPayment, recorded by the secretary).
"""
from collections import defaultdict
from django.utils.translation import gettext as _
from django.db.models import F, Q, Sum
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from inventory.models import LotAllocation
from Traders.models import Trader, TraderPayment, TraderSettlement
from Traders.serializers import TraderPaymentHistorySerializer, TraderSettlementDetailSerializer
from Traders.services.trader_totals import trader_totals
from sunvalley_deputymanager.services.deputy_common import ZERO, decimal_or_zero, paginate_queryset, ref
from sunvalley_deputymanager.permissions import IsDeputyManager
from sunvalley_deputymanager.serializers import DeputyTraderListSerializer
from .base import DeputyScopeMixin, _filter_by_params


def _scoped_trader(pk, sunvalleys):
    """Trader `pk` if linked to one of `sunvalleys`, else None."""
    return Trader.objects.filter(id=pk, sunvalleys__in=sunvalleys).distinct().first()


def _trader_not_found_response():
    return Response({"error": _("Trader not found")}, status=status.HTTP_404_NOT_FOUND)


def _trader_sunvalley_refs(trader, sunvalleys):
    """Which of the deputy's SunValleys this trader is linked to."""
    return [ref(v) for v in trader.sunvalleys.filter(id__in=sunvalleys)]


def _trader_payments(trader, sunvalleys, date_from, date_to):
    """A trader's payments to the deputy's SunValleys, newest first, optionally limited by paid date."""
    payments = TraderPayment.objects.filter(
        trader=trader,
        sunvalley__in=sunvalleys,
    ).select_related("settlement").prefetch_related(
        "allocations__trader_settlement__settlement__crop",
        "allocations__trader_settlement__variety",
    ).order_by("-paid_date", "-id")

    if date_from:
        payments = payments.filter(paid_date__gte=date_from)
    if date_to:
        payments = payments.filter(paid_date__lte=date_to)
    return payments


class DeputyTraderListAPIView(DeputyScopeMixin, APIView):
    """Traders linked to the deputy manager's SunValleys, with optional search."""

    permission_classes = [IsDeputyManager]

    def get(self, request):
        traders = Trader.objects.filter(
            sunvalleys__in=self.get_sunvalleys(request)
        ).prefetch_related("sunvalleys").distinct().order_by("name")

        search_query = request.query_params.get("search")
        if search_query:
            traders = traders.filter(
                Q(name__icontains=search_query)
                | Q(company_name__icontains=search_query)
                | Q(phone_number__icontains=search_query)
            )

        serializer = DeputyTraderListSerializer(traders, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class DeputyTraderSalesAPIView(DeputyScopeMixin, APIView):
    """Trader sales grouped trader -> date -> crop -> contributing farmers."""

    permission_classes = [IsDeputyManager]

    FILTERS = {
        "sunvalley_id": "lot__sunvalley_id",
        "trader_id": "trader_id",
        "crop_id": "lot__crop_id",
        "farmer_id": "lot__farmer_id",
        "variety_id": "lot__variety_id",
        "settlement_status": "settlement__status",
        "grade": "lot__grade__iexact",
        "start_date": "settlement__settlement_date__gte",
        "end_date": "settlement__settlement_date__lte",
    }

    def get(self, request):
        sunvalleys = self.get_sunvalleys(request)

        queryset = LotAllocation.objects.filter(
            lot__sunvalley__in=sunvalleys
        ).select_related(
            "trader", "lot", "lot__crop", "lot__variety",
            "lot__sunvalley", "lot__farmer", "settlement",
        )
        queryset, filters = _filter_by_params(queryset, request.query_params, self.FILTERS)

        traders_qs = Trader.objects.filter(sunvalleys__in=sunvalleys).distinct()
        if filters["trader_id"]:
            traders_qs = traders_qs.filter(id=filters["trader_id"])

        trader_data = self._init_trader_data(traders_qs)
        self._aggregate_allocations(queryset, trader_data)

        return Response(self._format_results(trader_data), status=status.HTTP_200_OK)

    def _init_trader_data(self, traders_qs):
        return {
            trader.id: {
                "trader_id": trader.id,
                "trader_name": trader.name,
                "phone_number": trader.phone_number,
                "company_name": trader.company_name,
                "address": trader.address,
                "sales_by_date": {},
            }
            for trader in traders_qs
        }

    def _aggregate_allocations(self, queryset, trader_data):
        for alloc in queryset:
            if not alloc.trader or alloc.trader.id not in trader_data:
                continue

            crop = alloc.lot.crop
            if not crop:
                continue

            sale_date = (
                str(alloc.settlement.settlement_date)
                if alloc.settlement and alloc.settlement.settlement_date
                else "Unknown Date"
            )

            date_group = trader_data[alloc.trader.id]["sales_by_date"].setdefault(
                sale_date, {"date": sale_date, "crops": {}}
            )
            crop_entry = date_group["crops"].setdefault(crop.id, {
                "crop_id": crop.id,
                "crop_name": crop.name,
                "total_quantity_sold": ZERO,
                "total_amount": ZERO,
                "farmers_included": {},
            })

            qty = decimal_or_zero(alloc.quantity)
            amount = qty * decimal_or_zero(alloc.price_per_kg)

            crop_entry["total_quantity_sold"] += qty
            crop_entry["total_amount"] += amount

            farmer = alloc.lot.farmer
            if farmer:
                farmer_entry = crop_entry["farmers_included"].setdefault(farmer.id, {
                    "farmer_id": farmer.id,
                    "farmer_name": (
                        getattr(farmer, "name", None)
                        or getattr(farmer, "full_name", None)
                        or getattr(farmer, "username", None)
                    ),
                    "quantity_contributed": ZERO,
                    "amount_contributed": ZERO,
                })
                farmer_entry["quantity_contributed"] += qty
                farmer_entry["amount_contributed"] += amount

    def _format_results(self, trader_data):
        results = []

        for trader in trader_data.values():
            sales_by_date = trader["sales_by_date"]
            dates = []
            for date in sorted(sales_by_date, reverse=True):
                crops = list(sales_by_date[date]["crops"].values())
                for crop in crops:
                    crop["farmers_included"] = list(crop["farmers_included"].values())
                dates.append({"date": date, "crops": crops})

            trader["sales_by_date"] = dates
            results.append(trader)

        return results


class DeputyTraderPurchaseSummaryAPIView(DeputyScopeMixin, APIView):
    """
    GET traders/payments/  All traders across the deputy manager's assigned
    SunValleys, with total quantity / purchased / SunValley commission /
    paid / pending and a status (paid / partial / not_paid).
    ?status=paid|partial|not_paid|pending  (pending = anything still owed)
    Deputy-manager equivalent of TraderViewSet.summary() for a SunValley admin.
    """

    permission_classes = [IsDeputyManager]

    def get(self, request):
        sunvalleys = self.get_sunvalleys(request)

        qp = request.query_params
        status_filter = qp.get("status")
        date_from = qp.get("date_from")
        date_to = qp.get("date_to")
        trader_id = qp.get("trader_id")
        sunvalley_id = qp.get("sunvalley_id")

        if sunvalley_id:
            sunvalleys = sunvalleys.filter(id=sunvalley_id)
            if not sunvalleys.exists():
                return Response(
                    {"error": _("sunvalley_id is not assigned to this deputy manager")},
                    status=403,
                )

        traders = Trader.objects.filter(sunvalleys__in=sunvalleys).distinct()
        if trader_id:
            traders = traders.filter(id=trader_id)

        # every line in range, grouped by trader in one query
        ts_qs = TraderSettlement.objects.filter(
            settlement__sunvalley__in=sunvalleys
        ).select_related("settlement")
        if date_from:
            ts_qs = ts_qs.filter(settlement__settlement_date__gte=date_from)
        if date_to:
            ts_qs = ts_qs.filter(settlement__settlement_date__lte=date_to)

        lines_by_trader = defaultdict(list)
        for line in ts_qs:
            lines_by_trader[line.trader_id].append(line)

        results = []

        for trader in traders:
            lines = lines_by_trader.get(trader.id)
            if not lines:  # no settlements in range
                continue

            totals = trader_totals(lines)
            if status_filter == "pending":
                if totals["total_pending"] <= 0:
                    continue
            elif status_filter and status_filter != totals["status"]:
                continue

            results.append({
                "trader_id": trader.id,
                "trader_name": trader.name,
                "phone_number": trader.phone_number,
                "company_name": trader.company_name,
                "sunvalleys": _trader_sunvalley_refs(trader, sunvalleys),
                **totals,
            })

        return Response({
            "filters": {
                "status": status_filter,
                "date_from": date_from,
                "date_to": date_to,
                "trader_id": trader_id,
                "sunvalley_id": sunvalley_id,
            },
            "count": len(results),
            "results": results,
        })


class DeputyTraderPurchaseDetailAPIView(DeputyScopeMixin, APIView):
    """
    GET traders/<pk>/payments/  What one trader bought across the deputy
    manager's assigned SunValleys, with SunValley's commission per line,
    lines split by paid / partial / not_paid, and paginated payment history.
    ?status=paid|partial|not_paid narrows `settlements`.
    Deputy-manager equivalent of TraderViewSet.details() for a SunValley admin.
    """

    permission_classes = [IsDeputyManager]

    def get(self, request, pk):
        sunvalleys = self.get_sunvalleys(request)

        trader = _scoped_trader(pk, sunvalleys)
        if not trader:
            return _trader_not_found_response()

        status_filter = request.query_params.get("status")
        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")

        ts_qs = TraderSettlement.objects.filter(
            trader=trader,
            settlement__sunvalley__in=sunvalleys,
        ).select_related("settlement", "settlement__crop", "variety").order_by("settlement__settlement_date", "id")

        if date_from:
            ts_qs = ts_qs.filter(settlement__settlement_date__gte=date_from)
        if date_to:
            ts_qs = ts_qs.filter(settlement__settlement_date__lte=date_to)

        paid_qs = ts_qs.filter(paid_amount__gte=F("total_amount"))
        unpaid_qs = ts_qs.filter(paid_amount=0)
        partial_qs = ts_qs.filter(paid_amount__gt=0).exclude(paid_amount__gte=F("total_amount"))

        status_map = {"paid": paid_qs, "partial": partial_qs, "not_paid": unpaid_qs}
        settlements_qs = status_map.get(status_filter, ts_qs)

        payments = _trader_payments(trader, sunvalleys, date_from, date_to)
        payment_page, payment_pagination = paginate_queryset(payments, request)

        return Response({
            "trader_id": trader.id,
            "trader_name": trader.name,
            "phone_number": trader.phone_number,
            "company_name": trader.company_name,
            "sunvalleys": _trader_sunvalley_refs(trader, sunvalleys),

            "summary": trader_totals(ts_qs),

            "settlements": TraderSettlementDetailSerializer(settlements_qs, many=True).data,
            "paid_settlements": TraderSettlementDetailSerializer(paid_qs, many=True).data,
            "partially_paid_settlements": TraderSettlementDetailSerializer(partial_qs, many=True).data,
            "unpaid_settlements": TraderSettlementDetailSerializer(unpaid_qs, many=True).data,

            "payment_history": TraderPaymentHistorySerializer(payment_page, many=True).data,
            "payment_history_pagination": payment_pagination,
        })


class DeputyTraderPaymentHistoryAPIView(DeputyScopeMixin, APIView):
    """
    GET traders/<pk>/payment-history/  Payments one trader made to the deputy
    manager's assigned SunValleys, newest first, paginated.
    ?date_from=&date_to=&payment_method=cash|upi|bank&page=&page_size=
    Deputy-manager equivalent of TraderViewSet.payment_history() for a SunValley admin.
    """

    permission_classes = [IsDeputyManager]

    def get(self, request, pk):
        sunvalleys = self.get_sunvalleys(request)

        trader = _scoped_trader(pk, sunvalleys)
        if not trader:
            return _trader_not_found_response()

        payments = _trader_payments(
            trader,
            sunvalleys,
            request.query_params.get("date_from"),
            request.query_params.get("date_to"),
        )
        payment_method = request.query_params.get("payment_method")
        if payment_method:
            payments = payments.filter(payment_method=payment_method)

        total_amount = payments.aggregate(total=Sum("amount"))["total"] or ZERO

        page, pagination = paginate_queryset(payments, request)

        return Response({
            "trader_id": trader.id,
            "trader_name": trader.name,
            "sunvalleys": _trader_sunvalley_refs(trader, sunvalleys),
            "total_amount_in_range": total_amount,
            "results": TraderPaymentHistorySerializer(page, many=True).data,
            "pagination": pagination,
        })

