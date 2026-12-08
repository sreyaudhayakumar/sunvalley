"""Answer language: the `language` header, else English (never Accept-Language or the saved language).
Notifications are written in the recipient's saved language."""
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from accounts.models import CustomUser
from accounts.services import authentication_service
from common_testing.fixtures import make_user
from notifications.models import Notification
from notifications.services.harvest_triggers import notify_farmer_harvest_verified

LANGUAGE = "/api/v1/accounts/language/"
BAD_CODE_EN = "Choose one of these languages: en, ml, ta, hi."
BAD_CODE_ML = "ഈ ഭാഷകളിൽ ഒന്ന് തിരഞ്ഞെടുക്കുക: en, ml, ta, hi."


class LanguageTests(TestCase):
    def setUp(self):
        self.farmer = make_user("+919811100001", "Ravi", CustomUser.FARMER)

    def client_for(self, user, **headers):
        """Real JWT login (not force_authenticate), so the language step in the auth class runs."""
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}", **headers)
        return client

    def test_default_is_english_and_unchanged(self):
        r = self.client_for(self.farmer).patch(LANGUAGE, {"language": "xx"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json(), {"error": BAD_CODE_EN})

    def test_before_login(self):
        body = {"phone_number": "9811100001", "mpin": "9999"}
        r = APIClient().post("/api/v1/accounts/login/", body, format="json", HTTP_LANGUAGE="ml")
        self.assertIn("MPIN തെറ്റാണ്.", str(r.json()))
        self.assertEqual(r["Content-Language"], "ml")
        # a phone set to Malayalam sends this on its own: still English
        r = APIClient().post("/api/v1/accounts/login/", body, format="json", HTTP_ACCEPT_LANGUAGE="ml")
        self.assertIn("Invalid MPIN.", str(r.json()))
        self.assertEqual(r["Content-Language"], "en")

    def test_english_without_header_even_when_malayalam_is_saved(self):
        self.farmer.preferred_language = "ml"
        self.farmer.save()
        r = self.client_for(self.farmer).patch(LANGUAGE, {"language": "xx"}, format="json")
        self.assertEqual(r.json()["error"], BAD_CODE_EN)
        self.assertEqual(r["Content-Language"], "en")

    def test_one_malayalam_request_does_not_change_the_next(self):
        from common_testing.fixtures import build_sunvalley_world
        w = build_sunvalley_world()
        w.sunvalley_crop.local_name_ml = "നേന്ത്രവാഴ"
        w.sunvalley_crop.save()
        url = "/api/v1/crops/farmer/sunvalley-crops/"

        def names(**headers):
            row = self.client_for(w.farmer, **headers).get(url).json()["sunvalley_crops"][0]
            return row["local_name"], row["display_name"]

        manglish, malayalam = ("Nendran Vazha",) * 2, ("നേന്ത്രവാഴ",) * 2
        self.assertEqual(names(), manglish)
        self.assertEqual(names(HTTP_LANGUAGE="ml"), malayalam)
        self.assertEqual(names(), manglish)
        self.assertEqual(names(HTTP_ACCEPT_LANGUAGE="ml-IN,ml;q=0.9"), manglish)

    def test_phone_accept_language_is_ignored(self):
        # phones (iOS) send Accept-Language with the phone's language on every request
        r = self.client_for(self.farmer, HTTP_ACCEPT_LANGUAGE="ml").patch(LANGUAGE, {"language": "xx"}, format="json")
        self.assertEqual(r.json()["error"], BAD_CODE_EN)

    def test_language_header(self):
        r = self.client_for(self.farmer, HTTP_LANGUAGE="ml").patch(LANGUAGE, {"language": "xx"}, format="json")
        self.assertEqual(r.json()["error"], BAD_CODE_ML)
        self.assertEqual(r["Content-Language"], "ml")

    def test_language_header_wins_over_accept_language(self):
        client = self.client_for(self.farmer, HTTP_LANGUAGE="en", HTTP_ACCEPT_LANGUAGE="ml")
        self.assertEqual(client.patch(LANGUAGE, {"language": "xx"}, format="json").json()["error"], BAD_CODE_EN)

    def test_unknown_language_header_is_ignored(self):
        self.farmer.preferred_language = "ml"
        self.farmer.save()
        client = self.client_for(self.farmer, HTTP_LANGUAGE="xx")
        self.assertEqual(client.patch(LANGUAGE, {"language": "xx"}, format="json").json()["error"], BAD_CODE_EN)

    def test_language_header_wins_over_saved_language(self):
        self.farmer.preferred_language = "ml"
        self.farmer.save()
        r = self.client_for(self.farmer, HTTP_LANGUAGE="en").patch(LANGUAGE, {"language": "xx"}, format="json")
        self.assertEqual(r.json()["error"], BAD_CODE_EN)

    def test_secretary_crop_list_with_language_header(self):
        from common_testing.fixtures import build_sunvalley_world
        w = build_sunvalley_world()
        w.master.name_ml = "വാഴ"
        w.master.save()
        rows = self.client_for(w.admin, HTTP_LANGUAGE="ml").get("/api/v1/sunvalley/secretary/crops/").json()
        self.assertEqual(rows[0]["crop_master_name"], "വാഴ")
        self.assertEqual(rows[0]["local_name"], "Nendran Vazha")  # the secretary's own name stays as typed

    def test_tamil_and_hindi(self):
        expected = {
            "ta": "இந்த மொழிகளில் ஒன்றைத் தேர்ந்தெடுக்கவும்: en, ml, ta, hi.",
            "hi": "इनमें से एक भाषा चुनें: en, ml, ta, hi.",
        }
        for language, text in expected.items():
            r = self.client_for(self.farmer, HTTP_LANGUAGE=language).patch(LANGUAGE, {"language": "xx"}, format="json")
            self.assertEqual(r.json()["error"], text)
            self.assertEqual(r["Content-Language"], language)

    def test_unknown_language_falls_back_to_english(self):
        r = self.client_for(self.farmer, HTTP_ACCEPT_LANGUAGE="fr").patch(LANGUAGE, {"language": "xx"}, format="json")
        self.assertEqual(r.json()["error"], BAD_CODE_EN)

    def test_get_and_save_language(self):
        client = self.client_for(self.farmer)
        r = client.get(LANGUAGE)
        self.assertEqual(r.json()["language"], "en")
        self.assertIn({"code": "ml", "name": "Malayalam", "native_name": "മലയാളം"}, r.json()["available"])

        r = client.patch(LANGUAGE, {"language": "ML-in"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["language"], "ml")
        self.assertEqual(r.json()["message"], "ഭാഷ സേവ് ചെയ്തു.")  # answered in the new language
        self.farmer.refresh_from_db()
        self.assertEqual(self.farmer.preferred_language, "ml")

    def test_anonymous_401(self):
        self.assertEqual(APIClient().get(LANGUAGE).status_code, 401)

    def test_language_header_is_saved_for_notifications(self):
        self.client_for(self.farmer, HTTP_LANGUAGE="ml").get(LANGUAGE)
        self.farmer.refresh_from_db()
        self.assertEqual(self.farmer.preferred_language, "ml")
        # unknown header, or no header: the saved language stays
        self.client_for(self.farmer, HTTP_LANGUAGE="xx").get(LANGUAGE)
        self.client_for(self.farmer, HTTP_ACCEPT_LANGUAGE="en").get(LANGUAGE)
        self.farmer.refresh_from_db()
        self.assertEqual(self.farmer.preferred_language, "ml")
        # the next notification is in Malayalam
        harvest = SimpleNamespace(id="h-1", farmer=self.farmer, harvest_date=timezone.localdate(), verified_by=None)
        with patch("notifications.services.harvest_triggers.send_notification_push"):
            notify_farmer_harvest_verified(harvest)
        self.assertEqual(Notification.objects.get(user=self.farmer).title, "വിളവെടുപ്പ് സ്ഥിരീകരിച്ചു")
        # switching back to English saves English
        self.client_for(self.farmer, HTTP_LANGUAGE="en").get(LANGUAGE)
        self.farmer.refresh_from_db()
        self.assertEqual(self.farmer.preferred_language, "en")

    def test_update_language_ignores_unknown(self):
        authentication_service.update_language(self.farmer, "fr")
        authentication_service.update_language(self.farmer, "")
        self.farmer.refresh_from_db()
        self.assertEqual(self.farmer.preferred_language, "en")
        authentication_service.update_language(self.farmer, "hi")
        self.farmer.refresh_from_db()
        self.assertEqual(self.farmer.preferred_language, "hi")


class ApiMessageLanguageTests(TestCase):
    """API messages (Phase 3): plain, with values (was an f-string) and class-level (lazy)."""

    def setUp(self):
        self.farmer = make_user("+919811100004", "Ravi", CustomUser.FARMER)
        self.client = APIClient()
        self.client.force_authenticate(self.farmer)

    def test_plain_message(self):
        r = self.client.post("/api/v1/notifications/device-token/", {}, format="json", HTTP_LANGUAGE="ml")
        self.assertEqual(r.json(), {"error": "fcm_token ആവശ്യമാണ്"})
        r = self.client.post("/api/v1/notifications/device-token/", {}, format="json")
        self.assertEqual(r.json(), {"error": "fcm_token is required"})

    def test_message_with_value(self):
        from notifications.models import Notification as N
        for _i in range(2):
            N.objects.create(user=self.farmer, title="t", message="m", date=timezone.localdate())
        r = self.client.post("/api/v1/notifications/mark-all-read/", HTTP_LANGUAGE="ml")
        self.assertEqual(r.json()["message"], "2 അറിയിപ്പുകൾ വായിച്ചതായി രേഖപ്പെടുത്തി.")

    def test_login_error(self):
        body = {"phone_number": "9811100004", "mpin": "9999"}
        r = APIClient().post("/api/v1/accounts/login/", body, format="json", HTTP_LANGUAGE="ml")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("MPIN തെറ്റാണ്.", str(r.json()))
        r = APIClient().post("/api/v1/accounts/login/", body, format="json")
        self.assertIn("Invalid MPIN.", str(r.json()))

    def test_class_level_message_follows_request_language(self):
        from accounts.services.otp_service import OTP_LENGTH
        body = {"phone_number": "9876543210", "otp": "1", "device_id": "phone-1"}
        r = APIClient().post("/api/v1/accounts/farmer/otp/verify/", body, format="json", HTTP_LANGUAGE="ml")
        self.assertEqual(r.json()["otp"], [f"{OTP_LENGTH} അക്ക OTP നൽകുക."])
        r = APIClient().post("/api/v1/accounts/farmer/otp/verify/", body, format="json")
        self.assertEqual(r.json()["otp"], [f"Enter the {OTP_LENGTH}-digit OTP."])


class NotificationLanguageTests(TestCase):
    def notify(self, farmer):
        harvest = SimpleNamespace(id=f"h-{farmer.pk}", farmer=farmer, harvest_date=timezone.localdate(), verified_by=None)
        with patch("notifications.services.harvest_triggers.send_notification_push"):
            notify_farmer_harvest_verified(harvest)
        return Notification.objects.get(user=farmer, notification_type="harvest_verified")

    def test_written_in_the_farmers_language(self):
        ml_farmer = make_user("+919811100002", "Lekha", CustomUser.FARMER, preferred_language="ml")
        en_farmer = make_user("+919811100003", "Ravi", CustomUser.FARMER)
        ml_note, en_note = self.notify(ml_farmer), self.notify(en_farmer)
        self.assertEqual(ml_note.title, "വിളവെടുപ്പ് സ്ഥിരീകരിച്ചു")
        self.assertEqual(ml_note.push_summary, "നിങ്ങളുടെ വിളവെടുപ്പ് സ്ഥിരീകരിച്ചു.")
        self.assertEqual(ml_note.actions, [{"id": "view_harvest", "title": "കാണുക"}])
        self.assertEqual(en_note.title, "Harvest Verified")
        self.assertEqual(en_note.push_summary, "Your harvest has been verified.")
