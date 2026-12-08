"""
What would still show in English for a language.

  python manage.py check_translations ml        (also: ta, hi)

Lists: API / notification messages without a translation (locale/<lang>/LC_MESSAGES/django.po),
crops, varieties and default plans without a translated name, default plan rows without a
translated stage / action, and SunValley local names that show in English in that language.
Exits with code 1 when something is missing, so it can run in a deploy script.
"""
import ast
import re
import sys
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from crops.models import CropMaster, CropVariety, DefaultCropPlan
from crops.models.plan import DefaultCropPlanRow
from crops.models.translated import TRANSLATED_LANGUAGES
from sunvalley_secretary.models import SunValleyCrop

ENTRY = re.compile(r'^msgid ((?:".*"\n?)+)msgstr ((?:".*"\n?)+)', re.M)


def untranslated_messages(language):
    """msgids of locale/<language>/django.po with an empty (or fuzzy) translation."""
    path = Path(settings.BASE_DIR) / "locale" / language / "LC_MESSAGES" / "django.po"
    text = path.read_text(encoding="utf-8")
    missing = []
    for entry in text.split("\n\n")[1:]:
        if entry.lstrip().startswith("#~"):
            continue
        match = ENTRY.search(entry)
        if not match:
            continue
        msgid, msgstr = ("".join(ast.literal_eval(x) for x in group.split("\n") if x.strip()) for group in match.groups())
        if msgid and (not msgstr or "#, fuzzy" in entry):
            missing.append(msgid)
    return missing


class Command(BaseCommand):
    help = "List what would show in English for a language (ml, ta or hi)."

    def add_arguments(self, parser):
        parser.add_argument("language", choices=TRANSLATED_LANGUAGES)

    def handle(self, language, **options):
        problems = 0

        def section(title, items):
            nonlocal problems
            if items:
                problems += len(items)
                self.stdout.write(self.style.WARNING(f"{title}: {len(items)}"))
                for item in items:
                    self.stdout.write(f"   {item}")

        section("Messages without a translation", untranslated_messages(language))
        name = f"name_{language}"
        for label, model in (("Crops", CropMaster), ("Varieties", CropVariety), ("Default plans", DefaultCropPlan)):
            section(f"{label} without a {language} name",
                    [f"id={obj.id} {obj.name}" for obj in model.objects.filter(**{name: ""}).order_by("name")])
        rows = DefaultCropPlanRow.objects.select_related("default_plan").order_by("default_plan_id", "day")
        section(f"Default plan rows without a {language} stage / action", [
            f"{row.default_plan.name} day {row.day}" for row in rows
            if (row.stage and not getattr(row, f"stage_{language}", "")) or (row.action and not getattr(row, f"action_{language}", ""))
        ])
        script = f"local_name_{language}"
        english = []
        for crop in SunValleyCrop.objects.exclude(local_name="").filter(**{script: ""}).select_related("sunvalley", "crop_master"):
            if not getattr(crop.crop_master, name):
                english.append(f"id={crop.id} {crop.local_name} ({crop.sunvalley.name})")
        section(f"SunValley local names shown in English (no {language} script, no translated crop name)", english)
        no_script = SunValleyCrop.objects.exclude(local_name="").filter(**{script: ""}).count()
        if no_script:
            self.stdout.write(f"Note: {no_script} local names have no {language} script yet and show the translated "
                              f"crop name instead. Run: manage.py local_name_translations fill")

        if problems:
            self.stdout.write(self.style.ERROR(f"{problems} things would show in English for {language}."))
            sys.exit(1)
        self.stdout.write(self.style.SUCCESS(f"Everything has a {language} translation."))
