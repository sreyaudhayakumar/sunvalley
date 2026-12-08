"""
SunValley crop (local name + id) on stock and lot answers, and the ?sunvalley_crop= filter.

Nothing new is stored: "sunvalley_crop" is looked up from the SunValley crop list (crop master + variety).
Old answers only get the new "sunvalley_crop" key next to "local_name".
"""
import datetime
from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import CustomUser, FarmerProfile
from crops.models import CropMaster, CropVariety
from inventory.models import Lot, StockEntry
from sunvalley_secretary.models import SunValley, SunValleyAdmin, SunValleyCrop

API = "/api/v1/inventory/"
OLD = datetime.date(2020, 1, 10)


class SunValleyCropInStockTests(TestCase):
    def setUp(self):
        self.sunvalley = SunValley.objects.create(name="Thrissur SunValley")
        other = SunValley.objects.create(name="Other SunValley")
        sec = CustomUser.objects.create_user(
            phone_number="+919811000001", password="1", name="Secretary",
            user_type=CustomUser.SUNVALLEY_ADMIN, is_verified=True,
        )
        SunValleyAdmin.objects.create(user=sec, sunvalley=self.sunvalley)
        farmer = CustomUser.objects.create_user(
            phone_number="+919811000002", password="2", name="Ravi K", user_type=CustomUser.FARMER, is_verified=True)
        FarmerProfile.objects.create(user=farmer, sunvalley=self.sunvalley)

        banana = CropMaster.objects.create(name="Banana")
        self.okra = CropMaster.objects.create(name="Lady's Finger")
        njali = CropVariety.objects.create(name="Njali Poovan", crop_master=banana)
        L = SunValleyCrop.objects.create
        self.lc_njali = L(sunvalley=self.sunvalley, crop_master=banana, variety=njali, local_name="Njali poovan")
        self.lc_plain = L(sunvalley=self.sunvalley, crop_master=banana, variety=None, local_name="Nadan vazha")
        self.lc_other = L(sunvalley=other, crop_master=banana, variety=njali, local_name="x")

        self.lots = {}
        for key, crop, variety, qty in (("njali", banana, njali, "40"), ("plain", banana, None, "30"),
                                        ("okra", self.okra, None, "8")):
            self.lots[key] = Lot.objects.create(
                sunvalley=self.sunvalley, farmer=farmer, crop=crop, variety=variety, grade="A",
                total_quantity=Decimal(qty), remaining_quantity=Decimal(qty), arrival_date=OLD,
            )
            StockEntry.objects.create(sunvalley=self.sunvalley, crop=crop, variety=variety, grade="A", farmer=farmer,
                                      quantity=Decimal(qty), entry_type="IN", date=OLD)
        self.client = APIClient()
        self.client.force_authenticate(sec)

    def get(self, path, **params):
        return self.client.get(API + path, params)

    def by_lot(self, rows):
        return {r["lot"]["id"]: r for r in rows}

    # ---- sunvalley_crop next to local_name
    def test_lots_show_sunvalley_crop(self):
        rows = self.by_lot(self.get("lots/").json())
        self.assertEqual(rows[self.lots["njali"].id]["sunvalley_crop"], self.lc_njali.id)
        self.assertEqual(rows[self.lots["njali"].id]["local_name"], "Njali poovan")
        self.assertEqual(rows[self.lots["plain"].id]["sunvalley_crop"], self.lc_plain.id)
        # not on the list -> null, as local_name
        self.assertIsNone(rows[self.lots["okra"].id]["sunvalley_crop"])
        self.assertIsNone(rows[self.lots["okra"].id]["local_name"])

    def test_stock_screens_show_sunvalley_crop(self):
        for path in ("dashboard/", "stock-by-date/", "carry-forward/"):
            names = {(r["local_name"], r["sunvalley_crop"]) for r in self.get(path).json()["results"]}
            self.assertEqual(names, {("Njali poovan", self.lc_njali.id), ("Nadan vazha", self.lc_plain.id), (None, None)}, path)

    def test_trash_list_shows_sunvalley_crop(self):
        self.client.post(API + f"lots/{self.lots['njali'].id}/trash/")
        (row,) = self.get("lots/trash/").json()
        self.assertEqual(row["sunvalley_crop"], self.lc_njali.id)

    # ---- ?sunvalley_crop= filter
    def test_filter_by_sunvalley_crop(self):
        rows = self.get("lots/", sunvalley_crop=self.lc_njali.id).json()
        self.assertEqual([r["lot"]["id"] for r in rows], [self.lots["njali"].id])
        # a list crop without variety -> only stock without variety
        rows = self.get("lots/", sunvalley_crop=self.lc_plain.id).json()
        self.assertEqual([r["lot"]["id"] for r in rows], [self.lots["plain"].id])
        body = self.get("dashboard/", sunvalley_crop=self.lc_plain.id).json()
        self.assertEqual([r["local_name"] for r in body["results"]], ["Nadan vazha"])
        self.assertEqual(self.get("filter/", sunvalley_crop=self.lc_njali.id).json()["total"], 40.0)
        self.assertEqual(self.get("carry-forward/", sunvalley_crop=self.lc_njali.id).json()["count"], 1)
        self.assertEqual(self.get("stock-by-date/", sunvalley_crop=self.lc_njali.id).json()["count"], 1)

    def test_filter_errors(self):
        for bad in (self.lc_other.id, "abc", 999999):
            r = self.get("lots/", sunvalley_crop=bad)
            self.assertEqual(r.status_code, 400)
            self.assertIn("sunvalley_crop", r.json())

    def test_without_filter_unchanged(self):
        self.assertEqual(len(self.get("lots/").json()), 3)
        self.assertEqual(self.get("filter/").json()["total"], 78.0)
