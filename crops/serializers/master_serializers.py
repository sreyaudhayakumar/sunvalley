from rest_framework import serializers

from crops.models import CropMaster, CropVariety


class TranslatedNameMixin:
    """Answer with the name in the request language (the stored `name` stays English)."""

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["name"] = instance.translated_name
        return data


class CropMasterSerializer(TranslatedNameMixin, serializers.ModelSerializer):
    class Meta:
        model = CropMaster
        fields = ["id", "name", "image"]


class CropVarietySerializer(TranslatedNameMixin, serializers.ModelSerializer):
    class Meta:
        model = CropVariety
        fields = ["id", "name", "crop_master", "image"]
