"""
What the farmer sees about sales and money (Phase 2, read only).

Nothing new is stored. Everything is read from the records the secretary already creates:

    HarvestCrop -(verify)-> Lot -(sale)-> LotAllocation -> Settlement
        -> FarmerSettlement (farmer's share, commission) -> FarmerPayment (cash / UPI / bank)

Sale lines are split per lot with harvest/payments.split_farmer_settlement, the same FIFO split
the harvest screens already use, so the numbers match the secretary's ledger.
Crop names come from the Lot (crop master + variety + grade), never from
FarmerSettlement.crop, which can point at another farmer's crop row.
"""
from collections import OrderedDict
from decimal import Decimal

from crops.services.local_names import LocalNames
from harvest.services.payments import ZERO, _payment_chunks, _q, _status, split_farmer_settlement
from inventory.models import Lot, LotAllocation
from Traders.models import FarmerSettlement

PAYMENT_METHODS = ("upi", "cash", "bank")
HUNDRED = Decimal("100")


def _image_url(request, image):
    if not image:
        return None
    try:
        url = image.url
    except ValueError:
        return None
    return request.build_absolute_uri(url) if request is not None else url


def _crop_block(lot, names, request):
    master = lot.crop
    variety = lot.variety
    return {
        "crop_id": lot.crop_id,
        "crop_name": master.translated_name if master else None,
        "variety_id": lot.variety_id,
        "crop_variety": variety.translated_name if variety else None,
        "local_name": names.get(lot.sunvalley_id, lot.crop_id, lot.variety_id),
        "crop_image": _image_url(request, getattr(variety, "image", None) or getattr(master, "image", None)),
        "type": "banana" if master and (master.name or "").strip().lower() == "banana" else "normal",
    }


def _harvest_block(lot):
    hc = lot.harvest_crop
    return {
        "harvest_id": hc.harvest_id if hc else None,
        "harvest_crop_id": hc.id if hc else None,
        "booked_grade": hc.grade if hc else None,
        "booked_quantity": hc.expected_quantity if hc else None,
        "bunch_count": hc.bunch_count if hc else None,
        "gross_weight": hc.actual_quantity if hc else None,  # banana: weight before cut loss
        "cut_type": hc.cut_type if hc else None,
    }


def _lot_block(lot):
    return {
        "lot_id": lot.id,
        "arrival_date": lot.arrival_date,
        "grade": lot.grade,  # actual grade given by the secretary
        "sunvalley_weight": lot.total_quantity,  # kg weighed at the SunValley (after banana cut loss)
        "remaining_quantity": lot.remaining_quantity,
    }


def _methods(payments):
    seen = []
    for p in payments:
        m = p.get("payment_method")
        if m and m not in seen:
            seen.append(m)
    return seen


def _strip_payment(p):
    return {
        "payment_id": p["payment_id"],
        "payment_method": p["payment_method"],
        "paid_date": p["paid_date"],
        "payment_reference": p["payment_reference"],
        "bank_transaction_id": p["bank_transaction_id"],
        "amount": p["applied_amount"],
    }


class FarmerLedger:
    """All of one farmer's sales lines and payments, built once per request."""

    def __init__(self, farmer, request=None):
        self.farmer = farmer
        self.request = request
        self.names = LocalNames()
        self.cache = {}
        self._settlements = None

    # ---- data ------------------------------------------------------------------

    def settlements(self):
        if self._settlements is None:
            self._settlements = list(
                FarmerSettlement.objects.filter(farmer=self.farmer)
                .select_related("settlement", "crop__master_crop", "crop__variety")
                .prefetch_related("payments")
                .order_by("settlement__settlement_date", "id")
            )
        return self._settlements

    def _lots(self):
        return {
            lot.id: lot
            for lot in Lot.objects.filter(farmer=self.farmer).select_related(
                "crop", "variety", "harvest_crop", "sunvalley"
            )
        }

    # ---- sales lines -----------------------------------------------------------

    def sales_lines(self):
        """
        One line per lot sale (line_type "sale"), plus:
          "settlement" - a farmer settlement with no lot allocations (manual settlements)
          "unsold"     - kg of a lot not sold yet
        """
        lots = self._lots()
        lines = []
        covered_allocations = set()

        for fs in self.settlements():
            split = split_farmer_settlement(fs, self.cache)
            if not split:
                lines.append(self._settlement_line(fs))
                continue
            for alloc_id, s in split.items():
                covered_allocations.add(alloc_id)
                lot = lots.get(s["lot_id"])
                if lot is None:
                    continue
                lines.append(self._sale_line(lot, s))

        # sold to a trader but no farmer settlement row yet
        pending = (
            LotAllocation.objects.filter(lot__farmer=self.farmer)
            .exclude(id__in=covered_allocations)
            .select_related("settlement")
        )
        for a in pending:
            lot = lots.get(a.lot_id)
            if lot is not None:
                lines.append(self._pending_line(lot, a))

        for lot in lots.values():
            if lot.remaining_quantity and lot.remaining_quantity > 0 and not lot.is_trashed:
                lines.append(self._unsold_line(lot))

        lines.sort(key=lambda l: (l["date"] or l["arrival_date"], l["lot_id"] or 0), reverse=True)
        return lines

    def _base(self, lot):
        line = {}
        line.update(_lot_block(lot))
        line.update(_crop_block(lot, self.names, self.request))
        line.update(_harvest_block(lot))
        return line

    def _sale_line(self, lot, s):
        line = self._base(lot)
        payments = [_strip_payment(p) for p in s["payments"]]
        line.update({
            "line_type": "sale",
            "allocation_id": s["allocation_id"],
            "farmer_settlement_id": s["farmer_settlement_id"],
            "settlement_id": s["settlement_id"],
            "date": s["settlement_date"],
            "quantity_sold": s["quantity_sold"],
            "price_per_kg": s["price_per_kg"],
            "gross_amount": s["gross_amount"],
            "commission_percentage": s["commission_percentage"],
            "commission_amount": s["commission_amount"],
            "amount_payable": s["amount_payable"],
            "paid_amount": s["paid_amount"],
            "balance": s["balance"],
            "status": s["status"],  # incomplete / partial / paid
            "payment_methods": _methods(payments),
            "payments": payments,
        })
        return line

    def _pending_line(self, lot, a):
        gross = _q(a.quantity * a.price_per_kg)
        pct = Decimal(str(a.settlement.commission_percentage or 0))
        commission = _q(gross * pct / HUNDRED)
        line = self._base(lot)
        line.update({
            "line_type": "sale",
            "allocation_id": a.id,
            "farmer_settlement_id": None,
            "settlement_id": a.settlement_id,
            "date": a.settlement.settlement_date,
            "quantity_sold": a.quantity,
            "price_per_kg": a.price_per_kg,
            "gross_amount": gross,
            "commission_percentage": pct,
            "commission_amount": commission,
            "amount_payable": gross - commission,
            "paid_amount": ZERO,
            "balance": gross - commission,
            "status": "incomplete",
            "payment_methods": [],
            "payments": [],
        })
        return line

    def _settlement_line(self, fs):
        master = fs.crop.master_crop if fs.crop_id else None
        qty = fs.quantity_contributed or ZERO
        payable = _q(fs.amount_payable)
        paid = _q(fs.paid_amount)
        gross = _q(fs.gross_amount) or payable
        commission = _q(fs.commission_amount)
        pct = Decimal(str(fs.settlement.commission_percentage or 0))
        payments = []
        for chunk in _payment_chunks(fs):
            payments.append({
                "payment_id": chunk["payment_id"],
                "payment_method": chunk["payment_method"],
                "paid_date": chunk["paid_date"],
                "payment_reference": chunk["payment_reference"],
                "bank_transaction_id": chunk["bank_transaction_id"],
                "amount": chunk["payment_total"],
            })
        sunvalley_id = fs.settlement.sunvalley_id
        return {
            "line_type": "settlement",
            "lot_id": None,
            "arrival_date": None,
            "grade": None,
            "sunvalley_weight": None,
            "remaining_quantity": None,
            "crop_id": master.id if master else None,
            "crop_name": master.translated_name if master else None,
            "variety_id": None,
            "crop_variety": None,
            "local_name": self.names.get(sunvalley_id, master.id if master else None, None),
            "crop_image": _image_url(self.request, getattr(master, "image", None)),
            "type": "banana" if master and (master.name or "").strip().lower() == "banana" else "normal",
            "harvest_id": None,
            "harvest_crop_id": None,
            "booked_grade": None,
            "booked_quantity": None,
            "bunch_count": None,
            "gross_weight": None,
            "cut_type": None,
            "allocation_id": None,
            "farmer_settlement_id": fs.id,
            "settlement_id": fs.settlement_id,
            "date": fs.settlement.settlement_date,
            "quantity_sold": qty,
            "price_per_kg": _q(gross / qty) if qty else None,
            "gross_amount": gross,
            "commission_percentage": pct,
            "commission_amount": commission,
            "amount_payable": payable,
            "paid_amount": paid,
            "balance": payable - paid,
            "status": _status(payable, paid),
            "payment_methods": _methods(payments),
            "payments": payments,
        }

    def _unsold_line(self, lot):
        line = self._base(lot)
        line.update({
            "line_type": "unsold",
            "allocation_id": None,
            "farmer_settlement_id": None,
            "settlement_id": None,
            "date": None,
            "quantity_sold": ZERO,
            "price_per_kg": None,
            "gross_amount": ZERO,
            "commission_percentage": None,
            "commission_amount": ZERO,
            "amount_payable": ZERO,
            "paid_amount": ZERO,
            "balance": ZERO,
            "status": "not_sold",
            "payment_methods": [],
            "payments": [],
        })
        return line

    # ---- payments --------------------------------------------------------------

    def payment_history(self):
        """Every payment to the farmer, newest first, with the lots each one paid."""
        history = []
        for fs in self.settlements():
            split = split_farmer_settlement(fs, self.cache)
            for chunk in _payment_chunks(fs):
                lots = []
                for s in split.values():
                    for p in s["payments"]:
                        same = (
                            p["payment_id"] == chunk["payment_id"]
                            if chunk["payment_id"] is not None
                            else p["payment_id"] is None
                        )
                        if same:
                            lots.append({"lot_id": s["lot_id"], "allocation_id": s["allocation_id"], "amount": p["applied_amount"]})
                master = fs.crop.master_crop if fs.crop_id else None
                history.append({
                    "payment_id": chunk["payment_id"],  # null: amount recorded on the settlement without a payment row
                    "farmer_settlement_id": fs.id,
                    "settlement_id": fs.settlement_id,
                    "settlement_date": fs.settlement.settlement_date,
                    "crop_name": master.translated_name if master else None,
                    "paid_date": chunk["paid_date"],
                    "amount": chunk["payment_total"],
                    "payment_method": chunk["payment_method"],
                    "payment_reference": chunk["payment_reference"],
                    "bank_transaction_id": chunk["bank_transaction_id"],
                    "lots": lots,
                })
        history.sort(key=lambda h: (h["paid_date"] is not None, h["paid_date"], h["payment_id"] or 0), reverse=True)
        return history

    def summary(self):
        total_payable = ZERO
        total_received = ZERO
        by_method = OrderedDict((m, ZERO) for m in PAYMENT_METHODS)
        by_method["other"] = ZERO
        gross = ZERO
        commission = ZERO

        for fs in self.settlements():
            total_payable += _q(fs.amount_payable)
            total_received += _q(fs.paid_amount)
            for chunk in _payment_chunks(fs):
                method = chunk["payment_method"] if chunk["payment_method"] in PAYMENT_METHODS else "other"
                by_method[method] += chunk["payment_total"]

        for line in self.sales_lines():
            if line["line_type"] in ("sale", "settlement") and line["farmer_settlement_id"]:
                gross += line["gross_amount"] or ZERO
                commission += line["commission_amount"] or ZERO

        unsold = sum(
            (lot.remaining_quantity for lot in Lot.objects.filter(farmer=self.farmer, is_trashed=False) if lot.remaining_quantity > 0),
            ZERO,
        )
        pending = total_payable - total_received
        return {
            "total_sales_amount": gross,
            "total_commission": commission,
            "total_payable": total_payable,
            "total_received": total_received,
            "total_pending": pending if pending > 0 else ZERO,
            "received_by_method": by_method,
            "unsold_quantity": unsold,
            "settlement_count": len(self.settlements()),
        }
