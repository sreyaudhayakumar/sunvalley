# Generated manually for QueryResponse is_read and read_at

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('crop_clinic', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='queryresponse',
            name='is_read',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='queryresponse',
            name='read_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
