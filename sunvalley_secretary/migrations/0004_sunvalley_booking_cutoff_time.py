# Phase 2: per-SunValley harvest booking cutoff (default 6 AM on the harvest day). Additive only.

import datetime

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("sunvalley", "0003_sunvalleycrop_sunvalleycrop_unique_sunvalley_crop_with_variety_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="sunvalley",
            name="booking_cutoff_time",
            field=models.TimeField(default=datetime.time(6, 0)),
        ),
    ]
