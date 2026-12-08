from rest_framework import serializers

from crops.models import Crop, CropMaster, CropVariety

VARIETY_MISMATCH = "Selected variety does not belong to selected crop"


class CropSerializer(serializers.ModelSerializer):
    image = serializers.ImageField(required=False, allow_null=True)
    master_crop = serializers.PrimaryKeyRelatedField(
        queryset=CropMaster.objects.all(), required=False, allow_null=True
    )
    variety = serializers.PrimaryKeyRelatedField(
        queryset=CropVariety.objects.all(), required=False, allow_null=True
    )

    class Meta:
        model = Crop
        fields = [
            "id", "crop_id", "crop_name", "master_crop", "variety",
            "image", "color", "created_by", "created", "updated",
        ]
        read_only_fields = ["id", "crop_id", "created_by", "created", "updated"]

    def validate(self, data):
        master_crop = data.get("master_crop")
        variety = data.get("variety")
        if variety and master_crop and variety.crop_master_id != master_crop.id:
            raise serializers.ValidationError(VARIETY_MISMATCH)
        return data

    def to_representation(self, instance):
        """
        master_crop and variety are shown as {id, name}; on input both are still plain ids.
        sunvalley_crop (read only, last key): id of the SunValley crop list item this crop is linked to,
        null for a crop that is not linked ("Other" or an old crop not yet moved to the list).
        """
        rep = super().to_representation(instance)
        master = instance.master_crop
        rep["master_crop"] = {"id": master.id, "name": master.translated_name} if master else None
        variety = instance.variety
        rep["variety"] = {"id": variety.id, "name": variety.translated_name} if variety else None
        rep["sunvalley_crop"] = instance.sunvalley_crop_id
        return rep
