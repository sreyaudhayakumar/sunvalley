"""farmer_report / history: lot-wise sales_details, received_payments, pending_details (new keys only)."""
import datetime
from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import CustomUser, FarmerProfile
from accounts.models.farmer import FarmerBankDetails
from crops.models import Crop, CropMaster, CropVariety
from inventory.models import Lot, LotAllocation
from harvest.models import Harvest, HarvestCrop
from Traders.models import Trader, Settlement, FarmerSettlement, FarmerPayment
from sunvalley_secretary.models import SunValley, SunValleyAdmin, SunValleyCrop

URL = "/api/v1/traders/farmer-settlements/"


class FarmerReportDetailsTests(TestCase):
    def setUp(self):
        today = datetime.date(2026, 11, 15)
        self.v = SunValley.objects.create(name="V1")
        sec = CustomUser.objects.create_user(phone_number="+919800000001", password="x", name="Sec", user_type=CustomUser.SUNVALLEY_ADMIN)
        SunValleyAdmin.objects.create(user=sec, sunvalley=self.v)
        self.farmer = CustomUser.objects.create_user(phone_number="+919800000002", password="x", name="Abhishek", user_type=CustomUser.FARMER)
        prof = FarmerProfile.objects.create(user=self.farmer, sunvalley=self.v)
        FarmerBankDetails.objects.create(farmer_profile=prof, account_holder_name="Abhishek", bank_name="Canara", branch_name="PKD", account_number="0012345", ifsc_code="CNRB0001")
        ban = CropMaster.objects.create(name="Banana"); nen = CropVariety.objects.create(crop_master=ban, name="Nendran")
        tap = CropMaster.objects.create(name="Tapioca")
        cb = Crop.objects.create(master_crop=ban, variety=nen, created_by=self.farmer, crop_name="Banana")
        ct = Crop.objects.create(master_crop=tap, created_by=self.farmer, crop_name="Tapioca")
        self.nendran = SunValleyCrop.objects.create(sunvalley=self.v, crop_master=ban, variety=nen, local_name="Nendran")
        h = Harvest.objects.create(farmer=self.farmer, sunvalley=self.v, harvest_date=today, status="verified")
        hb = HarvestCrop.objects.create(harvest=h, crop=cb, crop_variety=nen, grade="A", bunch_count=Decimal("12"), cut_type="1.5",
                                        actual_quantity=Decimal("400"), submitted_quantity=Decimal("382"), calculated_kg=Decimal("382"))
        ht = HarvestCrop.objects.create(harvest=h, crop=ct, grade="A", expected_quantity=Decimal("120"), submitted_quantity=Decimal("110"))
        lb = Lot.objects.create(sunvalley=self.v, farmer=self.farmer, crop=ban, variety=nen, grade="A", total_quantity=Decimal("382"), remaining_quantity=Decimal("82"), arrival_date=today, harvest_crop=hb)
        lt = Lot.objects.create(sunvalley=self.v, farmer=self.farmer, crop=tap, grade="A", total_quantity=Decimal("110"), remaining_quantity=Decimal("0"), arrival_date=today, harvest_crop=ht)
        tr = Trader.objects.create(name="rijish", phone_number="8657867898"); tr.sunvalleys.add(self.v)

        def sale(master, crop, lot, qty, price):
            gross = Decimal(qty) * Decimal(price)
            s = Settlement.objects.create(sunvalley=self.v, crop=master, settlement_date=today, total_yield=0, total_sold=qty, avg_price_per_kg=price,
                                          total_revenue=gross, commission_percentage=Decimal("5"), commission_amount=gross / 20, net_payable=gross * 19 / 20)
            LotAllocation.objects.create(lot=lot, trader=tr, settlement=s, quantity=Decimal(qty), price_per_kg=Decimal(price))
            return FarmerSettlement.objects.create(settlement=s, farmer=self.farmer, crop=crop, quantity_contributed=Decimal(qty),
                                                   gross_amount=gross, commission_amount=gross / 20, amount_payable=gross * 19 / 20)
        self.fs_ban = sale(ban, cb, lb, "300", "40")      # 12000 gross, 600 commission, 11400 payable
        self.fs_tap = sale(tap, ct, lt, "110", "25")      # 2750 gross, 137.5 commission, 2612.5 payable
        for amt, method in (("5000", "cash"), ("3000", "upi")):
            FarmerPayment.objects.create(farmer_settlement=self.fs_ban, amount=Decimal(amt), payment_method=method, paid_date=today)
        FarmerPayment.objects.create(farmer_settlement=self.fs_tap, amount=Decimal("1500"), payment_method="bank", bank_transaction_id="NEFT-1", paid_date=today)
        self.fs_ban.paid_amount = Decimal("8000"); self.fs_ban.save()
        self.fs_tap.paid_amount = Decimal("1500"); self.fs_tap.save()
        self.c = APIClient(); self.c.force_authenticate(sec)

    def _rows(self):
        r = self.c.get(URL + f"farmer_report/?farmer_id={self.farmer.id}")
        self.assertEqual(r.status_code, 200)
        return r.data, {row["crop_name"]: row for row in r.data["results"]}

    def test_banana_lot_line(self):
        _, rows = self._rows()
        line = rows["Banana"]["sales_details"][0]
        self.assertEqual(line["crop_type"], "banana")
        self.assertEqual(line["local_name"], "Nendran")
        self.assertEqual(line["sunvalley_crop"], self.nendran.id)
        self.assertEqual(line["bunch_count"], Decimal("12"))
        self.assertEqual(line["weight_before_cut"], Decimal("400"))
        self.assertEqual(line["cut_loss_kg"], Decimal("18.00"))
        self.assertEqual(line["weight_after_cut"], Decimal("382"))
        self.assertEqual(line["sale_price_per_kg"], Decimal("40"))
        self.assertEqual(line["trader_name"], "rijish")

    def test_other_crop_booked_and_actual(self):
        _, rows = self._rows()
        line = rows["Tapioca"]["sales_details"][0]
        self.assertEqual(line["crop_type"], "normal")
        self.assertEqual(line["booked_kg"], Decimal("120"))
        self.assertEqual(line["actual_kg"], Decimal("110"))
        self.assertIsNone(line["bunch_count"])

    def test_received_payments_and_pending(self):
        data, rows = self._rows()
        rp = rows["Banana"]["received_payments"]
        self.assertEqual(rp["gross_amount"], Decimal("12000.00"))
        self.assertEqual(rp["commission_retained"], Decimal("600.00"))
        self.assertEqual([p["credited_to"] for p in rp["payments"]], ["cash", "upi"])
        self.assertIsNone(rp["payments"][0]["bank_details"])
        bank = rows["Tapioca"]["received_payments"]["payments"][0]
        self.assertEqual(bank["credited_to"], "bank")
        self.assertEqual(bank["bank_details"]["account_number"], "0012345")
        self.assertEqual(rows["Banana"]["pending_details"]["pending_amount"], Decimal("3400.00"))
        self.assertEqual(data["total_commission_retained"], Decimal("737.50"))

    def test_old_keys_still_there(self):
        _, rows = self._rows()
        for key in ("farmer_id", "farmer_name", "date", "crop_id", "crop_name", "quantity_contributed", "amount_payable",
                    "paid_amount", "balance", "is_paid", "payment_breakdown", "status"):
            self.assertIn(key, rows["Banana"])

    def test_history_has_blocks_and_bank(self):
        r = self.c.get(URL + f"history/?farmer_id={self.farmer.id}")
        self.assertEqual(r.status_code, 200)
        crops = [c for day in r.data["date_wise_history"].values() for c in day["crops"]]
        self.assertEqual(len(crops), 2)
        for crop in crops:
            self.assertIn("sales_details", crop)
            self.assertIn("received_payments", crop)
            self.assertIn("pending_details", crop)
        self.assertEqual(r.data["bank_details"]["ifsc"], "CNRB0001")
        self.assertEqual(r.data["overall_summary"]["total_gross_all_time"], Decimal("14750.00"))

    def test_farmer_sees_own(self):
        c = APIClient(); c.force_authenticate(self.farmer)
        r = c.get(URL + "farmer_report/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.data["results"]), 2)


class FarmerStatementTests(FarmerReportDetailsTests):
    """statement/: lots, received_payments, pending in one answer."""

    def test_statement_sections(self):
        r = self.c.get(URL + f"statement/?farmer_id={self.farmer.id}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual([l["crop_name"] for l in r.data["lots"]], ["Banana", "Tapioca"])
        self.assertEqual(len(r.data["received_payments"]), 3)
        self.assertEqual(r.data["summary"]["received_by"]["bank"], Decimal("1500.00"))
        self.assertEqual(r.data["summary"]["total_pending"], Decimal("4512.50"))
        self.assertEqual(r.data["pending"]["unsold_lots"][0]["unsold_kg"], Decimal("82"))
        bank = [p for p in r.data["received_payments"] if p["credited_to"] == "bank"][0]
        self.assertEqual(bank["lots"][0]["amount"], Decimal("1500.00"))

    def test_statement_needs_farmer_for_secretary(self):
        self.assertEqual(self.c.get(URL + "statement/").status_code, 400)
        self.assertEqual(self.c.get(URL + "statement/?farmer_id=99999").status_code, 404)

    def test_statement_farmer_own(self):
        c = APIClient(); c.force_authenticate(self.farmer)
        r = c.get(URL + "statement/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.data["lots"]), 2)

    def test_statement_date_filter(self):
        r = self.c.get(URL + f"statement/?farmer_id={self.farmer.id}&date_from=2026-11-16")
        self.assertEqual(r.data["lots"], [])
        self.assertEqual(r.data["summary"]["total_pending"], Decimal("0"))
