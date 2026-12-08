"""
Recorded responses for every inventory endpoint (see common_testing/snapshot.py).

Stock is checked before and after a sale, so the dashboard, lots and analytics numbers are pinned
both empty-ish and with sold quantities. The clock is frozen (common_testing.fixtures.NOW).
"""
from django.test import TestCase
from rest_framework.test import APIClient

from common_testing.fixtures import DAY, build_sunvalley_world, freeze_time, sell_through_api
from common_testing.snapshot import SnapshotMixin

API = "/api/v1/inventory/"
PERIODS = ("today", "weekly", "monthly", "yearly")


class InventorySnapshotTests(SnapshotMixin, TestCase):
    def setUp(self):
        freeze_time(self)
        self.client = APIClient(raise_request_exception=False)
        self.w = build_sunvalley_world()

    def get(self, path, params=None):
        return self.client.get(API + path, params or {})

    def record_reads(self, prefix):
        """Every read endpoint, with its filters. Called before and after selling."""
        w = self.w
        day = str(DAY)
        self.assert_snapshot(f"{prefix}_dashboard", self.get("dashboard/"))
        self.assert_snapshot(f"{prefix}_stock_by_date", self.get("stock-by-date/"))
        self.assert_snapshot(f"{prefix}_stock_by_date_filtered", self.get("stock-by-date/", {"crop_id": w.master.id, "date": day}))
        self.assert_snapshot(f"{prefix}_filter", self.get("filter/"))
        self.assert_snapshot(f"{prefix}_filter_crop_date", self.get("filter/", {"crop_id": w.master.id, "date": day}))
        self.assert_snapshot(f"{prefix}_lots", self.get("lots/"))
        self.assert_snapshot(f"{prefix}_lots_open", self.get("lots/", {"closed": "false"}))
        self.assert_snapshot(f"{prefix}_lots_closed", self.get("lots/", {"closed": "true"}))
        self.assert_snapshot(f"{prefix}_lot_traders", self.get(f"lots/{w.lots[0].id}/traders/"))
        self.assert_snapshot(f"{prefix}_sales_by_date", self.get("sales-by-date/", {"date": day}))
        self.assert_snapshot(
            f"{prefix}_sales_by_date_filtered",
            self.get("sales-by-date/", {"date": day, "trader_id": w.trader.id, "crop_id": w.master.id, "grade": "A"}),
        )
        self.assert_snapshot(f"{prefix}_sales_no_date", self.get("sales-by-date/"))
        self.assert_snapshot(f"{prefix}_analytics", self.get("analytics/"))
        self.assert_snapshot(f"{prefix}_analytics_date", self.get("analytics/", {"date": day}))
        self.assert_snapshot(
            f"{prefix}_analytics_filtered",
            self.get("analytics/", {"crop_id": w.master.id, "variety_id": w.variety.id, "grade": "B"}),
        )
        self.assert_snapshot(f"{prefix}_analytics_grade_a", self.get("analytics/", {"crop_id": w.master.id, "grade": "A"}))
        self.assert_snapshot(f"{prefix}_top_crops", self.get("top-crops/"))
        self.assert_snapshot(f"{prefix}_top_crops_date", self.get("top-crops/", {"date": day}))
        for period in PERIODS:
            self.assert_snapshot(f"{prefix}_analytics_{period}", self.get("analytics/", {"period": period}))
            self.assert_snapshot(f"{prefix}_top_crops_{period}", self.get("top-crops/", {"period": period}))
        self.assert_snapshot(f"{prefix}_carry_forward", self.get("carry-forward/"))
        self.assert_snapshot(f"{prefix}_carry_forward_date", self.get("carry-forward/", {"date": day}))
        self.assert_snapshot(
            f"{prefix}_carry_forward_filtered",
            self.get("carry-forward/", {"crop_id": w.master.id, "grade": "B", "variety_id": w.variety.id}),
        )
        self.assert_snapshot(f"{prefix}_trash_list", self.get("lots/trash/"))

    def test_access(self):
        self.assert_snapshot("unauthenticated_dashboard", self.get("dashboard/"))
        self.assert_snapshot("unauthenticated_lots", self.get("lots/"))
        self.client.force_authenticate(self.w.farmer)
        for name, path in (("dashboard", "dashboard/"), ("lots", "lots/"), ("analytics", "analytics/"),
                           ("top_crops", "top-crops/"), ("carry_forward", "carry-forward/"), ("filter", "filter/")):
            self.assert_snapshot(f"farmer_{name}", self.get(path))
        self.client.force_authenticate(self.w.other_admin)
        self.assert_snapshot("other_sunvalley_lots", self.get("lots/"))
        self.assert_snapshot("other_sunvalley_trash", self.client.post(API + f"lots/{self.w.lots[0].id}/trash/"))
        self.assert_snapshot("other_sunvalley_lot_traders", self.get(f"lots/{self.w.lots[0].id}/traders/"))

    def test_before_and_after_sale(self):
        self.client.force_authenticate(self.w.admin)
        self.record_reads("before")
        self.assertEqual(sell_through_api(self.client, self.w).status_code, 201)
        self.record_reads("after")

    def test_trash_and_restore(self):
        self.client.force_authenticate(self.w.admin)
        lot = self.w.lots[1]
        self.assert_snapshot("trash_missing", self.client.post(API + "lots/999999/trash/"))
        self.assert_snapshot("trash_ok", self.client.post(API + f"lots/{lot.id}/trash/"))
        self.assert_snapshot("trash_list_after", self.get("lots/trash/"))
        self.assert_snapshot("lots_after_trash", self.get("lots/"))
        self.assert_snapshot("dashboard_after_trash", self.get("dashboard/"))
        self.assert_snapshot("restore_missing", self.client.post(API + "lots/999999/restore/"))
        self.assert_snapshot("restore_ok", self.client.post(API + f"lots/{lot.id}/restore/"))
        self.assert_snapshot("trash_list_after_restore", self.get("lots/trash/"))
