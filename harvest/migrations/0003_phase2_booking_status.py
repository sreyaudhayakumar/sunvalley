# Phase 2: harvest booking status, cancel instead of delete.
# Additive only: new nullable / defaulted columns. Existing rows are not changed,
# except that crops the secretary already weighed are marked "received".

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def mark_weighed_as_received(apps, schema_editor):
    HarvestCrop = apps.get_model("harvest", "HarvestCrop")
    HarvestCrop.objects.filter(submitted_quantity__isnull=False).update(booking_status="received")


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("harvest", "0002_harvest_organization_alter_harvest_sunvalley"),
    ]

    operations = [
        migrations.AlterField(
            model_name="harvest",
            name="status",
            field=models.CharField(
                choices=[("submitted", "Submitted"), ("verified", "Verified"), ("cancelled", "Cancelled")],
                default="submitted",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="harvestcrop",
            name="booking_status",
            field=models.CharField(
                choices=[("booked", "Booked"), ("cancelled", "Cancelled"), ("received", "Received")],
                db_index=True,
                default="booked",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="harvestcrop",
            name="cancelled_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="harvestcrop",
            name="cancelled_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="cancelled_harvest_crops",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="harvestcrop",
            name="cancel_reason",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
        migrations.AddField(
            model_name="harvestcrop",
            name="created_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="harvestcrop",
            name="updated_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(mark_weighed_as_received, migrations.RunPython.noop),
    ]
