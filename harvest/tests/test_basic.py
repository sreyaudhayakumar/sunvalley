import json
from datetime import timedelta
from unittest.mock import patch
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import CustomUser, FarmerProfile
from sunvalley_secretary.models import SunValley, SunValleyAdmin
from crops.models import Crop, CropMaster
from harvest.models import Harvest, HarvestCrop
from notifications.models import Notification


class HarvestViewsNotificationIntegrationTest(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.sunvalley = SunValley.objects.create(name="Test SunValley")
        self.admin = CustomUser.objects.create_user(
            phone_number="9876543201",
            name="Admin User",
            password="testpassword",
            user_type=CustomUser.SUNVALLEY_ADMIN,
        )
        self.sunvalley_admin = SunValleyAdmin.objects.create(
            user=self.admin,
            sunvalley=self.sunvalley,
        )
        self.farmer = CustomUser.objects.create_user(
            phone_number="9876543202",
            name="Farmer User",
            password="testpassword",
            user_type=CustomUser.FARMER,
        )
        self.farmer_profile = FarmerProfile.objects.create(
            user=self.farmer,
            sunvalley=self.sunvalley,
        )
        self.crop_master = CropMaster.objects.create(name="Tomato")
        self.crop = Crop.objects.create(
            master_crop=self.crop_master,
            created_by=self.farmer,
            crop_name="Tomato",
        )

    @patch("harvest.views.realtime.async_to_sync")
    @patch("notifications.harvest_triggers.send_notification_push")
    def test_farmer_harvest_submit_triggers_notification(self, mock_push, mock_async):
        mock_async.return_value = lambda *args, **kwargs: None
        self.client.force_authenticate(user=self.farmer)

        response = self.client.post(
            "/api/v1/harvest/farmer/submit/",
            data=json.dumps({
                # today closes at the booking cutoff, tomorrow is always open
                "harvest_date": str(timezone.localdate() + timedelta(days=1)),
                "crop": self.crop_master.id,
                "expected_quantity": 50,
                "grade": "A",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        notif = Notification.objects.filter(
            user=self.admin,
            notification_type="harvest_submitted",
        ).first()
        self.assertIsNotNone(notif)
        self.assertEqual(notif.route, "/admin/harvest")
        mock_push.assert_called_once()

    @patch("notifications.harvest_triggers.send_notification_push")
    def test_verify_harvest_triggers_notification(self, mock_push):
        harvest = Harvest.objects.create(
            farmer=self.farmer,
            sunvalley=self.sunvalley,
            harvest_date=timezone.now().date(),
            status="submitted",
        )
        harvest_crop = HarvestCrop.objects.create(
            harvest=harvest,
            crop=self.crop,
            expected_quantity=50,
            grade="A",
        )

        self.client.force_authenticate(user=self.admin)
        response = self.client.post(
            f"/api/v1/harvest/admin/verify/{harvest.id}/",
            data=json.dumps({
                "crops": [
                    {
                        "harvest_crop_id": harvest_crop.id,
                        "submitted_quantity": 48,
                    }
                ]
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        harvest.refresh_from_db()
        self.assertEqual(harvest.status, "verified")

        notif = Notification.objects.filter(
            user=self.farmer,
            notification_type="harvest_verified",
            reference_id=str(harvest.id),
        ).first()
        self.assertIsNotNone(notif)
        self.assertEqual(notif.route, "/harvest")
        mock_push.assert_called_once()
