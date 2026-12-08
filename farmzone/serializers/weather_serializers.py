"""Weather data and satellite image serializers."""
from rest_framework import serializers
from django.conf import settings
from farmzone.models import SatelliteImage, WeatherData


class WeatherDataSerializer(serializers.ModelSerializer):
    """serializer for WeatherData model"""
    class Meta:
        model = WeatherData
        fields = '__all__'


class SatelliteImageSerializer(serializers.ModelSerializer):
    """serializer for SatelliteImage model"""
    image_url = serializers.SerializerMethodField()
    
    def get_image_url(self, obj):
        request = self.context.get('request')
        if obj.image_url and request:
            return request.build_absolute_uri(settings.MEDIA_URL + obj.image_url.split('/')[-1])
        return None
    
    class Meta:
        model = SatelliteImage
        fields = '__all__'
