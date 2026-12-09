"""
Recorded responses for the /api/v1/crop-clinic/ endpoints (see common_testing/snapshot.py).

Farmer asks an expert -> admin lists / reads / responds -> farmer follows up; AI chat;
issue patterns, admin issue notifications and area alerts. The AI (Gemini) and push
notifications are mocked at their entry points, the network is blocked and files go to memory.
The clock ticks one second per call, so time-sorted lists are stable.
"""
import datetime
from unittest import mock

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import CustomUser
from common_testing.fixtures import (
    NOW, block_network, build_farm_world, build_sunvalley_world, freeze_time, make_user, memory_storage,
)
from common_testing.snapshot import SnapshotMixin
from crop_clinic.models import AdminIssueNotification, AreaAlert, IssuePattern

API = "/api/v1/crop-clinic/"
GEMINI_REPLY = {"candidates": [{"content": {"parts": [{"text": "Spray neem oil twice a week."}]}}]}


class CropClinicSnapshotTests(SnapshotMixin, TestCase):
    def setUp(self):
        freeze_time(self, tick=True)
        block_network(self)
        memory_storage(self)
        for target, kwargs in (
            ("crop_clinic.services.gemini_service.process_query_async", {}),
            ("crop_clinic.views.ai_query_views.ask_gemini", {"return_value": GEMINI_REPLY}),
            ("crop_clinic.views.admin_issue_views.generate_ai_alert_message",
             {"return_value": {"title": "Disease Alert", "message": "Leaf spot seen nearby. Spray copper."}}),
            # websocket broadcast after a reply (Redis is not running in tests)
            ("crop_clinic.views.admin_query_views.async_to_sync", {"return_value": lambda *a, **k: None}),
            ("crop_clinic.views.admin_query_views.get_channel_layer", {}),
            ("crop_clinic.views.farmer_query_views.async_to_sync", {"return_value": lambda *a, **k: None}),
            ("crop_clinic.views.farmer_query_views.get_channel_layer", {}),
            ("crop_clinic.services.notification_service.send_notification_push", {}),
            ("notifications.services.push.send_notification_push", {}),
            ("notifications.harvest_triggers.send_notification_push", {}),
        ):
            patcher = mock.patch(target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.w = build_farm_world(build_sunvalley_world())
        self.clinic_admin = make_user("+919877000001", "Clinic Admin", CustomUser.CROP_CLINIC_ADMIN)
        self.pattern = IssuePattern.objects.create(
            crop=self.w.crop, issue_summary="Leaf spot on banana", center_latitude=10.005, center_longitude=76.305,
            first_reported_at=NOW - datetime.timedelta(days=2), last_reported_at=NOW, severity="high",
            detection_source="ai", ai_metadata={"issue_category": "disease", "confidence": 0.9},
        )
        self.issue_note = AdminIssueNotification.objects.create(issue_pattern=self.pattern, admin=self.clinic_admin)
        self.alert = AreaAlert.objects.create(
            issue_pattern=self.pattern, title="Leaf spot alert", message="Check your banana leaves.",
            sent_by=self.clinic_admin, status="draft", ai_generated=True,
        )

    def client_for(self, user=None):
        client = APIClient(raise_request_exception=False)
        if user is not None:
            client.force_authenticate(user)
        return client

    def snap(self, name, response):
        self.assert_snapshot(name, response)
        return response

    def ask(self, client, **extra):
        body = {"farm": str(self.w.farm.id), "zone": str(self.w.zone.id), "crop": self.w.crop.id,
                "query_title": "Yellow leaves", "query_description": "Leaves turning yellow with spots", **extra}
        return client.post(API + "expert-queries/", body, format="multipart")

    def test_secretary_answers_and_deputy_cannot(self):
        """A farmer's query is answered by their SunValley secretary; a deputy manager can't see or answer it."""
        from sunvalley_secretary.models import DeputyManagerProfile

        qid = self.ask(self.client_for(self.w.farmer)).json()["query_id"]
        deputy = make_user("+919877000002", "Deputy", CustomUser.DEPUTY_MANAGER)
        DeputyManagerProfile.objects.create(user=deputy).sunvalleys.add(self.w.sunvalley)
        d = self.client_for(deputy)
        self.assertEqual(d.get(API + "admin/expert-queries/").status_code, 403)
        self.assertEqual(d.post(API + f"admin/expert-queries/{qid}/respond/", {"response_text": "x"},
                                format="multipart").status_code, 403)

        r = self.client_for(self.w.admin).post(API + f"admin/expert-queries/{qid}/respond/",
                                               {"response_text": "Apply potash."}, format="multipart")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["response"]["admin_type"], "sunvalley_admin")

        from crop_clinic.services.notification_service import get_admins_for_farmer
        notified = set(get_admins_for_farmer(self.w.farmer).values_list("id", flat=True))
        self.assertIn(self.w.admin.id, notified)
        self.assertNotIn(deputy.id, notified)

    def test_expert_query_flow(self):
        f, admin = self.client_for(self.w.farmer), self.client_for(self.clinic_admin)
        self.snap("farmer_list_empty", f.get(API + "expert-queries/"))
        self.snap("farmer_create_no_text", self.ask(f, query_title="", query_description=""))
        created = self.snap("farmer_create", self.ask(f, priority="high"))
        qid = created.json().get("query_id")
        self.snap("farmer_list", f.get(API + "expert-queries/"))
        self.snap("farmer_list_unread", f.get(API + "expert-queries/", {"unread": "true"}))
        self.snap("farmer_detail", f.get(API + f"expert-queries/{qid}/"))
        self.snap("farmer_unread_summary", f.get(API + "expert-queries/unread_summary/"))

        self.snap("admin_list", admin.get(API + "admin/expert-queries/"))
        for name, params in (("unread", {"unread": "true"}), ("unanswered", {"unanswered": "true"}), ("answered", {"answered": "true"})):
            self.snap(f"admin_list_{name}", admin.get(API + "admin/expert-queries/", params))
        self.snap("admin_detail", admin.get(API + f"admin/expert-queries/{qid}/"))
        self.snap("admin_unread_summary", admin.get(API + "admin/expert-queries/unread_summary/"))
        self.snap("admin_mark_read", admin.post(API + f"admin/expert-queries/{qid}/mark_read/"))
        self.snap("admin_respond_empty", admin.post(API + f"admin/expert-queries/{qid}/respond/", {}, format="multipart"))
        self.snap("admin_respond", admin.post(API + f"admin/expert-queries/{qid}/respond/", {"response_text": "Apply potash."}, format="multipart"))
        self.snap("admin_patch_status", admin.patch(API + f"admin/expert-queries/{qid}/", {"priority": "medium"}, format="json"))

        self.snap("farmer_detail_answered", f.get(API + f"expert-queries/{qid}/"))
        self.snap("farmer_mark_read", f.post(API + f"expert-queries/{qid}/mark_read/"))
        self.snap("farmer_follow_up", f.post(API + f"expert-queries/{qid}/follow_up/", {"response_text": "Still yellow."}, format="multipart"))
        self.snap("farmer_follow_up_final", f.post(API + f"expert-queries/{qid}/follow_up/", {"response_text": "Fixed, thanks", "is_final": "true"}, format="multipart"))
        self.snap("farmer_detail_end", f.get(API + f"expert-queries/{qid}/"))
        self.snap("admin_respond_closed", admin.post(API + f"admin/expert-queries/{qid}/respond/", {"response_text": "x"}, format="multipart"))

        self.snap("secretary_list", self.client_for(self.w.admin).get(API + "admin/expert-queries/"))
        self.snap("other_secretary_list", self.client_for(self.w.other_admin).get(API + "admin/expert-queries/"))
        self.snap("other_secretary_respond", self.client_for(self.w.other_admin).post(
            API + f"admin/expert-queries/{qid}/respond/", {"response_text": "x"}, format="multipart"))
        self.snap("org_admin_list", self.client_for(self.w.org_admin).get(API + "admin/expert-queries/"))
        self.snap("farmer2_detail", self.client_for(self.w.farmer2).get(API + f"expert-queries/{qid}/"))
        self.snap("farmer_as_admin", f.get(API + "admin/expert-queries/"))
        self.snap("anon_list", self.client_for().get(API + "expert-queries/"))
        self.snap("farmer_delete", f.delete(API + f"expert-queries/{qid}/"))

    def test_ai_chat(self):
        f, w = self.client_for(self.w.farmer), self.w
        self.snap("ai_list_empty", f.get(API + "ai-queries/"))
        self.snap("ai_create_invalid", f.post(API + "ai-queries/", {}, format="multipart"))
        created = self.snap("ai_create", f.post(API + "ai-queries/", {
            "farm": str(w.farm.id), "zone": str(w.zone.id), "crop": w.crop.id, "question": "Why yellow leaves?"},
            format="multipart"))
        self.snap("ai_list", f.get(API + "ai-queries/"))
        self.snap("ai_list_filtered", f.get(API + "ai-queries/", {
            "farm_id": str(w.farm.id), "crop_id": w.crop.id, "zone_id": str(w.zone.id)}))
        aid = (created.json().get("data") or {}).get("id")
        self.snap("ai_detail", f.get(API + f"ai-queries/{aid}/"))
        self.snap("ai_other_farmer_detail", self.client_for(w.farmer2).get(API + f"ai-queries/{aid}/"))
        admin = self.client_for(self.clinic_admin)
        self.snap("admin_ai_list", admin.get(API + "admin/ai-queries/"))
        self.snap("admin_ai_detail", admin.get(API + f"admin/ai-queries/{aid}/"))
        self.snap("ai_delete", f.delete(API + f"ai-queries/{aid}/"))

    def test_secretary_acts_as_farmer(self):
        """With X-FARMER-ID a secretary asks and follows up for the farmer, and uses AI chat for them."""
        w = self.w
        header = {"HTTP_X_FARMER_ID": str(w.farmer.id)}
        sec, other = self.client_for(w.admin), self.client_for(w.other_admin)

        created = sec.post(API + "expert-queries/", {
            "farm": str(w.farm.id), "zone": str(w.zone.id), "crop": w.crop.id,
            "query_title": "Yellow leaves", "query_description": "Asked by the secretary"}, format="multipart", **header)
        self.snap("sec_expert_create", created)
        qid = created.json().get("query_id")
        self.snap("sec_expert_list", sec.get(API + "expert-queries/", **header))
        self.snap("sec_expert_detail", sec.get(API + f"expert-queries/{qid}/", **header))
        self.snap("sec_expert_follow_up", sec.post(
            API + f"expert-queries/{qid}/follow_up/", {"response_text": "More spots today."}, format="multipart", **header))
        self.snap("sec_expert_unread_summary", sec.get(API + "expert-queries/unread_summary/", **header))
        self.snap("farmer_sees_sec_query", self.client_for(w.farmer).get(API + f"expert-queries/{qid}/"))
        self.snap("sec_expert_list_no_header", sec.get(API + "expert-queries/"))
        self.snap("sec_expert_farmer2_detail", sec.get(
            API + f"expert-queries/{qid}/", HTTP_X_FARMER_ID=str(w.farmer2.id)))
        self.snap("other_sec_expert_list", other.get(API + "expert-queries/", **header))

        ai = sec.post(API + "ai-queries/", {
            "farm": str(w.farm.id), "zone": str(w.zone.id), "crop": w.crop.id, "question": "Why yellow leaves?"},
            format="multipart", **header)
        self.snap("sec_ai_create", ai)
        self.snap("sec_ai_list", sec.get(API + "ai-queries/", **header))
        self.snap("farmer_sees_sec_ai", self.client_for(w.farmer).get(API + "ai-queries/"))
        self.snap("other_sec_ai_list", other.get(API + "ai-queries/", **header))

    def test_issues_and_alerts(self):
        admin, pid = self.client_for(self.clinic_admin), self.pattern.id
        filters = {"all": {}, "inactive_too": {"active_only": "false"}, "severity": {"severity": "high"},
                   "crop": {"crop_id": self.w.crop.id}, "category": {"ai_category": "disease"},
                   "confidence": {"min_confidence": "0.5"}, "not_notified": {"not_notified": "true"},
                   "alert_not_sent": {"alert_not_sent": "true"}}
        for name, params in filters.items():
            self.snap(f"patterns__{name}", admin.get(API + "admin/issue-patterns/", params))
        self.snap("pattern_detail", admin.get(API + f"admin/issue-patterns/{pid}/"))
        self.snap("patterns_statistics", admin.get(API + "admin/issue-patterns/statistics/"))
        self.snap("patterns_ai_insights", admin.get(API + "admin/issue-patterns/ai_insights/"))
        self.snap("pattern_alert_draft", admin.post(API + f"admin/issue-patterns/{pid}/generate_alert_draft/"))
        self.snap("manual_detect_invalid", admin.post(API + "admin/issue-patterns/manual_detect/", {}, format="json"))

        self.snap("issue_notes", admin.get(API + "admin/issue-notifications/"))
        self.snap("issue_notes_unread", admin.get(API + "admin/issue-notifications/", {"unread_only": "true"}))
        nid = self.issue_note.id
        self.snap("issue_note_detail", admin.get(API + f"admin/issue-notifications/{nid}/"))
        self.snap("issue_note_mark_read", admin.post(API + f"admin/issue-notifications/{nid}/mark_read/"))
        self.snap("issue_note_mark_action_bad", admin.post(API + f"admin/issue-notifications/{nid}/mark_action/", {"action_taken": "nope"}, format="json"))
        self.snap("issue_notes_mark_all", admin.post(API + "admin/issue-notifications/mark_all_read/"))

        self.snap("alerts", admin.get(API + "admin/area-alerts/"))
        self.snap("alerts_filtered", admin.get(API + "admin/area-alerts/", {"date_from": "2026-01-01", "date_to": "2026-12-31", "crop_id": self.w.crop.id}))
        self.snap("alert_detail", admin.get(API + f"admin/area-alerts/{self.alert.id}/"))
        self.snap("alert_approve_send", admin.post(API + f"admin/area-alerts/{self.alert.id}/approve_and_send/"))
        self.snap("pattern_send_alert", admin.post(API + f"admin/issue-patterns/{pid}/send_alert/", {"issue_pattern_id": str(pid), "custom_message": "Spray copper today."}, format="json"))
        self.snap("pattern_dismiss", admin.post(API + f"admin/issue-patterns/{pid}/dismiss/"))
        self.snap("patterns_after_dismiss", admin.get(API + "admin/issue-patterns/"))
        self.snap("farmer_notifications", self.client_for(self.w.farmer).get("/api/v1/notifications/"))
        self.snap("farmer_as_issue_admin", self.client_for(self.w.farmer).get(API + "admin/issue-patterns/"))
        self.snap("pattern_missing", admin.get(API + "admin/issue-patterns/00000000-0000-0000-0000-000000000000/"))
