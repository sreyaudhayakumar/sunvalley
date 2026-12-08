"""Zones, zone types and sub-zones inside a farm."""
import logging
from django.contrib.gis.db import models
from crops.models import Crop
import uuid
from .farm import AREA_UNITS, Farm, calculate_area_hectares

logger = logging.getLogger(__name__)


class ZoneType(models.Model):
    """model representing different types of zones"""
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True, null=True)
    
    def __str__(self):
        return self.name


class Zone(models.Model):
    """model representing a specific zone within a farm"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    farm = models.ForeignKey(Farm, on_delete=models.CASCADE, related_name='zones')
    # zone_type = models.ForeignKey(ZoneType, on_delete=models.CASCADE, related_name='zones')
    # crop = models.ForeignKey(Crop, on_delete=models.SET_NULL, null=True, blank=True, related_name='zones')
    crops = models.ManyToManyField(Crop, related_name='zones', blank=True)
    boundary = models.PolygonField(geography=True)
    area_value = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    area_unit = models.CharField(max_length=20, choices=AREA_UNITS, default="hectare")
    description = models.TextField(blank=True,null=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"{self.name} - {self.farm.name}"
    
    @property
    def zone_color(self):
        first_crop = self.crops.first()
        return first_crop.color if first_crop else "#382AFF" 
    
    def save(self, *args, **kwargs):
        if self.boundary:
            try:
                # Only calculate if area_value was not provided
                if self.area_value is None:
                    self.area_value = calculate_area_hectares(self.boundary)
            except Exception as e:
                if self.area_value is None:  # keep manual if user set
                    self.area_value = None
                logger.warning("Area calculation failed: %s", e)
        super().save(*args, **kwargs)


class SubZone(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    name = models.CharField(max_length=255)

    zone = models.ForeignKey(
        Zone,
        on_delete=models.CASCADE,
        related_name="subzones"
    )

    crops = models.ManyToManyField(
        Crop,
        related_name="subzones",
        blank=True
    )

    boundary = models.PolygonField(
        srid=4326,
        geography=True
    )

    area_value = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        blank=True,
        null=True
    )

    area_unit = models.CharField(
        max_length=20,
        choices=AREA_UNITS,
        default="hectare"
    )

    description = models.TextField(blank=True, null=True)

    active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("zone", "name")
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.name} ({self.zone.name})"

    def save(self, *args, **kwargs):
        if self.boundary and self.area_value is None:
            try:
                self.area_value = calculate_area_hectares(self.boundary)
            except Exception as e:
                logger.warning("SubZone area calc failed: %s", e)
                self.area_value = None
        super().save(*args, **kwargs)
