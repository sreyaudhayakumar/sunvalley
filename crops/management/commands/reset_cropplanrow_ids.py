"""
Delete ALL crop plan rows and restart their ids at 1 (PostgreSQL only).
This was crops/utils.py reset_cropplanrow_id(); it is now a command so it can't run by accident.

    python manage.py reset_cropplanrow_ids --yes-delete-all-rows
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

CONFIRM_FLAG = "--yes-delete-all-rows"


class Command(BaseCommand):
    help = "Delete every CropPlanRow (and their to-dos) and restart the id sequence. PostgreSQL only."

    def add_arguments(self, parser):
        parser.add_argument(CONFIRM_FLAG, action="store_true", dest="confirmed")

    def handle(self, *args, **options):
        if not options["confirmed"]:
            raise CommandError(f"This deletes all crop plan rows. Run again with {CONFIRM_FLAG} to confirm.")
        if connection.vendor != "postgresql":
            raise CommandError("Only supported on PostgreSQL.")
        with connection.cursor() as cursor:
            cursor.execute("TRUNCATE TABLE crops_cropplanrow RESTART IDENTITY CASCADE;")
        self.stdout.write(self.style.SUCCESS("All crop plan rows deleted; ids restart at 1."))
