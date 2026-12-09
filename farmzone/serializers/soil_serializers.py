"""Soil type, soil data and soil test serializers."""
from django.utils.translation import gettext as _
from rest_framework import serializers
from accounts.services.farmer_context import get_effective_farmer
from crops.serializer import CropSerializer
from crops.models import Crop
from farmzone.models import SoilData, SoilTest, SoilType


class SoilTypeSerializer(serializers.ModelSerializer):
    """serializer for SoilType model"""
    class Meta:
        model = SoilType
        fields = '__all__'


class SoilDataSerializer(serializers.ModelSerializer):
    """serializer for SoilData model"""
    soil_type_name = serializers.ReadOnlyField(source='soil_type.name')
    
    class Meta:
        model = SoilData
        fields = [
            'id', 'zone', 'soil_type', 'soil_type_name', 'ph_value',
            'organic_matter', 'nitrogen', 'phosphorus', 'potassium',
            'sand_percentage', 'silt_percentage', 'clay_percentage',
            'cec', 'ec', 'data_source', 'created_at', 'updated_at' 
        ]


class SoilTestSerializer(serializers.ModelSerializer):
    crop = serializers.PrimaryKeyRelatedField(queryset=Crop.objects.all(), write_only=True)
    crop_details = CropSerializer(source='crop', read_only=True)
    user = serializers.PrimaryKeyRelatedField(read_only=True)

    # File upload
    soil_test = serializers.FileField(required=True)
    # Explicit URL for response
 

    class Meta:
        model = SoilTest
        fields = ('id', 'user', 'zone', 'crop', 'crop_details', 'soil_test' , 'uploaded_at')

    def validate(self, data):
        request = self.context.get("request")
        user = get_effective_farmer(request)  # the farmer, also when a secretary uploads
        if SoilTest.objects.filter(user=user, zone=data["zone"], crop=data["crop"]).exists():
            raise serializers.ValidationError(
                _("Soil test already exists for this user, zone and crop. Please delete it before uploading a new one.")
            )
        return data
