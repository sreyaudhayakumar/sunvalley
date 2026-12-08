# Nendran idiv / Nendrapazham: a SunValley list crop can be a "type of" another list crop,
# and every list crop can say how it is counted (bunches / weight / either).
# Additive only: two nullable/defaulted columns, no data is changed.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("sunvalley", "0004_sunvalley_booking_cutoff_time"),
    ]

    operations = [
        migrations.AddField(
            model_name="sunvalleycrop",
            name="parent",
            field=models.ForeignKey(
                blank=True,
                help_text="'Type of': e.g. 'Nendran idiv' is a type of 'Nendran'. Farmers register only the main crop and pick the type when they book. Empty = a main crop.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="types",
                to="sunvalley.sunvalleycrop",
            ),
        ),
        migrations.AddField(
            model_name="sunvalleycrop",
            name="quantity_mode",
            field=models.CharField(
                blank=True,
                choices=[("bunch", "Bunches"), ("weight", "Weight (kg)"), ("either", "Bunches or weight")],
                default="",
                help_text="'Counted by'. Empty = old rule: Banana by bunches, every other crop by kg (a type with no value follows its main crop).",
                max_length=10,
            ),
        ),
    ]
