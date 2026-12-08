"""Additive notification API changes: mark one read, detail, paging, types, device token, dead-token cleanup."""
from unittest import skipUnless
from unittest.mock import MagicMock, patch

from django.apps import apps
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import CustomUser
from notifications.models import Notification
from notifications.services import send_notification_push
from notifications.services.firebase import firebase_credentials_path

API = "/api/v1/notifications/"


def note(user, title="Harvest Verified", kind="harvest_verified", payload_type="announce", **kw):
    return Notification.objects.create(user=user, title=title, message=f"{title} text", date=timezone.localdate(),
                                       notification_type=kind, payload_type=payload_type, **kw)


class StandardApiTests(TestCase):
    def setUp(self):
        self.farmer = CustomUser.objects.create_user("+919000000011", "1111", name="Ravi", user_type=CustomUser.FARMER,
                                                     fcm_token="tok-ravi")
        self.other = CustomUser.objects.create_user("+919000000012", "2222", name="Lekha", user_type=CustomUser.FARMER)
        self.mine = [note(self.farmer, f"N{i}") for i in range(5)]
        self.chat = note(self.farmer, "Reply from Crop Expert", "expert_query_reply", "message", reference_id="q-1")
        self.theirs = note(self.other, "Other")
        self.c = APIClient()
        self.c.force_authenticate(self.farmer)

    # ---- mark one read
    def test_mark_read_by_url_id(self):
        r = self.c.patch(f"{API}mark-read/{self.mine[0].id}/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["unread_count"], 5)
        self.mine[0].refresh_from_db()
        self.assertTrue(self.mine[0].is_read)

    def test_mark_read_old_url_with_body_id_and_query(self):
        self.assertEqual(self.c.patch(f"{API}mark-read/", {"id": self.mine[1].id}, format="json").status_code, 200)
        self.assertEqual(self.c.patch(f"{API}mark-read/?id={self.mine[2].id}").status_code, 200)
        self.assertEqual(self.c.post(f"{API}notifications/mark-read/{self.mine[3].id}/").status_code, 200)

    def test_mark_read_errors(self):
        self.assertEqual(self.c.patch(f"{API}mark-read/").status_code, 400)
        self.assertEqual(self.c.patch(f"{API}mark-read/", {"id": "abc"}, format="json").status_code, 400)
        self.assertEqual(self.c.patch(f"{API}mark-read/{self.theirs.id}/").status_code, 404)
        self.assertEqual(self.c.patch(f"{API}mark-read/999999/").status_code, 404)
        self.assertEqual(self.c.get(f"{API}mark-read/").status_code, 405)

    # ---- mark all
    def test_mark_all_by_type_then_all(self):
        r = self.c.post(f"{API}mark-all-read/?notification_type=expert_query_reply")
        self.assertEqual(r.json()["updated"], 1)
        self.assertEqual(r.json()["unread_count"], 5)
        r = self.c.post(f"{API}mark-all-read/")
        self.assertEqual(r.json()["message"], "5 notifications marked as read.")
        self.assertEqual(r.json()["unread_count"], 0)
        self.assertFalse(Notification.objects.get(id=self.theirs.id).is_read)

    def test_empty_json_body_is_fine(self):
        r = self.c.generic("POST", f"{API}mark-all-read/", "", content_type="application/json")
        self.assertEqual(r.status_code, 200)
        r = self.c.generic("PATCH", f"{API}mark-read/?id={self.mine[0].id}", "", content_type="application/json")
        self.assertEqual(r.status_code, 200)

    # ---- detail
    def test_detail(self):
        r = self.c.get(f"{API}{self.chat.id}/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["title"], "")  # contract unchanged
        self.assertEqual(r.json()["display_title"], "Reply from Crop Expert")
        self.assertEqual(self.c.get(f"{API}{self.theirs.id}/").status_code, 404)

    # ---- list unchanged without paging, new keys only
    def test_list_old_shape_plus_new_keys(self):
        r = self.c.get(API)
        self.assertIsInstance(r.json(), list)
        self.assertEqual(len(r.json()), 6)
        row = r.json()[0]
        for key in ("id", "title", "message", "notification_type", "type", "description", "is_read", "display_title", "type_label"):
            self.assertIn(key, row)

    def test_list_paging(self):
        r = self.c.get(API, {"page": 2, "page_size": 4})
        body = r.json()
        self.assertEqual((body["count"], body["page"], body["total_pages"]), (6, 2, 2))
        self.assertEqual(len(body["results"]), 2)
        self.assertIsNone(body["next"])
        self.assertIn("page=1", body["previous"])
        self.assertEqual(r["X-Total-Count"], "6")
        self.assertEqual(self.c.get(API, {"page": "x"}).status_code, 400)
        self.assertEqual(self.c.get(API, {"page_size": 500}).json()["page_size"], 100)

    def test_types(self):
        r = self.c.get(f"{API}types/")
        self.assertIn({"notification_type": "payment_settled", "label": "Payment received", "for": "farmer"}, r.json())

    # ---- device token
    def test_device_token_save_and_remove(self):
        self.assertEqual(self.c.post(f"{API}device-token/", {"fcm_token": "tok-new"}, format="json").status_code, 200)
        self.farmer.refresh_from_db()
        self.assertEqual(self.farmer.fcm_token, "tok-new")
        self.assertEqual(self.c.post(f"{API}device-token/", {}, format="json").status_code, 400)
        r = self.c.delete(f"{API}device-token/", {"fcm_token": "tok-old-phone"}, format="json")
        self.assertFalse(r.json()["removed"])  # another phone's token: kept
        r = self.c.delete(f"{API}device-token/", {"fcm_token": "tok-new"}, format="json")
        self.assertTrue(r.json()["removed"])
        self.farmer.refresh_from_db()
        self.assertIsNone(self.farmer.fcm_token)

    def test_anonymous_401(self):
        anon = APIClient()
        for method, url in (("get", API), ("get", f"{API}types/"), ("post", f"{API}device-token/"), ("patch", f"{API}mark-read/1/")):
            self.assertEqual(getattr(anon, method)(url).status_code, 401)


class PushHelpersTests(TestCase):
    def setUp(self):
        self.farmer = CustomUser.objects.create_user("+919000000011", "1111", name="Ravi", user_type=CustomUser.FARMER,
                                                     fcm_token="tok-dead")

    def _send_with_error(self, exc):
        n = note(self.farmer)
        fake = MagicMock()
        fake.send.side_effect = exc
        with patch("notifications.services.push.messaging", fake), patch("notifications.services.push.init_firebase"):
            self.assertIsNone(send_notification_push(n))
        self.farmer.refresh_from_db()

    def test_dead_token_is_cleared(self):
        UnregisteredError = type("UnregisteredError", (Exception,), {})
        self._send_with_error(UnregisteredError("Requested entity was not found."))
        self.assertIsNone(self.farmer.fcm_token)

    def test_network_error_keeps_token(self):
        self._send_with_error(ConnectionError("timeout"))
        self.assertEqual(self.farmer.fcm_token, "tok-dead")

    def test_credentials_path(self):
        with self.settings(FIREBASE_CREDENTIALS_PATH="/etc/keys/fb.json"):
            self.assertEqual(firebase_credentials_path(), "/etc/keys/fb.json")
        with self.settings(FIREBASE_CREDENTIALS_PATH=None):
            path = firebase_credentials_path()
            self.assertNotIn("\\\\", path)
            # Compare with "/" so the check also passes on Windows, where os.path.join uses "\".
            self.assertTrue(path.replace("\\", "/").endswith("firebase/simplifyagri-farm-firebase-adminsdk-fbsvc-764440f615.json"))


@skipUnless(apps.is_installed("todo"), "the `todo` app is not in INSTALLED_APPS, so send_todo_notifications cannot run")
class TodoCommandTests(TestCase):
    def test_two_tasks_same_day_both_notified(self):
        from todo.models import Todo
        farmer = CustomUser.objects.create_user("+919000000011", "1111", name="Ravi", user_type=CustomUser.FARMER)
        tomorrow = timezone.localdate() + timezone.timedelta(days=1)
        Todo.objects.create(user=farmer, title="Check drip lines", task_date=tomorrow)
        Todo.objects.create(user=farmer, title="Buy urea", task_date=tomorrow)
        with patch("notifications.management.commands.send_todo_notifications.send_notification_push"):
            call_command("send_todo_notifications", stdout=MagicMock())
            call_command("send_todo_notifications", stdout=MagicMock())  # second run: no duplicates
        self.assertEqual(Notification.objects.filter(user=farmer, notification_type="todo").count(), 2)
