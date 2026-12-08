"""
Lot-wise sale details, payments received and pending amount for farmer settlements
(farmer-settlements/farmer_report/ and farmer-settlements/history/). Read only; nothing new is stored.

    Lot (+ its HarvestCrop) -> LotAllocation (kg sold, sale price) -> Settlement -> FarmerSettlement -> FarmerPayment

One FarmerSettlement = one farmer's share of one sale. Its lots, commission and payments are split per lot
with harvest/services/payments.split_farmer_settlement (oldest lot paid first), the same split the
farmer app's sales screen uses, so the numbers match.
"""
from decimal import Decimal, InvalidOperation

from crops.services.local_names import LocalNames
from harvest.services.payments import ZERO, _payment_chunks, _q, split_farmer_settlement
from inventory.models import Lot
from inventory.services.sunvalley_crops import SunValleyCrops


def _dec(value):
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def bank_details(farmer):
    """The farmer's bank account (same fields as the bank-settlement screens), or None."""
    profile = getattr(farmer, "farmer_profile", None)
    bank = getattr(profile, "bank_details", None) if profile else None
    if not bank:
        return None
    return {
        "account_holder_name": getattr(bank, "account_holder_name", None),
        "bank_name": bank.bank_name,
        "branch_name": getattr(bank, "branch_name", None),
        "account_number": bank.account_number,
        "ifsc": bank.ifsc_code,
    }


class FarmerSaleDetails:
    """Use one per request."""

    def __init__(self):
        self.cache = {}
        self.names = LocalNames()
        self.list_crops = SunValleyCrops()
        self._banks = {}

    def _bank(self, farmer):
        if farmer.id not in self._banks:
            self._banks[farmer.id] = bank_details(farmer)
        return self._banks[farmer.id]

    # ---- 1. sales details, one line per lot -------------------------------------------

    def _crop_part(self, sunvalley_id, crop, crop_id, variety, variety_id):
        name = crop.name if crop else None
        return {
            "crop_id": crop_id,
            "crop_name": name,
            "variety_id": variety_id,
            "variety": variety.translated_name if variety else None,
            "sunvalley_crop": self.list_crops.id(sunvalley_id, crop_id, variety_id),
            "local_name": self.names.get(sunvalley_id, crop_id, variety_id),
            "crop_type": "banana" if (name or "").strip().lower() == "banana" else "normal",
        }

    def _weights(self, lot, crop_type):
        """Banana: bunches, cut type, weight before / after cut. Other crops: booked kg and actual kg."""
        hc = lot.harvest_crop if lot else None
        booked = hc.expected_quantity if hc else None
        actual = lot.total_quantity if lot else None
        out = {
            "booked_kg": booked,
            "actual_kg": actual,
            "bunch_count": None,
            "cut_type": None,
            "weight_before_cut": None,
            "cut_loss_kg": None,
            "weight_after_cut": None,
        }
        if crop_type == "banana":
            bunches = _dec(hc.bunch_count) if hc else None
            cut = _dec(hc.cut_type) if hc else None
            before = _dec(hc.actual_quantity) if hc else None
            out.update({
                "bunch_count": bunches,
                "cut_type": hc.cut_type if hc else None,
                "weight_before_cut": before,
                "cut_loss_kg": _q(bunches * cut) if bunches is not None and cut is not None else None,
                "weight_after_cut": actual,
            })
        return out

    def sales_details(self, fs):
        split = split_farmer_settlement(fs, self.cache)
        sunvalley_id = fs.settlement.sunvalley_id
        if not split:
            # old / manual settlement with no lot record: one line from the settlement itself
            master = fs.crop.master_crop if fs.crop_id else None
            qty = fs.quantity_contributed or ZERO
            gross = _q(fs.gross_amount) or _q(fs.amount_payable) + _q(fs.commission_amount)
            line = {"lot_id": None, "arrival_date": None, "grade": None}
            line.update(self._crop_part(sunvalley_id, master, master.id if master else None, None, None))
            line.update(self._weights(None, line["crop_type"]))
            line.update({
                "trader_id": None,
                "trader_name": None,
                "quantity_sold": qty,
                "sale_price_per_kg": _q(gross / qty) if qty else None,
                "gross_amount": gross,
                "commission_percentage": fs.settlement.commission_percentage,
                "commission_amount": _q(fs.commission_amount),
                "amount_payable": _q(fs.amount_payable),
                "paid_amount": _q(fs.paid_amount),
                "balance": _q(fs.amount_payable) - _q(fs.paid_amount),
                "status": fs.status,
            })
            return [line]

        lots = {
            lot.id: lot
            for lot in Lot.objects.filter(id__in=[s["lot_id"] for s in split.values()]).select_related(
                "crop", "variety", "harvest_crop"
            )
        }
        lines = []
        for s in split.values():
            lot = lots.get(s["lot_id"])
            line = {
                "lot_id": s["lot_id"],
                "arrival_date": s["arrival_date"],
                "grade": s["grade"],
            }
            line.update(self._crop_part(
                sunvalley_id,
                lot.crop if lot else None, lot.crop_id if lot else None,
                lot.variety if lot else None, lot.variety_id if lot else None,
            ))
            line.update(self._weights(lot, line["crop_type"]))
            line.update({
                "trader_id": s["trader_id"],
                "trader_name": s["trader_name"],
                "quantity_sold": s["quantity_sold"],
                "sale_price_per_kg": s["price_per_kg"],
                "gross_amount": s["gross_amount"],
                "commission_percentage": s["commission_percentage"],
                "commission_amount": s["commission_amount"],
                "amount_payable": s["amount_payable"],
                "paid_amount": s["paid_amount"],
                "balance": s["balance"],
                "status": s["status"],
            })
            lines.append(line)
        return lines

    # ---- 2. payments received -----------------------------------------------------

    def received_payments(self, fs):
        payable = _q(fs.amount_payable)
        commission = _q(fs.commission_amount)
        gross = _q(fs.gross_amount) or payable + commission
        bank = None
        payments = []
        for chunk in _payment_chunks(fs):
            method = chunk["payment_method"]
            if method == "bank" and bank is None:
                bank = self._bank(fs.farmer)
            payments.append({
                "payment_id": chunk["payment_id"],  # null: paid amount recorded without a payment row (old data)
                "paid_date": chunk["paid_date"],
                "amount": chunk["payment_total"],
                "credited_to": method,  # cash / upi / bank
                "payment_reference": chunk["payment_reference"],
                "bank_transaction_id": chunk["bank_transaction_id"],
                "bank_details": bank if method == "bank" else None,
            })
        return {
            "gross_amount": gross,
            "commission_percentage": fs.settlement.commission_percentage,
            "commission_retained": commission,
            "net_payable": payable,
            "total_received": _q(fs.paid_amount),
            "payments": payments,
        }

    # ---- 3. pending -----------------------------------------------------------------

    def pending_details(self, fs, sales=None):
        sales = sales if sales is not None else self.sales_details(fs)
        balance = _q(fs.amount_payable) - _q(fs.paid_amount)
        return {
            "pending_amount": balance if balance > 0 else ZERO,
            "status": fs.status,
            "lots": [
                {
                    "lot_id": l["lot_id"],
                    "crop_name": l["crop_name"],
                    "local_name": l["local_name"],
                    "grade": l["grade"],
                    "quantity_sold": l["quantity_sold"],
                    "amount_payable": l["amount_payable"],
                    "paid_amount": l["paid_amount"],
                    "balance": l["balance"],
                }
                for l in sales
                if l["balance"] and l["balance"] > 0
            ],
        }

    def for_settlement(self, fs):
        """The three new blocks for one farmer settlement."""
        sales = self.sales_details(fs)
        return {
            "sales_details": sales,
            "received_payments": self.received_payments(fs),
            "pending_details": self.pending_details(fs, sales),
        }


# ---- farmer statement: three sections for one farmer ------------------------------

def farmer_statement(farmer, settlements, sunvalley=None, date_from=None, date_to=None):
    """
    One farmer, three sections:
      lots              - every lot sale line (oldest sale first)
      received_payments - every payment, newest first, with the sale and lots it paid
      pending           - money still to be paid (per lot) + stock not sold yet
    settlements: FarmerSettlement queryset already limited to this farmer (and SunValley).
    """
    details = FarmerSaleDetails()
    if date_from:
        settlements = settlements.filter(settlement__settlement_date__gte=date_from)
    if date_to:
        settlements = settlements.filter(settlement__settlement_date__lte=date_to)
    settlements = list(
        settlements.select_related("settlement", "farmer", "crop__master_crop")
        .prefetch_related("payments")
        .order_by("settlement__settlement_date", "id")
    )

    lots, payments, pending_lots = [], [], []
    sold_kg = gross = commission = payable = received = ZERO
    by_method = {"cash": ZERO, "upi": ZERO, "bank": ZERO, "other": ZERO}

    for fs in settlements:
        sale_date = fs.settlement.settlement_date
        sales = details.sales_details(fs)
        for line in sales:
            row = {"sale_date": sale_date, "settlement_id": fs.settlement_id, "farmer_settlement_id": fs.id}
            row.update(line)
            lots.append(row)
            sold_kg += line["quantity_sold"] or ZERO
            if line["balance"] and line["balance"] > 0:
                pending_lots.append({
                    "sale_date": sale_date,
                    "settlement_id": fs.settlement_id,
                    "farmer_settlement_id": fs.id,
                    "lot_id": line["lot_id"],
                    "crop_name": line["crop_name"],
                    "local_name": line["local_name"],
                    "grade": line["grade"],
                    "quantity_sold": line["quantity_sold"],
                    "amount_payable": line["amount_payable"],
                    "paid_amount": line["paid_amount"],
                    "balance": line["balance"],
                    "status": line["status"],
                })

        rp = details.received_payments(fs)
        gross += rp["gross_amount"]
        commission += rp["commission_retained"]
        payable += rp["net_payable"]
        received += rp["total_received"]

        # which lots each payment paid (from the per-lot split)
        split = split_farmer_settlement(fs, details.cache)
        crop_names = sorted({l["local_name"] or l["crop_name"] for l in sales if (l["local_name"] or l["crop_name"])})
        for p in rp["payments"]:
            paid_lots = []
            for s in split.values():
                for sp in s["payments"]:
                    if sp["payment_id"] == p["payment_id"]:
                        paid_lots.append({"lot_id": s["lot_id"], "amount": sp["applied_amount"]})
            method = p["credited_to"] if p["credited_to"] in by_method else "other"
            by_method[method] += p["amount"]
            row = dict(p)
            row.update({
                "sale_date": sale_date,
                "settlement_id": fs.settlement_id,
                "farmer_settlement_id": fs.id,
                "crops": ", ".join(crop_names),
                "sale_gross_amount": rp["gross_amount"],
                "commission_percentage": rp["commission_percentage"],
                "commission_retained": rp["commission_retained"],
                "sale_net_payable": rp["net_payable"],
                "lots": paid_lots,
            })
            payments.append(row)

    payments.sort(key=lambda p: (p["paid_date"] is not None, p["paid_date"], p["payment_id"] or 0), reverse=True)

    # stock brought in but not sold yet (not money, shown so the farmer sees everything pending)
    unsold_qs = Lot.objects.filter(farmer=farmer, is_trashed=False, remaining_quantity__gt=0).select_related("crop", "variety")
    if sunvalley is not None:
        unsold_qs = unsold_qs.filter(sunvalley=sunvalley)
    if date_from:
        unsold_qs = unsold_qs.filter(arrival_date__gte=date_from)
    if date_to:
        unsold_qs = unsold_qs.filter(arrival_date__lte=date_to)
    unsold = []
    for lot in unsold_qs.order_by("arrival_date", "id"):
        crop = details._crop_part(lot.sunvalley_id, lot.crop, lot.crop_id, lot.variety, lot.variety_id)
        unsold.append({
            "lot_id": lot.id,
            "arrival_date": lot.arrival_date,
            "crop_name": crop["crop_name"],
            "variety": crop["variety"],
            "local_name": crop["local_name"],
            "sunvalley_crop": crop["sunvalley_crop"],
            "grade": lot.grade,
            "total_kg": lot.total_quantity,
            "unsold_kg": lot.remaining_quantity,
        })

    pending_amount = payable - received
    return {
        "farmer_id": farmer.id,
        "farmer_name": getattr(farmer, "name", None),
        "filters": {"date_from": date_from, "date_to": date_to},
        "summary": {
            "total_sold_kg": sold_kg,
            "total_gross": gross,
            "total_commission_retained": commission,
            "total_net_payable": payable,
            "total_received": received,
            "received_by": by_method,
            "total_pending": pending_amount if pending_amount > 0 else ZERO,
            "unsold_kg": sum((u["unsold_kg"] for u in unsold), ZERO),
        },
        "lots": lots,
        "received_payments": payments,
        "pending": {
            "pending_amount": pending_amount if pending_amount > 0 else ZERO,
            "lots": pending_lots,
            "unsold_lots": unsold,
        },
        "bank_details": bank_details(farmer),
    }
