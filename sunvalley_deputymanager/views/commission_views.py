"""
(moved from sunvalley_deputymanager/views_commission.py)

Deputy Manager commission endpoints:

    GET /deputy-manager/deputy/commission/              -> DeputyCommissionReportAPIView
    GET /deputy-manager/deputy/commission/settlements/  -> DeputyCommissionSettlementListAPIView
"""

from datetime import date
from decimal import Decimal

from django.db.models import Count, DecimalField, IntegerField, OuterRef, Subquery, Sum, Value
from django.db.models.functions import Coalesce

from rest_framework.response import Response

from inventory.models import LotAllocation
from Traders.models import FarmerSettlement, Settlement, TraderSettlement

from sunvalley_deputymanager.services.commission import (
    ALL_DIMENSIONS,
    CommissionBucket,
    build_commission_report,
    commission_filters_echo,
    commission_lookups,
    compare_summaries,
    delta,
    paid_ratio,
)
from sunvalley_deputymanager.services.deputy_common import (
    CENT,
    ZERO,
    DeputyReportAPIView,
    int_param,
    paginate_queryset,
    pct,
    ref,
)
from sunvalley_deputymanager.services.periods import VIEW_GROUPING, parse_year, previous_range, shift_year


MONTH_LABELS = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]
DEFAULT_VIEWS = ("daily", "monthly", "yearly")
YOY_METRICS = (
    "commission_earned",
    "gross_sales",
    "quantity_sold",
    "effective_rate",
    "commission_realised",
)


# =====================================================================
# Param parsing (all raise ValueError with a user-facing message)
# =====================================================================

def _parse_views(raw):
    if not raw:
        return DEFAULT_VIEWS
    if raw.strip().lower() == "all":
        return tuple(VIEW_GROUPING)

    views = tuple(v.strip().lower() for v in raw.split(",") if v.strip())
    bad = [v for v in views if v not in VIEW_GROUPING]
    if bad:
        raise ValueError(f"Invalid views: {', '.join(bad)}. Allowed: {', '.join(VIEW_GROUPING)}, all")
    return views


def _parse_top(raw, default=50):
    if not raw:
        return default
    try:
        top = int(raw)
    except ValueError:
        raise ValueError("top must be an integer")
    return min(max(top, 1), 500)


def _parse_compare_years(raw, anchor_year):
    if not raw:
        return [anchor_year - 1, anchor_year]
    years = sorted({parse_year(y) for y in raw.split(",") if y.strip()})
    if not years:
        raise ValueError("compare_years must list at least one year")
    if len(years) > 5:
        raise ValueError("compare_years accepts at most 5 years")
    return years


ALLOCATION_FILTERS = {
    "crop_id": "lot__crop_id",
    "farmer_id": "lot__farmer_id",
    "trader_id": "trader_id",
    "variety_id": "lot__variety_id",
    "settlement_id": "settlement_id",
}


def _scoped_allocations(sunvalleys, qp, commission_filters):
    qs = LotAllocation.objects.filter(settlement__sunvalley__in=sunvalleys)

    for param, lookup in ALLOCATION_FILTERS.items():
        value = int_param(qp, param)
        if value is not None:
            qs = qs.filter(**{lookup: value})

    if qp.get("grade"):
        qs = qs.filter(lot__grade__iexact=qp["grade"].strip())

    if commission_filters:
        qs = qs.filter(**commission_filters)

    return qs


def _in_range(qs, start, end, field="settlement__settlement_date"):
    if start:
        qs = qs.filter(**{f"{field}__gte": start})
    if end:
        qs = qs.filter(**{f"{field}__lte": end})
    return qs


def _pick(row):
    return {k: row[k] for k in YOY_METRICS}


def _year_over_year(base, years):
    """Jan..Dec matrix of commission for each requested year + yearly totals."""
    qs = _in_range(base, date(years[0], 1, 1), date(years[-1], 12, 31))
    report = build_commission_report(qs, views=("monthly", "yearly"))

    monthly = {r["period_start"]: r for r in report["timeline"]["monthly"]}
    yearly = {r["period_start"]: r for r in report["timeline"]["yearly"]}
    empty = CommissionBucket().as_dict()

    months = []
    for m in range(1, 13):
        values = [
            {"year": y, **_pick(monthly.get(date(y, m, 1).isoformat(), empty))}
            for y in years
        ]
        entry = {"month": m, "label": MONTH_LABELS[m - 1], "years": values}
        if len(values) >= 2:
            entry["change_vs_previous_year"] = delta(
                values[-1]["commission_earned"], values[-2]["commission_earned"]
            )
        months.append(entry)

    totals = []
    for i, y in enumerate(years):
        row = {"year": y, **_pick(yearly.get(date(y, 1, 1).isoformat(), empty))}
        if i:
            row["change_vs_previous_year"] = delta(
                row["commission_earned"], totals[i - 1]["commission_earned"]
            )
        totals.append(row)

    return {"years": years, "yearly_totals": totals, "months": months}


# =====================================================================
# 1. Commission report
# =====================================================================

class DeputyCommissionReportAPIView(DeputyReportAPIView):
    """
    Commission the SunValleys earned, across the deputy manager's SunValleys.

    Range:     date | month=YYYY-MM | year=YYYY | period | start_date/end_date
    Filters:   sunvalley_ids, crop_id, farmer_id, trader_id, variety_id, grade,
               settlement_id, commission_percentage,
               min/max_commission_percentage, min/max_commission_amount
    Output:    views=daily,weekly,monthly,yearly|all   (default daily,monthly,yearly)
               top=N              (farmer/trader breakdown size, default 50)
               compare_years=2025,2026   (year-over-year matrix)
    """

    def parse_params(self, qp, sunvalleys, start, end, today):
        views = _parse_views(qp.get("views"))
        top = _parse_top(qp.get("top"))
        compare_years = _parse_compare_years(
            qp.get("compare_years"), (end or today).year
        )
        commission_filters = commission_lookups(qp, prefix="settlement__")
        base = _scoped_allocations(sunvalleys, qp, commission_filters)
        return {"views": views, "top": top, "compare_years": compare_years, "base": base}

    def build_response(self, request, sunvalleys, start, end, today, params):
        qp = request.query_params
        views, top, compare_years, base = (
            params["views"], params["top"], params["compare_years"], params["base"]
        )

        report = build_commission_report(
            _in_range(base, start, end),
            views=views,
            dimensions=ALL_DIMENSIONS,
            top=top,
        )

        comparison = None
        if start and end:
            prev_start, prev_end, mode = previous_range(start, end)
            ly_start, ly_end = shift_year(start, -1), shift_year(end, -1)

            prev = build_commission_report(_in_range(base, prev_start, prev_end))["summary"]
            last_year = build_commission_report(_in_range(base, ly_start, ly_end))["summary"]

            comparison = {
                "previous_period": {
                    "mode": mode,
                    "start_date": prev_start,
                    "end_date": prev_end,
                    "summary": prev,
                    "change": compare_summaries(report["summary"], prev),
                },
                "same_period_last_year": {
                    "start_date": ly_start,
                    "end_date": ly_end,
                    "summary": last_year,
                    "change": compare_summaries(report["summary"], last_year),
                },
            }

        return Response({
            "filters": {
                "date": qp.get("date"),
                "month": qp.get("month"),
                "year": qp.get("year"),
                "period": qp.get("period"),
                "start_date": start,
                "end_date": end,
                "crop_id": qp.get("crop_id"),
                "farmer_id": qp.get("farmer_id"),
                "trader_id": qp.get("trader_id"),
                "variety_id": qp.get("variety_id"),
                "grade": qp.get("grade"),
                "settlement_id": qp.get("settlement_id"),
                **commission_filters_echo(qp),
                "sunvalley_ids": list(sunvalleys.values_list("id", flat=True)),
                "views": list(views),
                "top": top,
                "compare_years": compare_years,
            },
            "summary": report["summary"],
            "timeline": report.get("timeline", {}),
            "breakdown": report["breakdown"],
            "comparison": comparison,
            "year_over_year": _year_over_year(base, compare_years),
        })


# =====================================================================
# 2. Settlement-wise commission list
# =====================================================================

SETTLEMENT_ORDERING = {
    "settlement_date", "-settlement_date",
    "commission_amount", "-commission_amount",
    "commission_percentage", "-commission_percentage",
    "total_revenue", "-total_revenue",
}
MONEY = DecimalField(max_digits=14, decimal_places=2)


def _sum_subquery(model, field):
    return Coalesce(
        Subquery(
            model.objects.filter(settlement=OuterRef("pk"))
            .order_by()
            .values("settlement")
            .annotate(total=Sum(field))
            .values("total")[:1],
            output_field=MONEY,
        ),
        Value(Decimal("0.00")),
        output_field=MONEY,
    )


class DeputyCommissionSettlementListAPIView(DeputyReportAPIView):
    """
    Paginated settlement-by-settlement commission ledger
    (stored Settlement values + how much of it trader payments cover).

    Same range params as the report, plus crop_id, farmer_id, trader_id,
    sunvalley_ids, the commission filters, ordering, page, page_size.
    """

    def parse_params(self, qp, sunvalleys, start, end, today):
        params = {
            "crop_id": int_param(qp, "crop_id"),
            "farmer_id": int_param(qp, "farmer_id"),
            "trader_id": int_param(qp, "trader_id"),
            "commission_filters": commission_lookups(qp),
        }

        ordering = qp.get("ordering") or "-settlement_date"
        if ordering not in SETTLEMENT_ORDERING:
            raise ValueError(
                f"Invalid ordering. Allowed: {', '.join(sorted(SETTLEMENT_ORDERING))}"
            )
        params["ordering"] = ordering
        return params

    def build_response(self, request, sunvalleys, start, end, today, params):
        qp = request.query_params
        crop_id, farmer_id, trader_id = params["crop_id"], params["farmer_id"], params["trader_id"]
        commission_filters, ordering = params["commission_filters"], params["ordering"]

        qs = Settlement.objects.filter(sunvalley__in=sunvalleys)
        qs = _in_range(qs, start, end, field="settlement_date")

        if crop_id:
            qs = qs.filter(crop_id=crop_id)
        if farmer_id:
            # id__in subquery avoids join duplication
            qs = qs.filter(id__in=LotAllocation.objects.filter(
                lot__farmer_id=farmer_id
            ).values("settlement_id"))
        if trader_id:
            qs = qs.filter(id__in=TraderSettlement.objects.filter(
                trader_id=trader_id
            ).values("settlement_id"))
        if commission_filters:
            qs = qs.filter(**commission_filters)

        totals = qs.aggregate(
            gross_sales=Sum("total_revenue"),
            commission_earned=Sum("commission_amount"),
            net_to_farmers=Sum("net_payable"),
            settlements=Count("id"),
        )
        gross_total = totals["gross_sales"] or ZERO
        commission_total = totals["commission_earned"] or ZERO

        qs = qs.select_related("sunvalley", "crop").annotate(
            trader_billed=_sum_subquery(TraderSettlement, "total_amount"),
            trader_paid=_sum_subquery(TraderSettlement, "paid_amount"),
            farmer_count=Coalesce(
                Subquery(
                    FarmerSettlement.objects.filter(settlement=OuterRef("pk"))
                    .order_by()
                    .values("settlement")
                    .annotate(c=Count("farmer", distinct=True))
                    .values("c")[:1],
                    output_field=IntegerField(),
                ),
                Value(0),
                output_field=IntegerField(),
            ),
        ).order_by(ordering, "-id")

        page, pagination = paginate_queryset(qs, request)

        results = []
        for s in page:
            commission = s.commission_amount or ZERO
            billed = s.trader_billed or ZERO
            paid = s.trader_paid or ZERO
            realised = (commission * paid_ratio(paid, billed)).quantize(CENT)

            results.append({
                "settlement_id": s.id,
                "settlement_date": s.settlement_date,
                "mode": s.mode,
                "sunvalley": ref(s.sunvalley),
                "crop": ref(s.crop),
                "total_sold": s.total_sold,
                "avg_price_per_kg": s.avg_price_per_kg,
                "gross_sales": s.total_revenue,
                "commission_percentage": s.commission_percentage,
                "commission_earned": commission,
                "net_to_farmers": s.net_payable,
                "trader_billed": billed,
                "trader_paid": paid,
                "commission_realised": realised,
                "commission_pending": commission - realised,
                "farmer_count": s.farmer_count,
            })

        return Response({
            "filters": {
                "start_date": start,
                "end_date": end,
                "crop_id": crop_id,
                "farmer_id": farmer_id,
                "trader_id": trader_id,
                **commission_filters_echo(qp),
                "sunvalley_ids": list(sunvalleys.values_list("id", flat=True)),
                "ordering": ordering,
            },
            "totals": {
                "settlements": totals["settlements"],
                "gross_sales": gross_total,
                "commission_earned": commission_total,
                "net_to_farmers": totals["net_to_farmers"] or ZERO,
                "effective_rate": pct(commission_total, gross_total),
            },
            "results": results,
            "pagination": pagination,
        })
