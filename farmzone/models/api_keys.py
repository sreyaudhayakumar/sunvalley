"""Third-party API keys (weather, soil, satellite providers)."""
from django.contrib.gis.db import models


class ThirdPartyAPIKey(models.Model):
    """model for storing API keys for third-party services."""
    service_name = models.CharField(max_length=100)
    api_key = models.CharField(max_length=255)
    api_url = models.URLField(blank=True, null=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at =models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"{self.service_name} API key"
