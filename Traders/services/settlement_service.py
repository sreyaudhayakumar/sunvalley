"""
Creating a settlement: stock check, selling from lots, trader and farmer shares.

Used by Traders.serializers.SettlementSerializer.create(), which runs these steps in order
inside one transaction:

    check_stock_and_totals()      -> total sold / revenue, raises when stock is short
    Settlement row                (created by the serializer)
    allocate_manual() / allocate_auto()  per trader -> StockEntry OUT, LotAllocation, TraderSettlement
    create_farmer_settlements()   -> one FarmerSettlement per farmer, after commission

Errors are rest_framework ValidationErrors, so the API answers 400 with the message as before.
"""
from django.utils.translation import gettext as _
from collections import defaultdict
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone
from rest_framework import serializers

from inventory.models import Lot, LotAllocation, StockEntry
from Traders.models import FarmerSettlement, TraderSettlement
from Traders.services.local_crop import check_lot_matches


def get_available_stock(sunvalley, crop, grade, variety):
    incoming = StockEntry.objects.filter(
        sunvalley=sunvalley,
        crop=crop,
        grade=grade,
        variety=variety,
        entry_type="IN"
    ).aggregate(total=Sum("quantity"))["total"] or 0

    outgoing = StockEntry.objects.filter(
        sunvalley=sunvalley,
        crop=crop,
        grade=grade,
        variety=variety,
        entry_type="OUT"
    ).aggregate(total=Sum("quantity"))["total"] or 0

    return incoming - outgoing


def _requested_quantity(trader_data, mode):
    """Quantity this trader buys: sum of farmer_allocations (manual) or quantity_sold (auto)."""
    if mode == "manual":
        allocations = trader_data.get("farmer_allocations", [])

        if not allocations:
            raise serializers.ValidationError(
                _("Manual mode requires farmer_allocations")
            )

        return sum([
            Decimal(str(a["quantity"])) for a in allocations
        ])

    return trader_data["quantity_sold"]


def check_stock_and_totals(sunvalley, master_crop, traders_data, mode):
    """Check every trader line against available stock. Returns (total_sold, total_revenue)."""
    total_sold = Decimal("0")
    total_revenue = Decimal("0")

    for t in traders_data:
        total_qty = _requested_quantity(t, mode)

        variety_value = t.get("variety")
        variety_obj = None

        if variety_value:
            variety_obj = t.get("variety", None)   # already a CropVariety object

            if not variety_obj:
                raise serializers.ValidationError(_("Invalid variety"))

        available = get_available_stock(
            sunvalley,
            master_crop,
            t["grade"],
            variety_obj
        )

        if total_qty > available:
            raise serializers.ValidationError(
                _("Insufficient stock for grade %(grade)s") % {"grade": t['grade']}
            )

        total_sold += total_qty
        total_revenue += total_qty * t["price_per_kg"]

    return total_sold, total_revenue


def allocate_manual(sunvalley, settlement, master_crop, date, t):
    """Manual mode: take the given quantity from each chosen lot, then record the trader's share."""
    price = t["price_per_kg"]
    allocations = t.get("farmer_allocations", [])
    total_qty = Decimal("0")

    for alloc in allocations:

        lot = Lot.objects.select_for_update().get(id=alloc["lot_id"])
        qty = Decimal(str(alloc["quantity"]))

        # NEW: line sent with sunvalley_crop -> the lot must be exactly that crop + variety + grade
        if t.get("sunvalley_crop"):
            check_lot_matches(lot, sunvalley, master_crop, t["sunvalley_crop"], t["grade"])

        if lot.remaining_quantity < qty:
            raise serializers.ValidationError(
                _("Lot %(lot_id)s insufficient stock") % {"lot_id": lot.id}
            )

        # Reduce lot
        lot.remaining_quantity -= qty

        if lot.remaining_quantity == 0:
            lot.is_closed = True
            lot.closed_at = timezone.now()

        lot.save()

        # Stock out
        StockEntry.objects.create(
            sunvalley=sunvalley,
            crop=master_crop,
            grade=lot.grade,
            variety=lot.variety,
            farmer=lot.farmer,
            quantity=qty,
            entry_type="OUT",
            reference_id=f"SETTLEMENT_{settlement.id}",
            date=date
        )

        # Lot tracking
        LotAllocation.objects.create(
            lot=lot,
            trader_id=t["trader"],
            settlement=settlement,
            quantity=qty,
            price_per_kg=price
        )

        total_qty += qty

    TraderSettlement.objects.create(
        settlement=settlement,
        trader_id=t["trader"],
        quantity_sold=total_qty,
        grade=t["grade"],
        variety=t.get("variety"),

        price_per_kg=price,
        total_amount=total_qty * price
    )


def allocate_auto(sunvalley, settlement, master_crop, date, t):
    """Auto mode: sell from the oldest open lots first (FIFO), then record the trader's share."""
    qty_needed = Decimal(str(t.get("quantity_sold", 0)))

    lots = Lot.objects.filter(
        sunvalley=sunvalley,
        crop=master_crop,
        grade=t["grade"],
        remaining_quantity__gt=0,
        is_closed=False,
        is_trashed=False
    ).order_by(
        "arrival_date",
        "arrival_time",
        "id"
    )
    variety_value = t.get("variety")
    variety_obj = None

    if variety_value:
        variety_obj = t.get("variety", None)   # already a CropVariety object

        if not variety_obj:
            raise serializers.ValidationError(_("Invalid variety"))

        lots = lots.filter(variety=variety_obj)
    elif t.get("sunvalley_crop"):
        # NEW: local name of a crop without variety -> only stock without variety
        lots = lots.filter(variety__isnull=True)

    remaining = qty_needed

    for lot in lots:

        if remaining <= 0:
            break

        take = min(lot.remaining_quantity, remaining)

        lot.remaining_quantity = max(
            lot.remaining_quantity - take,
            Decimal("0")
        )

        if lot.remaining_quantity == 0:
            lot.is_closed = True
            lot.closed_at = timezone.now()

        lot.save()

        StockEntry.objects.create(
            sunvalley=sunvalley,
            crop=master_crop,
            grade=t["grade"],
            variety=lot.variety,
            farmer=lot.farmer,
            quantity=take,
            entry_type="OUT",
            reference_id=f"SETTLEMENT_{settlement.id}",
            date=date
        )

        LotAllocation.objects.create(
            lot=lot,
            trader_id=t["trader"],
            settlement=settlement,
            quantity=take,
            price_per_kg=t["price_per_kg"]
        )

        remaining -= take

    if remaining > 0:
        raise serializers.ValidationError(_("Insufficient stock"))

    TraderSettlement.objects.create(
        settlement=settlement,
        trader_id=t["trader"],
        quantity_sold=t["quantity_sold"],
        grade=t["grade"],
        variety=t.get("variety"),
        price_per_kg=t["price_per_kg"],
        total_amount=t["quantity_sold"] * t["price_per_kg"]
    )


def create_farmer_settlements(settlement, crop, commission_percentage):
    """One FarmerSettlement per farmer whose lots were sold: gross, commission, payable."""
    farmer_map = defaultdict(lambda: {
        "quantity": Decimal("0"),
        "amount": Decimal("0")
    })

    allocations = LotAllocation.objects.filter(settlement=settlement)

    for alloc in allocations:
        farmer = alloc.lot.farmer
        qty = alloc.quantity
        amount = qty * alloc.price_per_kg

        farmer_map[farmer]["quantity"] += qty
        farmer_map[farmer]["amount"] += amount

    for farmer, data in farmer_map.items():

        total_sales = data["amount"]

        # Farmer-level commission
        commission = (total_sales * commission_percentage) / Decimal("100")

        # Final payable after commission
        final_amount = total_sales - commission

        FarmerSettlement.objects.create(
            settlement=settlement,
            farmer=farmer,
            crop=crop,
            quantity_contributed=data["quantity"],
            gross_amount=total_sales,
            commission_amount=commission,
            amount_payable=final_amount
        )
