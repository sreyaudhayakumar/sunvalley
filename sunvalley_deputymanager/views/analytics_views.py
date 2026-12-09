"""
(moved from sunvalley_deputymanager/views_analytics.py)

    GET /deputy-manager/deputy/analytics/  -> DeputyBusinessAnalyticsAPIView

Farmer, crop, trader, sales, commission and payment analytics across the
deputy manager's SunValleys. Read-only.

Every number comes from the same source, with the same filters, as the
endpoint that already reports it, so the screens agree:

  stock received / sold / remaining   -> get_stock_summary   (dashboard today_summary)
  sales, commission                   -> commission engine   (dashboard commission_summary,
                                                              deputy/commission/)
  farmer dues                         -> FarmerSettlement    (dashboard amount_paid_to_farmers /
                                                              pending_amount, deputy/farmer-payments/)
  trader dues                         -> TraderSettlement    (traders/payments/)
  lot remaining / available / trashed -> Lot                 (deputy/stock/)

Range:   date | month=YYYY-MM | year=YYYY | period | start_date / end_date
         (sales, commission and dues use the SALE date; lots and stock IN
         use the ARRIVAL date — same as the dashboard)
Filters: sunvalley_ids (or sunvalley_id), crop_id, farmer_id, trader_id
Output:  top=N (1-100, default 10)
"""

from django.db.models import Exists, OuterRef, Q, Sum

from rest_framework.response import Response

from accounts.models import CustomUser
from inventory.models import Lot, LotAllocation, StockEntry
from Traders.models import FarmerSettlement, TraderSettlement

from sunvalley_deputymanager.services.commission import CommissionBucket, iter_commission_rows
from sunvalley_deputymanager.services.deputy_common import ZERO, DeputyReportAPIView, int_param, pct, q
from sunvalley_deputymanager.services.stock_summary import get_stock_summary


SALES_FIELDS = ("quantity", "sales_value", "commission_earned")

# billed vs allocated differences below this (in rupees) are rounding
RECONCILE_TOLERANCE = 1


# =====================================================================
# Helpers
# =====================================================================

def _add_sale(store, key, label, row):
    """Accumulate one commission-engine row into store[key]."""
    entry = store.get(key)
    if entry is None:
        entry = store[key] = {
            **label,
            "quantity": ZERO,
            "sales_value": ZERO,
            "commission_earned": ZERO,
            "allocation_count": 0,
        }
    entry["quantity"] += row["quantity"]
    entry["sales_value"] += row["gross"]
    entry["commission_earned"] += row["commission"]
    entry["allocation_count"] += 1


def _rounded(rows, fields=SALES_FIELDS):
    """Round the money/quantity fields once, after summing."""
    for row in rows:
        for field in fields:
            row[field] = q(row[field])
    return rows


def _top(rows, key, top, reverse=True):
    return sorted(rows, key=lambda r: r[key], reverse=reverse)[:top]


def _trader_status(billed, paid):
    # same rule as DeputyTraderPaymentSummaryAPIView
    if billed - paid <= 0:
        return "paid"
    if paid <= 0:
        return "not_paid"
    return "partial"


# =====================================================================
# View
# =====================================================================

class DeputyBusinessAnalyticsAPIView(DeputyReportAPIView):
    """Business analytics for a deputy manager (see module docstring)."""

    def parse_params(self, qp, sunvalleys, start, end, today):
        top = int_param(qp, "top") or 10
        if not 1 <= top <= 100:
            raise ValueError("top must be between 1 and 100")

        return {
            "crop_id": int_param(qp, "crop_id"),
            "farmer_id": int_param(qp, "farmer_id"),
            "trader_id": int_param(qp, "trader_id"),
            "top": top,
        }

    # -- querysets (mirror Deputy_ManagerDashboardSummaryAPIView._apply_filters)

    def _querysets(self, sunvalleys, start, end, p):
        crop_id, farmer_id, trader_id = p["crop_id"], p["farmer_id"], p["trader_id"]

        allocation = LotAllocation.objects.filter(settlement__sunvalley__in=sunvalleys)
        payment = FarmerSettlement.objects.filter(settlement__sunvalley__in=sunvalleys)
        trader_bill = TraderSettlement.objects.filter(settlement__sunvalley__in=sunvalleys)
        lot = Lot.objects.filter(sunvalley__in=sunvalleys)
        stock = StockEntry.objects.filter(sunvalley__in=sunvalleys)

        # sales side by sale date
        sale_range = Q()
        if start:
            sale_range &= Q(settlement__settlement_date__gte=start)
        if end:
            sale_range &= Q(settlement__settlement_date__lte=end)
        allocation = allocation.filter(sale_range)
        payment = payment.filter(sale_range)
        trader_bill = trader_bill.filter(sale_range)

        # inventory side by arrival / entry date
        if start:
            lot = lot.filter(arrival_date__gte=start)
            stock = stock.filter(date__gte=start)
        if end:
            lot = lot.filter(arrival_date__lte=end)
            stock = stock.filter(date__lte=end)

        if crop_id:
            # same crop paths as the dashboard
            allocation = allocation.filter(settlement__crop_id=crop_id)
            payment = payment.filter(settlement__crop_id=crop_id)
            trader_bill = trader_bill.filter(settlement__crop_id=crop_id)
            lot = lot.filter(crop_id=crop_id)
            stock = stock.filter(crop_id=crop_id)

        if farmer_id:
            allocation = allocation.filter(lot__farmer_id=farmer_id)
            payment = payment.filter(farmer_id=farmer_id)
            lot = lot.filter(farmer_id=farmer_id)
            stock = stock.filter(farmer_id=farmer_id)

        if trader_id:
            # traders only connect through LotAllocation
            allocation = allocation.filter(trader_id=trader_id)
            trader_bill = trader_bill.filter(trader_id=trader_id)
            trader_farmers = allocation.order_by().values("lot__farmer_id")
            lot = lot.filter(id__in=allocation.order_by().values("lot_id"))
            stock = stock.filter(farmer_id__in=trader_farmers)
            payment = payment.filter(farmer_id__in=trader_farmers)

        if farmer_id:
            # trader bills for the (settlement, trader) pairs that carried
            # this farmer's produce (the bill is the whole bill, not a share)
            trader_bill = trader_bill.filter(Exists(
                allocation.filter(
                    settlement_id=OuterRef("settlement_id"),
                    trader_id=OuterRef("trader_id"),
                )
            ))

        return {
            "allocation": allocation,
            "payment": payment,
            "trader_bill": trader_bill,
            "lot": lot.select_related("farmer", "crop"),
            "stock": stock,
        }

    # -- response ----------------------------------------------------------

    def build_response(self, request, sunvalleys, start, end, today, p):
        qp = request.query_params
        top = p["top"]
        qs = self._querysets(sunvalleys, start, end, p)

        sales, crop_sales, trader_sales, farmer_sales = self._sales(qs["allocation"])
        farmer_rows, crop_rows, zero_qty_lots = self._deliveries(qs["lot"])
        stock = get_stock_summary(stock_qs=qs["stock"], allocation_qs=qs["allocation"])

        # farmer dues: same source as dashboard / farmer-payments report
        dues = qs["payment"].aggregate(
            payable=Sum("amount_payable"), paid=Sum("paid_amount")
        )
        farmer_payable = q(dues["payable"])
        farmer_paid = q(dues["paid"])

        allocated_by_trader = {r["trader_id"]: r["purchase_value"] for r in trader_sales}
        payment_rows = self._trader_payments(qs["trader_bill"], allocated_by_trader)
        trader_billed = sum((r["billed"] for r in payment_rows), ZERO)
        trader_paid = sum((r["paid"] for r in payment_rows), ZERO)

        no_delivery = self._no_delivery(sunvalleys, p, qs["allocation"], farmer_rows)

        mismatched = [
            r for r in payment_rows
            if abs(r["difference"]) >= RECONCILE_TOLERANCE
        ]

        return Response({
            "filters": {
                "date": qp.get("date"),
                "month": qp.get("month"),
                "year": qp.get("year"),
                "period": qp.get("period"),
                "start_date": start,
                "end_date": end,
                "sunvalley_ids": list(sunvalleys.values_list("id", flat=True)),
                "crop_id": p["crop_id"],
                "farmer_id": p["farmer_id"],
                "trader_id": p["trader_id"],
                "top": top,
            },

            "summary": {
                "farmers_delivered": len(farmer_rows),
                "total_lots_received": sum(r["lot_count"] for r in farmer_rows),
                "crops_received": (
                    qs["stock"].filter(entry_type="IN").values("crop_id").distinct().count()
                ),

                # == dashboard today_summary
                "total_stock_received": q(stock["total_stock_received"]),
                "total_quantity_sold": q(stock["total_stock_sold"]),
                "remaining_stock": q(stock["remaining_stock"]),

                # == dashboard commission_summary / commission report
                "total_sales_value": sales["gross_sales"],
                "commission_earned": sales["commission_earned"],
                "net_to_farmers": sales["net_to_farmers"],
                "commission_realised": sales["commission_realised"],
                "commission_pending": sales["commission_pending"],
                "effective_commission_rate": sales["effective_rate"],

                # == dashboard amount_paid_to_farmers / pending_amount
                "farmer_amount_payable": farmer_payable,
                "amount_paid_to_farmers": farmer_paid,
                "pending_to_farmers": farmer_payable - farmer_paid,

                # == traders/payments/
                "trader_billed": trader_billed,
                "trader_paid": trader_paid,
                "trader_pending": trader_billed - trader_paid,

                "traders_purchased_from": len(trader_sales),
                "farmers_with_no_delivery": len(no_delivery),
            },

            "farmers": {
                "top_by_quantity": _top(farmer_rows, "quantity", top),
                "lowest_by_quantity": _top(farmer_rows, "quantity", top, reverse=False),
                "top_by_sales_value": _top(farmer_sales, "sales_value", top),
                "no_delivery": no_delivery[:top],
            },

            "crops": {
                "most_received": _top(crop_rows, "quantity", top),
                "least_received": _top(crop_rows, "quantity", top, reverse=False),
                "most_sold": _top(crop_sales, "quantity", top),
                "least_sold": _top(crop_sales, "quantity", top, reverse=False),
                "top_sales_value": _top(crop_sales, "sales_value", top),
                "top_commission": _top(crop_sales, "commission_earned", top),
                "stock_remaining": _top(crop_rows, "available_quantity", len(crop_rows)),
            },

            "traders": {
                "top_by_quantity": _top(trader_sales, "quantity", top),
                "lowest_by_quantity": _top(trader_sales, "quantity", top, reverse=False),
                "top_by_purchase_value": _top(trader_sales, "purchase_value", top),
                "payment_status": _top(payment_rows, "pending", top),
            },

            # things that make two screens disagree; should all be 0
            "data_checks": {
                "lots_with_zero_quantity": zero_qty_lots,
                "traders_billed_vs_sold_mismatch": len(mismatched),
                "billed_minus_sold_total": trader_billed - sales["gross_sales"],
                "mismatched_traders": [
                    {
                        "trader_id": r["trader_id"],
                        "trader_name": r["trader_name"],
                        "billed": r["billed"],
                        "allocated_value": r["allocated_value"],
                        "difference": r["difference"],
                    }
                    for r in sorted(mismatched, key=lambda r: abs(r["difference"]), reverse=True)
                ],
            },
        })

    # -- sales & commission: one pass over the commission engine rows -------

    def _sales(self, allocation_qs):
        total = CommissionBucket()
        crops, traders, farmers = {}, {}, {}

        for row in iter_commission_rows(allocation_qs):
            total.add(row)
            _add_sale(crops, row["crop_id"], {
                "crop_id": row["crop_id"],
                "crop_name": row["crop_name"] or "Unknown",
            }, row)
            _add_sale(traders, row["trader_id"], {
                "trader_id": row["trader_id"],
                "trader_name": row["trader_name"] or "Unknown",
            }, row)
            _add_sale(farmers, row["farmer_id"], {
                "farmer_id": row["farmer_id"],
                "farmer_name": row["farmer_name"] or "Unknown",
            }, row)

        trader_rows = _rounded(list(traders.values()))
        for r in trader_rows:
            r["purchase_value"] = r.pop("sales_value")

        return (
            total.as_dict(),
            _rounded(list(crops.values())),
            trader_rows,
            _rounded(list(farmers.values())),
        )

    # -- deliveries (lots) ---------------------------------------------------

    def _deliveries(self, lot_qs):
        farmers, crops = {}, {}
        zero_qty_lots = 0

        for lot in lot_qs:
            qty = q(lot.total_quantity)
            remaining = q(lot.remaining_quantity)
            trashed = remaining if lot.is_trashed else ZERO
            if qty <= 0:
                zero_qty_lots += 1

            crop_name = lot.crop.name if lot.crop else "Unknown"

            farmer = farmers.setdefault(lot.farmer_id, {
                "farmer_id": lot.farmer_id,
                "farmer_name": lot.farmer.name if lot.farmer else "Unknown",
                "quantity": ZERO,
                "lot_count": 0,
                "crops": {},
            })
            farmer["quantity"] += qty
            farmer["lot_count"] += 1

            farmer_crop = farmer["crops"].setdefault(lot.crop_id, {
                "crop_id": lot.crop_id,
                "crop_name": crop_name,
                "quantity": ZERO,
                "lot_count": 0,
            })
            farmer_crop["quantity"] += qty
            farmer_crop["lot_count"] += 1

            crop = crops.setdefault(lot.crop_id, {
                "crop_id": lot.crop_id,
                "crop_name": crop_name,
                "quantity": ZERO,
                "lot_count": 0,
                "remaining_quantity": ZERO,
                "available_quantity": ZERO,
                "trashed_quantity": ZERO,
                "sold_quantity": ZERO,
            })
            crop["quantity"] += qty
            crop["lot_count"] += 1
            crop["remaining_quantity"] += remaining
            crop["available_quantity"] += remaining - trashed
            crop["trashed_quantity"] += trashed
            crop["sold_quantity"] += max(qty - remaining, ZERO)

        farmer_rows = []
        for f in farmers.values():
            crop_list = sorted(f.pop("crops").values(), key=lambda c: c["crop_name"].lower())
            f["crop_count"] = len(crop_list)
            f["crops"] = crop_list
            farmer_rows.append(f)

        crop_rows = list(crops.values())
        for c in crop_rows:
            c["sold_pct"] = pct(c["sold_quantity"], c["quantity"])

        return farmer_rows, crop_rows, zero_qty_lots

    # -- trader dues -----------------------------------------------------------

    def _trader_payments(self, trader_bill_qs, allocated_by_trader):
        rows = (
            trader_bill_qs.order_by()
            .values("trader_id", "trader__name")
            .annotate(billed=Sum("total_amount"), paid=Sum("paid_amount"))
        )

        result = []
        for r in rows:
            billed = q(r["billed"])
            paid = q(r["paid"])
            allocated = q(allocated_by_trader.get(r["trader_id"]))
            result.append({
                "trader_id": r["trader_id"],
                "trader_name": r["trader__name"],
                "billed": billed,
                "paid": paid,
                "pending": billed - paid,
                "payment_completion_pct": pct(paid, billed),
                "status": _trader_status(billed, paid),
                # what the lot allocations say this trader bought
                "allocated_value": allocated,
                "difference": billed - allocated,
            })
        return result

    # -- farmers with no delivery ----------------------------------------------

    def _no_delivery(self, sunvalleys, p, allocation_qs, farmer_rows):
        farmers = CustomUser.objects.filter(
            user_type=CustomUser.FARMER,
            is_active=True,
            farmer_profile__sunvalley__in=sunvalleys,
        )
        if p["farmer_id"]:
            farmers = farmers.filter(id=p["farmer_id"])
        if p["trader_id"]:
            farmers = farmers.filter(
                id__in=allocation_qs.order_by().values("lot__farmer_id")
            )

        delivered = {r["farmer_id"] for r in farmer_rows}
        return [
            {"farmer_id": fid, "farmer_name": name}
            for fid, name in farmers.order_by("name").values_list("id", "name").distinct()
            if fid not in delivered
        ]
