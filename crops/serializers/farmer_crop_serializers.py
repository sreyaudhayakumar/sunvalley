from django.utils.translation import gettext as _
from rest_framework import serializers

from crops.models import CropMaster, CropVariety
from sunvalley_secretary.models import SunValleyCrop

HEX_COLOR_RE = r"^#[0-9A-Fa-f]{6}$"


def type_not_registrable(sunvalley_crop):
    """Message for a SunValley list crop that is a type of another (e.g. Nendran idiv of Nendran)."""
    return _("%(type)s is a type of %(main)s. Register %(main)s, then choose %(type)s when you book.") % {
        "type": sunvalley_crop.translated_display_name,
        "main": sunvalley_crop.parent.translated_display_name,
    }


class FarmerCropRegisterSerializer(serializers.Serializer):
    """
    Farmer registers a crop either from their SunValley's approved list (`sunvalley_crop`)
    or as "Other" from the master list (`master_crop` + optional `variety`).
    Pass the farmer's SunValley as context["sunvalley"].
    """

    sunvalley_crop = serializers.PrimaryKeyRelatedField(
        queryset=SunValleyCrop.objects.none(), required=False, allow_null=True
    )
    master_crop = serializers.PrimaryKeyRelatedField(
        queryset=CropMaster.objects.all(), required=False, allow_null=True
    )
    variety = serializers.PrimaryKeyRelatedField(
        queryset=CropVariety.objects.all(), required=False, allow_null=True
    )
    crop_name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    color = serializers.RegexField(HEX_COLOR_RE, required=False)
    image = serializers.ImageField(required=False, allow_null=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        sunvalley = self.context.get("sunvalley")
        if sunvalley:
            self.fields["sunvalley_crop"].queryset = SunValleyCrop.objects.filter(sunvalley=sunvalley, is_active=True)

    def validate(self, attrs):
        sunvalley_crop = attrs.get("sunvalley_crop")
        master = attrs.get("master_crop")
        variety = attrs.get("variety")

        if sunvalley_crop and master:
            raise serializers.ValidationError(_("Choose a crop from your SunValley list, or 'Other' - not both."))
        if not sunvalley_crop and not master:
            raise serializers.ValidationError(
                _("Choose a crop from your SunValley list, or pick 'Other' and select from the master list.")
            )

        if sunvalley_crop and sunvalley_crop.parent_id:
            raise serializers.ValidationError(type_not_registrable(sunvalley_crop))
        if sunvalley_crop:
            attrs["master_crop"] = sunvalley_crop.crop_master
            attrs["variety"] = sunvalley_crop.variety
            attrs["is_other_crop"] = False
            return attrs

        if variety and variety.crop_master_id != master.id:
            raise serializers.ValidationError({"variety": _("This variety does not belong to the selected crop.")})

        # Picked "Other" but the crop is actually on the SunValley list -> link it.
        sunvalley = self.context.get("sunvalley")
        match = None
        if sunvalley:
            match = SunValleyCrop.objects.filter(
                sunvalley=sunvalley, is_active=True, crop_master=master, variety=variety
            ).first()
        if match is not None and match.parent_id:
            raise serializers.ValidationError(type_not_registrable(match))
        attrs["sunvalley_crop"] = match
        attrs["is_other_crop"] = match is None
        return attrs
