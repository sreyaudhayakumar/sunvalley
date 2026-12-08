"""Translated crop / variety / plan names and plan rows (Malayalam, Tamil, Hindi).
The English `name` / `stage` / `action` never change, so logic like is_banana keeps working."""
import csv
import io
import os
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.utils import translation
from openpyxl import Workbook
from rest_framework.test import APIClient

from accounts.models import CustomUser
from common_testing.fixtures import make_user
from crops.models import CropMaster, CropPlanRow, CropVariety
from crops.serializers.plan_serializers import CropPlanRowSerializer
from crops.services.plan_excel import read_plan_sheet
from harvest.services import booking_rules

API = "/api/v1/crops/"


def excel(header, *rows):
    book = Workbook()
    book.active.append(header)
    for row in rows:
        book.active.append(list(row))
    buffer = io.BytesIO()
    book.save(buffer)
    return SimpleUploadedFile("plan.xlsx", buffer.getvalue())


class TranslatedNameTests(TestCase):
    def setUp(self):
        self.banana = CropMaster.objects.create(name="Banana", name_ml="വാഴ")
        self.tomato = CropMaster.objects.create(name="Tomato")  # no translation
        self.nendran = CropVariety.objects.create(name="Nendran", name_ml="നേന്ത്രൻ", crop_master=self.banana)
        self.client = APIClient()
        self.client.force_authenticate(make_user("+919811100010", "Admin", CustomUser.SUNVALLEY_ADMIN))

    def names(self, url, **headers):
        return [row["name"] for row in self.client.get(url, **headers).json()]

    def test_master_list_in_request_language(self):
        self.assertEqual(self.names(API + "master-crop/"), ["Banana", "Tomato"])
        self.assertEqual(self.names(API + "master-crop/", HTTP_LANGUAGE="ml"), ["വാഴ", "Tomato"])
        # no Tamil name saved in this test -> English
        self.assertEqual(self.names(API + "master-crop/", HTTP_LANGUAGE="ta"), ["Banana", "Tomato"])
        self.banana.name_ta, self.banana.name_hi = "வாழை", "केला"
        self.banana.save()
        self.assertEqual(self.names(API + "master-crop/", HTTP_LANGUAGE="ta"), ["வாழை", "Tomato"])
        self.assertEqual(self.names(API + "master-crop/", HTTP_LANGUAGE="hi"), ["केला", "Tomato"])

    def test_english_name_and_logic_unchanged(self):
        with translation.override("ml"):
            self.assertEqual(self.banana.name, "Banana")
            self.assertEqual(self.banana.translated_name, "വാഴ")
            self.assertTrue(booking_rules.is_banana(self.banana))
            self.assertEqual(self.nendran.translated_name, "നേന്ത്രൻ")

    def test_csv_export_and_import(self):
        path = os.path.join(tempfile.mkdtemp(), "names.csv")
        call_command("crop_translations", "export", path, stdout=io.StringIO())
        with open(path, newline="", encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        tomato = next(r for r in rows if r["model"] == "crop_master" and r["name"] == "Tomato")
        tomato["name_ml"] = "തക്കാളി"
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

        call_command("crop_translations", "import", path, "--dry-run", stdout=io.StringIO())
        self.tomato.refresh_from_db()
        self.assertEqual(self.tomato.name_ml, "")
        call_command("crop_translations", "import", path, stdout=io.StringIO())
        self.tomato.refresh_from_db()
        self.assertEqual((self.tomato.name, self.tomato.name_ml), ("Tomato", "തക്കാളി"))


    def test_csv_import_matches_by_name_when_ids_differ(self):
        path = os.path.join(tempfile.mkdtemp(), "server.csv")
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(["model", "id", "name", "name_ml", "name_ta", "name_hi"])
            writer.writerow(["crop_master", 99999, "Tomato", "തക്കാളി", "", ""])        # id from another database
            writer.writerow(["crop_master", self.banana.id, "Tomato", "തക്കാളി", "", ""])  # id of another crop
            writer.writerow(["crop_master", 88888, "Unknown crop", "x", "", ""])      # not found: skipped
        out = io.StringIO()
        call_command("crop_translations", "import", path, stdout=out)
        self.tomato.refresh_from_db()
        self.banana.refresh_from_db()
        self.assertEqual(self.tomato.name_ml, "തക്കാളി")
        self.assertEqual(self.banana.name_ml, "വാഴ")  # untouched
        self.assertIn("[4]", out.getvalue())


class PlanRowTranslationTests(TestCase):
    def test_excel_translation_columns(self):
        rows = read_plan_sheet(excel(
            ["Day", "Stage", "Action", "Stage (ml)", "Action (ML)", "stage_ta"],
            [1, "Planting", "Plant suckers", "നടീൽ", "കന്ന് നടുക", ""],
            [5, "Care", None, "", "", "பராமரிப்பு"],
        ))
        self.assertEqual(rows[0].translations, {"stage_ml": "നടീൽ", "action_ml": "കന്ന് നടുക"})
        self.assertEqual(rows[1].translations, {"stage_ta": "பராமரிப்பு"})

    def test_old_excel_without_translation_columns(self):
        rows = read_plan_sheet(excel(["Day", "Stage", "Action"], [1, "Planting", "Plant suckers"]))
        self.assertEqual((rows[0].stage, rows[0].action, rows[0].translations), ("Planting", "Plant suckers", {}))

    def test_row_answer_in_language_and_farmer_edit_clears_translation(self):
        from common_testing.fixtures import build_farm_world, build_sunvalley_world
        w = build_farm_world(build_sunvalley_world())
        row = CropPlanRow.objects.filter(user_crop_plan=w.plan).first()
        row.stage, row.action, row.stage_ml, row.action_ml = "Planting", "Plant suckers", "നടീൽ", "കന്ന് നടുക"
        row.save()

        data = CropPlanRowSerializer(row, context={"row_numbers": {}}).data
        self.assertEqual((data["stage"], data["action"]), ("Planting", "Plant suckers"))
        with translation.override("ml"):
            data = CropPlanRowSerializer(row, context={"row_numbers": {}}).data
            self.assertEqual((data["stage"], data["action"]), ("നടീൽ", "കന്ന് നടുക"))

        serializer = CropPlanRowSerializer(row, data={"action": "Water daily"}, partial=True)
        self.assertTrue(serializer.is_valid(), serializer.errors)
        serializer.save()
        row.refresh_from_db()
        self.assertEqual((row.action, row.action_ml, row.stage_ml), ("Water daily", None, "നടീൽ"))
        with translation.override("ml"):
            self.assertEqual(CropPlanRowSerializer(row, context={"row_numbers": {}}).data["action"], "Water daily")
