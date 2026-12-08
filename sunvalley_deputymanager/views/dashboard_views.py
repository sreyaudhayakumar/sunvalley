"""Deputy manager dashboard summary."""
from django.utils.translation import gettext as _
from collections import defaultdict
from decimal import Decimal
from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from accounts.models import CustomUser
from harvest.models import HarvestCrop
from inventory.models import Lot, LotAllocation, StockEntry
from Traders.models import FarmerSettlement, Settlement, Trader
from sunvalley_deputymanager.services.commission import (
    build_commission_report,
    commission_filters_echo,
    commission_lookups,
)
from sunvalley_deputymanager.services.deputy_common import ZERO, get_deputy_manager_safe, ref
from sunvalley_deputymanager.services.periods import (
    GROUP_BY_CHOICES,
    PERIOD_CHOICES,
    bucket_end,
    bucket_label,
    bucket_start,
    resolve_period,
)
from sunvalley_deputymanager.permissions import IsDeputyManager
from sunvalley_deputymanager.services.stock_summary import get_stock_summary
from .base import _apply_matching_filter


class Deputy_ManagerDashboardSummaryAPIView(APIView):
    """Deputy manager dashboard: today/date-wise/crop-wise/farmer-wise
    stock, sales, payment and commission summaries across the manager's
    SunValleys."""

    permission_classes = [IsAuthenticated, IsDeputyManager]

    # Field paths per logical filter, one per underlying queryset.
    # `harvest` has no date mapping: HarvestCrop has no usable date field.
    DATE_FIELDS = {
        "stock": "date",
        "lot": "arrival_date",
        "settlement": "settlement_date",
        "payment": "settlement__settlement_date",
        "allocation": "settlement__settlement_date",
    }
    CROP_FIELDS = {
        "stock": "crop_id",
        "lot": "crop_id",
        "settlement": "crop_id",
        "payment": "settlement__crop_id",
        "allocation": "settlement__crop_id",
        "harvest": "crop__master_crop_id",
    }

    def get(self, request):
        deputy_manager = get_deputy_manager_safe(request.user)

        if not deputy_manager:
            return Response(
                {"error": _("Deputy manager profile not found")}, status=403
            )

        sunvalleys = deputy_manager.sunvalleys.all()

        if not sunvalleys.exists():
            return Response(
                {"error": _("No SunValley assigned to this deputy manager")}, status=403
            )

        qp = request.query_params

        date = qp.get("date")
        start_date = qp.get("start_date")
        end_date = qp.get("end_date")
        crop_id = qp.get("crop_id")
        farmer_id = qp.get("farmer_id")
        trader_id = qp.get("trader_id")

        # `status` is a backward-compatible alias for `payment_status`.
        payment_status = qp.get("payment_status") or qp.get("status")

        min_stock = qp.get("min_stock")
        max_stock = qp.get("max_stock")

        # period: shortcut for start_date/end_date. Explicit dates win
        # over the period's bounds; an exact `date` disables it.
        period = qp.get("period")
        group_by = (qp.get("group_by") or "day").lower()

        if group_by not in GROUP_BY_CHOICES:
            return Response(
                {"error": _("Invalid group_by. Allowed: %(group_by_choices)s") % {"group_by_choices": ', '.join(GROUP_BY_CHOICES)}},
                status=400,
            )

        try:
            commission_filters = commission_lookups(qp)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=400)

        if period and not date:
            try:
                period_start, period_end = resolve_period(
                    period.lower(), timezone.localdate()
                )
            except ValueError:
                return Response(
                    {"error": _("Invalid period. Allowed: %(period_choices)s") % {"period_choices": ', '.join(PERIOD_CHOICES)}},
                    status=400,
                )
            start_date = start_date or period_start.isoformat()
            end_date = end_date or period_end.isoformat()

        # sunvalley_ids ("2" or "1,2,3") can only narrow the deputy's own SunValleys.
        sunvalley_ids_param = qp.get("sunvalley_ids")

        if sunvalley_ids_param:
            requested_sunvalley_ids = [v.strip() for v in sunvalley_ids_param.split(",") if v.strip()]
            sunvalleys = sunvalleys.filter(id__in=requested_sunvalley_ids)

            if not sunvalleys.exists():
                return Response(
                    {
                        "error": (
                            _("None of the requested sunvalley_ids are assigned "
                            "to this deputy manager")
                        )
                    },
                    status=403,
                )

        querysets = self._base_querysets(sunvalleys)
        querysets = self._apply_filters(
            querysets, date, start_date, end_date, crop_id, farmer_id,
            trader_id, payment_status, min_stock, max_stock,
            commission_filters,
        )

        stock_qs = querysets["stock"]
        lot_qs = querysets["lot"]
        settlement_qs = querysets["settlement"]
        payment_qs = querysets["payment"]
        allocation_qs = querysets["allocation"]
        harvest_qs = querysets["harvest"]

        # Commission totals + by SunValley / crop / rate, built from
        # allocations so farmer/trader filters slice it exactly.
        commission_report = build_commission_report(
            allocation_qs, dimensions=("sunvalley", "crop", "commission_rate")
        )

        return Response({
            "filters": {
                "date": date,
                "period": period,
                "group_by": group_by,
                "start_date": start_date,
                "end_date": end_date,
                "crop_id": crop_id,
                "farmer_id": farmer_id,
                "trader_id": trader_id,
                "payment_status": payment_status,
                "min_stock": min_stock,
                "max_stock": max_stock,
                **commission_filters_echo(qp),
                # the SunValleys actually applied, after narrowing
                "sunvalley_ids": list(sunvalleys.values_list("id", flat=True)),
            },
                        "today_summary": self._today_summary(
                stock_qs=stock_qs,
                payment_qs=payment_qs,
                lot_qs=lot_qs,
                allocation_qs=allocation_qs,
                sunvalleys=sunvalleys,
                commission_total=commission_report["summary"]["commission_earned"],
                farmer_id=farmer_id,
                trader_id=trader_id,
            ),
            "commission_summary": {
                **commission_report["summary"],
                **commission_report["breakdown"],
            },
            "date_wise_summary": self._date_wise_summary(
                stock_qs=stock_qs,
                allocation_qs=allocation_qs,
                payment_qs=payment_qs,
                group_by=group_by,
            ),
            "crop_wise_summary": self._crop_wise_summary(stock_qs),
            "farmer_wise_details": self._farmer_wise_details(
                lot_qs, harvest_qs, payment_qs, allocation_qs
            ),
        })

    # -- queryset construction -----------------------------------------

    def _base_querysets(self, sunvalleys):
        return {
            "stock": StockEntry.objects.filter(sunvalley__in=sunvalleys).select_related(
                "crop", "farmer"
            ),
            "lot": Lot.objects.filter(sunvalley__in=sunvalleys).select_related("farmer", "crop"),
            "settlement": Settlement.objects.filter(sunvalley__in=sunvalleys),
            "payment": FarmerSettlement.objects.filter(
                settlement__sunvalley__in=sunvalleys
            ).select_related("farmer", "settlement"),
            "allocation": LotAllocation.objects.filter(
                settlement__sunvalley__in=sunvalleys
            ).select_related("trader", "lot", "settlement"),
            "harvest": HarvestCrop.objects.filter(
                harvest__sunvalley__in=sunvalleys
            ).select_related("harvest", "harvest__farmer"),
        }

    def _apply_filters(
        self, querysets, date, start_date, end_date, crop_id, farmer_id,
        trader_id, payment_status, min_stock, max_stock,
        commission_filters=None,
    ):
        querysets = _apply_matching_filter(querysets, self.DATE_FIELDS, date)
        querysets = _apply_matching_filter(querysets, self.DATE_FIELDS, start_date, "gte")
        querysets = _apply_matching_filter(querysets, self.DATE_FIELDS, end_date, "lte")
        querysets = _apply_matching_filter(querysets, self.CROP_FIELDS, crop_id)

        if farmer_id:
            querysets["stock"] = querysets["stock"].filter(farmer_id=farmer_id)
            querysets["lot"] = querysets["lot"].filter(farmer_id=farmer_id)
            querysets["payment"] = querysets["payment"].filter(farmer_id=farmer_id)
            querysets["harvest"] = querysets["harvest"].filter(
                harvest__farmer_id=farmer_id
            )
            querysets["settlement"] = querysets["settlement"].filter(
                lotallocation__lot__farmer_id=farmer_id
            ).distinct()
            querysets["allocation"] = querysets["allocation"].filter(
                lot__farmer_id=farmer_id
            )

        if trader_id:
            # Traders only connect via LotAllocation: restrict allocations,
            # then narrow everything else to the farmers/lots involved.
            allocation_qs = querysets["allocation"].filter(trader_id=trader_id)
            querysets["allocation"] = allocation_qs

            trader_farmer_ids = allocation_qs.values_list(
                "lot__farmer_id", flat=True
            ).distinct()
            trader_lot_ids = allocation_qs.values_list("lot_id", flat=True).distinct()

            querysets["lot"] = querysets["lot"].filter(id__in=trader_lot_ids)
            querysets["stock"] = querysets["stock"].filter(farmer_id__in=trader_farmer_ids)
            querysets["payment"] = querysets["payment"].filter(
                farmer_id__in=trader_farmer_ids
            )
            querysets["harvest"] = querysets["harvest"].filter(
                harvest__farmer_id__in=trader_farmer_ids
            )
            querysets["settlement"] = querysets["settlement"].filter(
                id__in=allocation_qs.values_list("settlement_id", flat=True)
            )

        # Commission filters: sales-side querysets follow the matching
        # settlements; stock OUT entries are kept only for those
        # settlements; stock IN, lots and harvests are inventory and stay.
        if commission_filters:
            prefixed = {f"settlement__{k}": v for k, v in commission_filters.items()}

            querysets["settlement"] = querysets["settlement"].filter(**commission_filters)
            querysets["payment"] = querysets["payment"].filter(**prefixed)
            querysets["allocation"] = querysets["allocation"].filter(**prefixed)

            settlement_refs = [
                f"SETTLEMENT_{sid}"
                for sid in querysets["settlement"].values_list("id", flat=True)
            ]
            querysets["stock"] = querysets["stock"].filter(
                Q(entry_type="IN")
                | Q(entry_type="OUT", reference_id__in=settlement_refs)
            )

        if payment_status:
            querysets["payment"] = querysets["payment"].filter(
                is_paid=payment_status.lower() == "paid"
            )

        if min_stock:
            querysets["lot"] = querysets["lot"].filter(total_quantity__gte=min_stock)

        if max_stock:
            querysets["lot"] = querysets["lot"].filter(total_quantity__lte=max_stock)

        return querysets

    # -- summary builders -------------------------------------------------

    def _today_summary(
        self, stock_qs, payment_qs, lot_qs, allocation_qs, sunvalleys,
        commission_total, farmer_id=None, trader_id=None,
    ):
        farmers = CustomUser.objects.filter(
            user_type=CustomUser.FARMER,
            farmer_profile__sunvalley__in=sunvalleys,
        )
        if farmer_id:
            farmers = farmers.filter(id=farmer_id)

        traders = Trader.objects.filter(sunvalleys__in=sunvalleys).distinct()
        if trader_id:
            traders = traders.filter(id=trader_id)

        # stock = stock_qs.aggregate(
        #     received=Sum("quantity", filter=Q(entry_type="IN")),
        #     sold=Sum("quantity", filter=Q(entry_type="OUT")),
        # )
        # total_received = stock_qs.filter(entry_type="IN").aggregate(
        #     t=Sum("quantity")
        #     )["t"] or Decimal("0")

        # # sold = what was actually allocated to traders (same source as commission)
        # total_sold = allocation_qs.aggregate(t=Sum("quantity"))["t"] or Decimal("0")
        stock_summary = get_stock_summary(
        stock_qs=stock_qs,
        allocation_qs=allocation_qs,
        )

        total_received = stock_summary["total_stock_received"]
        total_sold = stock_summary["total_stock_sold"]

        payments = payment_qs.aggregate(
            paid=Sum("paid_amount"), payable=Sum("amount_payable")
        )
        amount_paid = payments["paid"] or Decimal("0")
        amount_payable = payments["payable"] or Decimal("0")

        return {
            "total_farmers": farmers.distinct().count(),
            "total_traders": traders.count(),
            "active_farmers": lot_qs.values("farmer").distinct().count(),
            "active_traders": allocation_qs.values("trader").distinct().count(),
            "total_crops": stock_qs.values("crop").distinct().count(),
            "total_lots": lot_qs.count(),
            "total_stock_received": float(total_received),
            "total_stock_sold": float(total_sold),
            "remaining_stock": float(total_received - total_sold),
            # same source as commission_summary -> always equal
            "commission_earned": float(commission_total or 0),
            "amount_paid_to_farmers": float(amount_paid),
            "pending_amount": float(amount_payable - amount_paid),
        }
    def _date_wise_summary(self, stock_qs, allocation_qs, payment_qs, group_by="day"):
        date_summary = defaultdict(lambda: {
            "stock_received": ZERO,
            "stock_sold": ZERO,
            "commission_earned": ZERO,
            "amount_paid": ZERO,
            "pending_amount": ZERO,
        })

                # stock IN: by the date it came in
        for stock in stock_qs:
            if stock.entry_type == "IN":
                date_summary[bucket_start(stock.date, group_by)]["stock_received"] += stock.quantity

        # stock OUT + commission: both by the settlement (sale) date
        for alloc in allocation_qs:
            settlement = alloc.settlement
            if not settlement or not settlement.settlement_date:
                continue
            qty = alloc.quantity or ZERO
            gross = qty * (alloc.price_per_kg or ZERO)
            rate = settlement.commission_percentage or ZERO
            bucket = bucket_start(settlement.settlement_date, group_by)
            date_summary[bucket]["stock_sold"] += qty
            date_summary[bucket]["commission_earned"] += gross * rate / Decimal("100")

        for payment in payment_qs:
            bucket = bucket_start(payment.settlement.settlement_date, group_by)
            date_summary[bucket]["amount_paid"] += payment.paid_amount
            date_summary[bucket]["pending_amount"] += (
                payment.amount_payable - payment.paid_amount
            )

        return [
            {
                "date": bucket_label(summary_date, group_by),
                "period_start": summary_date.isoformat(),
                "period_end": bucket_end(summary_date, group_by).isoformat(),
                "stock_received": values["stock_received"],
                "stock_sold": values["stock_sold"],
                "remaining_stock": values["stock_received"] - values["stock_sold"],
                "commission_earned": values["commission_earned"].quantize(Decimal("0.01")),
                "amount_paid_to_farmers": values["amount_paid"],
                "pending_amount": values["pending_amount"],
            }
            for summary_date, values in sorted(date_summary.items(), reverse=True)
        ]

    def _crop_wise_summary(self, stock_qs):
        crop_data = defaultdict(lambda: {
            "crop_id": None, "crop_name": "", "stock_received": ZERO, "stock_sold": ZERO,
        })

        for stock in stock_qs:
            entry = crop_data[stock.crop.id]
            entry["crop_id"] = stock.crop.id
            entry["crop_name"] = stock.crop.name
            key = "stock_received" if stock.entry_type == "IN" else "stock_sold"
            entry[key] += stock.quantity

        return [
            {
                **crop,
                "remaining_stock": crop["stock_received"] - crop["stock_sold"],
            }
            for crop in crop_data.values()
        ]

    def _farmer_wise_details(self, lot_qs, harvest_qs, payment_qs, allocation_qs):
        farmer_data = {}

        for lot in lot_qs:
            entry = farmer_data.get(lot.farmer.id)
            if entry is None:
                entry = farmer_data[lot.farmer.id] = {
                    "farmer": ref(lot.farmer),
                    "harvest": {"total_harvest": ZERO},
                    "lots": {"total_lots": 0, "total_stock": ZERO, "remaining_stock": ZERO},
                    "traders": [],
                    "payments": {"amount_paid": ZERO, "pending_amount": ZERO},
                    "status": "Pending",
                }
            entry["lots"]["total_lots"] += 1
            entry["lots"]["total_stock"] += lot.total_quantity
            entry["lots"]["remaining_stock"] += lot.remaining_quantity

        # harvests, payments and sales only for farmers that have lots
        for harvest in harvest_qs:
            entry = farmer_data.get(harvest.harvest.farmer.id)
            if entry:
                entry["harvest"]["total_harvest"] += harvest.submitted_quantity or ZERO

        for payment in payment_qs:
            entry = farmer_data.get(payment.farmer.id)
            if entry:
                entry["payments"]["amount_paid"] += payment.paid_amount
                entry["payments"]["pending_amount"] += (
                    payment.amount_payable - payment.paid_amount
                )
                entry["status"] = payment.status

        for allocation in allocation_qs:
            entry = farmer_data.get(allocation.lot.farmer.id)
            if entry:
                entry["traders"].append({
                    "trader_id": allocation.trader.id,
                    "trader_name": allocation.trader.name,
                    "quantity_sold": allocation.quantity,
                })

        return list(farmer_data.values())
