"""A farmer's own crop."""
from django.utils.translation import gettext as _
from django.core.exceptions import ValidationError
from django.db import models

from accounts.models import CustomUser
from sunvalley_project.utils import random_string

from .master import CropMaster, CropVariety

CROP_ID_PREFIX = "CRCAT"


class Crop(models.Model):
    DEFAULT_COLOR = "#382AFF"

    crop_id = models.CharField(max_length=255, null=True, blank=True, unique=True)
    crop_name = models.CharField(max_length=255, blank=True, null=True)
    master_crop = models.ForeignKey(CropMaster, on_delete=models.SET_NULL, null=True, blank=True)
    variety = models.ForeignKey(CropVariety, on_delete=models.SET_NULL, null=True, blank=True)
    image = models.ImageField(upload_to="images/", null=True, blank=True)
    color = models.CharField(max_length=7, default=DEFAULT_COLOR, null=True, blank=True)

    created_by = models.ForeignKey(CustomUser, blank=True, null=True, on_delete=models.SET_NULL)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    sunvalley_crop = models.ForeignKey(
        "sunvalley.SunValleyCrop",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="farmer_crops",
        help_text="Set when the farmer picked this crop from their SunValley's list.",
    )
    is_other_crop = models.BooleanField(
        default=False,
        help_text="Farmer picked 'Other' (a master crop not on the SunValley list).",
    )

    class Meta:
        verbose_name_plural = "Crops"

    def __str__(self):
        return self.crop_name or self.crop_id or f"Crop {self.pk}"

    def clean(self):
        if self.variety and self.master_crop and self.variety.crop_master_id != self.master_crop_id:
            raise ValidationError(_("Variety does not belong to selected crop"))

    def default_name(self):
        """
        List label when the farmer gives no name:
        the SunValley's local name (e.g. 'Njali poovan') if the crop is on the SunValley list and has one,
        else '<crop>-<variety>' (e.g. 'Banana-Nendran'), else '<crop>'.
        """
        if self.sunvalley_crop_id and self.sunvalley_crop.local_name:
            return self.sunvalley_crop.local_name
        master_name = self.master_crop.name if self.master_crop else "UnknownCrop"
        if self.variety:
            return f"{master_name}-{self.variety.name}"
        return master_name

    def save(self, *args, **kwargs):
        """
        Fills in the defaults in a single write:
        * crop_id is generated once,
        * an empty crop_name gets default_name(),
        * a crop without an image shows its master crop's image.
        """
        filled = []
        if not self.crop_id:
            self.crop_id = random_string(CROP_ID_PREFIX)
            filled.append("crop_id")
        if not self.crop_name:
            self.crop_name = self.default_name()
            filled.append("crop_name")
        if not self.image and self.master_crop and self.master_crop.image:
            self.image = self.master_crop.image.name
            filled.append("image")

        update_fields = kwargs.get("update_fields")
        if update_fields is not None and filled:
            kwargs["update_fields"] = {*update_fields, *filled}
        super().save(*args, **kwargs)

