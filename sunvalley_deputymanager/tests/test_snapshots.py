"""
Recorded responses for every /api/v1/deputy-manager/ endpoint (see common_testing/snapshot.py).

Data is created through the apps' own APIs: secretary quick entry (harvest -> lots + stock),
trader settlement, farmer payment, trader payment. Then every deputy report is read with
the period filters the app uses. Clock frozen at common_testing.fixtures.NOW (20 Jan 2026).
"""
from unittest import mock

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import CustomUser
from common_testing.fixtures import build_sunvalley_world, freeze_time, make_user
from common_testing.snapshot import SnapshotMixin
from sunvalley_secretary.models import DeputyManagerProfile, SunValleyCrop

API = "/api/v1/deputy-manager/"
DAY = "2026-01-20"  # quick entry is for today

READS = (
    "dashboard/summary/", "deputy/analytics/", "deputy/commission/", "deputy/commission/settlements/",
    "deputy/farmer-payments/", "deputy/stock/", "crop-stock/", "farmer-history/", "farmers/",
    "farmers_list/", "harvest/forecast/", "harvest/recent/", "harvests/",
    "trader-sales/", "traders/", "traders/payments/",
)
FILTERS = {
    "all": {},
    "date": {"date": DAY},
    "month": {"month": "2026-01"},
    "year": {"year": "2026"},
    "weekly": {"period": "weekly"},
    "range": {"start_date": "2026-01-01", "end_date": "2026-01-31"},
    "bad_date": {"date": "20-01-2026"},
}


class DeputySnapshotTests(SnapshotMixin, TestCase):
    def setUp(self):
        freeze_time(self)
        for target, kwargs in (
            ("harvest.views.realtime.async_to_sync", {"return_value": lambda *a, **k: None}),
            ("Traders.views.farmer_settlement_views.async_to_sync", {"return_value": lambda *a, **k: None}),
            ("Traders.views.farmer_settlement_views.get_channel_layer", {}),
            ("notifications.harvest_triggers.send_notification_push", {}),
        ):
            patcher = mock.patch(target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.w = build_sunvalley_world()
        self.deputy = make_user("+919855000001", "Deputy", CustomUser.DEPUTY_MANAGER)
        DeputyManagerProfile.objects.create(user=self.deputy).sunvalleys.add(self.w.sunvalley)
        self.other_deputy = make_user("+919855000002", "Other Deputy", CustomUser.DEPUTY_MANAGER)
        DeputyManagerProfile.objects.create(user=self.other_deputy).sunvalleys.add(self.w.other_sunvalley)
        self.no_profile_deputy = make_user("+919855000003", "Deputy Without Profile", CustomUser.DEPUTY_MANAGER)

        self.client = self.client_for(self.deputy)
        self.ids = self._make_business()

    def client_for(self, user=None):
        client = APIClient(raise_request_exception=False)
        if user is not None:
            client.force_authenticate(user)
        return client

    def _make_business(self):
        """Harvest -> lot -> sale -> farmer payment -> trader payment, all through the APIs."""
        w, sec = self.w, self.client_for(self.w.admin)
        SunValleyCrop.objects.create(sunvalley=w.sunvalley, crop_master=w.master)  # quick entry takes only list crops
        harvest = sec.post("/api/v1/harvest/admin/offline-submit/", {
            "farmer_id": w.farmer.id, "harvest_date": DAY,
            "crops": [{"crop": w.master.id, "grade": "A", "submitted_quantity": 120}],
        }, format="json")
        self.assertEqual(harvest.status_code, 200, harvest.content)
        sale = sec.post("/api/v1/traders/settlements/", {
            "crop": w.master.id, "settlement_date": DAY, "commission_percentage": "5.00",
            "traders": [{"trader": w.trader.id, "price_per_kg": "50.00", "grade": "A", "quantity_sold": "150"}],
        }, format="json")
        self.assertEqual(sale.status_code, 201, sale.content)
        fs_id = sale.json()["farmer_breakdown"][0]["id"]
        paid = sec.post(f"/api/v1/traders/farmer-settlements/{fs_id}/pay/",
                        {"paid_amount": "1000.00", "payment_method": "cash", "paid_date": DAY}, format="json")
        self.assertEqual(paid.status_code, 200, paid.content)
        # the trader pays SunValley part of the 150 kg x 50 = 7500 bill
        trader_paid = sec.post(f"/api/v1/traders/traders/{w.trader.id}/pay/",
                               {"amount": "3000.00", "payment_method": "bank", "paid_date": DAY}, format="json")
        self.assertEqual(trader_paid.status_code, 201, trader_paid.content)
        return {"harvest_id": harvest.json()["harvest_id"], "settlement_id": sale.json()["id"]}

    def test_reports_with_filters(self):
        for path in READS:
            slug = path.strip("/").replace("/", "_").replace("-", "_")
            for fname, params in FILTERS.items():
                self.assert_snapshot(f"{slug}__{fname}", self.client.get(API + path, params))

    def test_scoping_and_details(self):
        w = self.w
        own, other = {"sunvalley_id": w.sunvalley.id}, {"sunvalley_id": w.other_sunvalley.id}
        for path in ("dashboard/summary/", "deputy/analytics/", "farmers/", "traders/", "crop-stock/"):
            slug = path.strip("/").replace("/", "_").replace("-", "_")
            self.assert_snapshot(f"{slug}__own_sunvalley", self.client.get(API + path, own))
            self.assert_snapshot(f"{slug}__other_sunvalley", self.client.get(API + path, other))
            self.assert_snapshot(f"{slug}__bad_sunvalley_ids", self.client.get(API + path, {"sunvalley_ids": "1,x"}))
        hid, tid = self.ids["harvest_id"], w.trader.id
        self.assert_snapshot("traceability", self.client.get(API + f"harvest-traceability/{hid}/"))
        self.assert_snapshot("traceability_missing", self.client.get(API + "harvest-traceability/999999/"))
        self.assert_snapshot("trader_payments_detail", self.client.get(API + f"traders/{tid}/payments/"))
        self.assert_snapshot("trader_payments_detail_range", self.client.get(
            API + f"traders/{tid}/payments/", {"date_from": "2026-01-01", "date_to": "2026-01-31"}))
        self.assert_snapshot("trader_payments_detail_partial", self.client.get(API + f"traders/{tid}/payments/", {"status": "partial"}))
        self.assert_snapshot("trader_payment_history", self.client.get(API + f"traders/{tid}/payment-history/"))
        self.assert_snapshot("trader_payment_history_range", self.client.get(
            API + f"traders/{tid}/payment-history/", {"date_from": "2026-01-01", "date_to": "2026-01-31", "payment_method": "bank"}))
        self.assert_snapshot("trader_payment_history_missing", self.client.get(API + "traders/999999/payment-history/"))
        self.assert_snapshot("trader_payments_missing", self.client.get(API + "traders/999999/payments/"))
        self.assert_snapshot("traders_search", self.client.get(API + "traders/", {"search": "Trader"}))
        self.assert_snapshot("farmers_has_farm", self.client.get(API + "farmers/", {"has_farm": "true"}))
        self.assert_snapshot("farmers_list_filtered", self.client.get(API + "farmers_list/", {"farmer_id": w.farmer.id}))
        self.assert_snapshot("farmer_history_farmer", self.client.get(API + "farmer-history/", {"farmer_id": w.farmer.id}))
        self.assert_snapshot("crop_stock_filtered", self.client.get(API + "crop-stock/", {
            "crop_id": w.master.id, "grade": "A", "farmer_id": w.farmer.id, "trader_id": tid}))
        self.assert_snapshot("commission_filtered", self.client.get(API + "deputy/commission/", {"min_commission_percentage": "5"}))
        self.assert_snapshot("analytics_top", self.client.get(API + "deputy/analytics/", {"top": "1"}))
        self.assert_snapshot("harvests_paged", self.client.get(API + "harvests/", {"page": "1", "page_size": "1"}))

    def test_access(self):
        anon = self.client_for()
        for who, client in (("anon", anon), ("farmer", self.client_for(self.w.farmer)),
                            ("secretary", self.client_for(self.w.admin)),
                            ("no_profile", self.client_for(self.no_profile_deputy)),
                            ("other_deputy", self.client_for(self.other_deputy))):
            for path in ("dashboard/summary/", "farmers/", "traders/", "harvests/"):
                slug = path.strip("/").replace("/", "_")
                self.assert_snapshot(f"access_{who}_{slug}", client.get(API + path))
        self.assert_snapshot("access_other_deputy_traceability",
                             self.client_for(self.other_deputy).get(API + f"harvest-traceability/{self.ids['harvest_id']}/"))

