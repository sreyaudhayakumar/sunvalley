"""
Numbers behind GET inventory/stock-summary/: stock movement per day, week, month or year.

For each period and each crop + variety + grade of one SunValley:

  opening_stock   left at the start of the period
  received_stock  arrived in the period                      (Lot.total_quantity on arrival_date)
  sold_stock      sold in the period, on the day of the sale (LotAllocation on settlement_date)
  trashed_stock   thrown away in the period                  (what was left of a trashed lot, on trashed_at)
  closing_stock   opening + received - sold - trashed

A sale is counted on the day it was sold, whichever earlier lot it came from (sales take the oldest
lot first), so the closing stock of the last period equals the stock left on the dashboard.
"""
import calendar
import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import DateField, F, Sum
from django.db.models.functions import Coalesce, TruncDate

from crops.models import CropMaster, CropVariety
from inventory.models import Lot, LotAllocation

ZERO = Decimal("0")
PERIODS = ("daily", "weekly", "monthly", "yearly")
MAX_PERIODS = 400
FIELDS = ("opening_stock", "received_stock", "sold_stock", "trashed_stock", "closing_stock")


# ---- periods ----------------------------------------------------------------------------------
def period_start(day, period):
    if period == "weekly":
        return day - datetime.timedelta(days=day.weekday())  # Monday
    if period == "monthly":
        return day.replace(day=1)
    if period == "yearly":
        return day.replace(month=1, day=1)
    return day


def period_end(start, period):
    if period == "weekly":
        return start + datetime.timedelta(days=6)
    if period == "monthly":
        return start.replace(day=calendar.monthrange(start.year, start.month)[1])
    if period == "yearly":
        return start.replace(month=12, day=31)
    return start


def period_label(start, period):
    if period == "weekly":
        year, week, _ = start.isocalendar()
        return f"{year}-W{week:02d}"
    if period == "monthly":
        return start.strftime("%Y-%m")
    if period == "yearly":
        return str(start.year)
    return start.isoformat()


def default_window(period, today, first_day):
    """(date_from, date_to) when none is given: 30 days / 12 weeks / 12 months / every year with stock."""
    if period == "weekly":
        return period_start(today, period) - datetime.timedelta(weeks=11), today
    if period == "monthly":
        month = today.year * 12 + today.month - 1 - 11
        return datetime.date(month // 12, month % 12 + 1, 1), today
    if period == "yearly":
        return (first_day or today).replace(month=1, day=1), today
    return today - datetime.timedelta(days=29), today


def period_starts(date_from, date_to, period):
    starts, start = [], period_start(date_from, period)
    while start <= date_to:
        starts.append(start)
        start = period_end(start, period) + datetime.timedelta(days=1)
    return starts


# ---- movements --------------------------------------------------------------------------------
def _grade(value):
    return str(value).strip() if value is not None else None


def movements(sunvalley, filters):
    """[(day, (crop_id, variety_id, grade), field, quantity)] for every arrival, sale and trashing."""
    lots = Lot.objects.filter(sunvalley=sunvalley, **filters)
    sales = LotAllocation.objects.filter(lot__sunvalley=sunvalley, **{f"lot__{k}": v for k, v in filters.items()})
    out = []

    for row in lots.values("arrival_date", "crop_id", "variety_id", "grade").annotate(qty=Sum("total_quantity")):
        out.append((row["arrival_date"], (row["crop_id"], row["variety_id"], _grade(row["grade"])),
                    "received_stock", row["qty"] or ZERO))

    for row in (sales.values(day=F("settlement__settlement_date"), crop_id=F("lot__crop_id"),
                             variety_id=F("lot__variety_id"), grade=F("lot__grade"))
                .annotate(qty=Sum("quantity"))):
        out.append((row["day"], (row["crop_id"], row["variety_id"], _grade(row["grade"])),
                    "sold_stock", row["qty"] or ZERO))

    trashed = (lots.filter(is_trashed=True)
               .annotate(day=Coalesce(TruncDate("trashed_at"), F("arrival_date"), output_field=DateField()))
               .values("day", "crop_id", "variety_id", "grade").annotate(qty=Sum("remaining_quantity")))
    for row in trashed:
        out.append((row["day"], (row["crop_id"], row["variety_id"], _grade(row["grade"])),
                    "trashed_stock", row["qty"] or ZERO))
    return out


def _empty():
    return {field: ZERO for field in FIELDS}


# ---- summary ----------------------------------------------------------------------------------
def build_summary(sunvalley, period, date_from, date_to, filters, names, list_crops, today):
    """
    date_from / date_to: dates or None (default window); today: the local (IST) date.
    Returns the response body, or None when the range has more than MAX_PERIODS periods.
    """
    moves = [m for m in movements(sunvalley, filters) if m[0] is not None]
    if date_from is None or date_to is None:
        first_day = min((m[0] for m in moves), default=None)
        default_from, default_to = default_window(period, today, first_day)
        date_from = date_from or default_from
        date_to = date_to or default_to

    starts = period_starts(date_from, date_to, period)
    if len(starts) > MAX_PERIODS:
        return None
    window_start = starts[0]
    window_end = period_end(starts[-1], period)

    # balance per crop at the start of the window, and movements bucketed by period
    balance = defaultdict(lambda: ZERO)
    buckets = defaultdict(lambda: defaultdict(_empty))
    for day, key, field, qty in moves:
        sign = 1 if field == "received_stock" else -1
        if day < window_start:
            balance[key] += sign * qty
        elif day <= window_end:
            buckets[period_start(day, period)][key][field] += qty

    keys = set(balance) | {key for bucket in buckets.values() for key in bucket}
    crop_names = dict(CropMaster.objects.filter(id__in={k[0] for k in keys}).values_list("id", "name"))
    varieties = {v.id: v for v in CropVariety.objects.filter(id__in={k[1] for k in keys if k[1]})}

    def crop_info(key):
        crop_id, variety_id, grade = key
        variety = varieties.get(variety_id)
        return {
            "crop": {"id": crop_id, "name": crop_names.get(crop_id)},
            "variety": {"id": variety.id, "name": variety.translated_name} if variety else None,
            "grade": grade,
            "local_name": names.get(sunvalley.id, crop_id, variety_id),
            "sunvalley_crop": list_crops.id(sunvalley.id, crop_id, variety_id),
        }

    def sort_key(key):
        variety = varieties.get(key[1])
        return (crop_names.get(key[0]) or "", variety.name if variety else "", key[2] or "")

    ordered_keys = sorted(keys, key=sort_key)
    info = {key: crop_info(key) for key in ordered_keys}

    results = []
    for start in starts:
        totals = _empty()
        crops = []
        for key in ordered_keys:
            row = buckets[start][key] if start in buckets and key in buckets[start] else _empty()
            row["opening_stock"] = balance[key]
            row["closing_stock"] = (balance[key] + row["received_stock"]
                                    - row["sold_stock"] - row["trashed_stock"])
            balance[key] = row["closing_stock"]
            if not any(row[field] for field in FIELDS):
                continue
            crops.append({**info[key], **{field: row[field] for field in FIELDS}})
            for field in FIELDS:
                totals[field] += row[field]
        results.append({
            "period_start": start,
            "period_end": period_end(start, period),
            "label": period_label(start, period),
            "totals": totals,
            "crops": crops,
        })

    results.reverse()  # newest period first
    return {
        "period": period,
        "date_from": window_start,
        "date_to": window_end,
        "count": len(results),
        "results": results,
    }
