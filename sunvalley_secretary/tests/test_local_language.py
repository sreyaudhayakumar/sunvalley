"""
Malayalam mode shows everything in Malayalam: SunValley local names (typed in Manglish, written in
Malayalam script by Gemini), crop names inside notifications, and the translation files.
Gemini is never called here: manglish_to_scripts / _call_gemini are replaced.
"""
from decimal import Decimal
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone, translation

from crops.management.commands.check_translations import untranslated_messages
from crops.models import Crop
from crops.services.local_names import LocalNames, crop_label
from harvest.tests.test_nendran_types import NendranTypesBase
from notifications.models import Notification
from sunvalley_secretary.models import SunValleyCrop
from sunvalley_secretary.services import local_name_scripts

KAPPA = {"ml": "കപ്പ", "ta": "மரவள்ளி", "hi": "कसावा"}


class SyncThread:
    """threading.Thread stand-in that runs the target at once (so the test sees the result)."""

    def __init__(self, target, args=(), daemon=None):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


class Base(NendranTypesBase):
    def setUp(self):
        super().setUp()
        self.banana.name_ml, self.banana.name_ta, self.banana.name_hi = "വാഴ", "வாழை", "केला"
        self.banana.save()
        self.v_nendran.name_ml = "നേന്ത്രൻ"
        self.v_nendran.save()
        for target, value in (
            ("sunvalley_secretary.services.local_name_scripts.threading.Thread", SyncThread),
            # the background run closes its DB connection; inside a test that would end the test's transaction
            ("sunvalley_secretary.services.local_name_scripts.connection", mock.Mock()),
        ):
            patcher = mock.patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def ml(self, client):
        client.credentials(HTTP_LANGUAGE="ml")
        return client


class DisplayNameTests(Base):
    def test_translated_display_name(self):
        with translation.override("ml"):
            self.nendran.local_name_ml = "നേന്ത്രൻ കുല"
            self.assertEqual(self.nendran.translated_display_name, "നേന്ത്രൻ കുല")  # own script
            self.nendran.local_name_ml = ""
            self.assertEqual(self.nendran.translated_display_name, "വാഴ - നേന്ത്രൻ")  # master + variety
            self.assertEqual(self.njali.translated_display_name, "വാഴ")  # variety without Malayalam: master only
            tomato = SunValleyCrop(sunvalley=self.sunvalley, crop_master=self.tomato, local_name="thakkali")
            self.assertEqual(tomato.translated_display_name, "thakkali")  # nothing in Malayalam yet
        with translation.override("en"):
            self.nendran.local_name_ml = "നേന്ത്രൻ കുല"
            self.assertEqual(self.nendran.translated_display_name, "Nendran")  # English: as typed

    def test_local_names_and_crop_label_follow_language(self):
        self.njali.local_name_ml = "ഞാലിപ്പൂവൻ"
        self.njali.save()
        with translation.override("ml"):
            self.assertEqual(LocalNames().get(self.sunvalley.id, self.banana.id, self.v_njali.id), "ഞാലിപ്പൂവൻ")
            self.assertEqual(crop_label(self.c_njali), "ഞാലിപ്പൂവൻ")
            other = Crop.objects.create(created_by=self.farmer, master_crop=self.tomato, crop_name="My tomato")
            self.assertEqual(crop_label(other), "My tomato")  # Tomato has no Malayalam: as typed
            self.tomato.name_ml = "തക്കാളി"
            self.tomato.save()
            self.assertEqual(crop_label(other), "തക്കാളി")
        with translation.override("en"):
            self.assertEqual(LocalNames().get(self.sunvalley.id, self.banana.id, self.v_njali.id), "Njali poovan")


@override_settings(LOCAL_NAME_SCRIPTS_ENABLED=True, GEMINI_API_KEY="test-key")
class ManglishConversionTests(Base):
    URL = "/api/v1/sunvalley/secretary/crops/"

    def create(self, **body):
        with self.captureOnCommitCallbacks(execute=True):
            r = self.s.post(self.URL, {"crop_master": self.tomato.id, **body}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return SunValleyCrop.objects.get(pk=r.json()["id"])

    def test_new_local_name_is_written_in_each_script(self):
        with mock.patch.object(local_name_scripts, "_call_gemini", return_value='{"ml": "കപ്പ", "ta": "மரவள்ளி", "hi": "कसावा"}') as gemini:
            crop = self.create(local_name="kappa")
        gemini.assert_called_once_with("kappa")
        self.assertEqual((crop.local_name, crop.local_name_ml, crop.local_name_ta, crop.local_name_hi),
                         ("kappa", "കപ്പ", "மரவள்ளி", "कसावा"))
        # the secretary list in Malayalam shows it; local_name stays the typed text they edit
        row = next(r for r in self.ml(self.s).get(self.URL).json() if r["id"] == crop.id)
        self.assertEqual((row["display_name"], row["local_name"], row["local_name_ml"]), ("കപ്പ", "kappa", "കപ്പ"))

    def test_rename_converts_again_and_hand_correction_is_kept(self):
        with mock.patch.object(local_name_scripts, "manglish_to_scripts", return_value=KAPPA):
            crop = self.create(local_name="kappa", local_name_ml="കപ്പക്കിഴങ്ങ്")
        self.assertEqual((crop.local_name_ml, crop.local_name_ta), ("കപ്പക്കിഴങ്ങ്", "மரவள்ளி"))  # hand value kept

        with mock.patch.object(local_name_scripts, "manglish_to_scripts", return_value={"ml": "മരച്ചീനി"}) as gemini:
            with self.captureOnCommitCallbacks(execute=True):
                self.s.patch(f"{self.URL}{crop.id}/", {"is_active": False}, format="json")
            gemini.assert_not_called()  # name not changed: no new conversion
            with self.captureOnCommitCallbacks(execute=True):
                self.s.patch(f"{self.URL}{crop.id}/", {"local_name": "maracheeni"}, format="json")
        crop.refresh_from_db()
        self.assertEqual((crop.local_name_ml, crop.local_name_ta), ("മരച്ചീനി", ""))  # old scripts cleared

    def test_gemini_failure_still_saves(self):
        with mock.patch.object(local_name_scripts, "_call_gemini", side_effect=OSError("down")):
            crop = self.create(local_name="kappa")
        self.assertEqual((crop.local_name, crop.local_name_ml), ("kappa", ""))
        with translation.override("ml"):
            self.assertEqual(crop.translated_display_name, "kappa")  # Tomato has no Malayalam in this test

    def test_bad_gemini_answer_is_ignored(self):
        for answer in ("not json", "[1, 2]", '{"ml": 5}'):
            with mock.patch.object(local_name_scripts, "_call_gemini", return_value=answer):
                self.assertEqual(local_name_scripts.manglish_to_scripts("kappa"), {})

    @override_settings(LOCAL_NAME_SCRIPTS_ENABLED=False)
    def test_switched_off(self):
        with mock.patch.object(local_name_scripts, "_call_gemini") as gemini:
            self.create(local_name="kappa")
        gemini.assert_not_called()

    def test_fill_command(self):
        SunValleyCrop.objects.filter(pk__in=[self.nendran.pk, self.njali.pk]).update(local_name="kappa")
        with mock.patch.object(local_name_scripts, "_call_gemini", return_value='{"ml": "കപ്പ", "ta": "x", "hi": "y"}') as gemini:
            call_command("local_name_translations", "fill", "--delay", "0", stdout=mock.MagicMock())
        # 4 list crops, 3 different names (kappa twice): Gemini is asked once per name
        self.assertEqual(gemini.call_count, 3)
        self.assertEqual(SunValleyCrop.objects.get(pk=self.njali.pk).local_name_ml, "കപ്പ")


class FarmerScreensInMalayalamTests(Base):
    def test_booking_options(self):
        SunValleyCrop.objects.filter(pk=self.nendran.pk).update(local_name_ml="നേന്ത്രൻ")
        SunValleyCrop.objects.filter(pk=self.idiv.pk).update(local_name_ml="നേന്ത്രൻ ഇടിവ്")
        crops = self.ml(self.f).get("/api/v1/harvest/farmer/booking-options/").json()["crops"]
        nendran = next(c for c in crops if c["sunvalley_crop"] == self.nendran.id)
        self.assertEqual((nendran["display_name"], nendran["local_name"]), ("നേന്ത്രൻ", "നേന്ത്രൻ"))
        self.assertIn("നേന്ത്രൻ ഇടിവ്", [t["local_name"] for t in nendran["types"]])
        njali = next(c for c in crops if c["sunvalley_crop"] == self.njali.id)
        self.assertEqual(njali["local_name"], "വാഴ")  # no Malayalam script yet: the master crop in Malayalam

        self.f.credentials(HTTP_LANGUAGE="en")
        crops = self.f.get("/api/v1/harvest/farmer/booking-options/").json()["crops"]
        self.assertEqual(next(c for c in crops if c["sunvalley_crop"] == self.njali.id)["local_name"], "Njali poovan")


    def test_farmer_sunvalley_crop_list(self):
        SunValleyCrop.objects.filter(pk=self.nendran.pk).update(local_name_ml="നേന്ത്രൻ")
        rows = self.ml(self.f).get("/api/v1/crops/farmer/sunvalley-crops/").json()["sunvalley_crops"]
        nendran = next(r for r in rows if r["id"] == self.nendran.id)
        self.assertEqual((nendran["local_name"], nendran["display_name"]), ("നേന്ത്രൻ", "നേന്ത്രൻ"))
        # the secretary's list keeps the typed name in local_name (the box they edit)
        rows = self.ml(self.s).get("/api/v1/sunvalley/secretary/crops/").json()
        self.assertEqual(next(r for r in rows if r["id"] == self.nendran.id)["local_name"], "Nendran")


class NotificationCropNameTests(Base):
    def test_payment_notification_uses_the_malayalam_crop_name(self):
        from notifications.services.harvest_triggers import notify_farmer_payment
        from Traders.models import FarmerSettlement, Settlement

        self.farmer.preferred_language = "ml"
        self.farmer.save()
        SunValleyCrop.objects.filter(pk=self.njali.pk).update(local_name_ml="ഞാലിപ്പൂവൻ")
        settlement = Settlement.objects.create(
            sunvalley=self.sunvalley, settlement_date=timezone.localdate(), total_yield=Decimal("10"), total_sold=Decimal("10"),
            avg_price_per_kg=Decimal("50"), total_revenue=Decimal("500"), commission_percentage=Decimal("5"),
            commission_amount=Decimal("25"), net_payable=Decimal("475"),
        )
        farmer_settlement = FarmerSettlement.objects.create(
            settlement=settlement, farmer=self.farmer, crop=Crop.objects.get(pk=self.c_njali.pk),
            quantity_contributed=Decimal("10"), amount_payable=Decimal("500"), paid_amount=Decimal("500"),
        )
        with mock.patch("notifications.services.harvest_triggers.send_notification_push"):
            notify_farmer_payment(farmer_settlement, Decimal("500.00"))
        message = Notification.objects.get(user=self.farmer, notification_type="payment_settled").message
        self.assertIn("ഞാലിപ്പൂവൻ", message)
        self.assertNotIn("Njali", message)


class TranslationFilesTests(TestCase):
    def test_every_message_is_translated(self):
        # a new _("...") message must get its Malayalam / Tamil / Hindi text before it ships
        for language in ("ml", "ta", "hi"):
            self.assertEqual(untranslated_messages(language), [], language)
