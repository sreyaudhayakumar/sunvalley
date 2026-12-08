"""Traders who buy lots from the SunValley."""
from django.db import models


# -----------------------------------
# Trader Model
# -----------------------------------
class Trader(models.Model):
    # Basic trader information
    name = models.CharField(max_length=255)
    phone_number = models.CharField(max_length=15, unique=True)
    email = models.EmailField(blank=True, null=True)
    company_name = models.CharField(max_length=255, blank=True)
    address = models.TextField(blank=True)

    # Many-to-many relationship with SunValley
    sunvalleys = models.ManyToManyField(
        "sunvalley.SunValley",
        related_name="traders"
    )

    # Timestamp for record creation
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.phone_number})"
