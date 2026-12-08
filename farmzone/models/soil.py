"""Soil types, soil data and soil tests."""
from django.contrib.gis.db import models
from .zone import Zone


class SoilType(models.Model):
    """model representing soil type information"""
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True, null=True)
    texture = models.CharField(max_length=100, blank=True, null=True)
    ph_min = models.FloatField(blank=True, null=True)
    ph_max = models.FloatField(blank=True, null=True)
    organic_matter_percentage = models.FloatField(blank=True, null=True)
    drainage_rate = models.CharField(max_length=50,blank=True, null=True)
    water_holding_capacity = models.FloatField(blank=True,null=True)
    
    def __str__(self):
        return self.name


class SoilData(models.Model):
    """model representing soil data for a specific zone"""
    zone = models.ForeignKey(Zone,on_delete=models.CASCADE, related_name='soil_data')
    soil_type = models.ForeignKey(SoilType,on_delete=models.CASCADE)
    ph_value = models.FloatField(blank=True, null=True)
    organic_matter = models.FloatField(blank=True, null=True)
    nitrogen = models.FloatField(blank=True, null=True)
    phosphorus = models.FloatField(blank=True, null=True)
    potassium = models.FloatField(blank=True, null=True)
    sand_percentage = models.FloatField(blank=True, null=True)
    silt_percentage = models.FloatField(blank=True, null=True)
    clay_percentage = models.FloatField(blank=True, null=True)
    cec = models.FloatField(blank=True, null=True)
    ec = models.FloatField(blank=True, null=True)
    data_source = models.CharField(max_length=255, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"soil data for {self.zone.name}"


class SoilTest(models.Model):
    user = models.ForeignKey('accounts.CustomUser', on_delete=models.CASCADE)
    zone = models.ForeignKey('farmzone.Zone', on_delete=models.CASCADE)
    crop = models.ForeignKey('crops.Crop', on_delete=models.CASCADE)
    soil_test = models.FileField(upload_to='soil_tests/', null=True, blank=True)  
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'zone', 'crop')  
        verbose_name = "Soil Test"
        verbose_name_plural = "Soil Tests"
