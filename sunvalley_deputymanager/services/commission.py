"""
commission.py

SunValley commission engine used by the Deputy Manager commission report
and by the dashboard summary.

Commission is recomputed from LotAllocation rows:

    gross      = allocation.quantity * allocation.price_per_kg
    commission = gross * settlement.commission_percentage / 100

Working at allocation level (instead of Settlement.commission_amount)
lets the numbers be sliced exactly by farmer, trader, grade and variety.
Totals match Settlement.commission_amount to within paise rounding.

"Realised" commission = the part of the commission already backed by
trader payments: commission * (trader paid / trader billed) for that
trader in that settlement. "Pending" = commission - realised.
"""

from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.db.models import Sum

from Traders.models import TraderSettlement

from sunvalley_deputymanager.services.deputy_common import CENT, HUNDRED, ONE, ZERO, add_to
from sunvalley_deputymanager.services.periods import VIEW_GROUPING, bucket_start, period_fields


# =====================================================================
# Commission filters (shared by the report and the dashboard)
# =====================================================================

# query param -> lookup on Settlement
COMMISSION_FILTER_PARAMS = {
    "commission_percentage": "commission_percentage",
    "min_commission_percentage": "commission_percentage__gte",
    "max_commission_percentage": "commission_percentage__lte",
    "min_commission_amount": "commission_amount__gte",
    "max_commission_amount": "commission_amount__lte",
}


def commission_lookups(params, prefix=""):
    """
    Convert commission query params into ORM lookups.

    `prefix` is the path from the queryset's model to Settlement:
    ""             -> Settlement
    "settlement__" -> LotAllocation / FarmerSettlement / TraderSettlement

    Raises ValueError with a user-facing message for a bad number.
    """
    lookups = {}
    for param, lookup in COMMISSION_FILTER_PARAMS.items():
        raw = params.get(param)
        if raw is None or str(raw).strip() == "":
            continue
        try:
            value = Decimal(str(raw).strip())
        except InvalidOperation:
            raise ValueError(f"{param} must be a number")
        if not value.is_finite() or value < 0:
            raise ValueError(f"{param} must be a non-negative number")
        lookups[f"{prefix}{lookup}"] = value
    return lookups


def commission_filters_echo(params):
    """The commission params as received, for the `filters` block."""
    return {param: params.get(param) for param in COMMISSION_FILTER_PARAMS}


# =====================================================================
# Row extraction
# =====================================================================

ALLOCATION_FIELDS = (
    "quantity",
    "price_per_kg",
    "settlement_id",
    "settlement__settlement_date",
    "settlement__commission_percentage",
    "settlement__sunvalley_id",
    "settlement__sunvalley__name",
    "trader_id",
    "trader__name",
    "lot__crop_id",
    "lot__crop__name",
    "lot__farmer_id",
    "lot__farmer__name",
    "lot__grade",
    "lot__variety_id",
    "lot__variety__name",
)


def paid_ratio(paid, billed):
    """Share of the bill the trader has paid, capped at 1."""
    return min(paid / billed, ONE) if billed > 0 else ZERO


def _paid_ratios(allocation_qs):
    """
    {(settlement_id, trader_id): paid / billed} from TraderSettlement,
    capped at 1. One query, scoped to the settlements in allocation_qs.
    """
    rows = (
        TraderSettlement.objects
        .filter(settlement_id__in=allocation_qs.order_by().values("settlement_id"))
        .order_by()
        .values("settlement_id", "trader_id")
        .annotate(billed=Sum("total_amount"), paid=Sum("paid_amount"))
    )

    ratios = {}
    for r in rows:
        ratios[(r["settlement_id"], r["trader_id"])] = paid_ratio(
            r["paid"] or ZERO, r["billed"] or ZERO
        )
    return ratios


def iter_commission_rows(allocation_qs):
    """Yield one flat dict per LotAllocation with gross/commission/realised."""
    ratios = _paid_ratios(allocation_qs)

    for a in allocation_qs.order_by().values(*ALLOCATION_FIELDS).iterator():
        quantity = a["quantity"] or ZERO
        gross = quantity * (a["price_per_kg"] or ZERO)
        pct = a["settlement__commission_percentage"] or ZERO
        commission = gross * pct / HUNDRED
        ratio = ratios.get((a["settlement_id"], a["trader_id"]), ZERO)
        grade = a["lot__grade"]

        yield {
            "date": a["settlement__settlement_date"],
            "settlement_id": a["settlement_id"],
            "quantity": quantity,
            "gross": gross,
            "pct": pct,
            "commission": commission,
            "realised": commission * ratio,
            "sunvalley_id": a["settlement__sunvalley_id"],
            "sunvalley_name": a["settlement__sunvalley__name"],
            "crop_id": a["lot__crop_id"],
            "crop_name": a["lot__crop__name"],
            "trader_id": a["trader_id"],
            "trader_name": a["trader__name"],
            "farmer_id": a["lot__farmer_id"],
            "farmer_name": a["lot__farmer__name"],
            "grade": str(grade).strip() if grade is not None else None,
            "variety_id": a["lot__variety_id"],
            "variety_name": a["lot__variety__name"],
        }


# =====================================================================
# Aggregation
# =====================================================================

class CommissionBucket:
    __slots__ = (
        "quantity", "gross", "commission", "realised",
        "settlements", "farmers", "traders",
    )

    def __init__(self):
        self.quantity = ZERO
        self.gross = ZERO
        self.commission = ZERO
        self.realised = ZERO
        self.settlements = set()
        self.farmers = set()
        self.traders = set()

    def add(self, row):
        self.quantity += row["quantity"]
        self.gross += row["gross"]
        self.commission += row["commission"]
        self.realised += row["realised"]
        self.settlements.add(row["settlement_id"])
        self.farmers.add(row["farmer_id"])
        self.traders.add(row["trader_id"])

    def as_dict(self):
        gross = self.gross.quantize(CENT)
        commission = self.commission.quantize(CENT)
        realised = self.realised.quantize(CENT)

        return {
            "quantity_sold": self.quantity.quantize(CENT),
            "gross_sales": gross,
            "commission_earned": commission,
            "net_to_farmers": gross - commission,
            "commission_realised": realised,
            "commission_pending": commission - realised,
            "effective_rate": (
                (self.commission / self.gross * HUNDRED).quantize(CENT)
                if self.gross else ZERO
            ),
            "settlements": len(self.settlements),
            "farmers": len(self.farmers),
            "traders": len(self.traders),
        }


def _ref(id_, name):
    return {"id": id_, "name": name} if id_ is not None else None


# dimension name -> row -> (group key, label fields)
DIMENSIONS = {
    "sunvalley": lambda r: (r["sunvalley_id"], {"sunvalley": _ref(r["sunvalley_id"], r["sunvalley_name"])}),
    "crop": lambda r: (r["crop_id"], {"crop": _ref(r["crop_id"], r["crop_name"])}),
    "variety": lambda r: (r["variety_id"], {"variety": _ref(r["variety_id"], r["variety_name"])}),
    "grade": lambda r: (r["grade"], {"grade": r["grade"]}),
    "trader": lambda r: (r["trader_id"], {"trader": _ref(r["trader_id"], r["trader_name"])}),
    "farmer": lambda r: (r["farmer_id"], {"farmer": _ref(r["farmer_id"], r["farmer_name"])}),
    "commission_rate": lambda r: (r["pct"], {"commission_percentage": r["pct"]}),
}
ALL_DIMENSIONS = tuple(DIMENSIONS)

# these can be long lists, so `top` trims them
TOP_LIMITED_DIMENSIONS = {"farmer", "trader"}


def _format_timeline(buckets, group_by):
    return [
        {**period_fields(start, group_by), **buckets[start].as_dict()}
        for start in sorted(buckets)
    ]


def _format_dimension(store, total_commission, top=None):
    items = []
    for label, bucket in store.values():
        data = bucket.as_dict()
        data["share_pct"] = (
            (data["commission_earned"] / total_commission * HUNDRED).quantize(CENT)
            if total_commission else ZERO
        )
        items.append({**label, **data})

    items.sort(key=lambda x: x["commission_earned"], reverse=True)
    return items[:top] if top else items


def build_commission_report(allocation_qs, views=(), dimensions=(), top=None):
    """
    Single pass over allocation_qs.

    views:      any of "daily", "weekly", "monthly", "yearly"
    dimensions: any of DIMENSIONS keys
    top:        max rows for farmer/trader breakdowns (None = all)

    Returns {"summary": {...}, "timeline": {...}?, "breakdown": {...}?}
    """
    total = CommissionBucket()
    timelines = {view: defaultdict(CommissionBucket) for view in views}
    stores = {dim: {} for dim in dimensions}

    for row in iter_commission_rows(allocation_qs):
        total.add(row)

        if row["date"]:
            for view, buckets in timelines.items():
                buckets[bucket_start(row["date"], VIEW_GROUPING[view])].add(row)

        for dim, store in stores.items():
            key, label = DIMENSIONS[dim](row)
            add_to(store, key, label, CommissionBucket, row)

    summary = total.as_dict()
    report = {"summary": summary}

    if views:
        report["timeline"] = {
            view: _format_timeline(buckets, VIEW_GROUPING[view])
            for view, buckets in timelines.items()
        }

    if dimensions:
        report["breakdown"] = {
            f"by_{dim}": _format_dimension(
                store,
                summary["commission_earned"],
                top if dim in TOP_LIMITED_DIMENSIONS else None,
            )
            for dim, store in stores.items()
        }

    return report


# =====================================================================
# Comparison helpers
# =====================================================================

COMPARE_METRICS = (
    "commission_earned",
    "gross_sales",
    "quantity_sold",
    "commission_realised",
    "effective_rate",
    "settlements",
)


def delta(current, previous):
    diff = current - previous
    change_pct = (
        (Decimal(diff) / Decimal(previous) * HUNDRED).quantize(CENT)
        if previous else None
    )
    return {
        "current": current,
        "previous": previous,
        "change": diff,
        "change_pct": change_pct,
        "trend": "up" if diff > 0 else "down" if diff < 0 else "flat",
    }


def compare_summaries(current, previous):
    return {m: delta(current[m], previous[m]) for m in COMPARE_METRICS}
