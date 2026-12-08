"""Payments from SunValley to farmers. (SunValley is the trader; trader payments are not tracked.)"""
from django.db import models
from .settlement import FarmerSettlement


# -----------------------------------
# Farmer Payment Model
# -----------------------------------
class FarmerPayment(models.Model):

    # Payment methods
    PAYMENT_METHODS = (
        ("cash", "Cash"),
        ("upi", "UPI"),
        ("bank", "Bank"),
    )

    # Relationships
    farmer_settlement = models.ForeignKey(
        FarmerSettlement,
        on_delete=models.CASCADE,
        related_name="payments"
    )

    # Payment details
    amount = models.DecimalField(max_digits=14, decimal_places=2)

    payment_method = models.CharField(
        max_length=10,
        choices=PAYMENT_METHODS
    )

    payment_reference = models.CharField(max_length=100, blank=True)
    bank_transaction_id = models.CharField(max_length=100, blank=True)

    paid_date = models.DateField()

    # Timestamp
    created_at = models.DateTimeField(auto_now_add=True)
