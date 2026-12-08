# Remove the Bank Manager role.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0010_remove_farmer_group_and_code'),
    ]

    operations = [
        migrations.AlterField(
            model_name='customuser',
            name='user_type',
            field=models.CharField(choices=[('farmer', 'Farmer'), ('crop_clinic_admin', 'Crop Clinic Admin'), ('sunvalley_admin', 'SunValley Admin'), ('organization_admin', 'Organization Admin'), ('deputy_manager', 'Deputy Manager')], max_length=30),
        ),
    ]
