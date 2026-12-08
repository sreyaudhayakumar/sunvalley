"""Master crop list (Banana, Tomato, ...) and its varieties, managed by the platform."""
from django.db import models

from .translated import translated


class CropMaster(models.Model):
    name = models.CharField(max_length=255, unique=True)
    name_ml = models.CharField("name (Malayalam)", max_length=255, blank=True, default="")
    name_ta = models.CharField("name (Tamil)", max_length=255, blank=True, default="")
    name_hi = models.CharField("name (Hindi)", max_length=255, blank=True, default="")
    image = models.ImageField(upload_to="crop_master/", null=True, blank=True)

    def __str__(self):
        return self.name

    @property
    def translated_name(self):
        """Name in the active language (English when not translated)."""
        return translated(self, "name")


class CropVariety(models.Model):
    name = models.CharField(max_length=255)
    name_ml = models.CharField("name (Malayalam)", max_length=255, blank=True, default="")
    name_ta = models.CharField("name (Tamil)", max_length=255, blank=True, default="")
    name_hi = models.CharField("name (Hindi)", max_length=255, blank=True, default="")
    crop_master = models.ForeignKey(CropMaster, on_delete=models.CASCADE, related_name="varieties")
    image = models.ImageField(upload_to="crop_variety/", null=True, blank=True)

    def __str__(self):
        return f"{self.name} ({self.crop_master.name})"

    @property
    def translated_name(self):
        """Name in the active language (English when not translated)."""
        return translated(self, "name")
