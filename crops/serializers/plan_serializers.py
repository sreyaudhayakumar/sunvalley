from django.utils.translation import gettext as _, gettext_lazy
from rest_framework import serializers

from crops.models import Crop, CropPlanRow, DefaultCropPlan, UserCropPlan
from crops.models.translated import TRANSLATED_LANGUAGES

from .crop_serializers import CropSerializer

NO_ACTION_TEXT = gettext_lazy("No action is set for today")


def absolute_file_url(file_field, request):
    if not file_field:
        return None
    return request.build_absolute_uri(file_field.url) if request else file_field.url


class DefaultCropPlanSerializer(serializers.ModelSerializer):
    crop_master = serializers.SerializerMethodField()
    plan_file = serializers.SerializerMethodField()

    class Meta:
        model = DefaultCropPlan
        fields = ["id", "name", "plan_type", "crop_master", "plan_file", "description", "created"]

    def get_crop_master(self, obj):
        master = obj.crop_master
        return {
            "id": master.id,
            "name": master.translated_name,
            "image": master.image.url if master.image else None,
        }

    def get_plan_file(self, obj):
        return absolute_file_url(obj.plan_file, self.context.get("request"))

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["name"] = instance.translated_name
        return data


class UserCropPlanSerializer(serializers.ModelSerializer):
    user = serializers.PrimaryKeyRelatedField(read_only=True)
    default_plan = DefaultCropPlanSerializer(read_only=True)
    default_plan_id = serializers.PrimaryKeyRelatedField(
        queryset=DefaultCropPlan.objects.all(),
        source="default_plan",
        write_only=True,
        required=False,
        allow_null=True,
    )
    crop = serializers.PrimaryKeyRelatedField(queryset=Crop.objects.all(), write_only=True)
    crop_details = CropSerializer(source="crop", read_only=True)

    class Meta:
        model = UserCropPlan
        fields = (
            "id", "user", "crop", "crop_details", "zone", "subzone",
            "crop_plan", "default_plan", "default_plan_id", "start_date",
        )

    def validate(self, data):
        crop_plan = data.get("crop_plan")
        default_plan = data.get("default_plan")
        if not crop_plan and not default_plan:
            raise serializers.ValidationError(_("Upload crop_plan file OR select default_plan."))
        if crop_plan and default_plan:
            raise serializers.ValidationError(_("You cannot upload file and select default_plan together."))
        return data


class CropPlanRowSerializer(serializers.ModelSerializer):
    """
    row_number is the row's 1-based position in its plan (by id). List views pass
    context["row_numbers"] = {row_id: number} so it is not one query per row.
    """

    user = serializers.SerializerMethodField()
    zone = serializers.SerializerMethodField()
    crop = serializers.SerializerMethodField()
    row_number = serializers.SerializerMethodField()

    class Meta:
        model = CropPlanRow
        fields = (
            "row_number", "user_crop_plan", "date", "day", "stage",
            "action", "created", "updated", "user", "zone", "crop",
        )

    def get_user(self, obj):
        return obj.user_crop_plan.user_id

    def get_zone(self, obj):
        return obj.user_crop_plan.zone_id

    def get_crop(self, obj):
        crop = obj.user_crop_plan.crop
        return crop.crop_name if crop else None

    def get_row_number(self, obj):
        row_numbers = self.context.get("row_numbers")
        if row_numbers is None:
            row_numbers = row_numbers_for_plan(obj.user_crop_plan_id)
        return row_numbers.get(obj.id)

    def update(self, instance, validated_data):
        # The farmer's own text replaces the plan Excel's translations of that field,
        # so they see what they typed in every language.
        for field in ("stage", "action"):
            if field in validated_data:
                for language in TRANSLATED_LANGUAGES:
                    validated_data[f"{field}_{language}"] = "" if field == "stage" else None
        return super().update(instance, validated_data)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # stage / action in the request language (from the plan Excel's translation columns)
        data["stage"] = instance.translated_stage
        data["action"] = instance.translated_action
        action = data.get("action")
        if action is None or str(action).strip().lower() == "nan":
            data["action"] = NO_ACTION_TEXT
        return data


def row_numbers_for_plan(user_crop_plan_id):
    ids = CropPlanRow.objects.filter(user_crop_plan_id=user_crop_plan_id).order_by("id").values_list("id", flat=True)
    return {row_id: number for number, row_id in enumerate(ids, start=1)}
