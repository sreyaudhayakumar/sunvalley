"""
(moved from sunvalley_deputymanager/views_farmer_payments.py)

Deputy Manager farmer payment report: what each farmer is owed after a
sale (FarmerSettlement.amount_payable), how much has been paid, and what
is still pending, with detailed paid / pending farmer lists.

    GET /deputy-manager/deputy/farmer-payments/  -> DeputyFarmerPaymentReportAPIView

Totals match the dashboard's `amount_paid_to_farmers` / `pending_amount`
for the same filters (both come from FarmerSettlement).

Dates are SALE dates (Settlement.settlement_date): `month=2026-09` means
"farmer dues from September sales", whenever they were paid.
"""

from collections import defaultdict
from datetime import date

from django.db.models import Exists, Max, OuterRef, Q, Sum

from rest_framework.response import Response

from inventory.models import LotAllocation
from Traders.models import FarmerPayment, FarmerSettlement

from sunvalley_deputymanager.services.commission import commission_lookups
from sunvalley_deputymanager.services.deputy_common import (
    HUNDRED,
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


METHODS = ("cash", "upi", "bank")
STATUS_CHOICES = ("paid", "partial", "unpaid", "pending")

# (min days, max days, label) since the sale date, for unpaid balances
AGING_BUCKETS = (
    (0, 7, "0-7 days"),
    (8, 30, "8-30 days"),
    (31, 90, "31-90 days"),
    (91, None, "90+ days"),
)

ORDERING_KEYS = {
    "pending_amount": lambda r: r["pending_amount"],
    "paid_amount": lambda r: r["paid_amount"],
    "amount_payable": lambda r: r["amount_payable"],
    "oldest_pending_days": lambda r: r["oldest_pending_days"] or 0,
    "last_paid_date": lambda r: r["last_paid_date"] or date.min,
    "farmer_name": lambda r: (r["farmer"]["name"] or "").lower(),
}


def _status(payable, paid):
    if paid >= payable:
        return "paid"
    if paid > 0:
        return "partial"
    return "unpaid"


def _empty_methods():
    return {m: ZERO for m in (*METHODS, "other")}


# =====================================================================
# Aggregation
# =====================================================================

class PaymentTotals:
    __slots__ = (
        "quantity", "gross", "commission", "payable", "paid", "pending",
        "settlements", "farmers",
    )

    def __init__(self):
        self.quantity = ZERO
        self.gross = ZERO
        self.commission = ZERO
        self.payable = ZERO
        self.paid = ZERO
        self.pending = ZERO
        self.settlements = set()
        self.farmers = set()

    def add(self, line, farmer_id):
        self.quantity += line["quantity"]
        self.gross += line["gross_amount"]
        self.commission += line["commission_amount"]
        self.payable += line["amount_payable"]
        self.paid += line["paid_amount"]
        self.pending += line["pending_amount"]
        self.settlements.add(line["farmer_settlement_id"])
        self.farmers.add(farmer_id)

    def as_dict(self):
        return {
            "quantity": self.quantity,
            "gross_amount": self.gross,
            "commission_amount": self.commission,
            "amount_payable": self.payable,
            "paid_amount": self.paid,
            "pending_amount": self.pending,
            "paid_pct": pct(self.paid, self.payable),
            "settlements": len(self.settlements),
            "farmers": len(self.farmers),
        }


def _method_map(fs_qs):
    """{farmer_settlement_id: {method: {"total", "last"}}} in one query."""
    rows = (
        FarmerPayment.objects
        .filter(farmer_settlement_id__in=fs_qs.order_by().values("pk"))
        .order_by()
        .values("farmer_settlement_id", "payment_method")
        .annotate(total=Sum("amount"), last=Max("paid_date"))
    )
    result = defaultdict(dict)
    for r in rows:
        result[r["farmer_settlement_id"]][r["payment_method"]] = r
    return result


def _build_line(fs, today, method_map):
    """One FarmerSettlement -> one flat settlement line."""
    s = fs.settlement

    payable = q(fs.amount_payable)
    paid = q(fs.paid_amount)
    pending = max(payable - paid, ZERO)
    rate = s.commission_percentage or ZERO

    gross = q(fs.gross_amount)
    commission = q(fs.commission_amount)
    if not gross and payable:
        # older rows saved before gross/commission were stored
        gross = q(payable * HUNDRED / (HUNDRED - rate)) if rate < HUNDRED else payable
        commission = gross - payable

    methods = method_map.get(fs.id, {})
    breakdown = {m: q((methods.get(m) or {}).get("total")) for m in METHODS}
    # paid via settle-date / bank upload without a FarmerPayment row
    breakdown["other"] = max(paid - sum(breakdown.values(), ZERO), ZERO)

    paid_dates = [m["last"] for m in methods.values() if m.get("last")]
    if fs.paid_date:
        paid_dates.append(fs.paid_date)

    if s.crop_id:
        crop = ref(s.crop)
    else:
        master = getattr(fs.crop, "master_crop", None)
        crop = ref(master)

    return {
        "farmer_settlement_id": fs.id,
        "settlement_id": s.id,
        "settlement_date": s.settlement_date,
        "sunvalley": ref(s.sunvalley),
        "crop": crop,
        "quantity": q(fs.quantity_contributed),
        "gross_amount": gross,
        "commission_percentage": rate,
        "commission_amount": commission,
        "amount_payable": payable,
        "paid_amount": paid,
        "pending_amount": pending,
        "status": _status(payable, paid),
        "days_pending": (today - s.settlement_date).days if pending > 0 else None,
        "last_paid_date": max(paid_dates) if paid_dates else None,
        "payment_breakdown": breakdown,
    }


def _format_store(store, total_pending):
    items = []
    for label, totals in store.values():
        data = totals.as_dict()
        data["share_of_pending_pct"] = pct(data["pending_amount"], total_pending)
        items.append({**label, **data})
    items.sort(key=lambda x: (x["pending_amount"], x["amount_payable"]), reverse=True)
    return items


# =====================================================================
# View
# =====================================================================

class DeputyFarmerPaymentReportAPIView(DeputyReportAPIView):
    """
    Farmer payment report across the deputy manager's SunValleys.

    Range (sale date):  date | month=YYYY-MM | year=YYYY | period |
                        start_date / end_date      (none = all time)
    Scope filters:      sunvalley_ids (or sunvalley_id), crop_id, farmer_id,
                        trader_id, settlement_id,
                        payment_method=cash|upi|bank, search,
                        commission_percentage, min/max_commission_percentage,
                        min/max_commission_amount
    Farmer filters:     status=paid|partial|unpaid|pending
                        (pending = partial + unpaid), min_pending, max_pending
    Output:             group_by=day|week|month|year (timeline, default month)
                        ordering=-pending_amount (default) | pending_amount |
                          paid_amount | amount_payable | oldest_pending_days |
                          last_paid_date | farmer_name   ("-" = descending)
                        include_settlements=true|false (default true)
                        include_payments=true|false    (default true)
                        page, page_size (max 100)
    """

    def build_response(self, request, sunvalleys, start, end, today, params):
        qp = request.query_params

        fs_qs = self._queryset(sunvalleys, start, end, params)
        method_map = _method_map(fs_qs)

        report = self._aggregate(fs_qs, method_map, today, params["group_by"])
        farmers = self._farmer_rows(report.pop("farmers"), today)

        status_counts = {
            "farmers": self._count_status(farmers),
            "settlements": report.pop("settlement_status_counts"),
        }

        listed = self._filter_farmers(farmers, params)
        self._sort_farmers(listed, params["ordering"])
        list_totals = self._list_totals(listed)

        page, pagination = paginate_queryset(listed, request)
        page = self._finish_page(page, params)

        return Response({
            "filters": {
                "date": qp.get("date"),
                "month": qp.get("month"),
                "year": qp.get("year"),
                "period": qp.get("period"),
                "start_date": start,
                "end_date": end,
                "sunvalley_ids": list(sunvalleys.values_list("id", flat=True)),
                "crop_id": params["crop_id"],
                "farmer_id": params["farmer_id"],
                "trader_id": params["trader_id"],
                "settlement_id": params["settlement_id"],
                "payment_method": params["payment_method"],
                "search": params["search"],
                "status": params["status"],
                "min_pending": params["min_pending"],
                "max_pending": params["max_pending"],
                "group_by": params["group_by"],
                "ordering": params["ordering"],
            },
            "summary": report["summary"],
            "status_counts": status_counts,
            "payment_methods": report["payment_methods"],
            "pending_aging": report["pending_aging"],
            "timeline": report["timeline"],
            "breakdown": report["breakdown"],
            "list_totals": list_totals,
            "farmers": page,
            "pagination": pagination,
        })

    # -- params ----------------------------------------------------------

    def parse_params(self, qp, sunvalleys, start, end, today):
        status_value = (qp.get("status") or "").strip().lower() or None
        if status_value == "incomplete":
            status_value = "unpaid"
        if status_value and status_value not in STATUS_CHOICES:
            raise ValueError(f"Invalid status. Allowed: {', '.join(STATUS_CHOICES)}")

        method = choice_param(qp, "payment_method", METHODS)
        group_by = choice_param(qp, "group_by", GROUP_BY_CHOICES, default="month")
        ordering = ordering_param(qp, ORDERING_KEYS, "-pending_amount")

        return {
            "crop_id": int_param(qp, "crop_id"),
            "farmer_id": int_param(qp, "farmer_id"),
            "trader_id": int_param(qp, "trader_id"),
            "settlement_id": int_param(qp, "settlement_id"),
            "payment_method": method,
            "search": (qp.get("search") or "").strip() or None,
            "status": status_value,
            "min_pending": decimal_param(qp, "min_pending"),
            "max_pending": decimal_param(qp, "max_pending"),
            "group_by": group_by,
            "ordering": ordering,
            "commission_filters": commission_lookups(qp, prefix="settlement__"),
            "include_settlements": bool_param(qp, "include_settlements", True),
            "include_payments": bool_param(qp, "include_payments", True),
        }

    # -- queryset ----------------------------------------------------------

    def _queryset(self, sunvalleys, start, end, p):
        qs = FarmerSettlement.objects.filter(settlement__sunvalley__in=sunvalleys)

        if start:
            qs = qs.filter(settlement__settlement_date__gte=start)
        if end:
            qs = qs.filter(settlement__settlement_date__lte=end)

        if p["crop_id"]:
            qs = qs.filter(settlement__crop_id=p["crop_id"])
        if p["farmer_id"]:
            qs = qs.filter(farmer_id=p["farmer_id"])
        if p["settlement_id"]:
            qs = qs.filter(settlement_id=p["settlement_id"])
        if p["commission_filters"]:
            qs = qs.filter(**p["commission_filters"])

        if p["trader_id"]:
            # this farmer's produce in this settlement went to this trader
            qs = qs.filter(Exists(
                LotAllocation.objects.filter(
                    settlement_id=OuterRef("settlement_id"),
                    lot__farmer_id=OuterRef("farmer_id"),
                    trader_id=p["trader_id"],
                )
            ))

        if p["payment_method"]:
            qs = qs.filter(Exists(
                FarmerPayment.objects.filter(
                    farmer_settlement_id=OuterRef("pk"),
                    payment_method=p["payment_method"],
                )
            ))

        if p["search"]:
            term = p["search"]
            qs = qs.filter(
                Q(farmer__name__icontains=term)
                | Q(farmer__phone_number__icontains=term)
            )

        return qs.select_related(
            "farmer",
            "farmer__farmer_profile",
            "settlement",
            "settlement__sunvalley",
            "settlement__crop",
            "crop__master_crop",
        ).order_by("-settlement__settlement_date", "-id")

    # -- aggregation -----------------------------------------------------------

    def _aggregate(self, fs_qs, method_map, today, group_by):
        total = PaymentTotals()
        by_sunvalley, by_crop = {}, {}
        timeline = defaultdict(PaymentTotals)
        aging = {label: PaymentTotals() for _, _, label in AGING_BUCKETS}
        methods_total = _empty_methods()
        settlement_counts = {"paid": 0, "partial": 0, "unpaid": 0}
        farmers = {}

        for fs in fs_qs:
            line = _build_line(fs, today, method_map)
            farmer_id = fs.farmer_id

            total.add(line, farmer_id)
            settlement_counts[line["status"]] += 1
            for m, amount in line["payment_breakdown"].items():
                methods_total[m] += amount

            sunvalley = line["sunvalley"]
            add_to(by_sunvalley, sunvalley["id"] if sunvalley else None, {"sunvalley": sunvalley}, PaymentTotals, line, farmer_id)
            crop = line["crop"]
            add_to(by_crop, crop["id"] if crop else None, {"crop": crop}, PaymentTotals, line, farmer_id)

            timeline[bucket_start(line["settlement_date"], group_by)].add(line, farmer_id)

            if line["pending_amount"] > 0:
                aging[aging_label(line["days_pending"], AGING_BUCKETS)].add(line, farmer_id)

            entry = farmers.get(farmer_id)
            if entry is None:
                entry = farmers[farmer_id] = {
                    "farmer": {
                        "id": fs.farmer.id,
                        "name": fs.farmer.name,
                        "phone": fs.farmer.phone_number,
                    },
                    "sunvalleys": {},
                    "totals": PaymentTotals(),
                    "methods": _empty_methods(),
                    "last_paid_date": None,
                    "oldest_pending_date": None,
                    "settlements": [],
                }

            if sunvalley:
                entry["sunvalleys"][sunvalley["id"]] = sunvalley
            entry["totals"].add(line, farmer_id)
            for m, amount in line["payment_breakdown"].items():
                entry["methods"][m] += amount
            if line["last_paid_date"] and (
                not entry["last_paid_date"] or line["last_paid_date"] > entry["last_paid_date"]
            ):
                entry["last_paid_date"] = line["last_paid_date"]
            if line["pending_amount"] > 0 and (
                not entry["oldest_pending_date"]
                or line["settlement_date"] < entry["oldest_pending_date"]
            ):
                entry["oldest_pending_date"] = line["settlement_date"]
            entry["settlements"].append(line)

        summary = total.as_dict()
        total_pending = summary["pending_amount"]

        return {
            "summary": summary,
            "settlement_status_counts": settlement_counts,
            "payment_methods": methods_total,
            "pending_aging": [
                {"bucket": label, **{
                    k: v for k, v in aging[label].as_dict().items()
                    if k in ("pending_amount", "settlements", "farmers")
                }, "share_of_pending_pct": pct(aging[label].pending, total_pending)}
                for _, _, label in AGING_BUCKETS
            ],
            "timeline": [
                {**period_fields(start, group_by), **timeline[start].as_dict()}
                for start in sorted(timeline)
            ],
            "breakdown": {
                "by_sunvalley": _format_store(by_sunvalley, total_pending),
                "by_crop": _format_store(by_crop, total_pending),
            },
            "farmers": farmers,
        }

    # -- farmer list ---------------------------------------------------------

    def _farmer_rows(self, farmers, today):
        rows = []
        for entry in farmers.values():
            t = entry["totals"].as_dict()
            oldest = entry["oldest_pending_date"]
            rows.append({
                "farmer": entry["farmer"],
                "sunvalleys": list(entry["sunvalleys"].values()),
                "status": _status(t["amount_payable"], t["paid_amount"]),
                "settlement_count": t["settlements"],
                "quantity": t["quantity"],
                "gross_amount": t["gross_amount"],
                "commission_amount": t["commission_amount"],
                "amount_payable": t["amount_payable"],
                "paid_amount": t["paid_amount"],
                "pending_amount": t["pending_amount"],
                "paid_pct": t["paid_pct"],
                "payment_breakdown": entry["methods"],
                "last_paid_date": entry["last_paid_date"],
                "oldest_pending_date": oldest,
                "oldest_pending_days": (today - oldest).days if oldest else None,
                "settlements": entry["settlements"],
            })
        return rows

    def _count_status(self, rows):
        counts = {"paid": 0, "partial": 0, "unpaid": 0}
        for r in rows:
            counts[r["status"]] += 1
        counts["pending"] = counts["partial"] + counts["unpaid"]
        counts["total"] = len(rows)
        return counts

    def _filter_farmers(self, rows, p):
        wanted = p["status"]
        result = []
        for r in rows:
            if wanted == "pending" and r["status"] == "paid":
                continue
            if wanted and wanted != "pending" and r["status"] != wanted:
                continue
            if p["min_pending"] is not None and r["pending_amount"] < p["min_pending"]:
                continue
            if p["max_pending"] is not None and r["pending_amount"] > p["max_pending"]:
                continue
            result.append(r)
        return result

    def _sort_farmers(self, rows, ordering):
        key = ORDERING_KEYS[ordering.lstrip("-")]
        name_key = ORDERING_KEYS["farmer_name"]
        rows.sort(key=name_key)  # stable tie-break by name
        rows.sort(key=key, reverse=ordering.startswith("-"))

    def _list_totals(self, rows):
        payable = sum((r["amount_payable"] for r in rows), ZERO)
        paid = sum((r["paid_amount"] for r in rows), ZERO)
        return {
            "farmers": len(rows),
            "amount_payable": payable,
            "paid_amount": paid,
            "pending_amount": sum((r["pending_amount"] for r in rows), ZERO),
            "paid_pct": pct(paid, payable),
        }

    def _finish_page(self, page, p):
        if not p["include_settlements"]:
            return [{k: v for k, v in r.items() if k != "settlements"} for r in page]

        if p["include_payments"]:
            ids = [line["farmer_settlement_id"] for r in page for line in r["settlements"]]
            payments = defaultdict(list)
            rows = (
                FarmerPayment.objects
                .filter(farmer_settlement_id__in=ids)
                .order_by("paid_date", "id")
                .values(
                    "id", "farmer_settlement_id", "amount", "payment_method",
                    "payment_reference", "bank_transaction_id", "paid_date",
                )
            )
            for row in rows:
                payments[row.pop("farmer_settlement_id")].append(row)

            for r in page:
                for line in r["settlements"]:
                    line["payments"] = payments.get(line["farmer_settlement_id"], [])

        return page
