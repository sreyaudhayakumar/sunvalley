"""
Export / import translated crop and plan names as a CSV, so they can be filled in a spreadsheet.

  python manage.py crop_translations export crop_names.csv
  python manage.py crop_translations import crop_names.csv [--dry-run]

Columns: model, id, name (English), name_ml, name_ta, name_hi.
model is "crop_master", "crop_variety" or "default_plan". A row is matched by id when that
id has the same English name, otherwise by the English name. Import changes only the
name_ml / name_ta / name_hi columns; the English name is never changed. An empty cell
clears that translation (the app then shows the English name).
Plan stage / action translations come from the plan Excel instead (see crops/services/plan_excel.py).
"""
import csv

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from crops.models import CropMaster, CropVariety, DefaultCropPlan
from crops.models.translated import TRANSLATED_LANGUAGES

MODELS = {"crop_master": CropMaster, "crop_variety": CropVariety, "default_plan": DefaultCropPlan}
COLUMNS = ["model", "id", "name"] + [f"name_{language}" for language in TRANSLATED_LANGUAGES]


class Command(BaseCommand):
    help = "Export or import Malayalam / Tamil / Hindi names of crops, varieties and default plans (CSV)."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["export", "import"])
        parser.add_argument("path")
        parser.add_argument("--dry-run", action="store_true", help="import: show what would change, save nothing")

    def handle(self, action, path, dry_run=False, **options):
        if action == "export":
            self.export(path)
        else:
            self.import_(path, dry_run)

    def export(self, path):
        count = 0
        # utf-8-sig so Excel opens Malayalam / Tamil / Hindi text correctly
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(COLUMNS)
            for key, model in MODELS.items():
                for obj in model.objects.order_by("id"):
                    writer.writerow([key, obj.id, obj.name] + [getattr(obj, f"name_{l}") for l in TRANSLATED_LANGUAGES])
                    count += 1
        self.stdout.write(self.style.SUCCESS(f"Exported {count} names to {path}"))

    @staticmethod
    def find(model, row):
        """By id when that row has the same English name; otherwise by the English name
        (ids differ between a local copy and the server). None when not found or ambiguous."""
        raw_id = (row.get("id") or "").strip()
        name = (row.get("name") or "").strip()
        obj = model.objects.filter(pk=raw_id).first() if raw_id.isdigit() else None
        if obj is not None and (not name or obj.name.strip() == name):
            return obj
        matches = list(model.objects.filter(name=name)[:2]) if name else []
        return matches[0] if len(matches) == 1 else None

    def import_(self, path, dry_run):
        try:
            with open(path, newline="", encoding="utf-8-sig") as handle:
                rows = list(csv.DictReader(handle))
        except OSError as exc:
            raise CommandError(f"Cannot read {path}: {exc}") from exc
        if rows and not set(COLUMNS) <= set(rows[0]):
            raise CommandError(f"The CSV needs the columns: {', '.join(COLUMNS)}")

        changed, missing = 0, []
        with transaction.atomic():
            for line, row in enumerate(rows, start=2):
                model = MODELS.get((row.get("model") or "").strip())
                obj = self.find(model, row) if model else None
                if obj is None:
                    missing.append(line)
                    continue
                updates = {f"name_{l}": (row.get(f"name_{l}") or "").strip() for l in TRANSLATED_LANGUAGES}
                if any(getattr(obj, field) != value for field, value in updates.items()):
                    for field, value in updates.items():
                        setattr(obj, field, value)
                    obj.save(update_fields=list(updates))
                    changed += 1
            if dry_run:
                transaction.set_rollback(True)

        verb = "Would change" if dry_run else "Changed"
        self.stdout.write(self.style.SUCCESS(f"{verb} {changed} names."))
        if missing:
            self.stdout.write(self.style.WARNING(f"Skipped CSV lines with no matching crop / variety / plan: {missing}"))
