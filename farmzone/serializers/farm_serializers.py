"""Farm serializers (plain, GeoJSON and dashboard)."""
import logging
from rest_framework import serializers
from rest_framework_gis.serializers import GeoFeatureModelSerializer, GeometryField
from farmzone.models import Farm, WeatherData
from django.utils import timezone
from farmzone.services.external_data import fetch_weather_data_for_farm
from .weather_serializers import SatelliteImageSerializer, WeatherDataSerializer
from .zone_serializers import ZoneSerializer

logger = logging.getLogger(__name__)


class FarmWeatherMiniSerializer(serializers.ModelSerializer):
    class Meta:
        model = WeatherData
        fields = [
            'date',
            'temperature_min',
            'temperature_max',
            'temperature_avg',
            'humidity',
            'precipitation',
            'wind_speed',
            'cloud_cover',
            'weather_main',
            'weather_description'
        ]


class farmGeoserializer(GeoFeatureModelSerializer):
    """GeoJSON serializer for farm model."""
    owner_name = serializers.ReadOnlyField(source='owner.username')
    
    class Meta:
        model = Farm
        geo_field = 'boundary'
        fields = [
            'id', 'name', 'description', 'area_value', 'area_unit',
            'address', 'owner', 'owner_name', 'elevation',
            'created_at', 'updated_at'
        ]


class FarmSerializer(serializers.ModelSerializer):
    """serializers for Farm model with related zones."""
    zones = ZoneSerializer(many=True, read_only=True)
    owner_name = serializers.ReadOnlyField(source='owner.username')
    owner = serializers.PrimaryKeyRelatedField(read_only=True)
    boundary = GeometryField()
    area_value = serializers.DecimalField(required=False, max_digits=12, decimal_places=2, allow_null=True)       
    lease_duration_display = serializers.SerializerMethodField()
    weather = serializers.SerializerMethodField()
    class Meta:
        model = Farm
        fields = [
            'id', 'name', 'description', 'boundary', 'area_value', 'area_unit',
            'address', 'owner', 'owner_name', 'elevation', 'zones','ownership_type', 'lease_cost', 'lease_duration_value', 'lease_duration_unit',
            'lease_duration_display','weather',
            'created_at', 'updated_at'
        ] 
    def get_lease_duration_display(self, obj):
        if obj.lease_duration_value and obj.lease_duration_unit:
            return f"{obj.lease_duration_value} {obj.lease_duration_unit}"
        return None
    
    def get_weather(self, obj):
        today = timezone.localdate()

        # 🚫 NEVER return past days
        qs = WeatherData.objects.filter(
            farm=obj,
            date__gte=today
        ).order_by("date")

        needs_refresh = False

        if not qs.exists():
            needs_refresh = True
        else:
            latest = qs.last()
            if latest.created_at.date() < today:
                needs_refresh = True

        if needs_refresh:
            try:
                # 🧹 Delete old garbage rows first
                WeatherData.objects.filter(
                    farm=obj,
                    date__lt=today
                ).delete()

                fetch_weather_data_for_farm(obj)

                qs = WeatherData.objects.filter(
                    farm=obj,
                    date__gte=today
                ).order_by("date")
            except Exception as e:
                logger.warning("Weather fetch failed for farm %s: %s", obj.id, e)
                return []

        return FarmWeatherMiniSerializer(qs[:7], many=True).data


class FarmDashboardSerializer(serializers.ModelSerializer):
    """serializer for farm model with all related data for dashboard."""
    zones = ZoneSerializer(many=True, read_only=True)
    weather_data = serializers.SerializerMethodField()
    satellite_images = serializers.SerializerMethodField()
    owner_name = serializers.ReadOnlyField(source='owner.username')
    boundary = GeometryField()
    lease_duration_display = serializers.SerializerMethodField()
    
    class Meta:
        model = Farm
        fields = [
            'id', 'name', 'description', 'boundary', 'area_value', 'area_unit',
            'address', 'owner', 'owner_name', 'elevation', 'zones',
            'ownership_type', 'lease_cost', 'lease_duration_value', 'lease_duration_unit',
            'lease_duration_display',
            'weather_data', 'satellite_images', 'created_at', 'updated_at'
        ]
        
    def get_weather_data(self,obj):
        """get the latest weather data for the farm."""
        latest_weather = obj.weather_data.order_by('-date').first()
        if latest_weather:
            return WeatherDataSerializer(latest_weather).data
        return None
    
    def get_satellite_images(self,obj):
        """get the latest satellite image for the farm."""
        latest_image = obj.satellite_images.order_by('-image_date').first()
        if latest_image:
            return SatelliteImageSerializer(latest_image).data
        return None
    def get_lease_duration_display(self, obj):
        if obj.lease_duration_value and obj.lease_duration_unit:
            return f"{obj.lease_duration_value} {obj.lease_duration_unit}"
        return None
