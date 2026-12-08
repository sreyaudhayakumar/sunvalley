"""Organization dashboard, map, summary and crop distribution."""
from rest_framework import serializers
from farmzone.models import Farm
import json


class OrganizationDashboardSerializer(serializers.Serializer):
    total_farmers = serializers.IntegerField()
    total_farms = serializers.IntegerField()
    total_zones = serializers.IntegerField()
    total_subzones = serializers.IntegerField()
    total_crops = serializers.IntegerField()


class OrganizationFarmMapSerializer(serializers.ModelSerializer):

    farmer = serializers.SerializerMethodField()

    boundary = serializers.SerializerMethodField()

    center = serializers.SerializerMethodField()

    class Meta:
        model = Farm

        fields = [
            "id",
            "name",
            "boundary",
            "center",
            "area_value",
            "area_unit",
            "farmer"
        ]

    def get_boundary(self, obj):
        return json.loads(obj.boundary.geojson)

    def get_center(self, obj):
        centroid = obj.boundary.centroid

        return {
            "latitude": centroid.y,
            "longitude": centroid.x
        }

    def get_farmer(self, obj):

        request = self.context["request"]

        image = None

        try:
            if obj.owner.farmer_profile.profile_picture:
                image = request.build_absolute_uri(
                    obj.owner.farmer_profile.profile_picture.url
                )
        except Exception:
            pass

        return {
            "id": obj.owner.id,
            "name": obj.owner.name,
            "profile_picture": image
        }


class OrganizationDashboardSummarySerializer(serializers.Serializer):
    total_farmers = serializers.IntegerField()
    active_farmers = serializers.IntegerField()
    inactive_farmers = serializers.IntegerField()

    upcoming_harvests = serializers.IntegerField()
    recent_harvests = serializers.IntegerField()

    on_track = serializers.IntegerField()
    delayed = serializers.IntegerField()
    ahead = serializers.IntegerField()

    phase_counts = serializers.DictField()


class OrganizationCropDistributionItemSerializer(serializers.Serializer):
    crop_master_id = serializers.IntegerField()
    crop_name = serializers.CharField()
    farmer_count = serializers.IntegerField()
    percentage = serializers.FloatField()


class OrganizationCropDistributionSerializer(serializers.Serializer):
    total_crop_records = serializers.IntegerField()
    crop_distribution = OrganizationCropDistributionItemSerializer(many=True)
