"""Payments SunValley makes to farmers, and payments traders make to SunValley (with allocations to sale lines)."""
from django.db import models
from accounts.models import CustomUser
from sunvalley_secretary.models import SunValley
from .settlement import FarmerSettlement, Settlement, TraderSettlement
from .trader import Trader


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


# -----------------------------------
# Trader Payment Model (trader -> SunValley)
# -----------------------------------
class TraderPayment(models.Model):
    """
    A single payment made BY a trader TO a SunValley, settling dues from
    one or more TraderSettlement rows (see TraderPaymentAllocation).
    Independent of FarmerPayment: this is the trader-side ledger.
    """

    PAYMENT_METHODS = (
        ("cash", "Cash"),
        ("upi", "UPI"),
        ("bank", "Bank"),
    )

    # The SunValley that received the money. A trader can buy from more
    # than one SunValley, so every list of payments is scoped by this.
    sunvalley = models.ForeignKey(
        SunValley,
        on_delete=models.CASCADE,
        related_name="trader_payments"
    )

    trader = models.ForeignKey(
        Trader,
        on_delete=models.CASCADE,
        related_name="payments"
    )

    amount = models.DecimalField(max_digits=14, decimal_places=2)

    payment_method = models.CharField(
        max_length=10,
        choices=PAYMENT_METHODS,
        blank=True
    )

    payment_reference = models.CharField(max_length=100, blank=True)
    bank_transaction_id = models.CharField(max_length=100, blank=True)

    paid_date = models.DateField()

    # Optional: if the trader paid against one particular Settlement
    # (sale) rather than a free-form FIFO payment.
    settlement = models.ForeignKey(
        Settlement,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="trader_payments"
    )

    created_by = models.ForeignKey(
        CustomUser,
        null=True,
        blank=True,
        on_delete=models.SET_NULL
    )

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.trader.name} - {self.amount} - {self.paid_date}"


class TraderPaymentAllocation(models.Model):
    """
    How a TraderPayment was split across one or more TraderSettlement
    rows (FIFO or targeted). Mirrors BankSettlementItem, but for the
    trader -> SunValley direction.
    """

    payment = models.ForeignKey(
        TraderPayment,
        on_delete=models.CASCADE,
        related_name="allocations"
    )

    trader_settlement = models.ForeignKey(
        TraderSettlement,
        on_delete=models.CASCADE,
        related_name="payment_allocations"
    )

    amount = models.DecimalField(max_digits=14, decimal_places=2)

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.payment.trader.name} → TS#{self.trader_settlement_id} : {self.amount}"
