"""Third-party API key serializer."""
from rest_framework import serializers
from farmzone.models import ThirdPartyAPIKey


class ThirdPartyAPIKeySerializer(serializers.ModelSerializer):
    """serializer for ThirdPartyAPIKey model"""
    class Meta:
        model = ThirdPartyAPIKey
        fields = ['id', 'service_name', 'api_url', 'is_active', 'created_at', 'updated_at']
