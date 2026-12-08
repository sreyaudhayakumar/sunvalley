"""
SunValley local names in Malayalam / Tamil / Hindi script (local_name_ml / _ta / _hi).

  python manage.py local_name_translations fill                 # Gemini fills every empty one
  python manage.py local_name_translations export names.csv     # check them in a spreadsheet
  python manage.py local_name_translations import names.csv [--dry-run]

Saving a list crop already fills them in the background; `fill` is for crops saved before this
existed, or when Gemini was down. Columns: id, sunvalley, local_name, local_name_ml, local_name_ta,
local_name_hi. Import changes only the three script columns (matched by id, and only when the
local_name still matches); an empty cell clears it (the app then shows the master crop name).
"""
import csv
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from sunvalley_secretary.models import SunValleyCrop
from sunvalley_secretary.services.local_name_scripts import SCRIPT_FIELDS, fill_local_name_scripts, manglish_to_scripts

COLUMNS = ["id", "sunvalley", "local_name"] + list(SCRIPT_FIELDS.values())


class Command(BaseCommand):
    help = "Fill, export or import the Malayalam / Tamil / Hindi script of SunValley local names."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["fill", "export", "import"])
        parser.add_argument("path", nargs="?")
        parser.add_argument("--dry-run", action="store_true", help="import: show what would change, save nothing")
        parser.add_argument("--delay", type=float, default=8, help="fill: seconds between Gemini calls (default 8)")

    def handle(self, action, path=None, dry_run=False, **options):
        if action == "fill":
            return self.fill(options["delay"])
        if not path:
            raise CommandError(f"{action} needs a CSV path")
        if action == "export":
            self.export(path)
        else:
            self.import_(path, dry_run)

    def fill(self, delay):
        if not settings.GEMINI_API_KEY:
            raise CommandError("GEMINI_API_KEY is not set")
        missing = [
            row for row in SunValleyCrop.objects.exclude(local_name="").select_related("sunvalley").order_by("id")
            if not all(getattr(row, field) for field in SCRIPT_FIELDS.values())
        ]
        failed, answers = [], {}
        for n, row in enumerate(missing):
            key = row.local_name.strip().lower()
            if key not in answers:
                # Gemini's free quota allows only a few calls a minute: pause, and retry once
                for attempt in range(2):
                    if n or attempt:
                        time.sleep(delay * (attempt + 1))
                    answers[key] = manglish_to_scripts(row.local_name)
                    if answers[key]:
                        break
            filled = fill_local_name_scripts(row, scripts=answers[key])
            if filled:
                shown = ", ".join(f"{lang}={getattr(row, SCRIPT_FIELDS[lang])}" for lang in filled)
                self.stdout.write(f"{row.id:>5}  {row.local_name} ({row.sunvalley.name}): {shown}")
            else:
                failed.append(row)
        for row in failed:
            self.stdout.write(self.style.WARNING(f"{row.id:>5}  {row.local_name}: Gemini gave no answer, run fill again"))
        self.stdout.write(self.style.SUCCESS(f"Filled {len(missing) - len(failed)} of {len(missing)} local names"))

    def export(self, path):
        rows = SunValleyCrop.objects.exclude(local_name="").select_related("sunvalley").order_by("sunvalley__name", "local_name")
        # utf-8-sig so Excel opens Malayalam / Tamil / Hindi text correctly
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(COLUMNS)
            for row in rows:
                writer.writerow([row.id, row.sunvalley.name, row.local_name] + [getattr(row, f) for f in SCRIPT_FIELDS.values()])
        self.stdout.write(self.style.SUCCESS(f"Exported {rows.count()} local names to {path}"))

    def import_(self, path, dry_run):
        with open(path, newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames or not set(COLUMNS) <= set(reader.fieldnames):
                raise CommandError(f"The CSV needs the columns: {', '.join(COLUMNS)}")
            records = list(reader)
        changed = skipped = 0
        with transaction.atomic():
            for record in records:
                row = SunValleyCrop.objects.filter(pk=(record["id"] or "").strip() or None).first()
                if row is None or row.local_name != record["local_name"]:
                    skipped += 1
                    self.stdout.write(self.style.WARNING(f"skip id={record['id']} {record['local_name']!r}: not found or renamed"))
                    continue
                updates = {f: (record[f] or "").strip() for f in SCRIPT_FIELDS.values() if (record[f] or "").strip() != getattr(row, f)}
                if updates:
                    changed += 1
                    self.stdout.write(f"{row.id:>5}  {row.local_name}: {updates}")
                    for field, value in updates.items():
                        setattr(row, field, value)
                    row.save(update_fields=list(updates))
            if dry_run:
                transaction.set_rollback(True)
        verb = "Would change" if dry_run else "Changed"
        self.stdout.write(self.style.SUCCESS(f"{verb} {changed} local names ({skipped} skipped)"))
