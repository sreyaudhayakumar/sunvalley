"""
Selling to a trader by the SunValley local name (trader line "sunvalley_crop").

Old requests (no sunvalley_crop) must sell exactly as before; the answers only get new fields.
"""
import datetime
from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import CustomUser, FarmerProfile
from crops.models import Crop, CropMaster, CropVariety
from inventory.models import Lot, StockEntry
from Traders.models import TraderSettlement, Trader
from sunvalley_secretary.models import SunValley, SunValleyAdmin, SunValleyCrop

API = "/api/v1/traders/settlements/"
DAY = datetime.date(2026, 11, 14)


class SellByLocalNameTests(TestCase):
    def setUp(self):
        self.sunvalley = SunValley.objects.create(name="Thrissur SunValley")
        other = SunValley.objects.create(name="Other SunValley")
        sec = CustomUser.objects.create_user(
            phone_number="+919811000001", password="1111", name="Secretary",
            user_type=CustomUser.SUNVALLEY_ADMIN, is_verified=True,
        )
        SunValleyAdmin.objects.create(user=sec, sunvalley=self.sunvalley)
        self.f1 = CustomUser.objects.create_user(
            phone_number="+919811000002", password="2", name="Ravi K", user_type=CustomUser.FARMER, is_verified=True)
        self.f2 = CustomUser.objects.create_user(
            phone_number="+919811000003", password="3", name="Sita M", user_type=CustomUser.FARMER, is_verified=True)
        for f in (self.f1, self.f2):
            FarmerProfile.objects.create(user=f, sunvalley=self.sunvalley)

        self.banana = CropMaster.objects.create(name="Banana")
        tapioca = CropMaster.objects.create(name="Tapioca")
        self.nendran = CropVariety.objects.create(name="Nendran", crop_master=self.banana)
        self.njali = CropVariety.objects.create(name="Njali Poovan", crop_master=self.banana)
        for f in (self.f1, self.f2):
            Crop.objects.create(master_crop=self.banana, created_by=f, crop_name="Banana")

        L = SunValleyCrop.objects.create
        self.lc_nendran = L(sunvalley=self.sunvalley, crop_master=self.banana, variety=self.nendran, local_name="Nendran (local)")
        self.lc_njali = L(sunvalley=self.sunvalley, crop_master=self.banana, variety=self.njali, local_name="Njali poovan")
        self.lc_plain = L(sunvalley=self.sunvalley, crop_master=self.banana, variety=None, local_name="Nadan vazha")
        self.lc_tapioca = L(sunvalley=self.sunvalley, crop_master=tapioca, variety=None, local_name="Kappa")
        self.lc_other_sunvalley = L(sunvalley=other, crop_master=self.banana, variety=self.njali, local_name="x")

        self.trader = Trader.objects.create(name="Trader One", phone_number="9822000100")
        self.trader.sunvalleys.add(self.sunvalley)

        self.lots = {}
        for key, farmer, variety, qty in (
            ("nendran", self.f1, self.nendran, "60"),
            ("njali_f2", self.f2, self.njali, "40"),
            ("plain", self.f1, None, "30"),
            ("njali_f1", self.f1, self.njali, "25"),
        ):
            self.lots[key] = Lot.objects.create(
                sunvalley=self.sunvalley, farmer=farmer, crop=self.banana, variety=variety, grade="A",
                total_quantity=Decimal(qty), remaining_quantity=Decimal(qty), arrival_date=DAY,
            )
            StockEntry.objects.create(
                sunvalley=self.sunvalley, crop=self.banana, variety=variety, grade="A", farmer=farmer,
                quantity=Decimal(qty), entry_type="IN", date=DAY,
            )
        self.client = APIClient()
        self.client.force_authenticate(sec)

    def sell(self, *lines, mode=None):
        body = {"crop": self.banana.id, "settlement_date": str(DAY), "commission_percentage": "5.00",
                "traders": [{"trader": self.trader.id, "grade": "A", **line} for line in lines]}
        if mode:
            body["mode"] = mode
        return self.client.post(API, body, format="json")

    def remaining(self, key):
        return Lot.objects.get(pk=self.lots[key].pk).remaining_quantity

    # ---- old requests: unchanged
    def test_old_request_still_works_and_gets_new_fields(self):
        r = self.sell({"quantity_sold": "10", "price_per_kg": "40", "variety": self.nendran.id})
        self.assertEqual(r.status_code, 201, r.content)
        line = r.json()["trader_breakdown"][0]
        self.assertEqual(line["total_amount"], "400.00")
        self.assertEqual(line["variety"], {"id": self.nendran.id, "name": "Nendran"})
        self.assertEqual(line["master_crop"], {"id": self.banana.id, "name": "Banana"})
        self.assertEqual(line["sunvalley_crop"], self.lc_nendran.id)
        self.assertEqual(line["local_name"], "Nendran (local)")
        self.assertEqual(self.remaining("nendran"), Decimal("50"))

    # ---- auto
    def test_auto_by_local_name_sells_only_that_variety(self):
        r = self.sell({"sunvalley_crop": self.lc_njali.id, "quantity_sold": "50", "price_per_kg": "30"})
        self.assertEqual(r.status_code, 201, r.content)
        line = r.json()["trader_breakdown"][0]
        self.assertEqual(line["local_name"], "Njali poovan")
        self.assertEqual(line["variety"]["name"], "Njali Poovan")
        self.assertEqual(sum(l["quantity"] for l in line["lots"]), 50)
        self.assertEqual(self.remaining("njali_f2") + self.remaining("njali_f1"), Decimal("15"))
        self.assertEqual(self.remaining("nendran"), Decimal("60"))
        self.assertEqual(self.remaining("plain"), Decimal("30"))
        self.assertEqual(TraderSettlement.objects.get().variety, self.njali)

    def test_auto_local_name_without_variety_takes_only_no_variety_stock(self):
        r = self.sell({"sunvalley_crop": self.lc_plain.id, "quantity_sold": "20", "price_per_kg": "25"})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(self.remaining("plain"), Decimal("10"))
        self.assertEqual(self.remaining("nendran"), Decimal("60"))
        self.assertEqual(r.json()["trader_breakdown"][0]["local_name"], "Nadan vazha")

    def test_two_local_names_one_trader_lots_on_their_own_line(self):
        r = self.sell(
            {"sunvalley_crop": self.lc_nendran.id, "quantity_sold": "15", "price_per_kg": "45"},
            {"sunvalley_crop": self.lc_njali.id, "quantity_sold": "45", "price_per_kg": "30"},
        )
        self.assertEqual(r.status_code, 201, r.content)
        nendran_line, njali_line = r.json()["trader_breakdown"]
        self.assertEqual([l["lot_id"] for l in nendran_line["lots"]], [self.lots["nendran"].id])
        self.assertEqual(sum(l["quantity"] for l in njali_line["lots"]), 45)
        # farmer_breakdown: Ravi K sold both local names in this sale (Nendran 15 + Njali 5)
        rows = {f["farmer_name"]: f for f in r.json()["farmer_breakdown"]}
        ravi = rows["Ravi K"]
        self.assertIsNone(ravi["sunvalley_crop"])
        self.assertEqual(ravi["local_name"], "Nendran (local), Njali poovan")
        self.assertEqual([(p["local_name"], p["quantity"]) for p in ravi["crop_parts"]],
                         [("Nendran (local)", 15.0), ("Njali poovan", 5.0)])
        self.assertEqual(rows["Sita M"]["sunvalley_crop"], self.lc_njali.id)

    def test_farmer_breakdown_local_name(self):
        r = self.sell({"sunvalley_crop": self.lc_njali.id, "quantity_sold": "50", "price_per_kg": "30"})
        rows = {f["farmer_name"]: f for f in r.json()["farmer_breakdown"]}
        self.assertEqual(rows["Sita M"]["sunvalley_crop"], self.lc_njali.id)
        self.assertEqual(rows["Sita M"]["local_name"], "Njali poovan")
        self.assertEqual(rows["Sita M"]["crop_parts"][0]["variety"]["name"], "Njali Poovan")
        self.assertEqual(rows["Ravi K"]["crop_parts"][0]["quantity"], 10.0)

    # ---- manual
    def test_manual_by_local_name(self):
        r = self.sell({"sunvalley_crop": self.lc_nendran.id, "price_per_kg": "44",
                       "farmer_allocations": [{"lot_id": self.lots["nendran"].id, "quantity": "10"}]}, mode="manual")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["trader_breakdown"][0]["local_name"], "Nendran (local)")
        self.assertEqual(self.remaining("nendran"), Decimal("50"))

    def test_manual_lot_of_other_variety_refused(self):
        r = self.sell({"sunvalley_crop": self.lc_nendran.id, "price_per_kg": "44",
                       "farmer_allocations": [{"lot_id": self.lots["njali_f2"].id, "quantity": "1"}]}, mode="manual")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.remaining("njali_f2"), Decimal("40"))  # nothing sold

    # ---- errors
    def test_errors(self):
        cases = [
            ({"sunvalley_crop": self.lc_tapioca.id}, "sunvalley_crop"),
            ({"sunvalley_crop": self.lc_other_sunvalley.id}, "sunvalley_crop"),
            ({"sunvalley_crop": self.lc_njali.id, "variety": self.nendran.id}, "variety"),
        ]
        for extra, field in cases:
            r = self.sell({"quantity_sold": "1", "price_per_kg": "10", **extra})
            self.assertEqual(r.status_code, 400)
            self.assertIn(field, r.json())
        r = self.sell({"sunvalley_crop": self.lc_njali.id, "quantity_sold": "999", "price_per_kg": "10"})
        self.assertEqual(r.json(), ["Insufficient stock for grade A"])
        self.assertFalse(TraderSettlement.objects.exists())

    # ---- sale-level sunvalley_crop: sell by SunValley crop id instead of crop id
    def sell_by_list_crop(self, list_crop_id, *lines, mode=None, **extra):
        body = {"sunvalley_crop": list_crop_id, "settlement_date": str(DAY), "commission_percentage": 5,
                "traders": [{"trader": self.trader.id, "grade": "A", **line} for line in lines], **extra}
        if mode:
            body["mode"] = mode
        return self.client.post(API, body, format="json")

    def test_sale_sunvalley_crop_auto(self):
        r = self.sell_by_list_crop(self.lc_njali.id, {"quantity_sold": 50, "price_per_kg": 30})
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual((body["crop"], body["crop_name"]), (self.banana.id, "Banana"))
        self.assertEqual(body["sunvalley_crop"], self.lc_njali.id)
        self.assertEqual(body["local_name"], "Njali poovan")
        self.assertEqual(body["variety"], {"id": self.njali.id, "name": "Njali Poovan"})
        self.assertEqual(body["trader_breakdown"][0]["local_name"], "Njali poovan")
        self.assertEqual(self.remaining("nendran"), Decimal("60"))
        self.assertEqual(self.remaining("njali_f2") + self.remaining("njali_f1"), Decimal("15"))

    def test_sale_sunvalley_crop_manual(self):
        r = self.sell_by_list_crop(self.lc_nendran.id, {"price_per_kg": 44, "farmer_allocations": [
            {"lot_id": self.lots["nendran"].id, "quantity": 10}]}, mode="manual")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["local_name"], "Nendran (local)")
        r = self.sell_by_list_crop(self.lc_nendran.id, {"price_per_kg": 44, "farmer_allocations": [
            {"lot_id": self.lots["njali_f2"].id, "quantity": 1}]}, mode="manual")
        self.assertEqual(r.status_code, 400)

    def test_sale_sunvalley_crop_line_can_differ(self):
        r = self.sell_by_list_crop(self.lc_nendran.id, {"quantity_sold": 15, "price_per_kg": 45},
                                   {"sunvalley_crop": self.lc_njali.id, "quantity_sold": 10, "price_per_kg": 30})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertIsNone(r.json()["sunvalley_crop"])
        self.assertEqual(r.json()["local_name"], "Nendran (local), Njali poovan")

    def test_sale_sunvalley_crop_errors(self):
        line = {"quantity_sold": 1, "price_per_kg": 10}
        self.assertIn("sunvalley_crop", self.sell_by_list_crop(self.lc_other_sunvalley.id, line).json())
        self.assertIn("crop", self.sell_by_list_crop(self.lc_tapioca.id, line, crop=self.banana.id).json())
        r = self.client.post(API, {"settlement_date": str(DAY), "commission_percentage": 5,
                                   "traders": [{"trader": self.trader.id, "grade": "A", **line}]}, format="json")
        self.assertEqual(r.json(), {"crop": ["This field is required."]})
        self.assertFalse(TraderSettlement.objects.exists())
