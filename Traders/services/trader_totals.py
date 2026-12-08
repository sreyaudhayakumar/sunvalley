"""
What a trader bought from SunValley, and SunValley's commission on it.

SunValley is the trader: farmer gives crop -> SunValley sells it and keeps a commission
-> SunValley pays the farmer. Trader -> SunValley payments are not tracked, so a trader
line only has its quantity, value and commission.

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


def trader_totals(lines):
    """
    {total_quantity, total_purchased, total_commission} for TraderSettlement lines.
    Pass a queryset with select_related("settlement") to avoid one query per line.
    """
    total_quantity = total_purchased = total_commission = ZERO
    for line in lines:
        total_quantity += line.quantity_sold or ZERO
        total_purchased += line.total_amount or ZERO
        total_commission += line_commission_amount(line)
    return {
        "total_quantity": total_quantity,
        "total_purchased": total_purchased,
        "total_commission": total_commission,
    }
