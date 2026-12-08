"""
Numbers behind GET inventory/analytics/ and GET inventory/top-crops/.

  period_window()        ?period= / ?date=  ->  (start_date, end_date)
  apply_window()         filter one queryset by that window
  filtered_querysets()   settlements, farmer shares, trader sales, stock in/out for one SunValley + filters
  analytics_summary()    the "summary" block of analytics/
  top_crop_rows()        the "all_crops" list of top-crops/
"""
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.db.models import Sum

from inventory.models import StockEntry
from inventory.services.sunvalley_crops import SunValleyCrops
from Traders.models import FarmerSettlement, Settlement, TraderSettlement


def period_window(period, date, today, *, with_today):
    """
    weekly = last 7 days, monthly = this month, yearly = this year (open-ended: from start_date on).
    ?date= gives a single day. "today" is understood only when with_today is True (top-crops);
    analytics/ treats it like no period, so ?date= decides.
    """
    start_date = None
    end_date = None

    if with_today and period == "today":
        start_date = today
        end_date = today

    elif period == "weekly":
        start_date = today - timedelta(days=7)

    elif period == "monthly":
        start_date = today.replace(day=1)

    elif period == "yearly":
        start_date = today.replace(month=1, day=1)

    elif date:
        start_date = date
        end_date = date

    return start_date, end_date


def apply_window(qs, date_field, start_date, end_date):
    """[start, end] when both are set, >= start when only start is set, unchanged otherwise."""
    if start_date and end_date:
        return qs.filter(**{f"{date_field}__range": [start_date, end_date]})
    if start_date:
        return qs.filter(**{f"{date_field}__gte": start_date})
    return qs


def filtered_querysets(sunvalley, start_date, end_date, crop_id, variety_id, grade):
    q = SimpleNamespace(
        settlements=Settlement.objects.filter(sunvalley=sunvalley),
        farmer=FarmerSettlement.objects.filter(settlement__sunvalley=sunvalley),
        trader=TraderSettlement.objects.filter(settlement__sunvalley=sunvalley),
        stock_in=StockEntry.objects.filter(sunvalley=sunvalley, entry_type="IN"),
        stock_out=StockEntry.objects.filter(sunvalley=sunvalley, entry_type="OUT"),
    )

    # Date window
    q.settlements = apply_window(q.settlements, "settlement_date", start_date, end_date)
    q.farmer = apply_window(q.farmer, "settlement__settlement_date", start_date, end_date)
    q.trader = apply_window(q.trader, "settlement__settlement_date", start_date, end_date)
    q.stock_in = apply_window(q.stock_in, "date", start_date, end_date)
    q.stock_out = apply_window(q.stock_out, "date", start_date, end_date)

    # Crop: every queryset
    if crop_id:
        q.settlements = q.settlements.filter(crop_id=crop_id)
        q.farmer = q.farmer.filter(settlement__crop_id=crop_id)
        q.trader = q.trader.filter(settlement__crop_id=crop_id)
        q.stock_in = q.stock_in.filter(crop_id=crop_id)
        q.stock_out = q.stock_out.filter(crop_id=crop_id)

    # Variety and grade: stock only
    if variety_id:
        q.stock_in = q.stock_in.filter(variety_id=variety_id)
        q.stock_out = q.stock_out.filter(variety_id=variety_id)

    if grade:
        q.stock_in = q.stock_in.filter(grade=grade)
        q.stock_out = q.stock_out.filter(grade=grade)

    return q


def _total(qs, field):
    return qs.aggregate(total=Sum(field))["total"] or Decimal("0")


def analytics_summary(q):
    total_traders = q.trader.values("trader").distinct().count()
    total_yield = _total(q.stock_in, "quantity")
    total_sold = _total(q.trader, "quantity_sold")
    total_revenue = _total(q.settlements, "total_revenue")
    total_commission = _total(q.settlements, "commission_amount")
    total_settled = _total(q.farmer, "paid_amount")
    total_payable = _total(q.farmer, "amount_payable")
    total_pending = total_payable - total_settled

    total_in = _total(q.stock_in, "quantity")
    total_out = _total(q.stock_out, "quantity")
    stock_balance = total_in - total_out

    sold_percentage = (
        (total_sold / total_yield) * 100
        if total_yield > 0
        else Decimal("0")
    )

    return {
        "total_traders": total_traders,
        "total_yield": total_yield,
        "total_sold": total_sold,
        "sold_percentage": round(float(sold_percentage), 2),
        "stock_balance": stock_balance,
        "total_revenue": total_revenue,
        "total_commission": total_commission,
        "total_settled": total_settled,
        "total_pending": total_pending,
    }


def top_crop_rows(sunvalley, sales_qs, names, list_crops=None):
    """Sales grouped by crop + grade + variety, best seller first, with % of that crop's stock sold."""
    crops = sales_qs.values(
        "settlement__crop",
        "settlement__crop__name",
        "grade",
        "variety",
        "variety__name"
    ).annotate(
        total_sold=Sum("quantity_sold"),
        total_revenue=Sum("total_amount")
    ).order_by("-total_sold")

    result = []
    list_crops = list_crops or SunValleyCrops()

    for c in crops:
        total_sold = c["total_sold"] or Decimal("0")

        stock_total = StockEntry.objects.filter(
            sunvalley=sunvalley,
            crop_id=c["settlement__crop"],
            entry_type="IN"
        ).aggregate(
            total=Sum("quantity")
        )["total"] or Decimal("0")

        sold_percentage = (
            (total_sold / stock_total) * 100
            if stock_total > 0
            else Decimal("0")
        )

        result.append({
            "crop": {
                "id": c["settlement__crop"],
                "name": c["settlement__crop__name"]
            },
            "grade": c["grade"],
            "local_name": names.get(sunvalley.id, c["settlement__crop"], c["variety"]),
            "sunvalley_crop": list_crops.id(sunvalley.id, c["settlement__crop"], c["variety"]),
            "variety": {
                "id": c["variety"],
                "name": c["variety__name"]
            } if c["variety"] else None,
            "total_sold": c["total_sold"],
            "sold_percentage": round(sold_percentage, 2),
            "total_revenue": c["total_revenue"]
        })

    return result
