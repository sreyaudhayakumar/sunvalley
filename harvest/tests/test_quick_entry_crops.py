"""Quick entry for farmers who never log in: SunValley list crops only, added to the farmer's crops by themselves."""
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from rest_framework.test import APIClient

from accounts.models import CustomUser, FarmerProfile
from crops.models import Crop, CropMaster, CropVariety
from harvest.models import Harvest, HarvestCrop
from inventory.models import Lot, StockEntry
from Traders.models import Trader
from sunvalley_secretary.models import SunValleyCrop

from .test_nendran_types import H, NendranTypesBase, make_user

DAY = "2026-11-07"
NOT_ON_LIST = (
    " is not on your SunValley crop list. Only SunValley list crops can be sold through SunValley. "
    "Add it to the SunValley crop list first. Nothing was saved."
)


class QuickEntryCropsTests(NendranTypesBase):
    def setUp(self):
        super().setUp()
        self.list_tomato = SunValleyCrop.objects.create(sunvalley=self.sunvalley, crop_master=self.tomato)
        self.walk_in = CustomUser.objects.create_user(
            phone_number="+919844000002", password="1234", name="Walk-in", user_type=CustomUser.FARMER, is_verified=False
        )
        FarmerProfile.objects.create(user=self.walk_in, sunvalley=self.sunvalley)

    def enter(self, *crops, farmer=None, client=None, day=DAY):
        lines = [{"grade": "A", "submitted_quantity": 50, **crop} for crop in crops]
        return (client or self.s).post(H + "admin/offline-submit/", {
            "farmer_id": (farmer or self.walk_in).id, "harvest_date": day, "crops": lines}, format="json")

    def entered(self, *crops, **kwargs):
        r = self.enter(*crops, **kwargs)
        self.assertEqual(r.status_code, 200, r.content)
        return [(row["farmer_crop_id"], row["crop_auto_registered"]) for row in r.json()["crops"]]

    def crops_of(self, farmer):
        return Crop.objects.filter(created_by=farmer)

    def assert_refused(self, r, error, crops=0):
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(r.json(), error if isinstance(error, list) else {"error": error})
        for model in (Harvest, HarvestCrop, Lot, StockEntry):
            self.assertFalse(model.objects.exists(), model)
        self.assertEqual(self.crops_of(self.walk_in).count(), crops)

    # ---- adding and reusing
    def test_first_entry_adds_the_crop_and_next_entries_reuse_it(self):
        self.assertFalse(self.walk_in.is_verified)
        [(crop_id, added)] = self.entered({"sunvalley_crop": self.njali.id})
        self.assertTrue(added)
        crop = self.crops_of(self.walk_in).get()
        self.assertEqual(
            (crop.id, crop.master_crop, crop.variety, crop.sunvalley_crop, crop.is_other_crop, crop.crop_name),
            (crop_id, self.banana, self.v_njali, self.njali, False, "Njali poovan"),
        )
        lot = Lot.objects.get()
        self.assertEqual((lot.farmer, lot.sunvalley, lot.variety, lot.harvest_crop.crop), (self.walk_in, self.sunvalley, self.v_njali, crop))

        # both ways to name it, twice in one entry and on another day
        by_ids = {"crop": self.banana.id, "crop_variety": self.v_njali.id}
        self.assertEqual(self.entered({"sunvalley_crop": self.njali.id}, by_ids), [(crop_id, False)] * 2)
        self.assertEqual(self.entered(by_ids, day="2026-11-06"), [(crop_id, False)])
        self.assertEqual(self.crops_of(self.walk_in).count(), 1)

    def test_same_new_crop_twice_in_one_entry_is_added_once(self):
        first, second = self.entered({"crop": self.tomato.id}, {"crop": self.tomato.id, "crop_variety": ""})
        self.assertEqual((first, second), ((first[0], True), (first[0], False)))
        self.assertEqual(self.crops_of(self.walk_in).get().sunvalley_crop, self.list_tomato)

    def test_crop_without_variety_is_reused_by_a_farmer_with_an_older_variety(self):
        plain = SunValleyCrop.objects.create(sunvalley=self.sunvalley, crop_master=self.banana, local_name="Vazha")
        [(crop_id, added)] = self.entered({"sunvalley_crop": plain.id}, farmer=self.farmer)
        self.assertTrue(added)
        self.assertEqual(self.entered({"sunvalley_crop": plain.id}, {"crop": self.banana.id}, farmer=self.farmer), [(crop_id, False)] * 2)

    def test_type_adds_its_main_crop(self):
        for line in ({"sunvalley_crop": self.idiv.id}, {"crop": self.banana.id, "crop_variety": self.v_idiv.id}):
            with self.subTest(line=line):
                Harvest.objects.all().delete()
                Lot.objects.all().delete()
                self.crops_of(self.walk_in).delete()
                (crop_id, added), again, main = self.entered(line, line, {"sunvalley_crop": self.nendran.id})
                self.assertTrue(added)
                self.assertEqual((again, main), ((crop_id, False), (crop_id, False)))
                crop = self.crops_of(self.walk_in).get()
                self.assertEqual((crop.variety, crop.sunvalley_crop), (self.v_nendran, self.nendran))
                self.assertEqual(
                    sorted(Lot.objects.values_list("variety__name", flat=True)), ["Nendran", "Nendran idiv", "Nendran idiv"]
                )

    def test_existing_crops_are_used_and_not_changed(self):
        before = list(self.crops_of(self.farmer).order_by("id").values())
        self.assertEqual(
            self.entered({"sunvalley_crop": self.njali.id}, {"sunvalley_crop": self.idiv.id},
                         {"crop": self.banana.id, "crop_variety": self.v_nendran.id}, farmer=self.farmer),
            [(self.c_njali.id, False), (self.c_nendran.id, False), (self.c_nendran.id, False)],
        )
        self.assertEqual(list(self.crops_of(self.farmer).order_by("id").values()), before)

    def test_old_registration_without_variety_is_still_used(self):
        old = Crop.objects.create(created_by=self.walk_in, master_crop=self.banana)
        line = {"crop": self.banana.id, "crop_variety": self.v_njali.id}
        self.assertEqual(self.entered(line), [(old.id, False)])
        self.assertEqual(self.crops_of(self.walk_in).count(), 1)

    # ---- only SunValley list crops
    def test_crop_not_on_the_list_is_refused(self):
        ginger = CropMaster.objects.create(name="Ginger")
        robusta = CropVariety.objects.create(name="Robusta", crop_master=self.banana)
        self.assert_refused(self.enter({"crop": ginger.id}), "Ginger" + NOT_ON_LIST)
        self.assert_refused(self.enter({"crop": self.banana.id, "crop_variety": robusta.id}), "Banana - Robusta" + NOT_ON_LIST)
        self.assert_refused(self.enter({"crop": self.banana.id}), "Banana" + NOT_ON_LIST)  # only its varieties are listed

    def test_refusal_is_translated(self):
        ginger = CropMaster.objects.create(name="Ginger")
        for lang, word in (("ml", "പട്ടികയിൽ"), ("ta", "பட்டியலில்"), ("hi", "सूची")):
            with self.subTest(lang=lang):
                self.s.credentials(HTTP_LANGUAGE=lang)
                r = self.enter({"crop": ginger.id})
                self.assertEqual(r.status_code, 400)
                self.assertIn(word, r.json()["error"])

    def test_one_bad_line_refuses_the_whole_entry(self):
        ginger = CropMaster.objects.create(name="Ginger")
        self.assert_refused(self.enter({"sunvalley_crop": self.njali.id}, {"crop": ginger.id}), "Ginger" + NOT_ON_LIST)

    def test_old_other_crop_is_refused(self):
        ginger = CropMaster.objects.create(name="Ginger")
        Crop.objects.create(created_by=self.walk_in, master_crop=ginger, is_other_crop=True)
        self.assert_refused(self.enter({"crop": ginger.id}), "Ginger" + NOT_ON_LIST, crops=1)

    def test_crop_removed_from_the_list_only_for_farmers_who_have_it(self):
        SunValleyCrop.objects.filter(id__in=[self.njali.id, self.nendran.id]).update(is_active=False)
        self.assert_refused(self.enter({"sunvalley_crop": self.njali.id}), "Njali poovan" + NOT_ON_LIST)
        self.assert_refused(self.enter({"sunvalley_crop": self.idiv.id}), "Nendran" + NOT_ON_LIST)
        self.assertEqual(
            self.entered({"sunvalley_crop": self.njali.id}, {"sunvalley_crop": self.idiv.id}, farmer=self.farmer),
            [(self.c_njali.id, False), (self.c_nendran.id, False)],
        )

    # ---- wrong ids: the same errors as before, nothing added
    def test_wrong_ids_add_nothing(self):
        good = {"sunvalley_crop": self.njali.id}
        others = SunValleyCrop.objects.create(sunvalley=self.other_sunvalley, crop_master=self.tomato)
        cherry = CropVariety.objects.create(name="Cherry", crop_master=self.tomato)
        self.assert_refused(self.enter(good, {}), "crop required")
        self.assert_refused(self.enter(good, {"crop": 999999}), "Crop 999999 not registered")
        self.assert_refused(self.enter(good, {"sunvalley_crop": 999999}), "Crop 999999 is not on your SunValley list")
        self.assert_refused(self.enter(good, {"sunvalley_crop": others.id}), f"Crop {others.id} is not on your SunValley list")
        self.assert_refused(self.enter(good, {"sunvalley_crop": "abc"}), "sunvalley_crop must be a number")

        banana, tomato = {"crop": self.banana.id, "crop_variety": cherry.id}, {"crop": self.tomato.id, "crop_variety": self.v_njali.id}
        self.assert_refused(self.enter(good, banana), f"Crop {self.banana.id} not registered")
        Crop.objects.create(created_by=self.walk_in, master_crop=self.banana, variety=self.v_nendran)
        Crop.objects.create(created_by=self.walk_in, master_crop=self.tomato)
        self.assert_refused(self.enter(good, banana), f"Invalid variety {cherry.id} for Banana", crops=2)
        self.assert_refused(self.enter(good, tomato), [f"Invalid variety {self.v_njali.id} for selected crop"], crops=2)

    def test_farmer_of_another_sunvalley_or_reused_harvest_of_another_sunvalley_adds_nothing(self):
        harvest = Harvest.objects.create(farmer=self.walk_in, harvest_date=DAY, status="submitted", sunvalley=self.other_sunvalley)
        self.assertEqual(self.enter({"sunvalley_crop": self.njali.id}).status_code, 400)
        harvest.delete()
        FarmerProfile.objects.filter(user=self.walk_in).update(sunvalley=self.other_sunvalley)
        r = self.enter({"sunvalley_crop": self.njali.id})
        self.assertIn("is a farmer of Other SunValley", r.json()["error"])
        self.assertFalse(Harvest.objects.exists() or self.crops_of(self.walk_in).exists())

    def test_organization_admin_is_unchanged(self):
        from organizations.models import Organization, OrganizationAdminProfile

        org = Organization.objects.create(name="Org", code="ORG1")
        admin = make_user("+919844000030", "Org Admin", CustomUser.ORGANIZATION_ADMIN)
        OrganizationAdminProfile.objects.create(user=admin, organization=org)
        ginger = CropMaster.objects.create(name="Ginger")
        client = self.client_for(admin)
        r = self.enter({"crop": ginger.id}, client=client)
        self.assertEqual((r.status_code, r.json()), (400, {"error": f"Crop {ginger.id} not registered"}))
        crop = Crop.objects.create(created_by=self.walk_in, master_crop=ginger)  # on no list: still fine here
        self.assertEqual(self.entered({"crop": ginger.id}, client=client), [(crop.id, False)])

    # ---- later login
    @mock.patch("Traders.views.farmer_settlement_views.get_channel_layer")
    @mock.patch("Traders.views.farmer_settlement_views.async_to_sync", return_value=lambda *a, **k: None)
    @mock.patch("accounts.services.sms_service.send_otp_sms", return_value=True)
    @mock.patch("accounts.services.sms_service.generate_numeric_code", return_value="1234")
    def test_farmer_sees_crops_sales_and_payments_after_first_login(self, *_mocks):
        cache.clear()
        self.addCleanup(cache.clear)
        r = self.s.post("/api/v1/sunvalley/secretary/farmers/",
                        {"name": "Never Logged In", "phone_number": "9844000055"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        farmer = CustomUser.objects.get(id=r.json()["id"])

        [(crop_id, added)] = self.entered({"crop": self.tomato.id}, farmer=farmer)
        self.assertTrue(added)
        trader = Trader.objects.create(name="Trader", phone_number="9844000100")
        trader.sunvalleys.add(self.sunvalley)
        sale = self.s.post("/api/v1/traders/settlements/", {
            "crop": self.tomato.id, "settlement_date": DAY, "commission_percentage": "5.00",
            "traders": [{"trader": trader.id, "price_per_kg": "20.00", "grade": "A", "quantity_sold": "50"}]}, format="json")
        self.assertEqual(sale.status_code, 201, sale.content)
        settlement = sale.json()["farmer_breakdown"][0]["id"]
        paid = self.s.post(f"/api/v1/traders/farmer-settlements/{settlement}/pay/",
                           {"paid_amount": "300.00", "payment_method": "cash", "paid_date": DAY}, format="json")
        self.assertEqual(paid.status_code, 200, paid.content)
        farmer.refresh_from_db()
        self.assertFalse(farmer.is_verified)  # sold and paid without any login

        app = APIClient()
        phone = {"phone_number": "9844000055"}
        self.assertEqual(app.post("/api/v1/accounts/farmer/otp/request/", phone, format="json").status_code, 200)
        login = app.post("/api/v1/accounts/farmer/otp/verify/", {**phone, "otp": "1234", "device_id": "d1"}, format="json")
        self.assertEqual(login.status_code, 200, login.content)
        self.assertIn("access", login.json())

        app = self.client_for(farmer)
        crops = app.get("/api/v1/crops/get-crop/")
        self.assertEqual(crops.status_code, 200, crops.content)
        self.assertIn(f'"id":{crop_id},', crops.content.decode())
        sales = app.get(H + "farmer/sales/").json()
        self.assertEqual(sales["count"], 1, sales)
        self.assertEqual(app.get(H + "farmer/payments/summary/").status_code, 200)
        payments = app.get(H + "farmer/payments/").json()
        self.assertEqual(Decimal(str(payments["total_amount"])), Decimal("300"))
