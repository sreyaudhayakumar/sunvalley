"""
Recorded responses for the Traders endpoints (see common_testing/snapshot.py).

One flow, the way the secretary app uses it: traders -> settlement (sells stock from lots)
-> farmer settlement payments -> bank batch -> mark paid -> reports -> trader pays SunValley.
A failure means a response changed: fix the code, don't re-record, unless the change is wanted.
"""
import datetime
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import CustomUser, FarmerProfile
from common_testing.snapshot import SnapshotMixin
from crops.models import Crop, CropMaster
from inventory.models import Lot, StockEntry
from Traders.models import Trader
from sunvalley_secretary.models import SunValley, SunValleyAdmin

API = "/api/v1/traders/"
DAY = datetime.date(2026, 1, 15)


@patch("Traders.views.farmer_settlement_views.async_to_sync", return_value=lambda *a, **k: None)
@patch("Traders.views.farmer_settlement_views.get_channel_layer")
@patch("notifications.harvest_triggers.send_notification_push")
class TradersSnapshotTests(SnapshotMixin, TestCase):
    def setUp(self):
        self.client = APIClient(raise_request_exception=False)
        self.sunvalley = SunValley.objects.create(name="Snapshot SunValley")
        self.other_sunvalley = SunValley.objects.create(name="Other SunValley")
        self.admin = CustomUser.objects.create_user(
            phone_number="+919811000001", password="1111", name="Secretary",
            user_type=CustomUser.SUNVALLEY_ADMIN, is_verified=True,
        )
        SunValleyAdmin.objects.create(user=self.admin, sunvalley=self.sunvalley)
        self.farmer = CustomUser.objects.create_user(
            phone_number="+919811000002", password="2222", name="Farmer One",
            user_type=CustomUser.FARMER, is_verified=True,
        )
        FarmerProfile.objects.create(user=self.farmer, sunvalley=self.sunvalley)
        self.farmer2 = CustomUser.objects.create_user(
            phone_number="+919811000003", password="3333", name="Farmer Two",
            user_type=CustomUser.FARMER, is_verified=True,
        )
        FarmerProfile.objects.create(user=self.farmer2, sunvalley=self.sunvalley)

        self.master = CropMaster.objects.create(name="Banana")
        Crop.objects.create(master_crop=self.master, created_by=self.farmer, crop_name="Banana")
        self.trader = Trader.objects.create(name="Trader One", phone_number="9811000100", company_name="T1 Co")
        self.trader.sunvalleys.add(self.sunvalley)
        self.foreign_trader = Trader.objects.create(name="Elsewhere", phone_number="9811000101")
        self.foreign_trader.sunvalleys.add(self.other_sunvalley)

        # 60 kg from farmer one (arrived first), 40 kg from farmer two, grade A.
        for farmer, qty in ((self.farmer, "60"), (self.farmer2, "40")):
            Lot.objects.create(
                sunvalley=self.sunvalley, farmer=farmer, crop=self.master, grade="A",
                total_quantity=Decimal(qty), remaining_quantity=Decimal(qty), arrival_date=DAY,
            )
            StockEntry.objects.create(
                sunvalley=self.sunvalley, crop=self.master, grade="A", farmer=farmer,
                quantity=Decimal(qty), entry_type="IN", date=DAY,
            )

    def get(self, path, params=None):
        return self.client.get(API + path, params or {})

    def post(self, path, data=None):
        return self.client.post(API + path, data or {}, format="json")

    def create_settlement(self, quantity="80", price="50.00"):
        return self.post(
            "settlements/",
            {
                "crop": self.master.id,
                "settlement_date": str(DAY),
                "commission_percentage": "5.00",
                "traders": [
                    {"trader": self.trader.id, "price_per_kg": price, "grade": "A", "quantity_sold": quantity}
                ],
            },
        )

    # ------------------------------------------------------------------ access
    def test_access(self, *_):
        for name in ("traders", "settlements", "farmer-settlements"):
            self.assert_snapshot(f"unauthenticated_{name}", self.get(f"{name}/"))
        self.client.force_authenticate(self.farmer)
        self.assert_snapshot("farmer_traders", self.get("traders/"))
        self.assert_snapshot("farmer_settlements", self.get("settlements/"))
        self.assert_snapshot("farmer_mark_paid", self.get("bank-settlement/mark-paid/"))

    # ------------------------------------------------------------------ traders
    def test_traders(self, *_):
        self.client.force_authenticate(self.admin)
        self.assert_snapshot("traders_list", self.get("traders/"))
        self.assert_snapshot("traders_retrieve", self.get(f"traders/{self.trader.id}/"))
        self.assert_snapshot("traders_retrieve_other_sunvalley", self.get(f"traders/{self.foreign_trader.id}/"))
        self.assert_snapshot(
            "traders_create",
            self.post("traders/", {"name": "Trader Two", "phone_number": "9811000102", "company_name": "T2"}),
        )
        self.assert_snapshot("traders_create_duplicate_phone", self.post("traders/", {"name": "X", "phone_number": "9811000100"}))
        self.assert_snapshot("traders_create_missing", self.post("traders/", {}))
        self.assert_snapshot(
            "traders_update",
            self.client.patch(API + f"traders/{self.trader.id}/", {"address": "Market Road"}, format="json"),
        )
        self.assert_snapshot("traders_summary_empty", self.get("traders/summary/"))
        # traders are never deleted
        self.assertEqual(self.client.delete(API + f"traders/{self.trader.id}/").status_code, 405)
        self.assertTrue(Trader.objects.filter(id=self.trader.id).exists())
        # removed trader endpoints
        for path in ("traders/purchases/", "sales/"):
            self.assertEqual(self.get(path).status_code, 404, path)

    # ------------------------------------------------------------------ settlements
    def test_settlement_errors(self, *_):
        self.client.force_authenticate(self.admin)
        self.assert_snapshot("settlement_create_missing", self.post("settlements/", {}))
        self.assert_snapshot("settlement_create_insufficient", self.create_settlement(quantity="150"))
        self.assert_snapshot("settlement_crop_pending_empty", self.get("settlements/crop-pending/", {"date": str(DAY), "crop_id": self.master.id}))
        self.assert_snapshot("settlement_date_pending", self.get("settlements/date-pending/", {"date": str(DAY)}))
        self.assert_snapshot("settlement_list_empty", self.get("settlements/"))

    def test_full_flow(self, *_):
        self.client.force_authenticate(self.admin)
        self.assert_snapshot("settlement_crop_pending", self.get("settlements/crop-pending/", {"date": str(DAY), "crop_id": self.master.id}))
        created = self.create_settlement()
        self.assert_snapshot("settlement_create", created)
        settlement_id = created.json()["id"]
        farmer_rows = {row["farmer_name"]: row["id"] for row in created.json()["farmer_breakdown"]}
        fs1, fs2 = farmer_rows["Farmer One"], farmer_rows["Farmer Two"]

        self.assert_snapshot("settlement_list", self.get("settlements/"))
        self.assert_snapshot("settlement_list_by_date", self.get("settlements/", {"settlement_date": str(DAY)}))
        self.assert_snapshot("settlement_retrieve", self.get(f"settlements/{settlement_id}/"))
        self.assert_snapshot("settlement_crop_pending_after", self.get("settlements/crop-pending/", {"date": str(DAY), "crop_id": self.master.id}))
        self.assert_snapshot("settlement_date_pending_after", self.get("settlements/date-pending/", {"date": str(DAY)}))

        # farmer settlements
        self.assert_snapshot("fs_list", self.get("farmer-settlements/"))
        self.assert_snapshot("fs_retrieve", self.get(f"farmer-settlements/{fs1}/"))
        self.assert_snapshot("fs_summary", self.get("farmer-settlements/summary/"))
        self.assert_snapshot("fs_summary_by_settlement", self.get("farmer-settlements/summary/", {"settlement_id": settlement_id}))
        self.assert_snapshot("fs_farmer_report", self.get("farmer-settlements/farmer_report/", {"farmer_id": self.farmer.id}))
        self.assert_snapshot("fs_farmer_report_no_id", self.get("farmer-settlements/farmer_report/"))
        self.assert_snapshot("fs_history", self.get("farmer-settlements/history/", {"farmer_id": self.farmer.id}))
        self.assert_snapshot("fs_date_summary", self.get("farmer-settlements/date-summary/", {"farmer_id": self.farmer.id, "date": str(DAY)}))
        pay = {"paid_amount": "1000.00", "payment_method": "cash", "paid_date": str(DAY)}
        self.assert_snapshot("fs_pay_partial", self.post(f"farmer-settlements/{fs1}/pay/", pay))
        self.assert_snapshot("fs_pay_missing", self.post(f"farmer-settlements/{fs1}/pay/", {}))
        self.assert_snapshot("fs_pay_invalid_id", self.post("farmer-settlements/999999/pay/", pay))
        self.assert_snapshot("fs_pay_overpay", self.post(f"farmer-settlements/{fs1}/pay/", {**pay, "paid_amount": "99999.00"}))
        self.assert_snapshot("fs_after_pay", self.get(f"farmer-settlements/{fs1}/"))

        # bank settlement
        self.assert_snapshot("bank_pending_farmers", self.get("bank-settlement/pending-farmers/"))
        self.assert_snapshot("bank_mark_paid_get_missing", self.get("bank-settlement/mark-paid/"))
        self.assert_snapshot("bank_mark_paid_get", self.get("bank-settlement/mark-paid/", {"farmer_settlement_id": fs1}))
        self.assert_snapshot(
            "bank_mark_paid_post",
            self.post("bank-settlement/mark-paid/", {"farmer_settlement_id": fs1, "transaction_id": "TXN1", "amount": "500"}),
        )
        self.assert_snapshot("bank_mark_paid_post_invalid", self.post("bank-settlement/mark-paid/", {"farmer_settlement_id": 999999}))
        batch = self.post("bank-settlement/create_batch/", {"mode": "selected", "farmer_settlement_ids": [fs2]})
        self.assert_snapshot("bank_create_batch", batch)
        self.assert_snapshot("bank_create_batch_none_left", self.post("bank-settlement/create_batch/", {"mode": "selected", "farmer_settlement_ids": [fs2]}))
        self.assert_snapshot("bank_batches", self.get("bank-settlement/batches/"))
        batch_id = (batch.json() or {}).get("batch_id") if batch.status_code < 300 else None
        if batch_id:
            self.assert_snapshot("bank_batch_details", self.get(f"bank-settlement/{batch_id}/batch-details/"))
        self.assert_snapshot("bank_upload_sheet_no_file", self.post("bank-settlement/upload-sheet/"))
        self.assert_snapshot("bank_upload_excel_no_file", self.post("bank-settlement/upload-bank-excel/"))
        self.assert_snapshot("fs_settle_date_missing", self.post("farmer-settlements/settle-date/"))
        self.assert_snapshot(
            "fs_settle_date",
            self.post("farmer-settlements/settle-date/", {"farmer_id": self.farmer.id, "date": str(DAY), "payment_method": "cash"}),
        )
        self.assert_snapshot("ledger_farmer", self.get("ledger/farmer/", {"farmer_id": self.farmer.id}))
        self.assert_snapshot("ledger_farmer_missing", self.get("ledger/farmer/"))

        # trader side
        tid = self.trader.id
        self.assert_snapshot("trader_details", self.get(f"traders/{tid}/details/"))
        self.assert_snapshot("trader_summary", self.get("traders/summary/"))
        self.assert_snapshot("trader_details_range", self.get(f"traders/{tid}/details/", {"date_from": str(DAY), "date_to": str(DAY)}))
        self.assert_snapshot("trader_details_other_sunvalley", self.get(f"traders/{self.foreign_trader.id}/details/"))

        # trader -> SunValley payments (the sale is 80 kg x 50 = 4000)
        self.assert_snapshot("trader_pay_missing", self.post(f"traders/{tid}/pay/"))
        self.assert_snapshot("trader_pay_negative", self.post(f"traders/{tid}/pay/", {"amount": "-5"}))
        self.assert_snapshot("trader_pay_unknown_settlement", self.post(f"traders/{tid}/pay/", {"amount": "10", "settlement_id": 999999}))
        self.assert_snapshot(
            "trader_pay_partial",
            self.post(f"traders/{tid}/pay/", {"amount": "1500.00", "payment_method": "cash", "paid_date": str(DAY)}),
        )
        self.assert_snapshot("trader_summary_partial", self.get("traders/summary/", {"status": "partial"}))
        self.assert_snapshot(
            "trader_pay_rest",
            self.post(
                f"traders/{tid}/pay/",
                {"amount": "2500.00", "payment_method": "upi", "paid_date": str(DAY), "settlement_id": settlement_id},
            ),
        )
        self.assert_snapshot("trader_pay_other_sunvalley", self.post(f"traders/{self.foreign_trader.id}/pay/", {"amount": "1"}))
        self.assert_snapshot("trader_payment_history", self.get(f"traders/{tid}/payment-history/"))
        self.assert_snapshot("trader_payment_history_upi", self.get(f"traders/{tid}/payment-history/", {"payment_method": "upi"}))
        self.assert_snapshot("trader_details_after_pay", self.get(f"traders/{tid}/details/"))
        self.assert_snapshot("trader_summary_paid", self.get("traders/summary/", {"status": "paid"}))
        self.assert_snapshot("trader_summary_pending", self.get("traders/summary/", {"status": "pending"}))
        self.assert_snapshot("fs_summary_end", self.get("farmer-settlements/summary/"))

    # ------------------------------------------------------------------ manual-mode settlement
    def test_manual_settlement(self, *_):
        self.client.force_authenticate(self.admin)
        lot1, lot2 = Lot.objects.filter(sunvalley=self.sunvalley).order_by("id")
        base = {
            "crop": self.master.id,
            "settlement_date": str(DAY),
            "commission_percentage": "10.00",
            "mode": "manual",
        }

        def trader(allocations, **extra):
            return {"trader": self.trader.id, "price_per_kg": "40.00", "grade": "A",
                    "farmer_allocations": allocations, **extra}

        self.assert_snapshot("manual_no_allocations", self.post("settlements/", {**base, "traders": [trader([])]}))
        self.assert_snapshot(
            "manual_over_stock",
            self.post("settlements/", {**base, "traders": [trader([{"lot_id": lot1.id, "quantity": "150"}])]}),
        )
        self.assert_snapshot(
            "manual_lot_short",
            self.post("settlements/", {**base, "traders": [trader([{"lot_id": lot2.id, "quantity": "50"}])]}),
        )
        created = self.post(
            "settlements/",
            {**base, "traders": [trader([{"lot_id": lot1.id, "quantity": "60"}, {"lot_id": lot2.id, "quantity": "15.5"}])]},
        )
        self.assert_snapshot("manual_create", created)
        self.assert_snapshot(
            "manual_pending_after",
            self.get("settlements/crop-pending/", {"date": str(DAY), "crop_id": self.master.id}),
        )
        sid = created.json()["id"]
        self.assert_snapshot(
            "settlement_update",
            self.client.patch(
                API + f"settlements/{sid}/",
                {"commission_percentage": "8.00",
                 "traders": [{"trader": self.trader.id, "price_per_kg": "45.00", "grade": "A", "quantity_sold": "70"}]},
                format="json",
            ),
        )
        self.assert_snapshot("settlement_after_update", self.get(f"settlements/{sid}/"))

    # ------------------------------------------------------------------ mark-paid branches
    def test_secretary_farmer_header(self, *_):
        """farmer-settlements/: X-FARMER-ID narrows the secretary's list to that farmer; other SunValleys get 403."""
        self.client.force_authenticate(self.admin)
        self.create_settlement()
        self.assert_snapshot("fs_secretary_all", self.get("farmer-settlements/"))
        self.assert_snapshot("fs_secretary_farmer_header", self.client.get(
            API + "farmer-settlements/", HTTP_X_FARMER_ID=str(self.farmer.id)))
        other = CustomUser.objects.create_user(
            phone_number="+919811000009", password="9999", name="Other Secretary",
            user_type=CustomUser.SUNVALLEY_ADMIN, is_verified=True,
        )
        SunValleyAdmin.objects.create(user=other, sunvalley=self.other_sunvalley)
        self.client.force_authenticate(other)
        self.assert_snapshot("fs_other_secretary_farmer_header", self.client.get(
            API + "farmer-settlements/", HTTP_X_FARMER_ID=str(self.farmer.id)))

    def test_mark_paid_branches(self, *_):
        self.client.force_authenticate(self.admin)
        created = self.create_settlement()
        rows = {row["farmer_name"]: row["id"] for row in created.json()["farmer_breakdown"]}
        fs1, fs2 = rows["Farmer One"], rows["Farmer Two"]
        url = "bank-settlement/mark-paid/"

        self.assert_snapshot("mp_post_missing_id", self.post(url, {}))
        self.assert_snapshot("mp_post_negative", self.post(url, {"farmer_settlement_id": fs1, "amount": "-5"}))
        self.assert_snapshot("mp_post_txn", self.post(url, {"farmer_settlement_id": fs1, "amount": "100", "transaction_id": "TXN9"}))
        self.assert_snapshot("mp_post_dup_txn", self.post(url, {"farmer_settlement_id": fs1, "amount": "100", "transaction_id": "TXN9"}))
        self.assert_snapshot("mp_post_nan_txn", self.post(url, {"farmer_settlement_id": fs1, "amount": "50", "transaction_id": "nan"}))
        self.assert_snapshot("mp_post_full_balance", self.post(url, {"farmer_settlement_id": fs2}))
        self.assert_snapshot("mp_post_already_paid", self.post(url, {"farmer_settlement_id": fs2, "amount": "10"}))
        self.assert_snapshot("mp_get_after", self.get(url, {"farmer_settlement_id": fs1}))
        self.assert_snapshot("mp_get_invalid", self.get(url, {"farmer_settlement_id": 999999}))

        payment_id = self.get(url, {"farmer_settlement_id": fs1}).json()["payments"][0]["id"]
        put = lambda data: self.client.put(API + url, data, format="json")  # noqa: E731
        self.assert_snapshot("mp_put_missing", put({}))
        self.assert_snapshot("mp_put_invalid", put({"payment_id": 999999, "transaction_id": "X"}))
        self.assert_snapshot("mp_put_ok", put({"payment_id": payment_id, "transaction_id": "NEWTXN"}))
        self.assert_snapshot("mp_put_nan", put({"payment_id": payment_id, "transaction_id": "nan"}))
        self.assert_snapshot("mp_get_final", self.get(url, {"farmer_settlement_id": fs1}))

