# Generated manually for ExpertQuery admin_read and admin_read_at

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('crop_clinic', '0002_queryresponse_is_read_queryresponse_read_at'),
    ]

    operations = [
        migrations.AddField(
            model_name='expertquery',
            name='admin_read',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='expertquery',
            name='admin_read_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
