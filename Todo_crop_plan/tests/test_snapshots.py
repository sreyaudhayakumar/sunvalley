"""
Recorded responses for every /api/v1/todo-crop-plan/ endpoint (see common_testing/snapshot.py).
Farmer one has five crop-plan to-dos around NOW (common_testing.fixtures.build_farm_world).
"""
from django.test import TestCase
from rest_framework.test import APIClient

from common_testing.fixtures import block_network, build_farm_world, build_sunvalley_world, freeze_time
from common_testing.snapshot import SnapshotMixin

API = "/api/v1/todo-crop-plan/todos/"


class TodoSnapshotTests(SnapshotMixin, TestCase):
    def setUp(self):
        freeze_time(self)
        block_network(self)
        self.w = build_farm_world(build_sunvalley_world())

    def client_for(self, user=None):
        client = APIClient(raise_request_exception=False)
        if user is not None:
            client.force_authenticate(user)
        return client

    def test_list_filters(self):
        f, w = self.client_for(self.w.farmer), self.w
        filters = {
            "all": {},
            "zone": {"zone_id": str(w.zone.id)},
            "subzone": {"subzone_id": str(w.subzone.id)},
            "crop": {"crop_id": w.crop.id},
            "farm": {"farm_id": str(w.farm.id)},
            "status_pending": {"status": "pending"},
            "date": {"date": "2026-01-15"},
            "range": {"start_date": "2026-01-01", "end_date": "2026-01-31"},
            "future": {"future": "true"},
            "day_today": {"day": "today"},
            "day_tomorrow": {"day": "tomorrow"},
            "overdue": {"overdue": "true"},
            "bad_date": {"date": "15-01-2026"},
        }
        for name, params in filters.items():
            self.assert_snapshot(f"list__{name}", f.get(API, params))
        for name, params in {"today": {}, "date": {"date": "2026-01-14"}, "bad": {"date": "x"},
                             "crop": {"date": "2026-01-14", "crop_id": w.crop.id}}.items():
            self.assert_snapshot(f"by_date__{name}", f.get(API + "by-date/", params))

    def test_update_status(self):
        f, todo = self.client_for(self.w.farmer), self.w.todos[1]
        url = API + f"{todo.id}/"
        self.assert_snapshot("patch_bad_status", f.patch(url, {"status": "done"}, format="json"))
        self.assert_snapshot("patch_completed", f.patch(url, {"status": "completed"}, format="json"))
        self.assert_snapshot("patch_postponed_no_date", f.patch(url, {"status": "postponed"}, format="json"))
        self.assert_snapshot("patch_postponed", f.patch(
            url, {"status": "postponed", "postpone_reason": "Rain", "postponed_to": "2026-01-25"}, format="json"))
        self.assert_snapshot("patch_skipped", f.patch(url, {"status": "skipped"}, format="json"))
        self.assert_snapshot("patch_missing", f.patch(API + "999999/", {"status": "completed"}, format="json"))
        self.assert_snapshot("patch_other_farmer", self.client_for(self.w.farmer2).patch(url, {"status": "completed"}, format="json"))
        self.assert_snapshot("list_after", f.get(API))
        self.assert_snapshot("anon_list", self.client_for().get(API))
