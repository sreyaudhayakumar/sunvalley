"""OTP codes and trusted phones for the farmer login flow. Logic lives in accounts/services."""
from django.db import models


class PhoneOTP(models.Model):
    """One row per OTP sent. The code is stored hashed, with its own expiry and attempt counter."""

    PURPOSE_FARMER_LOGIN = "farmer_login"

    phone_number = models.CharField(max_length=15, db_index=True)
    purpose = models.CharField(max_length=20)
    code_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    consumed = models.BooleanField(default=False)

    class Meta:
        indexes = [models.Index(fields=["phone_number", "purpose", "-created_at"])]

    def __str__(self):
        return f"{self.purpose} OTP for {self.phone_number}"


class TrustedDevice(models.Model):
    """
    A phone that passed OTP for this farmer. The app keeps the raw device token
    in secure storage and sends it with the phone number; only its hash is stored.
    """

    user = models.ForeignKey("accounts.CustomUser", on_delete=models.CASCADE, related_name="trusted_devices")
    device_id = models.CharField(max_length=64)
    token_hash = models.CharField(max_length=64)
    name = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "device_id"], name="unique_device_per_user"),
        ]

    def __str__(self):
        return f"{self.name or self.device_id} ({self.user})"
