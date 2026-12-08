"""Bank settlement batches and their items."""
from django.db import models
from sunvalley_secretary.models import SunValley
from accounts.models import CustomUser
from .settlement import FarmerSettlement


# -----------------------------------
# Bank Settlement Batch Model
# -----------------------------------
class BankSettlementBatch(models.Model):

    # Batch status
    STATUS = (
        ("pending", "Pending"),
        ("sent", "Sent to Bank"),
        ("cleared", "Cleared"),
    )

    # Relationships
    sunvalley = models.ForeignKey(SunValley, on_delete=models.CASCADE)

    # Batch details
    batch_name = models.CharField(max_length=100)
    total_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    status = models.CharField(
        max_length=20,
        choices=STATUS,
        default="pending"
    )

    created_by = models.ForeignKey(
        CustomUser,
        null=True,
        on_delete=models.SET_NULL
    )

    # Timestamp
    created_at = models.DateTimeField(auto_now_add=True)


# -----------------------------------
# Bank Settlement Item Model
# -----------------------------------
class BankSettlementItem(models.Model):
    # Relationships
    batch = models.ForeignKey(
        BankSettlementBatch,
        on_delete=models.CASCADE,
        related_name="items"
    )
    farmer_settlement = models.ForeignKey(
        FarmerSettlement,
        on_delete=models.CASCADE
    )

    # Payment details
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    bank_transaction_id = models.CharField(max_length=100, blank=True)

    # Status
    cleared = models.BooleanField(default=False)
