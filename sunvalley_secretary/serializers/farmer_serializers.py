from django.utils.translation import gettext as _
from sunvalley_secretary.services.farmer_status import registration_status
from rest_framework import serializers

from accounts.models import CustomUser, FarmerProfile
from accounts.validators import mask_aadhaar, normalize_indian_mobile, validate_aadhaar, validate_pan
from sunvalley_secretary.services import secretary_farmer_service
from sunvalley_secretary.services.sunvalley_crop_service import image_url


class MySunValleyFarmerSerializer(serializers.ModelSerializer):
    """
    Farmer card for the secretary / deputy manager lists.
    Use farmer_directory.with_farmer_details() on the queryset to avoid per-farmer queries.
    """

    farmer_id = serializers.IntegerField(source="id", read_only=True)
    farmer_name = serializers.CharField(source="name", read_only=True)
    phone = serializers.CharField(source="phone_number", read_only=True)
    sunvalley_id = serializers.IntegerField(source="farmer_profile.sunvalley.id", read_only=True)
    sunvalley_name = serializers.CharField(source="farmer_profile.sunvalley.name", read_only=True)
    aadhar_number = serializers.CharField(source="farmer_profile.aadhar_number", read_only=True, allow_null=True)
    profile_image = serializers.SerializerMethodField()
    crops = serializers.SerializerMethodField()
    farms = serializers.SerializerMethodField()

    class Meta:
        model = CustomUser
        fields = [
            "farmer_id", "farmer_name", "phone", "sunvalley_id", "sunvalley_name",
            "aadhar_number", "profile_image", "crops", "farms",
        ]

    def get_profile_image(self, obj):
        profile = getattr(obj, "farmer_profile", None)
        picture = profile.profile_picture if profile else None
        return image_url(self.context.get("request"), picture)

    def get_crops(self, obj):
        return [{"crop_id": crop.id, "crop_name": crop.crop_name} for crop in obj.crop_set.all()]

    def get_farms(self, obj):
        return [
            {"farm_id": str(farm.id), "farm_name": farm.name, "location": farm.address, "area": farm.area_value}
            for farm in obj.farms.all()
        ]


class SecretaryFarmerSerializer(serializers.Serializer):
    """
    The secretary's farmer form. `instance` is a CustomUser (farmer); profile fields
    live on FarmerProfile. Pass context["sunvalley"] (the secretary's SunValley) and context["request"].
    """

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(max_length=255)
    # Optional: a farmer can be registered without a phone (cannot log in to the app until one is added).
    # Empty is stored as null, so many farmers can have none.
    phone_number = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    alternate_phone_number = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    aadhar_number = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    pan_number = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.sunvalley = self.context["sunvalley"]

    # ---- field validation -------------------------------------------------
    def validate_phone_number(self, value):
        if value is None or not str(value).strip():
            return None
        phone = normalize_indian_mobile(value)
        others = CustomUser.objects.exclude(pk=getattr(self.instance, "pk", None))
        if others.filter(phone_number=phone).exists():
            raise serializers.ValidationError(_("This phone number is already registered."))
        if others.filter(unverified_phone_number=phone, is_verified=False).exists():
            raise serializers.ValidationError(
                _("This number has an unfinished sign-up in the farmer app. "
                "Ask the farmer to finish it, or remove the pending sign-up in admin.")
            )
        return phone

    def validate_alternate_phone_number(self, value):
        return normalize_indian_mobile(value) if value else None

    def validate_aadhar_number(self, value):
        return validate_aadhaar(value, "Aadhaar must be exactly 12 digits.") or None

    def validate_pan_number(self, value):
        return validate_pan(value) or None

    def validate(self, attrs):
        main = attrs.get("phone_number", getattr(self.instance, "phone_number", None))
        alternate = attrs.get("alternate_phone_number")
        if alternate and alternate == main:
            raise serializers.ValidationError({"alternate_phone_number": _("Must be different from the main number.")})
        return attrs

    # ---- write ------------------------------------------------------------
    def create(self, validated_data):
        return secretary_farmer_service.register_farmer(self.sunvalley, self.context["request"].user, validated_data)

    def update(self, instance, validated_data):
        return secretary_farmer_service.update_farmer(instance, validated_data)

    # ---- read -------------------------------------------------------------
    def to_representation(self, user):
        return secretary_farmer_row(user)


def secretary_farmer_row(user):
    """One farmer as the secretary's farmer list shows it (also used by deputy-manager/sunvalley-farmers/)."""
    profile = getattr(user, "farmer_profile", None)
    return {
        "id": user.id,
        "name": user.name,
        "phone_number": user.phone_number,
        "alternate_phone_number": profile.alternate_phone_number if profile else None,
        "aadhar_number": mask_aadhaar(profile.aadhar_number) if profile else None,
        "pan_number": profile.pan_number if profile else None,
        "registered_by_secretary": user.registered_by_id is not None,
        "status": registration_status(user),
        "lock": user.effective_lock,  # mpin / pattern / none
        "crop_count": getattr(user, "crop_count", None),
    }
