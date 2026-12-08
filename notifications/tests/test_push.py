import json
from unittest.mock import MagicMock, patch
from django.test import TestCase
from django.utils import timezone

from accounts.models import CustomUser
from notifications.models import Notification
from notifications.serializers import NotificationSerializer
from notifications.services import PROJECT_NAME, build_payload, clean_push_text, send_notification_push


class NotificationPayloadTest(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            phone_number="9876543210",
            name="Ramesh Kumar",
            password="testpassword",
            user_type=CustomUser.FARMER,
            fcm_token="sample_fcm_token_12345",
        )

    def test_clean_push_text(self):
        raw = "🌾 Alert: High pest risk!\n\n• Check leaves\t• Spray neem oil. ⚠️"
        cleaned = clean_push_text(raw)
        self.assertNotIn("🌾", cleaned)
        self.assertNotIn("⚠️", cleaned)
        self.assertNotIn("\n", cleaned)
        self.assertNotIn("\t", cleaned)
        self.assertEqual(cleaned, "Alert: High pest risk! • Check leaves • Spray neem oil.")

    def test_message_payload_conforms_to_contract(self):
        notif = Notification.objects.create(
            user=self.user,
            title="Chat Message Title (Should be empty in push)",
            message="Farmer says: Need urgent help with tomatoes",
            date=timezone.now().date(),
            payload_type="message",
            route="/crop-clinic-chat",
            reference_id="42",
            sender_name="Ramesh Kumar",
            actions=[{"id": "action1", "title": "Reply"}],
        )

        payload = build_payload(notif)

        self.assertEqual(payload["type"], "message")
        self.assertEqual(payload["title"], "")
        self.assertEqual(payload["description"], "Farmer says: Need urgent help with tomatoes")
        self.assertEqual(payload["query_id"], "42")
        self.assertEqual(payload["sender_name"], "Ramesh Kumar")
        self.assertEqual(payload["actions"], "")  # No actions for message type
        self.assertEqual(payload["route"], "/crop-clinic-chat")
        self.assertEqual(payload["priority"], "high")
        self.assertEqual(payload["notification_id"], str(notif.id))
        self.assertEqual(payload["request_id"], str(notif.id))
        self.assertEqual(payload["project"], PROJECT_NAME)

        for k, v in payload.items():
            self.assertIsInstance(v, str, f"Value for {k} must be string")

    def test_announce_payload_conforms_to_contract(self):
        notif = Notification.objects.create(
            user=self.user,
            title="🌾 Tomato Crop Update",
            message="Line 1\nLine 2\twith tabs and emojis 🔔",
            push_summary="You have 3 crop plan updates. Tap to view.",
            date=timezone.now().date(),
            payload_type="announce",
            route="/profile",
            reference_id="101",
            sender_name="Admin Ramesh",
            actions=[{"id": "view_plan", "title": "View Crop Plan"}],
        )

        payload = build_payload(notif)

        self.assertEqual(payload["type"], "announce")
        self.assertEqual(payload["title"], "Tomato Crop Update")  # emoji stripped
        self.assertEqual(payload["description"], "You have 3 crop plan updates. Tap to view.")
        self.assertEqual(payload["query_id"], "")  # Empty for announce
        self.assertEqual(payload["sender_name"], "")  # Empty for announce
        self.assertEqual(payload["route"], "/profile")
        self.assertEqual(
            json.loads(payload["actions"]),
            [{"id": "view_plan", "title": "View Crop Plan"}],
        )
        self.assertEqual(payload["project"], PROJECT_NAME)

        for k, v in payload.items():
            self.assertIsInstance(v, str, f"Value for {k} must be string")

    def test_alert_payload_conforms_to_contract(self):
        notif = Notification.objects.create(
            user=self.user,
            title="⚠️ HIGH: Blight Detected",
            message="Detailed multi-line\nreport with emojis 🐛",
            push_summary="HIGH Alert: Blight detected in Tomato across 4 farms.",
            date=timezone.now().date(),
            payload_type="alert",
            route="/crop-alert-detail",
            reference_id="99",
            sender_name="System",
            actions=[{"id": "view_alert", "title": "View Alert"}],
        )

        payload = build_payload(notif)

        self.assertEqual(payload["type"], "alert")
        self.assertEqual(payload["title"], "HIGH: Blight Detected")  # emoji stripped
        self.assertEqual(payload["description"], "HIGH Alert: Blight detected in Tomato across 4 farms.")
        self.assertEqual(payload["query_id"], "")
        self.assertEqual(payload["sender_name"], "")
        self.assertEqual(payload["route"], "/crop-alert-detail")
        self.assertEqual(
            json.loads(payload["actions"]),
            [{"id": "view_alert", "title": "View Alert"}],
        )
        self.assertEqual(payload["project"], PROJECT_NAME)

        for k, v in payload.items():
            self.assertIsInstance(v, str, f"Value for {k} must be string")

    @patch("notifications.services.push.messaging")
    @patch("notifications.services.push.init_firebase")
    def test_send_notification_push_data_only(self, mock_init, mock_messaging):
        notif = Notification.objects.create(
            user=self.user,
            title="Task Reminder",
            message="Check irrigation today",
            date=timezone.now().date(),
            payload_type="announce",
            route="/todo",
        )

        mock_messaging.send.return_value = "projects/mock/messages/123"

        response = send_notification_push(notif)
        self.assertEqual(response, "projects/mock/messages/123")
        mock_init.assert_called_once()
        mock_messaging.Message.assert_called_once()

        _, kwargs = mock_messaging.Message.call_args
        self.assertEqual(kwargs["token"], self.user.fcm_token)
        self.assertIn("data", kwargs)
        self.assertNotIn("notification", kwargs)  # MUST BE DATA-ONLY
        self.assertEqual(kwargs["data"]["type"], "announce")

    def test_serializer_includes_all_fields(self):
        notif = Notification.objects.create(
            user=self.user,
            title="Test",
            message="Line 1\nLine 2",
            date=timezone.now().date(),
            payload_type="announce",
            route="/test-route",
            priority="high",
            sender_name="Test Sender",
            actions=[{"id": "1", "title": "Test"}],
            push_summary="Summary line",
        )

        serializer = NotificationSerializer(notif)
        data = serializer.data

        self.assertIn("type", data)
        self.assertIn("description", data)
        self.assertIn("route", data)
        self.assertIn("priority", data)
        self.assertIn("sender_name", data)
        self.assertIsInstance(data["actions"], list)
        self.assertIn("query_id", data)
        self.assertIn("request_id", data)
        self.assertIn("project", data)
        self.assertIn("is_read", data)
        self.assertIn("date", data)
        self.assertEqual(data["type"], "announce")
        self.assertEqual(data["route"], "/test-route")
        self.assertEqual(data["sender_name"], "Test Sender")
        self.assertEqual(data["actions"], [{"id": "1", "title": "Test"}])

    @patch("crop_clinic.notification_service.send_notification_push")
    def test_call_site_notify_admins_new_query(self, mock_push):
        from crop_clinic.notification_service import notify_admins_new_query

        admin = CustomUser.objects.create_user(
            phone_number="9876543211",
            name="Admin User",
            password="testpassword",
            user_type=CustomUser.CROP_CLINIC_ADMIN,
            is_staff=True,
        )

        mock_query = MagicMock()
        mock_query.id = "query-uuid-1234"
        mock_query.farmer = self.user
        mock_query.crop = None
        mock_query.query_title = "Pest on tomato"
        mock_query.query_description = "Leaves curling"

        notify_admins_new_query(mock_query)

        notif = Notification.objects.filter(user=admin).first()
        self.assertIsNotNone(notif)
        self.assertEqual(notif.payload_type, "message")
        self.assertEqual(notif.route, "/crop-clinic-chat")
        self.assertEqual(notif.sender_name, "Ramesh Kumar")
        self.assertEqual(notif.reference_id, "query-uuid-1234")

        payload = build_payload(notif)
        self.assertEqual(payload["type"], "message")
        self.assertEqual(payload["title"], "")
        self.assertEqual(payload["query_id"], "query-uuid-1234")
        self.assertEqual(payload["sender_name"], "Ramesh Kumar")

    @patch("crop_clinic.notification_service.send_notification_push")
    def test_call_site_notify_farmer_admin_response(self, mock_push):
        from crop_clinic.notification_service import notify_farmer_admin_response

        admin = CustomUser.objects.create_user(
            phone_number="9876543212",
            name="Dr. Agriculturalist",
            password="testpassword",
            user_type=CustomUser.CROP_CLINIC_ADMIN,
            is_staff=True,
        )

        mock_query = MagicMock()
        mock_query.id = "query-uuid-5678"
        mock_query.farmer = self.user
        mock_query.crop = None

        mock_response = MagicMock()
        mock_response.sender = admin
        mock_response.response_text = "Apply organic neem extract twice weekly."

        notify_farmer_admin_response(mock_query, mock_response)

        notif = Notification.objects.filter(user=self.user).first()
        self.assertIsNotNone(notif)
        self.assertEqual(notif.payload_type, "message")
        self.assertEqual(notif.route, "/crop-clinic-chat")
        self.assertEqual(notif.sender_name, "CropClinic Admin")

        payload = build_payload(notif)
        self.assertEqual(payload["type"], "message")
        self.assertEqual(payload["title"], "")
        self.assertEqual(payload["description"], "Apply organic neem extract twice weekly.")
        self.assertEqual(payload["query_id"], "query-uuid-5678")
        self.assertEqual(payload["sender_name"], "CropClinic Admin")

    @patch("crop_clinic.gemini_service.send_notification_push")
    def test_call_site_notify_admins_about_pattern(self, mock_push):
        from crop_clinic.gemini_service import notify_admins_about_pattern

        admin = CustomUser.objects.create_user(
            phone_number="9876543213",
            name="Super Admin",
            password="testpassword",
            user_type=CustomUser.CROP_CLINIC_ADMIN,
            is_staff=True,
        )

        from crops.models import Crop
        from crop_clinic.models import IssuePattern

        crop = Crop.objects.create(crop_name="Tomato", crop_id="TOMATO_01")

        pattern = IssuePattern.objects.create(
            crop=crop,
            issue_summary="Fungal leaf spot spreading",
            affected_farms_count=8,
            center_latitude=12.9716,
            center_longitude=77.5946,
            severity="high",
            first_reported_at=timezone.now(),
            last_reported_at=timezone.now(),
            ai_metadata={
                "issue_category": "Fungal Leaf Spot",
                "avg_confidence": 0.89,
                "key_symptoms": ["Brown spots", "Curling leaves"],
            },
        )

        notify_admins_about_pattern(pattern)

        notif = Notification.objects.filter(user=admin, payload_type="alert").first()
        self.assertIsNotNone(notif)
        self.assertEqual(notif.route, "/admin/crop-clinic/issue-patterns")
        mock_push.assert_called()  # Confirms fix for previously missing push call!

        payload = build_payload(notif)
        self.assertEqual(payload["type"], "alert")
        self.assertEqual(payload["query_id"], "")
        self.assertEqual(payload["sender_name"], "")
        self.assertNotIn("⚠️", payload["title"])
        self.assertNotIn("\n", payload["description"])
        self.assertNotIn("\t", payload["description"])


class HarvestAndSettlementNotificationTriggersTest(TestCase):
    def setUp(self):
        self.farmer = CustomUser.objects.create_user(
            phone_number="9876543220",
            name="Farmer John",
            password="testpassword",
            user_type=CustomUser.FARMER,
            fcm_token="farmer_fcm_token_123",
        )
        self.sunvalley_admin_user = CustomUser.objects.create_user(
            phone_number="9876543221",
            name="SunValley Admin Alice",
            password="testpassword",
            user_type=CustomUser.SUNVALLEY_ADMIN,
            fcm_token="sunvalley_admin_token_456",
        )
        from sunvalley_secretary.models import SunValley, SunValleyAdmin
        self.sunvalley = SunValley.objects.create(
            name="District Center",
        )
        self.sunvalley_admin = SunValleyAdmin.objects.create(
            user=self.sunvalley_admin_user,
            sunvalley=self.sunvalley,
        )

        self.org_admin_user = CustomUser.objects.create_user(
            phone_number="9876543222",
            name="Org Admin Bob",
            password="testpassword",
            user_type=CustomUser.ORGANIZATION_ADMIN,
            fcm_token="org_admin_token_789",
        )
        from organizations.models import Organization, OrganizationAdminProfile
        self.org = Organization.objects.create(
            name="Green Org",
            code="GO01",
        )
        self.org_admin = OrganizationAdminProfile.objects.create(
            user=self.org_admin_user,
            organization=self.org,
        )

    @patch("notifications.harvest_triggers.send_notification_push")
    def test_notify_admins_harvest_submitted_sunvalley(self, mock_push):
        from notifications.harvest_triggers import notify_admins_harvest_submitted
        from harvest.models import Harvest

        harvest = Harvest.objects.create(
            farmer=self.farmer,
            sunvalley=self.sunvalley,
            harvest_date=timezone.now().date(),
            status="submitted",
        )

        notify_admins_harvest_submitted(harvest)

        notif = Notification.objects.filter(
            user=self.sunvalley_admin_user,
            notification_type="harvest_submitted",
            reference_id=str(harvest.id),
        ).first()

        self.assertIsNotNone(notif)
        self.assertEqual(notif.title, "New Harvest Submitted")
        self.assertIn("Farmer John", notif.message)
        self.assertEqual(notif.route, "/admin/harvest")
        self.assertEqual(notif.priority, "high")
        self.assertEqual(notif.actions, [{"id": "view_harvest", "title": "Review"}])
        mock_push.assert_called_once_with(notif)

        # Deduplication check: second call does not duplicate or re-push
        mock_push.reset_mock()
        notify_admins_harvest_submitted(harvest)
        self.assertEqual(
            Notification.objects.filter(
                user=self.sunvalley_admin_user,
                notification_type="harvest_submitted",
                reference_id=str(harvest.id),
            ).count(),
            1,
        )
        mock_push.assert_not_called()

    @patch("notifications.harvest_triggers.send_notification_push")
    def test_notify_admins_harvest_submitted_organization(self, mock_push):
        from notifications.harvest_triggers import notify_admins_harvest_submitted
        from harvest.models import Harvest

        harvest = Harvest.objects.create(
            farmer=self.farmer,
            organization=self.org,
            harvest_date=timezone.now().date(),
            status="submitted",
        )

        notify_admins_harvest_submitted(harvest)

        notif = Notification.objects.filter(
            user=self.org_admin_user,
            notification_type="harvest_submitted",
            reference_id=str(harvest.id),
        ).first()

        self.assertIsNotNone(notif)
        self.assertEqual(notif.title, "New Harvest Submitted")
        self.assertIn("Farmer John", notif.message)
        self.assertEqual(notif.route, "/admin/harvest")
        mock_push.assert_called_once_with(notif)

    @patch("notifications.harvest_triggers.send_notification_push")
    def test_notify_farmer_harvest_verified(self, mock_push):
        from notifications.harvest_triggers import notify_farmer_harvest_verified
        from harvest.models import Harvest

        harvest = Harvest.objects.create(
            farmer=self.farmer,
            sunvalley=self.sunvalley,
            harvest_date=timezone.now().date(),
            status="verified",
        )

        notify_farmer_harvest_verified(harvest)

        notif = Notification.objects.filter(
            user=self.farmer,
            notification_type="harvest_verified",
            reference_id=str(harvest.id),
        ).first()

        self.assertIsNotNone(notif)
        self.assertEqual(notif.title, "Harvest Verified")
        self.assertEqual(notif.route, "/harvest")
        self.assertEqual(notif.priority, "high")
        self.assertEqual(notif.actions, [{"id": "view_harvest", "title": "View"}])
        mock_push.assert_called_once_with(notif)

        # Deduplication check
        mock_push.reset_mock()
        notify_farmer_harvest_verified(harvest)
        self.assertEqual(
            Notification.objects.filter(
                user=self.farmer,
                notification_type="harvest_verified",
                reference_id=str(harvest.id),
            ).count(),
            1,
        )
        mock_push.assert_not_called()

    @patch("notifications.harvest_triggers.send_notification_push")
    def test_notify_farmer_payment(self, mock_push):
        from notifications.harvest_triggers import notify_farmer_payment
        from crops.models import Crop, CropMaster
        from Traders.models import Settlement, FarmerSettlement
        from decimal import Decimal

        master_crop = CropMaster.objects.create(name="Banana")
        crop = Crop.objects.create(master_crop=master_crop, crop_name="Banana Robusta")
        settlement = Settlement.objects.create(
            sunvalley=self.sunvalley,
            settlement_date=timezone.now().date(),
            total_yield=Decimal("100.00"),
            total_sold=Decimal("100.00"),
            avg_price_per_kg=Decimal("50.00"),
            total_revenue=Decimal("5000.00"),
            commission_percentage=Decimal("5.00"),
            commission_amount=Decimal("250.00"),
            net_payable=Decimal("4750.00"),
        )
        farmer_settlement = FarmerSettlement.objects.create(
            settlement=settlement,
            farmer=self.farmer,
            crop=crop,
            quantity_contributed=Decimal("100.00"),
            amount_payable=Decimal("5000.00"),
            paid_amount=Decimal("2500.00"),
            paid_date=timezone.now().date(),
        )

        notify_farmer_payment(farmer_settlement, Decimal("2500.00"))

        notif = Notification.objects.filter(
            user=self.farmer,
            notification_type="payment_settled",
            reference_id=str(farmer_settlement.id),
        ).first()

        self.assertIsNotNone(notif)
        self.assertEqual(notif.title, "Payment Received")
        self.assertIn("₹2500.00 credited for Banana", notif.message)
        self.assertEqual(notif.route, "/payments")
        self.assertEqual(notif.priority, "high")
        self.assertEqual(notif.actions, [{"id": "view_payment", "title": "View"}],)
        mock_push.assert_called_once_with(notif)

    def test_triggers_fail_silently_on_exception(self):
        from notifications.harvest_triggers import (
            notify_admins_harvest_submitted,
            notify_farmer_harvest_verified,
            notify_farmer_payment,
        )

        # Pass None or invalid objects — shouldn't raise any unhandled exceptions
        notify_admins_harvest_submitted(None)
        notify_farmer_harvest_verified(None)
        notify_farmer_payment(None, 100)


class NotificationResponseUnificationTest(TestCase):
    def setUp(self):
        self.farmer = CustomUser.objects.create_user(
            phone_number="9876543230",
            name="Test Farmer",
            password="testpassword",
            user_type=CustomUser.FARMER,
        )

    def test_get_sender_label_for_each_user_type(self):
        from notifications.sender_labels import get_sender_label

        u_sunvalley = CustomUser(user_type=CustomUser.SUNVALLEY_ADMIN)
        self.assertEqual(get_sender_label(u_sunvalley), "SunValley Admin")

        u_org = CustomUser(user_type=CustomUser.ORGANIZATION_ADMIN)
        self.assertEqual(get_sender_label(u_org), "Organization Admin")

        u_clinic = CustomUser(user_type=CustomUser.CROP_CLINIC_ADMIN)
        self.assertEqual(get_sender_label(u_clinic), "CropClinic Admin")

        u_deputy = CustomUser(user_type=CustomUser.DEPUTY_MANAGER)
        self.assertEqual(get_sender_label(u_deputy), "Deputy Manager")

        u_super = CustomUser(user_type="custom", is_superuser=True)
        self.assertEqual(get_sender_label(u_super), "Admin")

        u_unknown = CustomUser(user_type="farmer")
        self.assertEqual(get_sender_label(u_unknown), "Admin")

        self.assertEqual(get_sender_label(None), "")

    def test_build_api_response_native_types(self):
        from notifications.services import build_api_response

        notif = Notification.objects.create(
            user=self.farmer,
            title="Paddy Needs Attention Today",
            message="Plough the land 2-3 times and make it smooth and levelled",
            date=timezone.now().date(),
            payload_type="alert",
            route="/cropplan/:cropplanid",
            priority="high",
            sender_name="CropClinic Admin",
            actions=[{"id": "act1", "title": "Review"}],
            push_summary="Plough the land 2-3 times",
        )

        api_data = build_api_response(notif)
        self.assertEqual(api_data["id"], notif.id)
        self.assertEqual(api_data["notification_id"], str(notif.id))
        self.assertEqual(api_data["type"], "alert")
        self.assertEqual(api_data["title"], "Paddy Needs Attention Today")
        self.assertEqual(api_data["description"], "Plough the land 2-3 times")
        self.assertEqual(api_data["route"], "/cropplan/:cropplanid")
        self.assertEqual(api_data["priority"], "high")
        self.assertEqual(api_data["query_id"], "")
        self.assertEqual(api_data["request_id"], str(notif.id))
        self.assertEqual(api_data["project"], "simplifyagri-farm")
        self.assertEqual(api_data["sender_name"], "CropClinic Admin")
        self.assertIsInstance(api_data["actions"], list)
        self.assertEqual(api_data["actions"], [{"id": "act1", "title": "Review"}])
        self.assertIs(api_data["is_read"], False)
        self.assertEqual(api_data["date"], str(timezone.now().date()))

    def test_notification_list_view_unified_contract(self):
        from rest_framework.test import APIClient
        client = APIClient()
        client.force_authenticate(user=self.farmer)

        Notification.objects.create(
            user=self.farmer,
            title="Paddy Needs Attention Today",
            message="Plough the land 2-3 times",
            date=timezone.now().date(),
            payload_type="alert",
            route="/cropplan/:cropplanid",
            priority="high",
            sender_name="",
            actions=[],
        )

        response = client.get("/api/v1/notifications/")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(len(response.data) >= 1)
        item = response.data[0]

        required_keys = [
            "id", "notification_id", "type", "title", "description",
            "route", "priority", "query_id", "request_id", "project",
            "sender_name", "actions", "is_read", "date"
        ]
        for key in required_keys:
            self.assertIn(key, item, f"Missing key '{key}' in unified notification API response")


