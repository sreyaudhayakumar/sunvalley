"""Weather data and satellite images."""
from django.contrib.gis.db import models
from .farm import Farm


class WeatherData(models.Model):
    """model for storing weather data for a farm"""
    farm = models.ForeignKey(Farm, on_delete=models.CASCADE,related_name='weather_data')
    date = models.DateField()
    temperature_min = models.FloatField(blank=True, null=True)
    temperature_max = models.FloatField(blank=True, null=True)
    temperature_avg = models.FloatField(blank=True, null=True)
    humidity = models.FloatField(blank=True, null=True)
    precipitation = models.FloatField(blank=True, null=True)
    wind_speed = models.FloatField(blank=True, null=True)
    wind_direction = models.CharField(max_length=50, blank=True, null=True)
    cloud_cover = models.FloatField(blank=True, null=True)
    solar_radiation = models.FloatField(blank=True, null=True)
    evapotranspiration = models.FloatField(blank=True, null=True)
    weather_main = models.CharField(max_length=50, blank=True, null=True)
    weather_description = models.CharField(max_length=100, blank=True, null=True)
    data_source = models.CharField(max_length=255, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        unique_together = ('farm', 'date') 
    
    def __str__(self):
        return f"weather data for {self.farm.name} on {self.date}"


class SatelliteImage(models.Model):
    """model for storing satellite imagery data"""
    farm = models.ForeignKey(Farm, on_delete=models.CASCADE, related_name='satellite_images')
    image_url = models.URLField()
    image_date = models.URLField()
    satellite_name = models.CharField(max_length=100)
    cloud_cover_percentage = models.FloatField(blank=True, null=True)
    resolution = models.CharField(max_length=50, blank=True, null=True)
    bands = models.CharField(max_length=255, blank=True, null=True)
    ndvi_avg = models.FloatField(blank=True, null=True) 
    evi_avg = models.FloatField(blank=True,null=True)
    data_source = models.CharField(max_length=255, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"satellite image for {self.farm.name} on {self.image_date}"
