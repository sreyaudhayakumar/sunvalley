# Remove the Bank Manager role.

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('sunvalley', '0007_remove_sunvalleygroup'),
    ]

    operations = [
        migrations.DeleteModel(
            name='BankManagerProfile',
        ),
    ]
