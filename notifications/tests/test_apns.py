"""iPhone pushes: the FCM message carries a visible APNs alert next to the data-only part Android uses."""
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from accounts.models import CustomUser
from notifications.models import Notification
from notifications.services.push import build_apns_config, send_notification_push


class ApnsTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user("+919811100030", "1111", name="Ravi", user_type=CustomUser.FARMER,
                                                   fcm_token="tok-ios")

    def note(self, **kw):
        defaults = dict(user=self.user, title="Harvest Verified", message="Your harvest for 2026-11-27 has been verified.",
                        push_summary="Your harvest has been verified.", date=timezone.localdate(), payload_type="announce")
        defaults.update(kw)
        return Notification.objects.create(**defaults)

    def alert(self, notification):
        apns = build_apns_config(notification)
        return apns, apns.payload.aps

    def test_announce_alert(self):
        apns, aps = self.alert(self.note())
        self.assertEqual(apns.headers, {"apns-push-type": "alert", "apns-priority": "10"})
        self.assertEqual((aps.alert.title, aps.alert.body), ("Harvest Verified", "Your harvest has been verified."))
        self.assertEqual(aps.sound, "default")

    def test_chat_message_alert_uses_sender(self):
        n = self.note(payload_type="message", title="Reply from Crop Expert", sender_name="CropClinic Admin",
                      message="Spray copper oxychloride", push_summary="", reference_id="q-1")
        _apns, aps = self.alert(n)
        self.assertEqual((aps.alert.title, aps.alert.body), ("CropClinic Admin", "Spray copper oxychloride"))

    def test_message_sent_with_data_and_apns(self):
        with patch("notifications.services.push.init_firebase"), \
             patch("notifications.services.push.messaging.send", return_value="projects/x/messages/1") as send:
            self.assertEqual(send_notification_push(self.note()), "projects/x/messages/1")
        message = send.call_args.args[0]
        self.assertEqual(message.token, "tok-ios")
        self.assertIsNone(message.notification)          # Android stays data-only
        self.assertEqual(message.data["type"], "announce")
        self.assertEqual(message.apns.payload.aps.alert.title, "Harvest Verified")
