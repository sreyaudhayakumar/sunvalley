from django.utils.translation import gettext as _
from rest_framework import serializers

from accounts.models import CustomUser
from accounts.validators import validate_legacy_phone, validate_mpin
from organizations.models import Organization


class ManagerSignUpSerializer(serializers.ModelSerializer):
    """Self sign-up from the apps: validates input only. The account is created by registration_service."""

    phone_number = serializers.CharField(required=True)
    mpin = serializers.CharField(write_only=True, required=True, style={"input_type": "password"})
    confirm_mpin = serializers.CharField(write_only=True, style={"input_type": "password"})
    email = serializers.EmailField(required=False)
    fcm_token = serializers.CharField(required=False, allow_blank=True)
    organization_id = serializers.IntegerField(required=False, allow_null=True)

    class Meta:
        model = CustomUser
        fields = [
            "name",
            "phone_number",
            "email",
            "fcm_token",
            "user_type",
            "mpin",
            "confirm_mpin",
            "organization_id",
        ]

    def validate_phone_number(self, value):
        phone_number = validate_legacy_phone(value)

        existing = CustomUser.objects.filter(phone_number=phone_number).first()
        if existing is not None:
            if existing.needs_onboarding:
                raise serializers.ValidationError(
                    _("Your SunValley secretary has already registered this number. Please log in with OTP.")
                )
            if existing.is_verified:
                raise serializers.ValidationError(_("User with this phone number already exists and is verified."))
        return phone_number

    def validate(self, attrs):
        if attrs.get("mpin") != attrs.get("confirm_mpin"):
            raise serializers.ValidationError(_("MPIN and Confirm MPIN do not match."))
        validate_mpin(attrs.get("mpin"))

        if attrs.get("user_type") == CustomUser.ORGANIZATION_ADMIN:
            organization_id = attrs.get("organization_id")
            if not organization_id:
                raise serializers.ValidationError({"organization_id": _("Organization is required.")})
            if not Organization.objects.filter(id=organization_id).exists():
                raise serializers.ValidationError({"organization_id": _("Invalid organization.")})
        return attrs
