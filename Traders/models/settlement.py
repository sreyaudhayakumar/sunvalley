"""Sales settlements: the settlement, its sales and the farmer / trader shares."""


from django.db import models
from sunvalley_secretary.models import SunValley
from crops.models import CropMaster
from accounts.models import CustomUser
from decimal import Decimal
from crops.models import Crop
from .trader import Trader


# -----------------------------------
# Settlement Model
# -----------------------------------
class Settlement(models.Model):
    # Linked SunValley
    sunvalley = models.ForeignKey(SunValley, on_delete=models.CASCADE)
    mode = models.CharField(
    max_length=10,
    choices=(("auto", "AUTO"), ("manual", "MANUAL")),
    default="auto"
)
    # Crop (optional)
    crop = models.ForeignKey(CropMaster, on_delete=models.CASCADE, null=True, blank=True)

    # Date of settlement
    settlement_date = models.DateField()

    # Quantity details
    total_yield = models.DecimalField(max_digits=12, decimal_places=2)
    total_sold = models.DecimalField(max_digits=12, decimal_places=2)

    # Pricing details
    avg_price_per_kg = models.DecimalField(max_digits=10, decimal_places=2)
    total_revenue = models.DecimalField(max_digits=14, decimal_places=2)

    # Commission details
    commission_percentage = models.DecimalField(max_digits=5, decimal_places=2)
    commission_amount = models.DecimalField(max_digits=14, decimal_places=2)

    # Net payable after commission
    net_payable = models.DecimalField(max_digits=14, decimal_places=2)

    # Timestamp
    created_at = models.DateTimeField(auto_now_add=True)

    # class Meta:
    #     # Ensures uniqueness per SunValley + Crop + Date
    #     unique_together = ("sunvalley", "crop", "settlement_date")

    def __str__(self):
        if self.crop:
            return f"{self.crop.name} - {self.settlement_date}"
        return f"Settlement - {self.settlement_date}"


# -----------------------------------
# Farmer Settlement Model
# -----------------------------------
class FarmerSettlement(models.Model):

    # Payment methods
    PAYMENT_METHODS = (
        ("cash", "Cash"),
        ("upi", "UPI"),
        ("bank", "Bank"),
    )

    # Relationships
    settlement = models.ForeignKey(
        Settlement,
        on_delete=models.CASCADE,
        related_name="farmer_settlements"
    )
    farmer = models.ForeignKey(CustomUser, on_delete=models.CASCADE)
    crop = models.ForeignKey(Crop, on_delete=models.CASCADE)

    # Contribution details
    quantity_contributed = models.DecimalField(max_digits=12, decimal_places=2)
    amount_payable = models.DecimalField(max_digits=14, decimal_places=2)

    # Payment tracking
    paid_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0.00")
    )
    payment_method = models.CharField(
        max_length=10,
        choices=PAYMENT_METHODS,
        null=True,
        blank=True
    )
    commission_amount = models.DecimalField(
    max_digits=12,
    decimal_places=2,
    default=Decimal("0.00")
    )

    gross_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0.00")
    )

    bank_transaction_id = models.CharField(max_length=100, blank=True)
    payment_reference = models.CharField(max_length=100, blank=True)

    is_paid = models.BooleanField(default=False)
    paid_date = models.DateField(null=True, blank=True)

    # Timestamp
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def balance_amount(self):
        # Remaining amount to be paid
        return self.amount_payable - self.paid_amount

    @property
    def status(self):
        # Payment status logic
        if self.paid_amount <= 0:
            return "incomplete"
        elif self.paid_amount < self.amount_payable:
            return "partial"
        return "paid"


# -----------------------------------
# Trader Settlement Model
# -----------------------------------
class TraderSettlement(models.Model):
    # Relationships
    settlement = models.ForeignKey(
        Settlement,
        on_delete=models.CASCADE,
        related_name="trader_settlements"
    )
    trader = models.ForeignKey(Trader, on_delete=models.CASCADE)

    # Sale details
    quantity_sold = models.DecimalField(max_digits=12, decimal_places=2)
    price_per_kg = models.DecimalField(max_digits=10, decimal_places=2)
    variety = models.ForeignKey(
    "crops.CropVariety",
    null=True,
    blank=True,
    on_delete=models.SET_NULL
    )

    grade = models.CharField(
        max_length=50,
        null=True,
        blank=True
    )
    # Total amount
    total_amount = models.DecimalField(max_digits=14, decimal_places=2)

    # How much of total_amount the trader has paid SunValley so far
    # (sum of TraderPaymentAllocation.amount for this line).
    paid_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0.00")
    )
    is_paid = models.BooleanField(default=False)

    @property
    def balance_amount(self):
        return self.total_amount - self.paid_amount

    @property
    def payment_status(self):
        if self.paid_amount <= 0:
            return "not_paid"
        elif self.paid_amount < self.total_amount:
            return "partial"
        return "paid"

    def save(self, *args, **kwargs):
        # Auto-calculate total amount
        self.total_amount = self.quantity_sold * self.price_per_kg
        super().save(*args, **kwargs)

