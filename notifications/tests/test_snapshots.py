"""
Recorded responses for every /api/v1/notifications/ endpoint (both URL spellings),
see common_testing/snapshot.py. Clock frozen, network blocked.
"""
from django.test import TestCase
from rest_framework.test import APIClient

from common_testing.fixtures import block_network, build_sunvalley_world, freeze_time
from common_testing.snapshot import SnapshotMixin
from notifications.models import Notification

PREFIXES = {"short": "/api/v1/notifications/", "long": "/api/v1/notifications/notifications/"}


class NotificationSnapshotTests(SnapshotMixin, TestCase):
    def setUp(self):
        freeze_time(self)
        block_network(self)
        self.w = build_sunvalley_world()
        self.notes = [
            Notification.objects.create(
                user=self.w.farmer, crop=self.w.crop, title=title, message=f"{title} message", date="2026-01-21",
                notification_type=kind, route="/farmer/home", sender_name="SunValley Secretary",
                actions=[{"label": "Open", "route": "/farmer/home"}], push_summary=title,
            )
            for title, kind in (("Harvest verified", "harvest_verified"), ("Payment received", "farmer_payment"),
                                ("Weed today", "crop_plan"))
        ]
        Notification.objects.create(user=self.w.farmer2, title="Other farmer", message="x", date="2026-01-21")

    def client_for(self, user=None):
        client = APIClient(raise_request_exception=False)
        if user is not None:
            client.force_authenticate(user)
        return client

    def snap(self, name, response):
        self.assert_snapshot(name, response)
        headers = {k: response[k] for k in ("X-Total-Count", "X-Unread-Count") if response.has_header(k)}
        if headers:
            self.assertTrue(all(v.isdigit() for v in headers.values()))
        return response

    def test_notifications(self):
        for spelling, api in PREFIXES.items():
            with self.subTest(spelling=spelling):
                Notification.objects.filter(user=self.w.farmer).update(is_read=False)
                f = self.client_for(self.w.farmer)
                self.snap(f"{spelling}_list", f.get(api))
                self.snap(f"{spelling}_list_unread", f.get(api, {"unread_only": "true"}))
                self.snap(f"{spelling}_list_type", f.get(api, {"notification_type": "farmer_payment"}))
                self.snap(f"{spelling}_unread_count", f.get(api + "unread-count/"))
                self.snap(f"{spelling}_mark_read_no_id", f.patch(api + "mark-read/", {"id": self.notes[0].id}, format="json"))
                self.snap(f"{spelling}_mark_read_get", f.get(api + "mark-read/"))
                self.snap(f"{spelling}_mark_all", f.post(api + "mark-all-read/"))
                self.snap(f"{spelling}_unread_after", f.get(api + "unread-count/"))
                self.snap(f"{spelling}_mark_all_again", f.post(api + "mark-all-read/"))
                anon = self.client_for()
                self.snap(f"{spelling}_anon_list", anon.get(api))
                self.snap(f"{spelling}_anon_by_phone", anon.get(api, {"phone_number": self.w.farmer.phone_number}))
                self.snap(f"{spelling}_anon_count_by_phone", anon.get(api + "unread-count/", {"phone_number": "+919822000002"}))
                self.snap(f"{spelling}_secretary_list", self.client_for(self.w.admin).get(api))

    def test_secretary_farmer_header(self):
        """X-FARMER-ID: the secretary reads and marks the farmer's notifications; another SunValley gets 403."""
        api = PREFIXES["short"]
        hdr = {"HTTP_X_FARMER_ID": str(self.w.farmer.id)}
        sec = self.client_for(self.w.admin)
        self.snap("sec_farmer_list", sec.get(api, **hdr))
        self.snap("sec_farmer_unread_count", sec.get(api + "unread-count/", **hdr))
        self.snap("sec_farmer_detail", sec.get(api + f"{self.notes[0].id}/", **hdr))
        self.snap("sec_farmer_mark_read", sec.patch(api + f"mark-read/{self.notes[0].id}/", **hdr))
        self.snap("sec_farmer_mark_all", sec.post(api + "mark-all-read/", **hdr))
        self.snap("sec_farmer2_detail", sec.get(api + f"{self.notes[0].id}/", HTTP_X_FARMER_ID=str(self.w.farmer2.id)))
        other = self.client_for(self.w.other_admin)
        self.snap("other_sec_farmer_list", other.get(api, **hdr))
