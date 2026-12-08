"""Crop-only expert query: a farmer can ask with only a crop (no farm / zone / sub zone).
The old way (with farm) must keep working exactly as before."""
from unittest import mock

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import CustomUser
from common_testing.fixtures import build_farm_world, build_sunvalley_world, make_user
from crop_clinic.models import ExpertQuery, IssuePattern
from crop_clinic.services.gemini_service import detect_similar_issues_ai

API = "/api/v1/crop-clinic/"


class CropOnlyQueryTests(TestCase):
    def setUp(self):
        for target in (
            "crop_clinic.services.gemini_service.process_query_async",
            "crop_clinic.services.notification_service.send_notification_push",
            "crop_clinic.views.admin_query_views.get_channel_layer",
            "crop_clinic.views.farmer_query_views.get_channel_layer",
        ):
            p = mock.patch(target)
            p.start()
            self.addCleanup(p.stop)
        for target in ("crop_clinic.views.admin_query_views.async_to_sync", "crop_clinic.views.farmer_query_views.async_to_sync"):
            p = mock.patch(target, return_value=lambda *a, **k: None)
            p.start()
            self.addCleanup(p.stop)
        self.w = build_farm_world(build_sunvalley_world())
        self.farmer = APIClient()
        self.farmer.force_authenticate(self.w.farmer)
        self.admin_user = make_user("+919877000001", "Clinic Admin", CustomUser.CROP_CLINIC_ADMIN)

    def ask(self, **body):
        return self.farmer.post(API + "expert-queries/", body, format="multipart")

    def test_crop_only_query_is_created_with_no_farm(self):
        r = self.ask(crop=self.w.crop.id, query_title="Bunch small")
        self.assertEqual(r.status_code, 201, r.content)
        q = ExpertQuery.objects.get(id=r.json()["query_id"])
        self.assertIsNone(q.farm)
        self.assertIsNone(q.zone)
        data = r.json()["data"]
        self.assertIsNone(data["farm"])
        self.assertEqual(data["crop"]["id"], self.w.crop.id)

    def test_zone_without_farm_is_refused(self):
        r = self.ask(crop=self.w.crop.id, zone=str(self.w.zone.id), query_title="x")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Select a farm", str(r.json()))

    def test_crop_still_required(self):
        r = self.ask(query_title="x")
        self.assertEqual(r.status_code, 400)
        self.assertIn("crop", r.json())

    def test_old_way_with_farm_unchanged(self):
        r = self.ask(farm=str(self.w.farm.id), zone=str(self.w.zone.id), crop=self.w.crop.id, query_title="Leaf spots")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["data"]["farm"]["id"], str(self.w.farm.id))
        self.assertEqual(r.json()["data"]["zone"]["id"], str(self.w.zone.id))

    def test_admin_sees_and_replies_crop_only_query(self):
        qid = self.ask(crop=self.w.crop.id, query_title="Bunch small").json()["query_id"]
        admin = APIClient()
        admin.force_authenticate(self.admin_user)
        listed = admin.get(API + "admin/expert-queries/").json()
        self.assertEqual([x["id"] for x in listed], [qid])
        self.assertIsNone(listed[0]["farm"])
        r = admin.post(API + f"admin/expert-queries/{qid}/respond/", {"response_text": "Give potash"}, format="multipart")
        self.assertEqual(r.status_code, 201)
        sec = APIClient()
        sec.force_authenticate(self.w.admin)
        self.assertEqual(len(sec.get(API + "admin/expert-queries/").json()), 1)

    def test_pattern_detection_skips_crop_only_query(self):
        q = ExpertQuery.objects.create(farmer=self.w.farmer, crop=self.w.crop, query_title="x",
                                       ai_metadata={"issue_category": "disease"})
        self.assertIsNone(detect_similar_issues_ai(q))
        self.assertEqual(IssuePattern.objects.count(), 0)

    def test_manual_pattern_from_crop_only_queries_gives_400(self):
        q = ExpertQuery.objects.create(farmer=self.w.farmer, crop=self.w.crop, query_title="x")
        admin = APIClient()
        admin.force_authenticate(self.admin_user)
        r = admin.post(API + "admin/issue-patterns/manual_detect/", {"crop": self.w.crop.id, "expert_query_ids": [str(q.id)]}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("location", str(r.json()))
