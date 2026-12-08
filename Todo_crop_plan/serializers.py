#Todo_crop_plan/serializers.py
from rest_framework import serializers
from .models import CropPlanTodo


class CropPlanTodoSerializer(serializers.ModelSerializer):
    
    title = serializers.CharField(source="description", read_only=True)
    description = serializers.CharField(source="title", read_only=True)
    day = serializers.IntegerField(source="crop_plan_row.day", read_only=True)

    crop_name = serializers.CharField(source="crop.crop_name", read_only=True)
    crop_image = serializers.SerializerMethodField()

    zone_name = serializers.CharField(source="zone.name", read_only=True)
    zone_area = serializers.DecimalField(source="zone.area_value", max_digits=10, decimal_places=2, read_only=True)
    zone_area_unit = serializers.CharField(source="zone.area_unit", read_only=True)
    farm_id = serializers.UUIDField(source="zone.farm.id", read_only=True)
    farm_name = serializers.CharField(source="zone.farm.name", read_only=True)

    subzone_name = serializers.SerializerMethodField()

    farmer_id = serializers.IntegerField(source="user.id", read_only=True)
    farmer_name = serializers.CharField(source="user.name", read_only=True)
    farmer_phone = serializers.CharField(source="user.phone_number", read_only=True)

    class Meta:
        model = CropPlanTodo
        fields = [
            # Farmer
            "farmer_id",
            "farmer_name",
            "farmer_phone",
            # Farm
            "farm_id",
            "farm_name",
            # Zone
            "zone",
            "zone_name",
            "zone_area",
            "zone_area_unit",
            # Subzone
            "subzone",
            "subzone_name",
            "day",
            # Crop
            "crop",
            "crop_name",
            "crop_image",
            # Todo
            "id",
            "title",        # shows stage (description in DB)
            "description",  # shows action text (title in DB)
            "scheduled_date",
            "todo_date",
            "status",
            "postpone_reason",
            "postponed_to",
            "is_closed",
        ]

    def get_crop_image(self, obj):
        request = self.context.get("request")
        if obj.crop and obj.crop.image:
            if request:
                return request.build_absolute_uri(obj.crop.image.url)
            return obj.crop.image.url
        return None

    def get_subzone_name(self, obj):
        return obj.subzone.name if obj.subzone else None