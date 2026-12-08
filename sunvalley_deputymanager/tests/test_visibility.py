"""What the deputy manager can see across their SunValleys: cancelled bookings, the SunValley crop lists,
and each farmer's registration state (pending first login / active / deactivated)."""
import datetime

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import CustomUser, FarmerProfile
from common_testing.fixtures import NOW, build_sunvalley_world, freeze_time, make_user
from crops.models import CropMaster
from harvest.models import Harvest, HarvestCrop
from sunvalley_secretary.models import DeputyManagerProfile, SunValleyCrop

API = "/api/v1/deputy-manager/"
TOMORROW = timezone.localtime(NOW).date() + datetime.timedelta(days=1)


class DeputyVisibilityTests(TestCase):
    def setUp(self):
        freeze_time(self)
        self.w = build_sunvalley_world()
        self.deputy = make_user("+919811100060", "Deputy", CustomUser.DEPUTY_MANAGER)
        DeputyManagerProfile.objects.create(user=self.deputy).sunvalleys.add(self.w.sunvalley)
        self.client = APIClient()
        self.client.force_authenticate(self.deputy)

        # a farmer of another SunValley, with a cancelled booking and a crop on that SunValley's list
        self.outsider = make_user("+919811100061", "Outsider", CustomUser.FARMER)
        FarmerProfile.objects.create(user=self.outsider, sunvalley=self.w.other_sunvalley)
        SunValleyCrop.objects.create(sunvalley=self.w.other_sunvalley, crop_master=CropMaster.objects.create(name="Tomato"),
                                 local_name="Thakkali", added_by=self.w.other_admin)
        self.cancel(self.w.farmer, self.w.sunvalley, "Rain")
        self.cancel(self.outsider, self.w.other_sunvalley, "Sick")

    def cancel(self, farmer, sunvalley, reason):
        harvest = Harvest.objects.create(farmer=farmer, sunvalley=sunvalley, harvest_date=TOMORROW, status="cancelled")
        HarvestCrop.all_objects.create(harvest=harvest, crop=self.w.crop, grade="A", expected_quantity=10,
                                       booking_status="cancelled", cancelled_by=farmer, cancel_reason=reason,
                                       cancelled_at=NOW)

    # ---- cancelled bookings
    def test_cancelled_bookings_of_own_sunvalleys_only(self):
        r = self.client.get(API + "cancelled-bookings/")
        self.assertEqual(r.status_code, 200, r.content)
        days = r.json()["results"]
        self.assertEqual([(d["farmer_name"], d["sunvalley_name"]) for d in days], [("Farmer One", "Snapshot SunValley")])
        self.assertEqual(days[0]["crops"][0]["cancel_reason"], "Rain")
        self.assertEqual(days[0]["crops"][0]["cancelled_by"]["role"], "farmer")

    def test_cancelled_bookings_filters(self):
        self.assertEqual(self.client.get(API + "cancelled-bookings/", {"date": str(TOMORROW)}).json()["count"], 1)
        self.assertEqual(self.client.get(API + "cancelled-bookings/", {"date": "2026-01-01"}).json()["count"], 0)
        self.assertEqual(self.client.get(API + "cancelled-bookings/", {"sunvalley_id": self.w.sunvalley.id}).json()["count"], 1)
        self.assertEqual(self.client.get(API + "cancelled-bookings/", {"sunvalley_id": self.w.other_sunvalley.id}).status_code, 403)
        self.assertEqual(self.client.get(API + "cancelled-bookings/", {"sunvalley_id": "x"}).status_code, 400)

    def test_secretary_answer_unchanged(self):
        secretary = APIClient()
        secretary.force_authenticate(self.w.admin)
        day = secretary.get("/api/v1/harvest/admin/cancelled/").json()["results"][0]
        self.assertNotIn("sunvalley_name", day)

    # ---- SunValley crop lists
    def test_sunvalley_crop_lists(self):
        r = self.client.get(API + "sunvalley-crops/")
        self.assertEqual(r.status_code, 200, r.content)
        groups = r.json()
        self.assertEqual([g["sunvalley_name"] for g in groups], ["Snapshot SunValley"])  # not the other SunValley
        crop = groups[0]["crops"][0]
        self.assertEqual((crop["local_name"], crop["crop_master_name"], crop["variety_name"]), ("Nendran Vazha", "Banana", "Nendran"))
        self.assertIn("farmer_count", crop)

    def test_sunvalley_crop_lists_active_filter(self):
        SunValleyCrop.objects.filter(sunvalley=self.w.sunvalley).update(is_active=False)
        self.assertEqual(len(self.client.get(API + "sunvalley-crops/").json()[0]["crops"]), 1)
        self.assertEqual(self.client.get(API + "sunvalley-crops/", {"active": "true"}).json()[0]["crops"], [])

    # ---- registration state
    def test_registration_status_and_counts(self):
        CustomUser.objects.filter(pk=self.w.farmer.pk).update(needs_onboarding=True)   # registered by SunValley, no login yet
        CustomUser.objects.filter(pk=self.w.farmer2.pk).update(is_active=False)        # deactivated
        body = self.client.get(API + "farmers/").json()["results"]
        states = {f["farmer_name"]: f["registration_status"] for f in body["farmers"]}
        self.assertEqual(states, {"Farmer One": "pending_first_login", "Farmer Two": "inactive"})
        self.assertEqual(body["registration_counts"], {"pending_first_login": 1, "active": 0, "inactive": 1})

        pending = self.client.get(API + "farmers/", {"registration_status": "pending"}).json()["results"]
        self.assertEqual([f["farmer_name"] for f in pending["farmers"]], ["Farmer One"])
        self.assertEqual(pending["registration_counts"]["inactive"], 1)  # counts are before this filter

        CustomUser.objects.filter(pk=self.w.farmer.pk).update(needs_onboarding=False)  # first login done
        states = {f["farmer_name"]: f["registration_status"] for f in self.client.get(API + "farmers/").json()["results"]["farmers"]}
        self.assertEqual(states["Farmer One"], "active")

    # ---- the secretary's farmer list, for the deputy manager
    def test_sunvalley_farmers_same_rows_as_secretary(self):
        CustomUser.objects.filter(pk=self.w.farmer.pk).update(needs_onboarding=True, registered_by=self.w.admin)
        CustomUser.objects.filter(pk=self.w.farmer2.pk).update(is_active=False)
        secretary = APIClient()
        secretary.force_authenticate(self.w.admin)
        expected = secretary.get("/api/v1/sunvalley/secretary/farmers/", {"status": "all"}).json()

        rows = self.client.get(API + "sunvalley-farmers/", {"status": "all"}).json()
        self.assertEqual([{k: v for k, v in r.items() if k not in ("sunvalley_id", "sunvalley_name")} for r in rows], expected)
        self.assertEqual({r["sunvalley_name"] for r in rows}, {"Snapshot SunValley"})  # not the other SunValley's farmer
        states = {r["name"]: (r["status"], r["registered_by_secretary"]) for r in rows}
        self.assertEqual(states, {"Farmer One": ("pending_first_login", True), "Farmer Two": ("inactive", False)})

    def test_sunvalley_farmers_filters(self):
        CustomUser.objects.filter(pk=self.w.farmer.pk).update(needs_onboarding=True)
        CustomUser.objects.filter(pk=self.w.farmer2.pk).update(is_active=False)
        names = lambda **p: [r["name"] for r in self.client.get(API + "sunvalley-farmers/", p).json()]  # noqa: E731
        self.assertEqual(names(), ["Farmer One"])                      # default: active + pending
        self.assertEqual(names(status="pending"), ["Farmer One"])
        self.assertEqual(names(status="inactive"), ["Farmer Two"])
        self.assertEqual(names(status="all", q="Two"), ["Farmer Two"])
        self.assertEqual(self.client.get(API + "sunvalley-farmers/", {"sunvalley_id": self.w.other_sunvalley.id}).status_code, 403)

    # ---- who may call
    def test_other_roles_refused(self):
        for user in (self.w.admin, self.w.farmer):
            client = APIClient()
            client.force_authenticate(user)
            for path in ("cancelled-bookings/", "sunvalley-crops/", "sunvalley-farmers/"):
                self.assertEqual(client.get(API + path).status_code, 403, (user.name, path))

    def test_other_deputy_sees_only_theirs(self):
        other = make_user("+919811100062", "Other Deputy", CustomUser.DEPUTY_MANAGER)
        DeputyManagerProfile.objects.create(user=other).sunvalleys.add(self.w.other_sunvalley)
        client = APIClient()
        client.force_authenticate(other)
        days = client.get(API + "cancelled-bookings/").json()["results"]
        self.assertEqual([d["farmer_name"] for d in days], ["Outsider"])
        self.assertEqual([c["local_name"] for c in client.get(API + "sunvalley-crops/").json()[0]["crops"]], ["Thakkali"])


class DeputyHarvestSearchTests(TestCase):
    def setUp(self):
        freeze_time(self)
        self.w = build_sunvalley_world()
        deputy = make_user("+919811100070", "Deputy", CustomUser.DEPUTY_MANAGER)
        DeputyManagerProfile.objects.create(user=deputy).sunvalleys.add(self.w.sunvalley)
        self.client = APIClient()
        self.client.force_authenticate(deputy)
        for farmer in (self.w.farmer, self.w.farmer2):
            Harvest.objects.create(farmer=farmer, sunvalley=self.w.sunvalley, harvest_date=TOMORROW, status="submitted")

    def test_search_by_farmer_name_and_phone(self):
        def names(q):
            r = self.client.get(API + "harvests/", {"search": q})
            self.assertEqual(r.status_code, 200, r.content)
            return sorted(h["farmer_name"] for h in r.json()["results"])
        self.assertEqual(names("Two"), ["Farmer Two"])
        self.assertEqual(names("9822000002"), ["Farmer One"])
        self.assertEqual(names("Snapshot SunValley"), ["Farmer One", "Farmer Two"])
