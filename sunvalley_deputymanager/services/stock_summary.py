
# sunvalley_deputymanager/stock_summary.py

from decimal import Decimal
from django.db.models import Sum

ZERO = Decimal("0")


def get_stock_summary(stock_qs, allocation_qs):
    received = (
        stock_qs.filter(entry_type="IN")
        .aggregate(total=Sum("quantity"))["total"]
        or ZERO
    )

    sold = (
        allocation_qs.aggregate(total=Sum("quantity"))["total"]
        or ZERO
    )

    return {
        "total_stock_received": received,
        "total_stock_sold": sold,
        "remaining_stock": received - sold,
    }
