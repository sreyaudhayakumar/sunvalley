from django.utils.translation import gettext as _
from datetime import date

from django.db import transaction
from rest_framework import serializers

from accounts.models import CustomUser, FarmerBankDetails, FarmerProfile
from accounts.validators import (
    AGRISTACK_RE,
    PINCODE_RE,
    normalize_indian_mobile,
    validate_aadhaar,
    validate_pan,
)
from organizations.models import Organization

from .bank_serializers import FarmerBankDetailsSerializer

# SunValley membership: a farmer may fill these when empty, but only the secretary may change them.
FARMER_LOCKED_FIELDS = ("sunvalley", "organization")
LOCKED_BY_SUNVALLEY = "Set by your SunValley. Ask your secretary to change it."


def _current_locked_values(profile):
    """Current value (an id) of each locked field."""
    return {
        "sunvalley": profile.sunvalley_id,
        "organization": profile.user.organization_id,
    }


def locked_fields(profile):
    """Locked fields that already have a value, so the farmer app can show them read-only."""
    return [field for field, value in _current_locked_values(profile).items() if value]


def _incoming_value(value):
    """A model instance becomes its id and a blank string becomes None, so it can be compared with the current value."""
    if hasattr(value, "pk"):
        return value.pk
    if isinstance(value, str):
        return value.strip() or None
    return value


class FarmerProfileSerializer(serializers.ModelSerializer):
    # Fields that live on the user row
    name = serializers.CharField(source="user.name", required=False)
    organization = serializers.PrimaryKeyRelatedField(
        source="user.organization", queryset=Organization.objects.all(), required=False, allow_null=True
    )
    organization_name = serializers.CharField(source="user.organization.name", read_only=True)

    # Files
    profile_picture = serializers.ImageField(required=False, allow_null=True, use_url=True)
    land_tax_receipt = serializers.FileField(required=False, allow_null=True, use_url=True)

    # SunValley membership
    sunvalley_name = serializers.CharField(source="sunvalley.name", read_only=True)

    age = serializers.IntegerField(read_only=True)
    bank_details = FarmerBankDetailsSerializer(required=False)

    class Meta:
        model = FarmerProfile
        fields = [
            "name",
            "sunvalley",
            "sunvalley_name",
            "profile_picture",
            "country",
            "state",
            "district",
            "city",
            "dob",
            "age",
            "gender",
            "agristack_id",
            "aadhar_number",
            "email",
            "pincode",
            "alternate_phone_number",
            "pan_number",
            "land_tax_receipt",
            "thandaper_number",
            "survey_number",
            "bank_details",
            "organization",
            "organization_name",
        ]
        read_only_fields = ["thandaper_number", "survey_number", "age"]

    # ---- Field validation --------------------------------------------------
    def validate_aadhar_number(self, value):
        return validate_aadhaar(value)

    def validate_agristack_id(self, value):
        if value and not AGRISTACK_RE.fullmatch(value):
            raise serializers.ValidationError(_("Agristack ID must be exactly 11 digits."))
        return value

    def validate_pincode(self, value):
        if value and not PINCODE_RE.fullmatch(value):
            raise serializers.ValidationError(_("Pincode must be exactly 6 digits."))
        return value

    def validate_dob(self, value):
        if value and value > date.today():
            raise serializers.ValidationError(_("Date of birth cannot be in the future."))
        return value

    def validate_alternate_phone_number(self, value):
        return normalize_indian_mobile(value) if value else None

    def validate_pan_number(self, value):
        return validate_pan(value) or None

    def validate(self, attrs):
        self._check_farmer_locked_fields(attrs)
        return attrs

    def _check_farmer_locked_fields(self, attrs):
        """A farmer editing their own profile can't change or clear SunValley membership once it is set."""
        request = self.context.get("request")
        if self.instance is None or request is None or request.user.user_type != CustomUser.FARMER:
            return

        incoming = {field: attrs[field] for field in FARMER_LOCKED_FIELDS if field in attrs}
        if "organization" in attrs.get("user", {}):
            incoming["organization"] = attrs["user"]["organization"]

        current = _current_locked_values(self.instance)
        errors = {
            field: LOCKED_BY_SUNVALLEY
            for field, value in incoming.items()
            if current[field] and _incoming_value(value) != current[field]
        }
        if errors:
            raise serializers.ValidationError(errors)

    # ---- Write -------------------------------------------------------------
    @transaction.atomic
    def update(self, instance, validated_data):
        self._update_user(instance.user, validated_data.pop("user", {}))
        bank_data = validated_data.pop("bank_details", None)

        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        if bank_data:
            FarmerBankDetails.objects.update_or_create(farmer_profile=instance, defaults=bank_data)
        return instance

    @staticmethod
    def _update_user(user, user_data):
        changed = []
        if user_data.get("organization") is not None:
            user.organization = user_data["organization"]
            changed.append("organization")
        if "name" in user_data:
            user.name = user_data["name"]
            changed.append("name")
        if changed:
            user.save(update_fields=[*changed, "updated_at"])
