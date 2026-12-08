"""Crop-wise stock for the deputy manager."""
from decimal import Decimal
from django.db.models import Sum
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from inventory.models import Lot, LotAllocation, StockEntry
from sunvalley_deputymanager.services.deputy_common import ZERO, decimal_or_zero, ref
from sunvalley_deputymanager.permissions import IsDeputyManager
from sunvalley_deputymanager.services.stock_summary import get_stock_summary
from .base import DeputyScopeMixin, _filter_by_params


class DeputyCropStockAPIView(DeputyScopeMixin, APIView):
    """Open (non-closed, non-trashed) stock, grouped
    crop -> farmer -> arrival date -> lots."""

    permission_classes = [IsDeputyManager]

    def get(self, request):
        queryset = Lot.objects.filter(
            sunvalley__in=self.get_sunvalleys(request),
            is_trashed=False,
        ).select_related(
            "crop", "variety", "sunvalley", "farmer"
        ).order_by(
            "crop__name",
            "farmer__name",
            "-arrival_date",
            "-id",
        )

        queryset, filters = _filter_by_params(
            queryset,
            request.query_params,
            {
                "sunvalley_id": "sunvalley_id",
                "crop_id": "crop_id",
                "variety_id": "variety_id",
                "grade": "grade",
                "farmer_id": "farmer_id",
                "start_date": "arrival_date__gte",
                "end_date": "arrival_date__lte",
            },
        )

        allocated_map = self._allocated_map(queryset)
        results = self._build_crop_tree(queryset, allocated_map)

        # Build the summary from stock movements and actual allocations.
        sunvalley_ids = self.get_sunvalleys(request).values_list("id", flat=True)

        stock_qs = StockEntry.objects.filter(
            sunvalley_id__in=sunvalley_ids,
            entry_type="IN",
        )

        allocation_qs = LotAllocation.objects.filter(
            settlement__sunvalley_id__in=sunvalley_ids,
        )

        params = request.query_params

        start_date = params.get("start_date")
        end_date = params.get("end_date")
        crop_id = params.get("crop_id")
        variety_id = params.get("variety_id")
        grade = params.get("grade")
        farmer_id = params.get("farmer_id")
        trader_id = params.get("trader_id")
        sunvalley_id = params.get("sunvalley_id")

        # Apply date filters to the date each event occurred.
        if start_date:
            stock_qs = stock_qs.filter(date__gte=start_date)
            allocation_qs = allocation_qs.filter(
                settlement__settlement_date__gte=start_date
            )

        if end_date:
            stock_qs = stock_qs.filter(date__lte=end_date)
            allocation_qs = allocation_qs.filter(
                settlement__settlement_date__lte=end_date
            )

        if crop_id:
            stock_qs = stock_qs.filter(crop_id=crop_id)
            allocation_qs = allocation_qs.filter(lot__crop_id=crop_id)

        if variety_id:
            stock_qs = stock_qs.filter(variety_id=variety_id)
            allocation_qs = allocation_qs.filter(lot__variety_id=variety_id)

        if grade:
            stock_qs = stock_qs.filter(grade=grade)
            allocation_qs = allocation_qs.filter(lot__grade=grade)

        if farmer_id:
            stock_qs = stock_qs.filter(farmer_id=farmer_id)
            allocation_qs = allocation_qs.filter(lot__farmer_id=farmer_id)

        if trader_id:
            allocation_qs = allocation_qs.filter(trader_id=trader_id)

        if sunvalley_id:
            stock_qs = stock_qs.filter(sunvalley_id=sunvalley_id)
            allocation_qs = allocation_qs.filter(
                settlement__sunvalley_id=sunvalley_id
            )

        summary = get_stock_summary(
            stock_qs=stock_qs,
            allocation_qs=allocation_qs,
        )

        return Response({
            "filters": filters,
            "summary": {
            "total_stock_received": summary["total_stock_received"],
            "total_remaining_stock": summary["remaining_stock"],
            "total_sold_stock": summary["total_stock_sold"],
            },
            "count": len(results),
            "results": results,
        }, status=status.HTTP_200_OK)

    # -- initial stock: Lot.total_quantity is the source of truth --------

    @staticmethod
    def _allocated_map(queryset):
        """{lot_id: allocated qty} in one query (only used as fallback)."""
        rows = (
            LotAllocation.objects
            .filter(lot_id__in=queryset.order_by().values("pk"))
            .order_by()
            .values("lot_id")
            .annotate(qty=Sum("quantity"))
        )
        return {r["lot_id"]: r["qty"] or ZERO for r in rows}

    @staticmethod
    def _resolve_initial_stock(lot, allocated_map):
        total = lot.total_quantity
        if total is not None and total > 0:
            return Decimal(total)
        # legacy lots without total_quantity: what's left + what's sold
        computed = decimal_or_zero(lot.remaining_quantity) + allocated_map.get(lot.id, ZERO)
        return max(computed, ZERO)

    # -- crop -> farmer -> date -> lots tree --

    @staticmethod
    def _add_stock(totals, initial_stock, remaining_stock):
        totals["total_stock"] += remaining_stock
        totals["total_remaining_stock"] += remaining_stock
        totals["total_stock_got"] += initial_stock
        totals["total_sold_stock"] += initial_stock - remaining_stock

    
    def _build_crop_tree(self, queryset, allocated_map):
        crop_data = {}

        for lot in queryset:
            if not lot.crop:
                continue

            initial_stock = self._resolve_initial_stock(
                lot, allocated_map
            )
            remaining_stock = decimal_or_zero(
                lot.remaining_quantity
            )
            sold_stock = max(
                initial_stock - remaining_stock, ZERO
            )

            crop = crop_data.setdefault(lot.crop.id, {
                "crop_id": lot.crop.id,
                "crop_name": lot.crop.name,
                "total_stock": ZERO,
                "total_stock_got": ZERO,
                "total_remaining_stock": ZERO,
                "total_sold_stock": ZERO,
                "varieties": {},
            })

            # Group by variety; None is a valid variety group.
            variety_id = lot.variety_id
            variety_key = variety_id

            variety = crop["varieties"].setdefault(
                variety_key, {
                    "variety_id": variety_id,
                    "variety_name": (
                        lot.variety.translated_name if lot.variety else None
                    ),
                    "total_stock": ZERO,
                    "total_stock_got": ZERO,
                    "total_remaining_stock": ZERO,
                    "total_sold_stock": ZERO,
                    "grades": {},
                }
            )

            # Keep different grades separate.
            grade_key = (
                str(lot.grade).strip()
                if lot.grade is not None else None
            )

            grade = variety["grades"].setdefault(
                grade_key, {
                    "grade": grade_key,
                    "total_stock": ZERO,
                    "total_stock_got": ZERO,
                    "total_remaining_stock": ZERO,
                    "total_sold_stock": ZERO,
                    "farmers": {},
                }
            )

            farmer_id = lot.farmer_id
            farmer_name = (
                lot.farmer.name if lot.farmer
                else "Unknown Farmer"
            )

            farmer = grade["farmers"].setdefault(
                farmer_id, {
                    "farmer_id": farmer_id,
                    "farmer_name": farmer_name,
                    "total_stock": ZERO,
                    "total_stock_got": ZERO,
                    "total_remaining_stock": ZERO,
                    "total_sold_stock": ZERO,
                    "stock_by_date": {},
                }
            )

            # Update totals at every parent level.
            for node in (crop, variety, grade, farmer):
                node["total_stock"] += remaining_stock
                node["total_stock_got"] += initial_stock
                node["total_remaining_stock"] += remaining_stock
                node["total_sold_stock"] += sold_stock

            date_key = (
                str(lot.arrival_date)
                if lot.arrival_date else "Unknown Date"
            )

            date_group = farmer["stock_by_date"].setdefault(
                date_key, {
                    "arrival_date": date_key,
                    "total_stock_got_on_date": ZERO,
                    "remaining_stock_on_date": ZERO,
                    "sold_stock_on_date": ZERO,
                    "lots": [],
                }
            )

            date_group["total_stock_got_on_date"] += initial_stock
            date_group["remaining_stock_on_date"] += remaining_stock
            date_group["sold_stock_on_date"] += sold_stock

            date_group["lots"].append({
                "lot_id": lot.id,
                "sunvalley": ref(lot.sunvalley),
                "farmer": {
                    "id": farmer_id,
                    "name": farmer_name,
                },
                "crop": ref(lot.crop),
                "variety": ref(lot.variety),
                "grade": lot.grade,
                "initial_stock": initial_stock,
                "remaining_stock": remaining_stock,
                "sold_stock": sold_stock,
                "arrival_date": lot.arrival_date,
                "arrival_time": lot.arrival_time,
                "is_closed": lot.is_closed,
            })

        return self._finalize_crop_tree(crop_data)


    def _finalize_crop_tree(self, crop_data):
        results = []

        for crop in crop_data.values():
            varieties = []

            for variety in crop["varieties"].values():
                grades = []

                for grade in variety["grades"].values():
                    farmers = []

                    for farmer in grade["farmers"].values():
                        farmer["stock_by_date"] = sorted(
                            farmer["stock_by_date"].values(),
                            key=lambda item: item["arrival_date"],
                            reverse=True,
                        )

                        farmers.append(farmer)

                    farmers.sort(
                        key=lambda item:
                            (item["farmer_name"] or "").lower()
                    )

                    grade["farmers"] = farmers
                    grades.append(grade)

                grades.sort(
                    key=lambda item: (
                        item["grade"] or ""
                    )
                )

                variety["grades"] = grades
                varieties.append(variety)

            varieties.sort(
                key=lambda item:
                    (item["variety_name"] or "").lower()
            )

            crop["varieties"] = varieties
            results.append(crop)

        results.sort(
            key=lambda item: (item["crop_name"] or "").lower()
        )

        return results
