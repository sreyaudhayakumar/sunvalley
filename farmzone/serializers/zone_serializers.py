"""Zone, zone-type and sub-zone serializers."""
from rest_framework import serializers
from rest_framework_gis.serializers import GeoFeatureModelSerializer, GeometryField
from crops.models import Crop
from farmzone.models import SubZone, Zone, ZoneType
from .soil_serializers import SoilDataSerializer


class ZoneTypeSerializer(serializers.ModelSerializer):
    """serializer for ZoneType model"""
    class Meta:
        model = ZoneType
        fields = ['id', 'name', 'description']


class SubZoneReadSerializer(serializers.ModelSerializer):
    boundary = GeometryField()

    class Meta:
        model = SubZone
        fields = [
            "id",
            "name",
            "zone",
            "crops",
            "boundary",
            "area_value",
            "area_unit",
            "description",
            "active",
            "created_at",
            "updated_at",
        ]  


class ZoneGeoSerializer(GeoFeatureModelSerializer):
    """GeoJSON serializer for Zone model"""
    # zone_type_name = serializers.ReadOnlyField(source='zone_type.name')
    crop_name = serializers.ReadOnlyField(source='crop.crop_name')
    farm_name = serializers.ReadOnlyField(source='farm.name')
    
    class Meta:
        model = Zone
        geo_fields = 'boundary'
        fields = [
            'id', 'name', 'farm', 'farm_name', 'crop', 'crop_name', 
            'area_value', 'area_unit', 'description', 'active',
            'created_at', 'updated_at'
        ]    


class ZoneSerializer(serializers.ModelSerializer):
    """serializer for zone model(without GeoJSON)"""
    # zone_type_name = serializers.ReadOnlyField(source='zone_type.name')
    # crop_name = serializers.ReadOnlyField(source='crop.crop_name')
    crop_names = serializers.SerializerMethodField()
    soil_data = SoilDataSerializer(many=True, read_only=True)
    boundary = GeometryField()
    subzones = SubZoneReadSerializer(many=True, read_only=True)
    area_value = serializers.DecimalField(required=False, max_digits=12, decimal_places=2, allow_null=True)    
    zone_color = serializers.ReadOnlyField()
    class Meta:
        model = Zone
        fields = [
            'id', 'name', 'farm', 'crops', 'crop_names', 'boundary',
            'area_value', 'area_unit', 'description', 'active', 'soil_data', 
            'subzones','created_at', 'updated_at',
            'zone_color'
        ]
        
    def get_crop_names(self, obj):
        return [crop.crop_name for crop in obj.crops.all()]


class SubZoneSerializer(serializers.ModelSerializer):
    boundary = GeometryField()

    crops = serializers.PrimaryKeyRelatedField(
        queryset=Crop.objects.all(),
        many=True,
        required=False
    )

    class Meta:
        model = SubZone
        fields = "__all__"
        read_only_fields = (
            "id",
            "area_value",
            "created_at",
            "updated_at"
        )
