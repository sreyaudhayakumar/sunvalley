# harvest/payments.py
"""
Per-harvest-crop sale & payment breakdown.

Chain:
    HarvestCrop -> Lot (Lot.harvest_crop) -> LotAllocation (qty sold to a trader)
        -> Settlement -> FarmerSettlement (one per farmer per settlement) -> FarmerPayment

FarmerSettlement / FarmerPayment are stored per farmer per settlement, so the
payments are split across that settlement's lot allocations FIFO (oldest lot
first). Nothing new is stored; it's recomputed on read so it always matches
the ledger.
"""
from decimal import Decimal

from Traders.models import FarmerSettlement
from inventory.models import LotAllocation

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
HUNDRED = Decimal("100")


def _q(v):
    return Decimal(str(v or 0)).quantize(CENT)


def _status(payable, paid):
    if paid <= 0:
        return "incomplete"
    if paid < payable:
        return "partial"
    return "paid"


def _payment_chunks(fs):
    """FarmerPayment rows in date order + any paid_amount recorded without a
    FarmerPayment row (settle-date / upload-sheet only bump paid_amount)."""
    chunks = []
    recorded = ZERO
    for p in fs.payments.all().order_by("paid_date", "id"):
        amt = _q(p.amount)
        chunks.append({
            "payment_id": p.id,
            "payment_method": p.payment_method,
            "paid_date": p.paid_date,
            "payment_reference": p.payment_reference,
            "bank_transaction_id": p.bank_transaction_id,
            "payment_total": amt,
            "remaining": amt,
        })
        recorded += amt

    gap = _q(fs.paid_amount) - recorded
    if gap > 0:
        chunks.append({
            "payment_id": None,
            "payment_method": fs.payment_method,
            "paid_date": fs.paid_date,
            "payment_reference": fs.payment_reference,
            "bank_transaction_id": fs.bank_transaction_id,
            "payment_total": gap,
            "remaining": gap,
        })
    return chunks


def split_farmer_settlement(fs, cache):
    """
    Returns {lot_allocation_id: line} for one FarmerSettlement, where each line
    has sold qty, gross, commission, payable, paid (FIFO) and the payments
    applied to it.
    """
    split_cache = cache.setdefault("split", {})
    if fs.id in split_cache:
        return split_cache[fs.id]

    allocs = list(
        LotAllocation.objects.filter(
            settlement_id=fs.settlement_id,
            lot__farmer_id=fs.farmer_id,
        ).select_related(
            "lot", "lot__variety", "lot__harvest_crop", "trader", "settlement"
        ).order_by("lot__arrival_date", "lot__arrival_time", "lot_id", "id")
    )

    pct = Decimal(str(fs.settlement.commission_percentage or 0))
    total_net = _q(fs.amount_payable)
    lines = {}
    net_so_far = ZERO

    for i, a in enumerate(allocs):
        gross = _q(a.quantity * a.price_per_kg)
        if i == len(allocs) - 1:
            # last line absorbs rounding so lines add up to amount_payable exactly
            net = total_net - net_so_far
        else:
            net = _q(gross - gross * pct / HUNDRED)
        net_so_far += net

        lines[a.id] = {
            "allocation_id": a.id,
            "farmer_settlement_id": fs.id,
            "settlement_id": fs.settlement_id,
            "settlement_date": a.settlement.settlement_date,
            "lot_id": a.lot_id,
            "harvest_crop_id": a.lot.harvest_crop_id,
            "harvest_id": a.lot.harvest_crop.harvest_id if a.lot.harvest_crop else None,
            "arrival_date": a.lot.arrival_date,
            "grade": a.lot.grade,
            "variety": a.lot.variety.translated_name if a.lot.variety else None,
            "trader_id": a.trader_id,
            "trader_name": a.trader.name,
            "quantity_sold": a.quantity,
            "price_per_kg": a.price_per_kg,
            "gross_amount": gross,
            "commission_percentage": pct,
            "commission_amount": gross - net,
            "amount_payable": net,
            "paid_amount": ZERO,
            "balance": net,
            "status": "incomplete",
            "payments": [],
        }

    # ---- apply payments FIFO across the lines ----
    chunks = _payment_chunks(fs)
    ci = 0
    for a in allocs:
        line = lines[a.id]
        need = line["amount_payable"]
        while need > 0 and ci < len(chunks):
            chunk = chunks[ci]
            take = min(need, chunk["remaining"])
            if take > 0:
                line["payments"].append({
                    "payment_id": chunk["payment_id"],
                    "payment_method": chunk["payment_method"],
                    "paid_date": chunk["paid_date"],
                    "payment_reference": chunk["payment_reference"],
                    "bank_transaction_id": chunk["bank_transaction_id"],
                    "payment_total": chunk["payment_total"],
                    "applied_amount": take,
                })
                line["paid_amount"] += take
                chunk["remaining"] -= take
                need -= take
            if chunk["remaining"] <= 0:
                ci += 1
        line["balance"] = line["amount_payable"] - line["paid_amount"]
        line["status"] = _status(line["amount_payable"], line["paid_amount"])

    split_cache[fs.id] = lines
    return lines


def _get_farmer_settlement(settlement_id, farmer_id, cache):
    fs_cache = cache.setdefault("fs", {})
    key = (settlement_id, farmer_id)
    if key not in fs_cache:
        fs_cache[key] = (
            FarmerSettlement.objects.select_related("settlement")
            .filter(settlement_id=settlement_id, farmer_id=farmer_id)
            .order_by("id")
            .first()
        )
    return fs_cache[key]


def harvest_crop_breakdown(hc, cache):
    """Sale + payment summary for ONE HarvestCrop row (one harvest entry)."""
    lots = list(hc.lot_set.all())

    if lots:
        total_qty = sum((l.total_quantity for l in lots), ZERO)
        remaining_qty = sum((l.remaining_quantity for l in lots), ZERO)
    else:
        # not verified yet → no lot/stock
        total_qty = _q(hc.calculated_kg or hc.submitted_quantity or hc.expected_quantity)
        remaining_qty = total_qty

    farmer_id = hc.harvest.farmer_id
    sales = []
    for alloc_id, settlement_id in (
        LotAllocation.objects.filter(lot__harvest_crop=hc)
        .order_by("settlement__settlement_date", "id")
        .values_list("id", "settlement_id")
    ):
        fs = _get_farmer_settlement(settlement_id, farmer_id, cache)
        if not fs:
            continue
        line = split_farmer_settlement(fs, cache).get(alloc_id)
        if line:
            sales.append(line)

    sold_qty = sum((s["quantity_sold"] for s in sales), ZERO)
    gross = sum((s["gross_amount"] for s in sales), ZERO)
    commission = sum((s["commission_amount"] for s in sales), ZERO)
    payable = sum((s["amount_payable"] for s in sales), ZERO)
    paid = sum((s["paid_amount"] for s in sales), ZERO)

    if sold_qty <= 0:
        sale_status = "not_sold"
    elif remaining_qty > 0:
        sale_status = "partially_sold"
    else:
        sale_status = "sold"

    refs = []
    for s in sales:
        for p in s["payments"]:
            ref = p["payment_reference"] or p["bank_transaction_id"]
            if ref and ref not in refs:
                refs.append(ref)

    return {
        "total_quantity": total_qty,
        "sold_quantity": sold_qty,
        "remaining_quantity": remaining_qty,
        "sale_status": sale_status,
        "gross_amount": gross,
        "commission_amount": commission,
        "amount_payable": payable,
        "paid_amount": paid,
        "balance": payable - paid,
        "status": _status(payable, paid) if sales else "incomplete",
        "is_paid": bool(sales) and paid >= payable,
        "payment_reference": ", ".join(refs),
        "sales": sales,
    }
