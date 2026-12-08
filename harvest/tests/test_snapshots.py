"""
Recorded responses for every harvest endpoint (see common_testing/snapshot.py).

The whole season of one booking, the way the apps use it:
farmer books -> edits -> cancels one crop -> secretary lists / edits / verifies (lot created)
-> secretary quick entry for a walk-in farmer -> trader settlement + farmer payment
-> farmer sees sales and payments; secretary reports (forecast, summary, graph).
Clock frozen at Saturday 7 Nov 2026, 3 PM IST: only tomorrow (8 Nov) is open for booking.
"""
import datetime
from unittest import mock
from zoneinfo import ZoneInfo

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import CustomUser, FarmerProfile
from common_testing.fixtures import make_user
from common_testing.snapshot import SnapshotMixin
from crops.models import Crop, CropMaster, CropVariety
from harvest.models import HarvestCrop
from Traders.models import Trader
from sunvalley_secretary.models import SunValley, SunValleyAdmin, SunValleyCrop

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime.datetime(2026, 11, 7, 15, 0, tzinfo=IST)
TODAY, TOMORROW = "2026-11-07", "2026-11-08"
API = "/api/v1/harvest/"


class HarvestSnapshotTests(SnapshotMixin, TestCase):
    def setUp(self):
        for target, kwargs in (
            ("django.utils.timezone.now", {"return_value": NOW}),
            ("harvest.views.realtime.async_to_sync", {"return_value": lambda *a, **k: None}),
            ("Traders.views.farmer_settlement_views.async_to_sync", {"return_value": lambda *a, **k: None}),
            ("Traders.views.farmer_settlement_views.get_channel_layer", {}),
            ("notifications.harvest_triggers.send_notification_push", {}),
        ):
            patcher = mock.patch(target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.sunvalley = SunValley.objects.create(name="Harvest SunValley")
        self.other_sunvalley = SunValley.objects.create(name="Other SunValley")
        self.banana = CropMaster.objects.create(name="Banana")
        self.tomato = CropMaster.objects.create(name="Tomato")
        self.njali = CropVariety.objects.create(name="Njali poovan", crop_master=self.banana)
        self.list_njali = SunValleyCrop.objects.create(
            sunvalley=self.sunvalley, crop_master=self.banana, variety=self.njali, local_name="Njali poovan"
        )

        self.secretary = make_user("+919833000009", "Secretary", CustomUser.SUNVALLEY_ADMIN)
        SunValleyAdmin.objects.create(user=self.secretary, sunvalley=self.sunvalley)
        self.other_secretary = make_user("+919833000019", "Other Secretary", CustomUser.SUNVALLEY_ADMIN)
        SunValleyAdmin.objects.create(user=self.other_secretary, sunvalley=self.other_sunvalley)

        self.farmer = make_user("+919833000001", "Ravi", CustomUser.FARMER)
        FarmerProfile.objects.create(user=self.farmer, sunvalley=self.sunvalley)
        self.c_njali = Crop.objects.create(
            created_by=self.farmer, master_crop=self.banana, variety=self.njali, sunvalley_crop=self.list_njali
        )
        self.c_tomato = Crop.objects.create(created_by=self.farmer, master_crop=self.tomato)

        self.walk_in = make_user("+919833000002", "Walk-in Farmer", CustomUser.FARMER)
        FarmerProfile.objects.create(user=self.walk_in, sunvalley=self.sunvalley)
        Crop.objects.create(created_by=self.walk_in, master_crop=self.tomato)
        Crop.objects.create(created_by=self.walk_in, master_crop=self.banana, variety=self.njali, sunvalley_crop=self.list_njali)

        self.trader = Trader.objects.create(name="Trader One", phone_number="9833000100")
        self.trader.sunvalleys.add(self.sunvalley)

        self.farmer_api = self._client(self.farmer)
        self.sec_api = self._client(self.secretary)

    @staticmethod
    def _client(user=None):
        client = APIClient(raise_request_exception=False)
        if user is not None:
            client.force_authenticate(user)
        return client

    # Most harvest views list bookings and their crops without order_by (e.g. harvest.crops.all()),
    # so PostgreSQL may return them in any order. These lists are compared as sets: every value is
    # still checked exactly, only their order is not.
    UNORDERED = ("crops", "results", "remaining_crops", "<root>")

    def snap(self, name, response):
        self.assert_snapshot(name, response, unordered=self.UNORDERED)
        return response

    def book(self, client=None, **body):
        return (client or self.farmer_api).post(API + "farmer/submit/", {"harvest_date": TOMORROW, **body}, format="json")

    # ------------------------------------------------------------------ farmer booking
    def test_farmer_booking(self):
        f = self.farmer_api
        tomato = {"crop": self.tomato.id, "grade": "A", "expected_quantity": 5}
        self.snap("booking_options", f.get(API + "farmer/booking-options/"))
        self.snap("book_past", self.book(**{**tomato, "harvest_date": "2026-11-06"}))
        self.snap("book_today_closed", self.book(**{**tomato, "harvest_date": TODAY}))
        self.snap("book_day_after", self.book(**{**tomato, "harvest_date": "2026-11-09"}))
        self.snap("book_no_grade", self.book(crop=self.tomato.id, expected_quantity=10))
        self.snap("book_no_quantity", self.book(crop=self.tomato.id, grade="A"))
        self.snap("book_negative", self.book(crop=self.tomato.id, grade="A", expected_quantity=-5))
        self.snap("book_banana_no_bunches", self.book(crop=self.banana.id, crop_variety=self.njali.id, grade="A"))
        self.snap("book_unknown_crop_in_list", self.book(crops=[tomato, {"crop": 999999, "grade": "A", "expected_quantity": 5}]))
        booked = self.snap(
            "book_ok_list",
            self.book(crops=[tomato, {"crop": self.banana.id, "crop_variety": self.njali.id, "grade": "A", "bunch_count": 20}]),
        )
        hid = booked.json()["harvest_id"]
        tom, ban = HarvestCrop.objects.filter(harvest_id=hid).order_by("id")
        self.snap("book_second_same_day", self.book(crop=self.tomato.id, grade="B", expected_quantity=3))

        self.snap("farmer_list", f.get(API + "farmer/submit/"))
        self.snap("farmer_detail", f.get(API + f"farmer/submit/{hid}/"))
        self.snap("farmer_detail_missing", f.get(API + "farmer/submit/999999/"))
        self.snap(
            "farmer_edit_list",
            f.put(API + f"farmer/submit/{hid}/", {"crops": [{"harvest_crop_id": ban.id, "bunch_count": 25}]}, format="json"),
        )
        self.snap("farmer_edit_crop", f.put(API + f"farmer/submit/crop/{tom.id}/", {"expected_quantity": 45}, format="json"))
        self.snap("farmer_edit_crop_missing", f.put(API + "farmer/submit/crop/999999/", {"bunch_count": 5}, format="json"))
        self.snap(
            "farmer_cancel_one",
            f.post(API + f"farmer/submit/{hid}/cancel/", {"harvest_crop_id": tom.id, "reason": "rain"}, format="json"),
        )
        self.snap("farmer_cancel_again", f.post(API + f"farmer/submit/{hid}/cancel/", {"harvest_crop_id": tom.id}, format="json"))
        self.snap("farmer_list_after_cancel", f.get(API + "farmer/submit/"))
        self.snap("farmer_list_with_cancelled", f.get(API + "farmer/submit/", {"include_cancelled": "true"}))

        s = self.sec_api
        self.snap("sec_cancelled", s.get(API + "admin/cancelled/", {"date": TOMORROW}))
        self.snap("sec_cancelled_all", s.get(API + "admin/cancelled/"))
        self.snap("sec_cancelled_bad_date", s.get(API + "admin/cancelled/", {"date": "08-11-2026"}))
        self.snap("sec_updated", s.get(API + "admin/updated/", {"date": TOMORROW}))
        self.snap("sec_not_updated", s.get(API + "admin/not-updated/", {"date": TOMORROW}))
        self.snap("sec_crop_farmers", s.get(API + "admin/crop-farmers/", {"date": TOMORROW}))
        self.snap("sec_crop_farmers_filtered", s.get(API + "admin/crop-farmers/", {"date": TOMORROW, "crop_id": self.banana.id}))
        self.snap("sec_detail", s.get(API + f"admin/{hid}/"))
        self.snap("sec_detail_missing", s.get(API + "admin/999999/"))
        self.snap("sec_edit_grade", s.put(API + f"admin/{hid}/", {"crops": [{"harvest_crop_id": ban.id, "grade": "B"}]}, format="json"))
        self.snap("sec_edit_flat", s.put(API + f"admin/{hid}/", {"harvest_crop_id": ban.id, "grade": "A"}, format="json"))
        self.snap(
            "sec_edit_for_farmer",
            s.put(API + f"farmer/submit/crop/{ban.id}/", {"bunch_count": 22}, format="json", HTTP_X_FARMER_ID=str(self.farmer.id)),
        )
        for name, path in (("forecast", "admin/harvest-forecast/"), ("summary", "admin/summary/"), ("graph", "graph/")):
            self.snap(f"sec_{name}_booked", s.get(API + path, {"date": TOMORROW}))

        # verify: cancelled crop refused, banana accepted (lot + stock created), second verify refused
        self.snap(
            "verify_cancelled_crop",
            s.post(API + f"admin/verify/{hid}/", {"crops": [{"harvest_crop_id": tom.id, "submitted_quantity": 5}]}, format="json"),
        )
        verify_body = {"crops": [{"harvest_crop_id": ban.id, "actual_quantity": 230, "bunch_count": 20, "cut_type": "1.5", "grade": "A"}]}
        self.snap("verify_ok", s.post(API + f"admin/verify/{hid}/", verify_body, format="json"))
        self.snap("verify_again", s.post(API + f"admin/verify/{hid}/", verify_body, format="json"))
        self.snap("verify_missing", s.post(API + "admin/verify/999999/", verify_body, format="json"))
        self.snap("farmer_cancel_verified", f.post(API + f"farmer/submit/{hid}/cancel/", {"harvest_crop_id": ban.id}, format="json"))
        self.snap("sec_detail_verified", s.get(API + f"admin/{hid}/"))
        self.snap(
            "sec_edit_verified",
            s.put(
                API + f"admin/{hid}/",
                {"crops": [{"harvest_crop_id": ban.id, "actual_quantity": 530, "bunch_count": 65, "cut_type": "1.5", "grade": "A"}]},
                format="json",
            ),
        )
        self.snap("sec_updated_verified", s.get(API + "admin/updated/", {"date": TOMORROW}))
        for name, path in (("forecast", "admin/harvest-forecast/"), ("summary", "admin/summary/"), ("graph", "graph/")):
            self.snap(f"sec_{name}_verified", s.get(API + path, {"date": TOMORROW}))
        self.snap("sec_summary_filtered", s.get(API + "admin/summary/", {"date": TOMORROW, "crop_id": self.banana.id, "farmer_id": self.farmer.id}))
        self.snap("sec_graph_filtered", s.get(API + "graph/", {"date": TOMORROW, "crop_id": self.banana.id, "farmer_id": self.farmer.id}))
        self.snap("sec_forecast_no_date", s.get(API + "admin/harvest-forecast/"))
        self.snap("sec_summary_no_date", s.get(API + "admin/summary/"))
        self.snap("sec_graph_no_date", s.get(API + "graph/"))

        # sell the banana lot and pay the farmer, then the farmer's money screens
        settlement = s.post(
            "/api/v1/traders/settlements/",
            {"crop": self.banana.id, "settlement_date": TOMORROW, "commission_percentage": "5.00",
             "traders": [{"trader": self.trader.id, "price_per_kg": "40.00", "grade": "A",
                          "variety": self.njali.id, "quantity_sold": "150"}]},
            format="json",
        )
        self.assertEqual(settlement.status_code, 201, settlement.content)
        fs_id = settlement.json()["farmer_breakdown"][0]["id"]
        paid = s.post(
            f"/api/v1/traders/farmer-settlements/{fs_id}/pay/",
            {"paid_amount": "800.00", "payment_method": "cash", "paid_date": TOMORROW}, format="json",
        )
        self.assertEqual(paid.status_code, 200, paid.content)
        self.snap("farmer_sales", f.get(API + "farmer/sales/"))
        self.snap("farmer_sales_paid", f.get(API + "farmer/sales/", {"status": "paid"}))
        self.snap("farmer_sales_bad_status", f.get(API + "farmer/sales/", {"status": "nope"}))
        self.snap("farmer_sales_settlement_lines", f.get(API + "farmer/sales/", {"line_type": "settlement"}))
        self.snap("farmer_sales_range", f.get(API + "farmer/sales/", {"from": TOMORROW, "to": TOMORROW}))
        self.snap("farmer_sales_bad_from", f.get(API + "farmer/sales/", {"from": "8-11-2026"}))
        self.snap("farmer_payment_summary", f.get(API + "farmer/payments/summary/"))
        self.snap("farmer_payments", f.get(API + "farmer/payments/"))
        self.snap("farmer_payments_cash", f.get(API + "farmer/payments/", {"method": "cash"}))
        self.snap("farmer_payments_upi", f.get(API + "farmer/payments/", {"method": "upi"}))
        self.snap("sec_farmer_sales", s.get(API + "farmer/sales/", HTTP_X_FARMER_ID=str(self.farmer.id)))
        self.snap("sec_summary_sold", s.get(API + "admin/summary/", {"date": TOMORROW}))

    def test_cancel_all_and_delete(self):
        f = self.farmer_api
        hid = self.book(crops=[
            {"crop": self.tomato.id, "grade": "A", "expected_quantity": 5},
            {"crop": self.banana.id, "crop_variety": self.njali.id, "grade": "A", "bunch_count": 10},
        ]).json()["harvest_id"]
        tom, ban = HarvestCrop.objects.filter(harvest_id=hid).order_by("id")
        self.snap("delete_one_crop", f.delete(API + f"farmer/submit/{hid}/", {"harvest_crop_id": tom.id}, format="json"))
        self.snap("cancel_all", f.post(API + f"farmer/submit/{hid}/cancel/", {}, format="json"))
        self.snap("list_after_cancel_all", f.get(API + "farmer/submit/"))
        self.snap("sec_not_updated_after_cancel", self.sec_api.get(API + "admin/not-updated/", {"date": TOMORROW}))
        hid2 = self.book(crop=self.tomato.id, grade="C", expected_quantity=7).json()["harvest_id"]
        self.snap("delete_whole_booking", f.delete(API + f"farmer/submit/{hid2}/"))
        self.snap("sec_delete_missing", self.sec_api.delete(API + "admin/999999/", {"harvest_crop_id": 1}, format="json"))

    # ------------------------------------------------------------------ secretary quick entry (walk-in farmer)
    def test_quick_entry(self):
        SunValleyCrop.objects.create(sunvalley=self.sunvalley, crop_master=self.tomato)  # quick entry takes only list crops
        s = self.sec_api
        url = API + "admin/offline-submit/"
        body = {"farmer_id": self.walk_in.id, "harvest_date": TODAY, "crops": [
            {"sunvalley_crop": self.list_njali.id, "grade": "A", "bunch_count": 20, "cut_type": "1.5", "submitted_quantity": 250},
            {"crop": self.tomato.id, "grade": "B", "submitted_quantity": 40},
        ]}
        self.snap("quick_missing_farmer", s.post(url, {**body, "farmer_id": None}, format="json"))
        self.snap("quick_empty_crops", s.post(url, {**body, "crops": []}, format="json"))
        created = self.snap("quick_ok", s.post(url, body, format="json"))
        # the stock entries and lots a quick entry creates are only visible in inventory
        self.snap("quick_stock_filter", s.get("/api/v1/inventory/filter/", {"date": TODAY}))
        self.snap("quick_stock_by_date", s.get("/api/v1/inventory/stock-by-date/", {"date": TODAY}))
        self.snap("quick_lots", s.get("/api/v1/inventory/lots/"))
        ban_id, tom_id = (c["harvest_crop_id"] for c in created.json()["crops"])
        self.snap("quick_list", s.get(url, {"date": TODAY}))
        self.snap("quick_list_other_day", s.get(url, {"date": "2026-11-06"}))
        self.snap("quick_list_bad_date", s.get(url, {"date": "7-11-2026"}))
        self.snap("quick_list_farmer", s.get(url, {"date": TODAY, "farmer_id": self.walk_in.id}))
        self.snap(
            "quick_edit",
            s.put(url, {"crops": [
                {"harvest_crop_id": ban_id, "submitted_quantity": 300, "bunch_count": 20, "cut_type": "1.5", "grade": "B"},
                {"harvest_crop_id": tom_id, "submitted_quantity": 55},
            ]}, format="json"),
        )
        self.snap("quick_edit_missing", s.put(url, {"crops": [{"harvest_crop_id": 999999, "submitted_quantity": 1}]}, format="json"))
        self.snap("quick_delete_tomato", s.delete(url, {"harvest_crop_id": tom_id}, format="json"))
        self.snap("quick_delete_missing", s.delete(url, {"harvest_crop_id": 999999}, format="json"))
        self.snap("quick_list_after_delete", s.get(url, {"date": TODAY}))
        self.snap("quick_summary", s.get(API + "admin/summary/", {"date": TODAY}))
        # Another SunValley's secretary entering for this SunValley's farmer: refused (400), nothing saved
        self.snap("quick_other_sunvalley_farmer", self.other_secretary_post(url, {**body, "harvest_date": "2026-11-06"}))

    def test_quick_entry_errors(self):
        """Every early exit of the quick entry, and the organization admin path (no stock / lots)."""
        from organizations.models import Organization, OrganizationAdminProfile

        SunValleyCrop.objects.create(sunvalley=self.sunvalley, crop_master=self.tomato)
        s, url = self.sec_api, API + "admin/offline-submit/"
        base = {"farmer_id": self.walk_in.id, "harvest_date": TODAY}
        tomato = {"crop": self.tomato.id, "grade": "A", "submitted_quantity": 10}
        self.snap("quick_err_invalid_farmer", s.post(url, {**base, "farmer_id": 999999, "crops": [tomato]}, format="json"))
        self.snap("quick_err_as_farmer", self.farmer_api.post(url, {**base, "crops": [tomato]}, format="json"))
        self.snap("quick_err_no_crop", s.post(url, {**base, "crops": [{"grade": "A", "submitted_quantity": 5}]}, format="json"))
        other_master = CropMaster.objects.create(name="Ginger")
        self.snap("quick_err_not_registered", s.post(url, {**base, "crops": [{"crop": other_master.id, "grade": "A", "submitted_quantity": 5}]}, format="json"))
        tomato_variety = CropVariety.objects.create(name="Cherry", crop_master=self.tomato)
        self.snap("quick_err_banana_variety", s.post(url, {**base, "crops": [
            tomato, {"crop": self.banana.id, "crop_variety": tomato_variety.id, "grade": "A", "bunch_count": 2, "cut_type": "1", "submitted_quantity": 30}]},
            format="json"))
        self.snap("quick_err_normal_variety", s.post(url, {**base, "crops": [{"crop": self.tomato.id, "crop_variety": self.njali.id, "grade": "A", "submitted_quantity": 5}]}, format="json"))
        self.snap("quick_err_list_after", s.get(url, {"date": TODAY}))
        self.snap("quick_err_bad_list_crop", s.post(url, {**base, "crops": [{"sunvalley_crop": 999999, "grade": "A", "submitted_quantity": 5}]}, format="json"))

        org = Organization.objects.create(name="Harvest Org", code="HORG")
        org_admin = make_user("+919833000030", "Org Admin", CustomUser.ORGANIZATION_ADMIN)
        OrganizationAdminProfile.objects.create(user=org_admin, organization=org)
        self.snap("quick_org_admin", self._client(org_admin).post(url, {**base, "harvest_date": "2026-11-05", "crops": [
            tomato, {"crop": self.banana.id, "crop_variety": self.njali.id, "grade": "B", "bunch_count": 4, "cut_type": "1.5", "submitted_quantity": 50}]},
            format="json"))

    def test_verify_branches(self):
        """Every branch of VerifyHarvestView.post, with the stock / lots it creates."""
        from harvest.models import Harvest
        from organizations.models import Organization, OrganizationAdminProfile

        s = self.sec_api
        hid = self.book(crops=[
            {"crop": self.tomato.id, "grade": "A", "expected_quantity": 30},
            {"crop": self.banana.id, "crop_variety": self.njali.id, "grade": "A", "bunch_count": 10},
        ]).json()["harvest_id"]
        tom, ban = HarvestCrop.objects.filter(harvest_id=hid).order_by("id")
        url = API + f"admin/verify/{hid}/"
        self.snap("verify_no_crops", s.post(url, {"crops": []}, format="json"))
        self.snap("verify_banana_no_actual", s.post(url, {"crops": [{"harvest_crop_id": ban.id, "bunch_count": 10, "cut_type": "1"}]}, format="json"))
        self.snap("verify_banana_no_bunch", s.post(url, {"crops": [{"harvest_crop_id": ban.id, "actual_quantity": 120, "cut_type": "1"}]}, format="json"))
        self.snap("verify_banana_no_cut", s.post(url, {"crops": [{"harvest_crop_id": ban.id, "actual_quantity": 120, "bunch_count": 10}]}, format="json"))
        self.snap("verify_normal_no_qty", s.post(url, {"crops": [{"harvest_crop_id": tom.id}]}, format="json"))
        self.snap("verify_normal", s.post(url, {"crops": [{"harvest_crop_id": tom.id, "submitted_quantity": 28.5, "grade": "B"}]}, format="json"))
        self.snap("verify_detail_half", s.get(API + f"admin/{hid}/"))
        self.snap("verify_banana_last", s.post(url, {"crops": [
            {"harvest_crop_id": ban.id, "actual_quantity": "120.5", "bunch_count": 10, "cut_type": "1.5"}]}, format="json"))
        self.snap("verify_detail_done", s.get(API + f"admin/{hid}/"))
        self.snap("verify_stock_filter", s.get("/api/v1/inventory/filter/", {"date": TOMORROW}))
        self.snap("verify_lots", s.get("/api/v1/inventory/lots/"))
        self.snap("verify_farmer_notifications", self.farmer_api.get("/api/v1/notifications/"))

        org = Organization.objects.create(name="Verify Org", code="VORG")
        org_admin = make_user("+919833000040", "Org Admin", CustomUser.ORGANIZATION_ADMIN)
        OrganizationAdminProfile.objects.create(user=org_admin, organization=org)
        org_harvest = Harvest.objects.create(farmer=self.walk_in, organization=org, harvest_date="2026-11-08", status="submitted")
        org_crop = HarvestCrop.objects.create(
            harvest=org_harvest, crop=Crop.objects.filter(created_by=self.walk_in, master_crop=self.tomato).first(),
            grade="A", expected_quantity=10,
        )
        self.snap("verify_org_harvest", self._client(org_admin).post(
            API + f"admin/verify/{org_harvest.id}/", {"crops": [{"harvest_crop_id": org_crop.id, "submitted_quantity": 9}]}, format="json"))
        self.snap("verify_org_stock_unchanged", s.get("/api/v1/inventory/filter/", {"date": TOMORROW}))

    def other_secretary_post(self, url, body):
        return self._client(self.other_secretary).post(url, body, format="json")

    # ------------------------------------------------------------------ access
    def test_access(self):
        anon = self._client()
        for name, path in (("submit", "farmer/submit/"), ("options", "farmer/booking-options/"),
                           ("updated", "admin/updated/"), ("graph", "graph/")):
            self.snap(f"anon_{name}", anon.get(API + path))
        f = self.farmer_api
        for name, path in (("updated", "admin/updated/"), ("not_updated", "admin/not-updated/"),
                           ("cancelled", "admin/cancelled/"), ("forecast", "admin/harvest-forecast/"),
                           ("summary", "admin/summary/"), ("crop_farmers", "admin/crop-farmers/"),
                           ("quick_list", "admin/offline-submit/"), ("graph", "graph/")):
            self.snap(f"farmer_as_admin_{name}", f.get(API + path, {"date": TOMORROW}))
        hid = self.book(crop=self.tomato.id, grade="A", expected_quantity=5).json()["harvest_id"]
        other = self._client(self.other_secretary)
        self.snap("other_sunvalley_detail", other.get(API + f"admin/{hid}/"))
        self.snap("other_sunvalley_verify", other.post(API + f"admin/verify/{hid}/", {"crops": []}, format="json"))
        self.snap("other_sunvalley_updated", other.get(API + "admin/updated/", {"date": TOMORROW}))
        self.snap("sec_options_no_header", self.sec_api.get(API + "farmer/booking-options/"))
        self.snap("sec_list_for_farmer", self.sec_api.get(API + "farmer/submit/", HTTP_X_FARMER_ID=str(self.farmer.id)))
        walk_in_api = self._client(self.walk_in)
        self.snap("walk_in_cannot_see_other", walk_in_api.get(API + f"farmer/submit/{hid}/"))
