import json
from decimal import Decimal
from unittest.mock import patch
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import CustomUser, FarmerProfile
from sunvalley_secretary.models import SunValley, SunValleyAdmin
from crops.models import Crop, CropMaster
from Traders.models import Settlement, FarmerSettlement
from notifications.models import Notification


class TradersViewsNotificationIntegrationTest(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.sunvalley = SunValley.objects.create(name="Test SunValley")
        self.admin = CustomUser.objects.create_user(
            phone_number="9876543203",
            name="Admin User",
            password="testpassword",
            user_type=CustomUser.SUNVALLEY_ADMIN,
        )
        self.sunvalley_admin = SunValleyAdmin.objects.create(
            user=self.admin,
            sunvalley=self.sunvalley,
        )
        self.farmer = CustomUser.objects.create_user(
            phone_number="9876543204",
            name="Farmer User",
            password="testpassword",
            user_type=CustomUser.FARMER,
        )
        self.farmer_profile = FarmerProfile.objects.create(
            user=self.farmer,
            sunvalley=self.sunvalley,
        )
        self.crop_master = CropMaster.objects.create(name="Banana")
        self.crop = Crop.objects.create(
            master_crop=self.crop_master,
            created_by=self.farmer,
            crop_name="Banana",
        )
        self.settlement = Settlement.objects.create(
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
        self.farmer_settlement = FarmerSettlement.objects.create(
            settlement=self.settlement,
            farmer=self.farmer,
            crop=self.crop,
            quantity_contributed=Decimal("100.00"),
            amount_payable=Decimal("5000.00"),
            paid_amount=Decimal("0.00"),
        )

    @patch("Traders.views.farmer_settlement_views.async_to_sync")
    @patch("notifications.harvest_triggers.send_notification_push")
    def test_farmer_settlement_pay_triggers_notification(self, mock_push, mock_async):
        mock_async.return_value = lambda *args, **kwargs: None
        self.client.force_authenticate(user=self.admin)
        response = self.client.post(
            f"/api/v1/traders/farmer-settlements/{self.farmer_settlement.id}/pay/",
            data=json.dumps({
                "paid_amount": "2000.00",
                "payment_method": "cash",
                "paid_date": str(timezone.now().date()),
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        notif = Notification.objects.filter(
            user=self.farmer,
            notification_type="payment_settled",
            reference_id=str(self.farmer_settlement.id),
        ).first()

        self.assertIsNotNone(notif)
        self.assertIn("₹2000.00", notif.message)
        self.assertEqual(notif.route, "/payments")
        self.assertEqual(notif.sender_name, "SunValley Admin")
        mock_push.assert_called_once()

    @patch("notifications.harvest_triggers.send_notification_push")
    def test_bank_settlement_mark_paid_triggers_notification(self, mock_push):
        self.client.force_authenticate(user=self.admin)
        response = self.client.post(
            "/api/v1/traders/bank-settlement/mark-paid/",
            data=json.dumps({
                "farmer_settlement_id": self.farmer_settlement.id,
                "amount": "1500.00",
                "transaction_id": "TXN_TEST_12345",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        notif = Notification.objects.filter(
            user=self.farmer,
            notification_type="payment_settled",
            reference_id=str(self.farmer_settlement.id),
        ).first()

        self.assertIsNotNone(notif)
        self.assertIn("₹1500.00", notif.message)
        self.assertEqual(notif.route, "/payments")
        self.assertEqual(notif.sender_name, "SunValley Admin")
        mock_push.assert_called_once()
