from django.utils.translation import gettext as _
from rest_framework import serializers

from crops.serializers import CropSerializer
from sunvalley_secretary.models import SunValleyCrop
from sunvalley_secretary.services.local_name_scripts import SCRIPT_FIELDS, local_name_saved
from sunvalley_secretary.services.sunvalley_crop_service import ALREADY_LISTED, image_url


class SunValleyCropSerializer(serializers.ModelSerializer):
    """
    A crop on the SunValley's list. Pass context["sunvalley"] when writing.
    context["read_only_names"] (farmer and deputy manager screens): local_name is also given in
    the request language. The secretary's own list keeps the typed text, since they edit it.
    """

    crop_master_name = serializers.CharField(source="crop_master.translated_name", read_only=True)
    variety_name = serializers.CharField(source="variety.translated_name", read_only=True, default=None)
    # in the request language (local_name stays the typed Manglish text the secretary edits)
    display_name = serializers.CharField(source="translated_display_name", read_only=True)
    image = serializers.SerializerMethodField()
    farmer_count = serializers.SerializerMethodField()
    # Nendran idiv / Nendrapazham: "Type of" (another crop on this list, e.g. Nendran) and "Counted by"
    type_of = serializers.PrimaryKeyRelatedField(
        source="parent", queryset=SunValleyCrop.objects.all(), required=False, allow_null=True
    )
    type_of_name = serializers.SerializerMethodField()
    quantity_mode = serializers.ChoiceField(
        choices=SunValleyCrop.QUANTITY_MODES, required=False, allow_blank=True
    )
    counted_by = serializers.CharField(read_only=True)  # quantity_mode, or the old rule when it is empty
    types = serializers.SerializerMethodField()

    class Meta:
        model = SunValleyCrop
        fields = [
            "id", "crop_master", "crop_master_name", "variety", "variety_name",
            "local_name", "display_name", "image", "is_active", "farmer_count", "created_at",
            "type_of", "type_of_name", "quantity_mode", "counted_by", "types",
            # the local name in each script: filled automatically from local_name, can be corrected
            "local_name_ml", "local_name_ta", "local_name_hi",
        ]
        read_only_fields = ["created_at"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if self.context.get("read_only_names") and instance.local_name:
            data["local_name"] = instance.translated_display_name
        return data

    def get_type_of_name(self, obj):
        return obj.parent.translated_display_name if obj.parent_id else None

    def get_types(self, obj):
        """The types of this main crop (e.g. Nendran -> Nendran idiv, Nendrapazham)."""
        if obj.parent_id:
            return []
        rows = obj.types.filter(is_active=True).select_related("crop_master", "variety", "parent")
        return [
            {
                "id": row.id,
                "local_name": row.translated_display_name,
                "variety": row.variety_id,
                "quantity_mode": row.quantity_mode,
                "counted_by": row.counted_by,
            }
            for row in sorted(rows, key=lambda r: r.translated_display_name)
        ]

    def save(self, **kwargs):
        created = self.instance is None
        old_name = None if created else self.instance.local_name
        sunvalley_crop = super().save(**kwargs)
        if created or sunvalley_crop.local_name != old_name:
            keep = [lang for lang, field in SCRIPT_FIELDS.items() if self.validated_data.get(field)]
            local_name_saved(sunvalley_crop, keep=keep)
        return sunvalley_crop

    def get_image(self, obj):
        """The variety's picture if it has one, otherwise the master crop's."""
        image = (obj.variety.image if obj.variety_id and obj.variety.image else None) or obj.crop_master.image
        return image_url(self.context.get("request"), image)

    def get_farmer_count(self, obj):
        return getattr(obj, "farmer_count", None)  # annotated in the list view

    def validate(self, attrs):
        sunvalley = self.context["sunvalley"]
        master = attrs.get("crop_master", getattr(self.instance, "crop_master", None))
        variety = attrs["variety"] if "variety" in attrs else getattr(self.instance, "variety", None)

        if master is None:
            raise serializers.ValidationError({"crop_master": _("Choose a crop from the master list.")})
        if variety and variety.crop_master_id != master.id:
            raise serializers.ValidationError({"variety": _("This variety does not belong to the selected crop.")})

        if self.instance is not None and self.instance.farmer_crops.exists():
            if master != self.instance.crop_master or variety != self.instance.variety:
                raise serializers.ValidationError(
                    _("Farmers already registered this crop, so only the local name and active flag can change.")
                )

        if "parent" in attrs and attrs["parent"] is not None:
            parent = attrs["parent"]
            if parent.sunvalley_id != sunvalley.id:
                raise serializers.ValidationError({"type_of": _("Choose a crop from your own SunValley list.")})
            if self.instance is not None and parent.pk == self.instance.pk:
                raise serializers.ValidationError({"type_of": _("A crop cannot be a type of itself.")})
            if parent.parent_id:
                raise serializers.ValidationError(
                    {"type_of": _("%(parent_display_name)s is itself a type of %(parent_parent_display_name)s. Choose the main crop.") % {"parent_display_name": parent.translated_display_name, "parent_parent_display_name": parent.parent.translated_display_name}}
                )
            if parent.crop_master_id != master.id:
                raise serializers.ValidationError(
                    {"type_of": _("%(parent_display_name)s is %(parent_crop_master_name)s, this crop is %(master_name)s.") % {"parent_display_name": parent.translated_display_name, "parent_crop_master_name": parent.crop_master.translated_name, "master_name": master.translated_name}}
                )
            if variety is None or variety.id == parent.variety_id:
                raise serializers.ValidationError(
                    {"variety": _("A type needs its own variety (e.g. 'Nendran idiv'), so its stock stays separate.")}
                )
            if self.instance is not None and self.instance.types.exists():
                raise serializers.ValidationError(
                    {"type_of": _("%(instance_display_name)s has its own types, so it cannot be a type.") % {"instance_display_name": self.instance.translated_display_name}}
                )

        duplicate = SunValleyCrop.objects.filter(sunvalley=sunvalley, crop_master=master, variety=variety)
        if self.instance is not None:
            duplicate = duplicate.exclude(pk=self.instance.pk)
        if duplicate.exists():
            raise serializers.ValidationError(ALREADY_LISTED)
        return attrs


class SecretaryFarmerCropSerializer(CropSerializer):
    """A farmer's crop as the secretary sees and edits it. Pass context["sunvalley"]."""

    farmer_id = serializers.IntegerField(source="created_by_id", read_only=True)
    farmer_name = serializers.CharField(source="created_by.name", read_only=True)
    sunvalley_crop = serializers.PrimaryKeyRelatedField(queryset=SunValleyCrop.objects.none(), required=False, allow_null=True)

    class Meta(CropSerializer.Meta):
        fields = CropSerializer.Meta.fields + ["farmer_id", "farmer_name", "sunvalley_crop", "is_other_crop"]
        read_only_fields = CropSerializer.Meta.read_only_fields + ["is_other_crop"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["sunvalley_crop"].queryset = SunValleyCrop.objects.filter(sunvalley=self.context["sunvalley"])

    def validate(self, data):
        data = super().validate(data)
        if "sunvalley_crop" in data:
            sunvalley_crop = data["sunvalley_crop"]
            if sunvalley_crop and sunvalley_crop.parent_id:
                from crops.serializers.farmer_crop_serializers import type_not_registrable

                raise serializers.ValidationError({"sunvalley_crop": type_not_registrable(sunvalley_crop)})
            if sunvalley_crop:
                data["master_crop"] = sunvalley_crop.crop_master
                data["variety"] = sunvalley_crop.variety
                data["is_other_crop"] = False
            else:
                data["is_other_crop"] = True
        return data
