"""Traders: list, sales, purchase summary / detail (quantity, value and SunValley's commission).

SunValley is the trader; trader -> SunValley payments are not tracked or shown.
"""
from collections import defaultdict
from django.utils.translation import gettext as _
from django.db.models import Q
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from inventory.models import LotAllocation
from Traders.models import Trader, TraderSettlement
from Traders.serializers import TraderSettlementDetailSerializer
from Traders.services.trader_totals import trader_totals
from sunvalley_deputymanager.services.deputy_common import ZERO, decimal_or_zero, ref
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
    SunValleys, with total quantity / purchased / SunValley commission.
    Deputy-manager equivalent of TraderViewSet.summary() for a SunValley admin.
    """

    permission_classes = [IsDeputyManager]

    def get(self, request):
        sunvalleys = self.get_sunvalleys(request)

        qp = request.query_params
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

            results.append({
                "trader_id": trader.id,
                "trader_name": trader.name,
                "phone_number": trader.phone_number,
                "company_name": trader.company_name,
                "sunvalleys": _trader_sunvalley_refs(trader, sunvalleys),
                **trader_totals(lines),
            })

        return Response({
            "filters": {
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
    manager's assigned SunValleys, with SunValley's commission per line.
    Deputy-manager equivalent of TraderViewSet.details() for a SunValley admin.
    """

    permission_classes = [IsDeputyManager]

    def get(self, request, pk):
        sunvalleys = self.get_sunvalleys(request)

        trader = _scoped_trader(pk, sunvalleys)
        if not trader:
            return _trader_not_found_response()

        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")

        ts_qs = TraderSettlement.objects.filter(
            trader=trader,
            settlement__sunvalley__in=sunvalleys,
        ).select_related("settlement", "settlement__crop", "variety")

        if date_from:
            ts_qs = ts_qs.filter(settlement__settlement_date__gte=date_from)
        if date_to:
            ts_qs = ts_qs.filter(settlement__settlement_date__lte=date_to)

        return Response({
            "trader_id": trader.id,
            "trader_name": trader.name,
            "phone_number": trader.phone_number,
            "company_name": trader.company_name,
            "sunvalleys": _trader_sunvalley_refs(trader, sunvalleys),

            "summary": trader_totals(ts_qs),

            "settlements": TraderSettlementDetailSerializer(ts_qs, many=True).data,
        })
