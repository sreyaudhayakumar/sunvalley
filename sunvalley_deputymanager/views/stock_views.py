"""
(moved from sunvalley_deputymanager/views_stocks.py)

Deputy Manager stock report: every lot received from farmers, how much
of it is sold, what is left, what is trashed, and how old the unsold
stock is.

    GET /deputy-manager/deputy/stock/  -> DeputyStockReportAPIView

Two date views in one response:

* summary / breakdown / lots  -> lots that ARRIVED in the range
  (sold + remaining of those lots, whenever they were sold)
* movement                    -> stock IN by arrival date and stock OUT
  by SALE date inside the range; this is what the dashboard's
  total_stock_received / total_stock_sold show for a date filter.

With no date filter both views cover all time and match the dashboard:
received = sold + remaining.
"""

from collections import defaultdict

from django.db.models import (
    Count, DecimalField, Exists, ExpressionWrapper, F, Max, OuterRef, Q, Sum,
)

from rest_framework.response import Response

from inventory.models import Lot, LotAllocation

from sunvalley_deputymanager.services.deputy_common import (
    ZERO,
    DeputyReportAPIView,
    add_to,
    aging_label,
    bool_param,
    choice_param,
    decimal_param,
    int_param,
    ordering_param,
    paginate_queryset,
    pct,
    q,
    ref,
)
from sunvalley_deputymanager.services.periods import GROUP_BY_CHOICES, bucket_start, period_fields


LOT_STATUS_CHOICES = ("available", "unsold", "partially_sold", "sold_out", "trashed")

# age of AVAILABLE (unsold, not trashed) stock since arrival
AGING_BUCKETS = (
    (0, 2, "0-2 days"),
    (3, 7, "3-7 days"),
    (8, 15, "8-15 days"),
    (16, None, "16+ days"),
)

ORDERING_KEYS = {
    "arrival_date": lambda r: (r["arrival_date"], r["lot_id"]),
    "available_quantity": lambda r: r["available_quantity"],
    "remaining_quantity": lambda r: r["remaining_quantity"],
    "total_quantity": lambda r: r["total_quantity"],
    "sold_quantity": lambda r: r["sold_quantity"],
    "age_days": lambda r: r["age_days"],
    "farmer_name": lambda r: (r["farmer"]["name"] or "").lower() if r["farmer"] else "",
}

MONEY = DecimalField(max_digits=20, decimal_places=4)


def _lot_status(total, remaining, is_trashed):
    if is_trashed:
        return "trashed"
    if remaining <= 0:
        return "sold_out"
    if remaining < total:
        return "partially_sold"
    return "unsold"


class StockTotals:
    __slots__ = (
        "received", "sold", "remaining", "available", "trashed",
        "sold_value", "allocated_qty", "lots", "farmers",
    )

    def __init__(self):
        self.received = ZERO
        self.sold = ZERO
        self.remaining = ZERO
        self.available = ZERO
        self.trashed = ZERO
        self.sold_value = ZERO
        self.allocated_qty = ZERO
        self.lots = set()
        self.farmers = set()

    def add(self, row):
        self.received += row["total_quantity"]
        self.sold += row["sold_quantity"]
        self.remaining += row["remaining_quantity"]
        self.available += row["available_quantity"]
        self.trashed += row["trashed_quantity"]
        self.sold_value += row["sold_value"]
        self.allocated_qty += row["_allocated_qty"]
        self.lots.add(row["lot_id"])
        if row["farmer"]:
            self.farmers.add(row["farmer"]["id"])

    def as_dict(self):
        return {
            "lots": len(self.lots),
            "farmers": len(self.farmers),
            "stock_received": self.received,
            "stock_sold": self.sold,
            "remaining_stock": self.remaining,
            "available_stock": self.available,
            "trashed_stock": self.trashed,
            "sold_pct": pct(self.sold, self.received),
            "sold_value": q(self.sold_value),
            "avg_price_per_kg": (
                q(self.sold_value / self.allocated_qty) if self.allocated_qty else ZERO
            ),
        }


def _id(item):
    return item["id"] if item else None


# breakdown name -> row -> (group key, label fields)
BREAKDOWN_DIMENSIONS = {
    "sunvalley": lambda r: (_id(r["sunvalley"]), {"sunvalley": r["sunvalley"]}),
    "crop": lambda r: (_id(r["crop"]), {"crop": r["crop"]}),
    "variety": lambda r: (
        (_id(r["crop"]), _id(r["variety"])),
        {"crop": r["crop"], "variety": r["variety"]},
    ),
    "grade": lambda r: ((_id(r["crop"]), r["grade"]), {"crop": r["crop"], "grade": r["grade"]}),
    "farmer": lambda r: (_id(r["farmer"]), {"farmer": r["farmer"]}),
}


def _format_store(store):
    items = [{**label, **totals.as_dict()} for label, totals in store.values()]
    items.sort(key=lambda x: (x["available_stock"], x["stock_received"]), reverse=True)
    return items


# =====================================================================
# View
# =====================================================================

class DeputyStockReportAPIView(DeputyReportAPIView):
    """
    Stock report across the deputy manager's SunValleys.

    Range (arrival date):  date | month=YYYY-MM | year=YYYY | period |
                           start_date / end_date        (none = all time)
    Scope filters:         sunvalley_ids (or sunvalley_id), crop_id, variety_id, grade,
                           farmer_id, trader_id, search
    Lot filters:           lot_status=available|unsold|partially_sold|sold_out|trashed
                           carry_forward=true  (arrived before today, still available)
                           min_quantity / max_quantity   (lot total quantity)
                           min_available / max_available
    Output:                group_by=day|week|month|year   (default day)
                           ordering=-arrival_date (default) | arrival_date |
                             -available_quantity | -remaining_quantity |
                             -total_quantity | -sold_quantity | -age_days |
                             farmer_name     ("-" = descending)
                           include_sales=true|false (default true)
                           page, page_size (max 100)
    """

    def build_response(self, request, sunvalleys, start, end, today, p):
        qp = request.query_params

        lot_qs = self._lot_queryset(sunvalleys, start, end, p)
        sales_map = self._sales_map(lot_qs)
        rows = [self._lot_row(lot, sales_map, today) for lot in lot_qs]

        report = self._aggregate(rows, p["group_by"])
        status_counts = self._status_counts(rows)

        listed = self._filter_rows(rows, p, today)
        self._sort_rows(listed, p["ordering"])
        list_totals = StockTotals()
        for r in listed:
            list_totals.add(r)

        page, pagination = paginate_queryset(listed, request)
        page = self._finish_page(page, p)

        movement = self._movement(sunvalleys, start, end, p, rows)

        return Response({
            "filters": {
                "date": qp.get("date"),
                "month": qp.get("month"),
                "year": qp.get("year"),
                "period": qp.get("period"),
                "start_date": start,
                "end_date": end,
                "sunvalley_ids": list(sunvalleys.values_list("id", flat=True)),
                "crop_id": p["crop_id"],
                "variety_id": p["variety_id"],
                "grade": p["grade"],
                "farmer_id": p["farmer_id"],
                "trader_id": p["trader_id"],
                "search": p["search"],
                "lot_status": p["lot_status"],
                "carry_forward": p["carry_forward"],
                "min_quantity": p["min_quantity"],
                "max_quantity": p["max_quantity"],
                "min_available": p["min_available"],
                "max_available": p["max_available"],
                "group_by": p["group_by"],
                "ordering": p["ordering"],
            },
            "summary": {
                **report["summary"],
                "crops": report["crop_count"],
            },
            "lot_status_counts": status_counts,
            "available_aging": report["aging"],
            "timeline": report["timeline"],
            "movement": movement,
            "breakdown": report["breakdown"],
            "list_totals": list_totals.as_dict(),
            "lots": page,
            "pagination": pagination,
        })

    # -- params ------------------------------------------------------------

    def parse_params(self, qp, sunvalleys, start, end, today):
        lot_status = choice_param(qp, "lot_status", LOT_STATUS_CHOICES)
        group_by = choice_param(qp, "group_by", GROUP_BY_CHOICES, default="day")
        ordering = ordering_param(qp, ORDERING_KEYS, "-arrival_date")

        return {
            "crop_id": int_param(qp, "crop_id"),
            "variety_id": int_param(qp, "variety_id"),
            "farmer_id": int_param(qp, "farmer_id"),
            "trader_id": int_param(qp, "trader_id"),
            "grade": (qp.get("grade") or "").strip() or None,
            "search": (qp.get("search") or "").strip() or None,
            "lot_status": lot_status,
            "carry_forward": bool_param(qp, "carry_forward", False),
            "min_quantity": decimal_param(qp, "min_quantity"),
            "max_quantity": decimal_param(qp, "max_quantity"),
            "min_available": decimal_param(qp, "min_available"),
            "max_available": decimal_param(qp, "max_available"),
            "group_by": group_by,
            "ordering": ordering,
            "include_sales": bool_param(qp, "include_sales", True),
        }

    # -- querysets ------------------------------------------------------------

    def _scope_q(self, p, prefix=""):
        """Crop / variety / grade / farmer / search filters as a Q,
        reachable from Lot (prefix "") or LotAllocation (prefix "lot__")."""
        cond = Q()
        if p["crop_id"]:
            cond &= Q(**{f"{prefix}crop_id": p["crop_id"]})
        if p["variety_id"]:
            cond &= Q(**{f"{prefix}variety_id": p["variety_id"]})
        if p["grade"]:
            cond &= Q(**{f"{prefix}grade__iexact": p["grade"]})
        if p["farmer_id"]:
            cond &= Q(**{f"{prefix}farmer_id": p["farmer_id"]})
        if p["search"]:
            term = p["search"]
            cond &= (
                Q(**{f"{prefix}farmer__name__icontains": term})
                | Q(**{f"{prefix}farmer__phone_number__icontains": term})
            )
        return cond

    def _lot_queryset(self, sunvalleys, start, end, p):
        qs = Lot.objects.filter(sunvalley__in=sunvalleys).filter(self._scope_q(p))

        if start:
            qs = qs.filter(arrival_date__gte=start)
        if end:
            qs = qs.filter(arrival_date__lte=end)

        if p["trader_id"]:
            qs = qs.filter(Exists(
                LotAllocation.objects.filter(lot_id=OuterRef("pk"), trader_id=p["trader_id"])
            ))

        return qs.select_related(
            "sunvalley", "crop", "variety", "harvest_crop",
            "farmer", "farmer__farmer_profile",
        ).order_by("-arrival_date", "-arrival_time", "-id")

    def _sales_map(self, lot_qs):
        """{lot_id: {qty, value, last_sale, traders}} in one query."""
        rows = (
            LotAllocation.objects
            .filter(lot_id__in=lot_qs.order_by().values("pk"))
            .order_by()
            .values("lot_id")
            .annotate(
                qty=Sum("quantity"),
                value=Sum(ExpressionWrapper(F("quantity") * F("price_per_kg"), output_field=MONEY)),
                last_sale=Max("settlement__settlement_date"),
                traders=Count("trader", distinct=True),
            )
        )
        return {r["lot_id"]: r for r in rows}

    # -- rows ---------------------------------------------------------------

    def _lot_row(self, lot, sales_map, today):
        total = q(lot.total_quantity)
        remaining = q(lot.remaining_quantity)
        sold = max(total - remaining, ZERO)
        trashed = remaining if lot.is_trashed else ZERO
        available = ZERO if lot.is_trashed else remaining

        sales = sales_map.get(lot.id) or {}
        allocated = q(sales.get("qty"))
        value = q(sales.get("value"))

        farmer = lot.farmer
        hc = lot.harvest_crop

        return {
            "lot_id": lot.id,
            "arrival_date": lot.arrival_date,
            "arrival_time": lot.arrival_time,
            "age_days": (today - lot.arrival_date).days,
            "sunvalley": ref(lot.sunvalley),
            "farmer": {
                "id": farmer.id,
                "name": farmer.name,
                "phone": farmer.phone_number,
            } if farmer else None,
            "crop": ref(lot.crop),
            "variety": ref(lot.variety),
            "grade": str(lot.grade).strip() if lot.grade is not None else None,
            "harvest_crop_id": lot.harvest_crop_id,
            "harvest_id": hc.harvest_id if hc else None,
            "total_quantity": total,
            "sold_quantity": sold,
            "remaining_quantity": remaining,
            "available_quantity": available,
            "trashed_quantity": trashed,
            "sold_pct": pct(sold, total),
            "status": _lot_status(total, remaining, lot.is_trashed),
            "is_closed": lot.is_closed,
            "closed_at": lot.closed_at,
            "is_trashed": lot.is_trashed,
            "trashed_at": lot.trashed_at,
            "sold_value": value,
            "avg_price_per_kg": q(value / allocated) if allocated else ZERO,
            "traders_count": sales.get("traders") or 0,
            "last_sale_date": sales.get("last_sale"),
            "_allocated_qty": allocated,
        }

    # -- aggregation ----------------------------------------------------------

    def _aggregate(self, rows, group_by):
        total = StockTotals()
        timeline = defaultdict(StockTotals)
        aging = {label: StockTotals() for _, _, label in AGING_BUCKETS}
        stores = {name: {} for name in BREAKDOWN_DIMENSIONS}

        for r in rows:
            total.add(r)
            timeline[bucket_start(r["arrival_date"], group_by)].add(r)
            if r["available_quantity"] > 0:
                aging[aging_label(r["age_days"], AGING_BUCKETS)].add(r)

            for name, store in stores.items():
                key, label = BREAKDOWN_DIMENSIONS[name](r)
                add_to(store, key, label, StockTotals, r)

        total_available = total.available

        return {
            "summary": total.as_dict(),
            "crop_count": len(stores["crop"]),
            "aging": [
                {
                    "bucket": label,
                    "lots": len(aging[label].lots),
                    "farmers": len(aging[label].farmers),
                    "available_stock": aging[label].available,
                    "share_of_available_pct": pct(aging[label].available, total_available),
                }
                for _, _, label in AGING_BUCKETS
            ],
            "timeline": [
                {**period_fields(s, group_by), **timeline[s].as_dict()}
                for s in sorted(timeline)
            ],
            "breakdown": {f"by_{name}": _format_store(store) for name, store in stores.items()},
        }

    def _status_counts(self, rows):
        counts = {s: 0 for s in ("unsold", "partially_sold", "sold_out", "trashed")}
        for r in rows:
            counts[r["status"]] += 1
        counts["available"] = counts["unsold"] + counts["partially_sold"]
        counts["total"] = len(rows)
        return counts

    # -- list -------------------------------------------------------------------

    def _filter_rows(self, rows, p, today):
        wanted = p["lot_status"]
        result = []
        for r in rows:
            if wanted == "available":
                if r["status"] not in ("unsold", "partially_sold"):
                    continue
            elif wanted and r["status"] != wanted:
                continue
            if p["carry_forward"] and not (
                r["arrival_date"] < today and r["available_quantity"] > 0
            ):
                continue
            if p["min_quantity"] is not None and r["total_quantity"] < p["min_quantity"]:
                continue
            if p["max_quantity"] is not None and r["total_quantity"] > p["max_quantity"]:
                continue
            if p["min_available"] is not None and r["available_quantity"] < p["min_available"]:
                continue
            if p["max_available"] is not None and r["available_quantity"] > p["max_available"]:
                continue
            result.append(r)
        return result

    def _sort_rows(self, rows, ordering):
        rows.sort(key=lambda r: -r["lot_id"])  # stable tie-break: newest lot first
        rows.sort(key=ORDERING_KEYS[ordering.lstrip("-")], reverse=ordering.startswith("-"))

    def _finish_page(self, page, p):
        page = [{k: v for k, v in r.items() if not k.startswith("_")} for r in page]
        if not p["include_sales"]:
            return page

        ids = [r["lot_id"] for r in page]
        sales = defaultdict(list)
        allocations = (
            LotAllocation.objects
            .filter(lot_id__in=ids)
            .select_related("trader", "settlement")
            .order_by("settlement__settlement_date", "id")
        )
        for a in allocations:
            quantity = a.quantity or ZERO
            price = a.price_per_kg or ZERO
            sales[a.lot_id].append({
                "allocation_id": a.id,
                "settlement_id": a.settlement_id,
                "sale_date": a.settlement.settlement_date if a.settlement else None,
                "trader": ref(a.trader),
                "quantity": quantity,
                "price_per_kg": price,
                "amount": q(quantity * price),
            })

        for r in page:
            r["sales"] = sales.get(r["lot_id"], [])
        return page

    # -- movement (stock in by arrival date, stock out by sale date) ----------

    def _movement(self, sunvalleys, start, end, p, rows):
        group_by = p["group_by"]
        buckets = defaultdict(lambda: {"received": ZERO, "sold": ZERO, "sold_value": ZERO})

        received = ZERO
        for r in rows:  # rows are already limited to arrivals in range
            received += r["total_quantity"]
            buckets[bucket_start(r["arrival_date"], group_by)]["received"] += r["total_quantity"]

        out_qs = LotAllocation.objects.filter(lot__sunvalley__in=sunvalleys).filter(self._scope_q(p, "lot__"))
        if p["trader_id"]:
            out_qs = out_qs.filter(trader_id=p["trader_id"])
        if start:
            out_qs = out_qs.filter(settlement__settlement_date__gte=start)
        if end:
            out_qs = out_qs.filter(settlement__settlement_date__lte=end)

        out_rows = (
            out_qs.order_by()
            .values("settlement__settlement_date")
            .annotate(
                qty=Sum("quantity"),
                value=Sum(ExpressionWrapper(F("quantity") * F("price_per_kg"), output_field=MONEY)),
            )
        )

        sold = ZERO
        sold_value = ZERO
        for o in out_rows:
            d = o["settlement__settlement_date"]
            qty = q(o["qty"])
            value = q(o["value"])
            sold += qty
            sold_value += value
            if d:
                b = buckets[bucket_start(d, group_by)]
                b["sold"] += qty
                b["sold_value"] += value

        return {
            "stock_received": received,
            "stock_sold": sold,
            "sold_value": sold_value,
            "net_change": received - sold,
            "timeline": [
                {
                    **period_fields(s, group_by),
                    "stock_received": buckets[s]["received"],
                    "stock_sold": buckets[s]["sold"],
                    "sold_value": buckets[s]["sold_value"],
                    "net_change": buckets[s]["received"] - buckets[s]["sold"],
                }
                for s in sorted(buckets)
            ],
        }
