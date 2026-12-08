"""
Nendran idiv (dropped bananas, weight only) and Nendrapazham (ripe, bunches or weight):
"types" of Nendran on the SunValley list, each with its own "Counted by".

Setup like the user's SunValley list: Banana with varieties Nendran, Nendran idiv, Nendrapazham, Njali poovan.
  Nendran       counted by bunch   (main crop)
  Nendran idiv  type of Nendran, counted by weight
  Nendrapazham  type of Nendran, counted by either
  Njali poovan  no setting (old rule: banana -> bunch)

Run: python manage.py test harvest.tests.test_nendran_types
Clock frozen at Saturday 7 Nov 2026, 3 PM IST: only 8 Nov is open for booking.
"""
import datetime
from decimal import Decimal
from unittest import mock
from zoneinfo import ZoneInfo

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import CustomUser, FarmerProfile
from crops.models import Crop, CropMaster, CropVariety
from harvest.models import HarvestCrop
from inventory.models import Lot
from sunvalley_secretary.models import SunValley, SunValleyAdmin, SunValleyCrop

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime.datetime(2026, 11, 7, 15, 0, tzinfo=IST)
TOMORROW = "2026-11-08"
H = "/api/v1/harvest/"


def make_user(phone, name, user_type):
    user = CustomUser.objects.create_user(phone_number=phone, password="1234", name=name, user_type=user_type)
    user.is_verified = True
    user.save()
    return user


class NendranTypesBase(TestCase):
    def setUp(self):
        for target, kwargs in (
            ("django.utils.timezone.now", {"return_value": NOW}),
            ("harvest.views.realtime.async_to_sync", {"return_value": lambda *a, **k: None}),
            ("notifications.harvest_triggers.notify_admins_harvest_submitted", {}),
            ("notifications.harvest_triggers.notify_farmer_harvest_verified", {}),
        ):
            patcher = mock.patch(target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.sunvalley = SunValley.objects.create(name="Nendran SunValley")
        self.other_sunvalley = SunValley.objects.create(name="Other SunValley")
        self.banana = CropMaster.objects.create(name="Banana")
        self.tomato = CropMaster.objects.create(name="Tomato")
        v = lambda name: CropVariety.objects.create(name=name, crop_master=self.banana)  # noqa: E731
        self.v_nendran, self.v_idiv, self.v_pazham, self.v_njali = (
            v("Nendran"), v("Nendran idiv"), v("Nendrapazham"), v("Njalipoovan")
        )
        item = lambda variety, name, **kw: SunValleyCrop.objects.create(  # noqa: E731
            sunvalley=self.sunvalley, crop_master=self.banana, variety=variety, local_name=name, **kw
        )
        self.nendran = item(self.v_nendran, "Nendran", quantity_mode="bunch")
        self.idiv = item(self.v_idiv, "Nendran idiv", parent=self.nendran, quantity_mode="weight")
        self.pazham = item(self.v_pazham, "Nendrapazham", parent=self.nendran, quantity_mode="either")
        self.njali = item(self.v_njali, "Njali poovan")

        self.secretary = make_user("+919844000009", "Secretary", CustomUser.SUNVALLEY_ADMIN)
        SunValleyAdmin.objects.create(user=self.secretary, sunvalley=self.sunvalley)
        self.farmer = make_user("+919844000001", "Ravi", CustomUser.FARMER)
        FarmerProfile.objects.create(user=self.farmer, sunvalley=self.sunvalley)
        # the farmer registered Nendran (main crop) and Njali poovan from the list, plus Robusta-like "Banana"
        self.c_nendran = Crop.objects.create(
            created_by=self.farmer, master_crop=self.banana, variety=self.v_nendran, sunvalley_crop=self.nendran
        )
        self.c_njali = Crop.objects.create(
            created_by=self.farmer, master_crop=self.banana, variety=self.v_njali, sunvalley_crop=self.njali
        )

        self.f = self.client_for(self.farmer)
        self.s = self.client_for(self.secretary)

    @staticmethod
    def client_for(user):
        client = APIClient(raise_request_exception=False)
        client.force_authenticate(user)
        return client

    def book(self, **item):
        return self.f.post(H + "farmer/submit/", {"harvest_date": TOMORROW, "grade": "A", **item}, format="json")


class SecretaryListTests(NendranTypesBase):
    URL = "/api/v1/sunvalley/secretary/crops/"

    def test_list_shows_type_of_and_counted_by(self):
        r = self.s.get(self.URL)
        self.assertEqual(r.status_code, 200, r.content)
        rows = r.json()["results"] if isinstance(r.json(), dict) else r.json()
        by_name = {row["local_name"]: row for row in rows}
        self.assertEqual(by_name["Nendran idiv"]["type_of"], self.nendran.id)
        self.assertEqual(by_name["Nendran idiv"]["type_of_name"], "Nendran")
        self.assertEqual(by_name["Nendran idiv"]["counted_by"], "weight")
        self.assertEqual(by_name["Njali poovan"]["quantity_mode"], "")
        self.assertEqual(by_name["Njali poovan"]["counted_by"], "bunch")  # old rule
        self.assertEqual([t["local_name"] for t in by_name["Nendran"]["types"]], ["Nendran idiv", "Nendrapazham"])

    def test_set_type_of_and_counted_by(self):
        self.idiv.parent, self.idiv.quantity_mode = None, ""
        self.idiv.save()
        r = self.s.patch(self.URL + f"{self.idiv.id}/", {"type_of": self.nendran.id, "quantity_mode": "weight"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.idiv.refresh_from_db()
        self.assertEqual((self.idiv.parent_id, self.idiv.quantity_mode), (self.nendran.id, "weight"))
        # clear it again
        r = self.s.patch(self.URL + f"{self.idiv.id}/", {"type_of": None, "quantity_mode": ""}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.idiv.refresh_from_db()
        self.assertEqual((self.idiv.parent_id, self.idiv.quantity_mode), (None, ""))

    def test_bad_type_of(self):
        url = self.URL + f"{self.pazham.id}/"
        self.assertEqual(self.s.patch(url, {"type_of": self.idiv.id}, format="json").status_code, 400)  # type of a type
        self.assertEqual(self.s.patch(self.URL + f"{self.nendran.id}/", {"type_of": self.njali.id}, format="json").status_code, 400)  # has types
        self.assertEqual(self.s.patch(url, {"type_of": self.pazham.id}, format="json").status_code, 400)  # itself
        tomato = SunValleyCrop.objects.create(sunvalley=self.sunvalley, crop_master=self.tomato, local_name="Tomato")
        r = self.s.patch(self.URL + f"{tomato.id}/", {"type_of": self.nendran.id}, format="json")
        self.assertEqual(r.status_code, 400)  # another crop master
        self.assertEqual(self.s.patch(url, {"quantity_mode": "litres"}, format="json").status_code, 400)
        foreign = SunValleyCrop.objects.create(sunvalley=self.other_sunvalley, crop_master=self.banana, variety=self.v_nendran)
        self.assertEqual(self.s.patch(url, {"type_of": foreign.id}, format="json").status_code, 400)


class FarmerRegistrationTests(NendranTypesBase):
    def test_list_hides_types_and_shows_them_under_nendran(self):
        r = self.f.get("/api/v1/crops/farmer/sunvalley-crops/")
        self.assertEqual(r.status_code, 200, r.content)
        names = [row["local_name"] for row in r.json()["sunvalley_crops"]]
        self.assertNotIn("Nendran idiv", names)
        self.assertNotIn("Nendrapazham", names)
        nendran = next(row for row in r.json()["sunvalley_crops"] if row["local_name"] == "Nendran")
        self.assertEqual(
            [(t["local_name"], t["counted_by"]) for t in nendran["types"]],
            [("Nendran idiv", "weight"), ("Nendrapazham", "either")],
        )

    def test_type_cannot_be_registered(self):
        r = self.f.post("/api/v1/crops/farmer/crops/register/", {"sunvalley_crop": self.idiv.id}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("is a type of Nendran", str(r.json()))
        r = self.f.post(
            "/api/v1/crops/farmer/crops/register/", {"master_crop": self.banana.id, "variety": self.v_pazham.id}, format="json"
        )
        self.assertEqual(r.status_code, 400)
        self.assertIn("Register Nendran", str(r.json()))


class BookingTests(NendranTypesBase):
    def test_booking_options_show_types(self):
        r = self.f.get(H + "farmer/booking-options/")
        self.assertEqual(r.status_code, 200, r.content)
        nendran = next(c for c in r.json()["crops"] if c["local_name"] == "Nendran")
        self.assertEqual(nendran["quantity_mode"], "bunch")
        self.assertEqual(
            [(t["local_name"], t["quantity_mode"], t["quantity_fields"]) for t in nendran["types"]],
            [
                ("Nendran", "bunch", ["bunch_count"]),
                ("Nendran idiv", "weight", ["expected_quantity"]),
                ("Nendrapazham", "either", ["bunch_count", "expected_quantity"]),
            ],
        )
        njali = next(c for c in r.json()["crops"] if c["local_name"] == "Njali poovan")
        self.assertEqual((njali["type"], njali["quantity_field"], njali["types"]), ("banana", "bunch_count", []))

    def test_idiv_by_weight(self):
        r = self.book(sunvalley_crop=self.idiv.id, expected_quantity=50)
        self.assertIn(r.status_code, (200, 201), r.content)
        hc = HarvestCrop.objects.get()
        self.assertEqual((hc.crop_id, hc.crop_variety_id), (self.c_nendran.id, self.v_idiv.id))
        self.assertEqual((hc.expected_quantity, hc.bunch_count), (Decimal("50.00"), None))

    def test_idiv_refuses_bunches_and_empty(self):
        r = self.book(sunvalley_crop=self.idiv.id, bunch_count=10)
        self.assertEqual(r.status_code, 400)
        self.assertIn("booked by weight", r.json()["error"])
        r = self.book(sunvalley_crop=self.idiv.id)
        self.assertEqual(r.json()["error"], "expected_quantity is required for Nendran idiv")
        self.assertFalse(HarvestCrop.objects.exists())

    def test_pazham_either_way(self):
        self.assertIn(self.book(sunvalley_crop=self.pazham.id, bunch_count=12).status_code, (200, 201))
        r = self.book(sunvalley_crop=self.pazham.id)
        self.assertEqual(r.status_code, 400)
        self.assertIn("bunch_count (bunches) or expected_quantity (kg)", r.json()["error"])

    def test_old_app_crop_and_variety(self):
        r = self.book(crop=self.banana.id, crop_variety=self.v_idiv.id, expected_quantity=20)
        self.assertIn(r.status_code, (200, 201), r.content)
        self.assertEqual(HarvestCrop.objects.get().crop_id, self.c_nendran.id)

    def test_nendran_and_njali_rules(self):
        self.assertEqual(self.book(sunvalley_crop=self.nendran.id).json()["error"], "bunch_count is required for Nendran")
        # Njali poovan has no setting: exactly the old message
        self.assertEqual(self.book(sunvalley_crop=self.njali.id).json()["error"], "bunch_count is required for banana")

    def test_idiv_needs_nendran_registered(self):
        self.c_nendran.delete()
        r = self.book(sunvalley_crop=self.idiv.id, expected_quantity=50)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"], "Register Nendran first, then book Nendran idiv")

    def test_same_day_nendran_and_idiv(self):
        r = self.f.post(
            H + "farmer/submit/",
            {"harvest_date": TOMORROW, "crops": [
                {"sunvalley_crop": self.nendran.id, "grade": "A", "bunch_count": 40},
                {"sunvalley_crop": self.idiv.id, "grade": "A", "expected_quantity": 30},
            ]},
            format="json",
        )
        self.assertIn(r.status_code, (200, 201), r.content)
        self.assertEqual(
            sorted(HarvestCrop.objects.values_list("crop_variety__name", flat=True)), ["Nendran", "Nendran idiv"]
        )

    def test_switch_type_on_edit(self):
        self.book(sunvalley_crop=self.nendran.id, bunch_count=40)
        hc = HarvestCrop.objects.get()
        r = self.f.put(
            H + f"farmer/submit/{hc.harvest_id}/",
            {"crops": [{"harvest_crop_id": hc.id, "sunvalley_crop": self.idiv.id, "expected_quantity": 55}]},
            format="json",
        )
        self.assertEqual(r.status_code, 200, r.content)
        hc.refresh_from_db()
        self.assertEqual((hc.crop_variety_id, hc.bunch_count, hc.expected_quantity), (self.v_idiv.id, None, Decimal("55.00")))
        # switching to idiv without kg is refused
        self.book(sunvalley_crop=self.pazham.id, bunch_count=5)
        hc2 = HarvestCrop.objects.get(crop_variety=self.v_pazham)
        r = self.f.put(
            H + f"farmer/submit/{hc2.harvest_id}/",
            {"crops": [{"harvest_crop_id": hc2.id, "sunvalley_crop": self.idiv.id}]},
            format="json",
        )
        self.assertEqual(r.status_code, 400)

    def test_detail_fields(self):
        self.book(sunvalley_crop=self.idiv.id, expected_quantity=50)
        self.book(sunvalley_crop=self.pazham.id, bunch_count=8)
        hid = HarvestCrop.objects.first().harvest_id
        crops = {c["local_name"]: c for c in self.f.get(H + f"farmer/submit/{hid}/").json()["crops"]}
        idiv, pazham = crops["Nendran idiv"], crops["Nendrapazham"]
        self.assertEqual((idiv["type"], idiv["quantity_mode"], idiv["counted_by"], idiv["type_of"]), ("normal", "weight", "weight", "Nendran"))
        self.assertEqual((pazham["type"], pazham["quantity_mode"], pazham["counted_by"]), ("banana", "either", "bunch"))


class VerifyAndQuickEntryTests(NendranTypesBase):
    def booked(self, **item):
        self.book(**item)
        return HarvestCrop.objects.order_by("-id").first()

    def verify(self, hc, **body):
        return self.s.post(H + f"admin/verify/{hc.harvest_id}/", {"crops": [{"harvest_crop_id": hc.id, **body}]}, format="json")

    def test_idiv_verified_by_weight(self):
        hc = self.booked(sunvalley_crop=self.idiv.id, expected_quantity=50)
        r = self.verify(hc)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"], f"submitted_quantity required for crop {hc.id}")
        r = self.verify(hc, submitted_quantity=47.5)
        self.assertEqual(r.status_code, 200, r.content)
        row = r.json()["crops"][0]
        self.assertEqual((row["counted_by"], row["calculated_kg"], row["local_name"]), ("weight", 47.5, "Nendran idiv"))
        lot = Lot.objects.get(harvest_crop=hc)
        self.assertEqual((lot.variety_id, lot.total_quantity), (self.v_idiv.id, Decimal("47.50")))

    def test_pazham_bunches_or_loose(self):
        hc = self.booked(sunvalley_crop=self.pazham.id, bunch_count=10)
        r = self.verify(hc, bunch_count=10, cut_type="1.5", actual_quantity=120)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["crops"][0]["counted_by"], r.json()["crops"][0]["calculated_kg"]), ("bunch", 105.0))
        self.assertEqual(Lot.objects.get(harvest_crop=hc).total_quantity, Decimal("105.00"))

        # next day it came loose, though booked as bunches
        HarvestCrop.objects.all().delete()
        hc = self.booked(sunvalley_crop=self.pazham.id, bunch_count=10)
        self.assertEqual(self.verify(hc).status_code, 400)
        r = self.verify(hc, submitted_quantity=80)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["crops"][0]["counted_by"], r.json()["crops"][0]["calculated_kg"]), ("weight", 80.0))
        detail = self.s.get(H + f"admin/{hc.harvest_id}/").json()["crops"][0]
        self.assertEqual((detail["counted_by"], detail["type"], detail["calculated_kg"]), ("weight", "normal", 80.0))

    def test_nendran_still_needs_bunches(self):
        hc = self.booked(sunvalley_crop=self.nendran.id, bunch_count=10)
        r = self.verify(hc, submitted_quantity=100)
        self.assertEqual(r.json()["error"], f"actual_quantity required for crop {hc.id}")

    def test_quick_entry(self):
        r = self.s.post(H + "admin/offline-submit/", {
            "farmer_id": self.farmer.id, "harvest_date": "2026-11-07",
            "crops": [
                {"sunvalley_crop": self.idiv.id, "grade": "A", "submitted_quantity": 30},
                {"sunvalley_crop": self.pazham.id, "grade": "A", "bunch_count": 4, "cut_type": "1.5", "submitted_quantity": 60},
                {"sunvalley_crop": self.nendran.id, "grade": "A", "bunch_count": 10, "cut_type": "1.3", "submitted_quantity": 150},
            ],
        }, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        rows = {row["local_name"]: row for row in r.json()["crops"]}
        self.assertEqual((rows["Nendran idiv"]["counted_by"], rows["Nendran idiv"]["calculated_kg"]), ("weight", 30.0))
        self.assertEqual((rows["Nendrapazham"]["counted_by"], rows["Nendrapazham"]["calculated_kg"]), ("bunch", 54.0))
        self.assertEqual(rows["Nendran"]["calculated_kg"], 137.0)
        self.assertEqual(
            sorted(Lot.objects.values_list("variety__name", "total_quantity")),
            [("Nendran", Decimal("137.00")), ("Nendran idiv", Decimal("30.00")), ("Nendrapazham", Decimal("54.00"))],
        )
        # every row is on the farmer's Nendran crop
        self.assertEqual(set(HarvestCrop.objects.values_list("crop_id", flat=True)), {self.c_nendran.id})

        # quick entry edit of the idiv row: kg as is, no cut
        idiv = HarvestCrop.objects.get(crop_variety=self.v_idiv)
        r = self.s.put(H + "admin/offline-submit/", {"harvest_crop_id": idiv.id, "submitted_quantity": 33}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Lot.objects.get(harvest_crop=idiv).total_quantity, Decimal("33.00"))
