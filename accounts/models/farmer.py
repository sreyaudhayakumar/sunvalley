"""Farmer profile and bank details."""
from datetime import date

from django.db import models

from .user import CustomUser


class FarmerProfile(models.Model):
    GENDER_CHOICES = [("Male", "Male"), ("Female", "Female"), ("Other", "Other")]

    user = models.OneToOneField(CustomUser, on_delete=models.CASCADE, related_name="farmer_profile")

    # ---- SunValley membership --------------------------------------------------
    sunvalley = models.ForeignKey(
        "sunvalley.SunValley",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="farmers_profile",
    )

    # ---- Personal ----------------------------------------------------------
    profile_picture = models.ImageField(upload_to="farmer_profiles/", null=True, blank=True)
    dob = models.DateField(null=True, blank=True)
    age = models.PositiveIntegerField(null=True, blank=True)
    gender = models.CharField(max_length=10, choices=GENDER_CHOICES, blank=True, null=True)
    email = models.EmailField(blank=True, null=True)
    alternate_phone_number = models.CharField(max_length=13, blank=True, null=True)

    # ---- Identity documents ------------------------------------------------
    aadhar_number = models.CharField(max_length=12, blank=True, null=True)
    pan_number = models.CharField(max_length=10, blank=True, null=True)
    agristack_id = models.CharField(max_length=100, blank=True)

    # ---- Address -----------------------------------------------------------
    country = models.CharField(max_length=100, blank=True, null=True)
    state = models.CharField(max_length=100, blank=True, null=True)
    district = models.CharField(max_length=100, blank=True, null=True)
    city = models.CharField(max_length=100, blank=True, null=True)
    pincode = models.CharField(max_length=6, blank=True, null=True)

    # ---- Land (filled from the land tax receipt by OCR) --------------------
    land_tax_receipt = models.FileField(upload_to="land_tax_receipts/", null=True, blank=True)
    thandaper_number = models.CharField(max_length=50, blank=True)
    survey_number = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"{self.user.name}'s Farmer Profile"

    def calculate_age(self):
        if not self.dob:
            return None
        today = date.today()
        had_birthday = (today.month, today.day) >= (self.dob.month, self.dob.day)
        return today.year - self.dob.year - (0 if had_birthday else 1)

    def save(self, *args, **kwargs):
        self.age = self.calculate_age()
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "age" not in update_fields:
            kwargs["update_fields"] = [*update_fields, "age"]
        super().save(*args, **kwargs)


class FarmerBankDetails(models.Model):
    farmer_profile = models.OneToOneField(
        FarmerProfile, on_delete=models.CASCADE, related_name="bank_details"
    )
    account_holder_name = models.CharField(max_length=255)
    bank_name = models.CharField(max_length=255)
    branch_name = models.CharField(max_length=255)
    account_number = models.CharField(max_length=30)
    ifsc_code = models.CharField(max_length=11)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.account_holder_name} - {self.bank_name}"
