"""Farmers of an organization: list, detail (farms, zones, crops) and crop phases."""


from rest_framework import serializers
from accounts.models import CustomUser
from farmzone.models import Farm, Zone, SubZone
from crops.models import Crop
import json


class OrganizationFarmerListSerializer(serializers.ModelSerializer):
    farmer_id = serializers.IntegerField(source="id")
    image = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()

    class Meta:
        model = CustomUser
        fields = [
            "farmer_id",
            "name",
            "phone_number",
            "image",
            "status"
        ]

    def get_image(self, obj):
        try:
            request = self.context.get("request")
            image = obj.farmer_profile.profile_picture

            if image:
                return request.build_absolute_uri(image.url)

            return None

        except Exception:
            return None
    def get_status(self, obj):
        status_map = self.context.get("status_map", {})
        return status_map.get(obj.id, "INACTIVE")


class OrganizationCropSerializer(serializers.ModelSerializer):

    crop_master = serializers.SerializerMethodField()
    image = serializers.SerializerMethodField()

    class Meta:
        model = Crop
        fields = [
            "id",
            "crop_name",
            "crop_master",
            "image",
            "created",
        ]

    def get_crop_master(self, obj):

        if obj.master_crop:
            return {
                "id": obj.master_crop.id,
                "name": obj.master_crop.translated_name
            }

        return None

    def get_image(self, obj):

        request = self.context.get("request")

        if obj.image:
            return request.build_absolute_uri(
                obj.image.url
            )

        return None


class OrganizationSubZoneSerializer(serializers.ModelSerializer):

    boundary = serializers.SerializerMethodField()

    crops = OrganizationCropSerializer(
        many=True,
        read_only=True
    )

    class Meta:
        model = SubZone
        fields = [
            "id",
            "name",
            "boundary",
            "area_value",
            "area_unit",
            "crops"
        ]

    def get_boundary(self, obj):
        return json.loads(obj.boundary.geojson)


class OrganizationZoneSerializer(serializers.ModelSerializer):

    boundary = serializers.SerializerMethodField()

    crops = OrganizationCropSerializer(
        many=True,
        read_only=True
    )

    subzones = OrganizationSubZoneSerializer(
        many=True,
        read_only=True
    )

    class Meta:
        model = Zone
        fields = [
            "id",
            "name",
            "boundary",
            "area_value",
            "area_unit",
            "crops",
            "subzones"
        ]

    def get_boundary(self, obj):
        return json.loads(obj.boundary.geojson)


class OrganizationFarmSerializer(serializers.ModelSerializer):

    boundary = serializers.SerializerMethodField()

    center = serializers.SerializerMethodField()

    zones = OrganizationZoneSerializer(
        many=True,
        read_only=True
    )

    weather = serializers.SerializerMethodField()

    class Meta:
        model = Farm
        fields = [
            "id",
            "name",
            "boundary",
            "center",
            "area_value",
            "area_unit",
            "weather",
            "zones"
        ]

    def get_boundary(self, obj):
        return json.loads(obj.boundary.geojson)

    def get_center(self, obj):
        centroid = obj.boundary.centroid

        return {
            "latitude": centroid.y,
            "longitude": centroid.x
        }

    def get_weather(self, obj):

        latest = obj.weather_data.order_by("-date").first()

        if not latest:
            return None

        return {
            "date": latest.date,
            "temperature_min": latest.temperature_min,
            "temperature_max": latest.temperature_max,
            "humidity": latest.humidity,
            "weather": latest.weather_main
        }


class OrganizationFarmerDetailSerializer(serializers.ModelSerializer):

    farmer_id = serializers.IntegerField(source="id")

    image = serializers.SerializerMethodField()

    farms = serializers.SerializerMethodField()

    crops = serializers.SerializerMethodField()

    class Meta:
        model = CustomUser
        fields = [
            "farmer_id",
            "name",
            "phone_number",
            "image",
            "farms",
            "crops"
        ]

    def get_image(self, obj):

        request = self.context.get("request")

        try:
            image = obj.farmer_profile.profile_picture

            if image:
                return request.build_absolute_uri(
                    image.url
                )

        except:
            pass

        return None

    def get_farms(self, obj):

        farms = obj.farms.all()

        return OrganizationFarmSerializer(
            farms,
            many=True,
            context=self.context
        ).data

    def get_crops(self, obj):

        crops = Crop.objects.filter(
            created_by=obj
        )

        return OrganizationCropSerializer(
            crops,
            many=True,
            context=self.context
        ).data


class OrganizationFarmerCropSerializer(serializers.Serializer):
    crop_id = serializers.IntegerField()
    crop_name = serializers.CharField()

    zone_name = serializers.CharField()
    subzone_name = serializers.CharField(allow_null=True)

    Crop_status = serializers.CharField()
    last_activity_date = serializers.DateField(allow_null=True)

    current_phase = serializers.CharField(allow_null=True)
    current_stage = serializers.CharField(allow_null=True)

    expected_harvest_date = serializers.DateField(allow_null=True)
    days_to_harvest = serializers.IntegerField(allow_null=True)


class OrganizationFarmerPhaseSerializer(serializers.Serializer):
    farmer_id = serializers.IntegerField()
    farmer_name = serializers.CharField()

    status = serializers.CharField()
    last_activity_date = serializers.DateField()
    crops = OrganizationFarmerCropSerializer(many=True)
