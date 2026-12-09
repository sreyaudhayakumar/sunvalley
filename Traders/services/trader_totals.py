"""
What a trader bought from SunValley, SunValley's commission on it, and how much
the trader has paid SunValley.

Farmer gives crop -> SunValley sells it to a trader and keeps a commission
-> the trader pays SunValley (TraderPayment) -> SunValley pays the farmer.

Commission of one TraderSettlement line = total_amount * settlement.commission_percentage / 100,
rounded to paise (same formula as the farmer-side commission in settlement_service).
"""
from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
HUNDRED = Decimal("100")


def line_commission_percentage(line):
    """Commission % of the sale this TraderSettlement line belongs to."""
    return line.settlement.commission_percentage or ZERO


def line_commission_amount(line):
    """SunValley's commission on one TraderSettlement line."""
    amount = (line.total_amount or ZERO) * line_commission_percentage(line) / HUNDRED
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def payment_status(purchased, paid):
    """paid / partial / not_paid for a trader's (or a line's) totals."""
    if purchased - paid <= 0:
        return "paid"
    if paid <= 0:
        return "not_paid"
    return "partial"


def trader_totals(lines):
    """
    {total_quantity, total_purchased, total_commission, total_paid, total_pending, status}
    for TraderSettlement lines.
    Pass a queryset with select_related("settlement") to avoid one query per line.
    """
    total_quantity = total_purchased = total_commission = total_paid = ZERO
    for line in lines:
        total_quantity += line.quantity_sold or ZERO
        total_purchased += line.total_amount or ZERO
        total_commission += line_commission_amount(line)
        total_paid += line.paid_amount or ZERO
    return {
        "total_quantity": total_quantity,
        "total_purchased": total_purchased,
        "total_commission": total_commission,
        "total_paid": total_paid,
        "total_pending": total_purchased - total_paid,
        "status": payment_status(total_purchased, total_paid),
    }
