# Trader -> SunValley payments (brings back what 0004 removed, now scoped to a SunValley).

from decimal import Decimal
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('sunvalley', '__first__'),
        ('Traders', '0005_remove_sale'),
    ]

    operations = [
        migrations.AddField(
            model_name='tradersettlement',
            name='paid_amount',
            field=models.DecimalField(decimal_places=2, default=Decimal('0.00'), max_digits=14),
        ),
        migrations.AddField(
            model_name='tradersettlement',
            name='is_paid',
            field=models.BooleanField(default=False),
        ),
        migrations.CreateModel(
            name='TraderPayment',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('amount', models.DecimalField(decimal_places=2, max_digits=14)),
                ('payment_method', models.CharField(blank=True, choices=[('cash', 'Cash'), ('upi', 'UPI'), ('bank', 'Bank')], max_length=10)),
                ('payment_reference', models.CharField(blank=True, max_length=100)),
                ('bank_transaction_id', models.CharField(blank=True, max_length=100)),
                ('paid_date', models.DateField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
                ('settlement', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='trader_payments', to='Traders.settlement')),
                ('sunvalley', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='trader_payments', to='sunvalley.sunvalley')),
                ('trader', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='payments', to='Traders.trader')),
            ],
        ),
        migrations.CreateModel(
            name='TraderPaymentAllocation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('amount', models.DecimalField(decimal_places=2, max_digits=14)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('payment', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='allocations', to='Traders.traderpayment')),
                ('trader_settlement', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='payment_allocations', to='Traders.tradersettlement')),
            ],
        ),
    ]
