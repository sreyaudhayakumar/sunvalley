from django.utils.translation import gettext as _, gettext_lazy
from rest_framework import serializers

from accounts.models import CustomUser
from accounts.services import authentication_service
from accounts.validators import normalize_indian_mobile, validate_legacy_phone


# ---------------------------------------------------------------------------
# Legacy MPIN login (/login/)
# ---------------------------------------------------------------------------
class LoginSerializer(serializers.Serializer):
    phone_number = serializers.CharField()
    mpin = serializers.CharField(style={"input_type": "password"}, trim_whitespace=False)
    apk_type = serializers.CharField(required=False)
    fcm_token = serializers.CharField(required=False, allow_blank=True)
    # Optional app language ("en", "ml", "ta", "hi"); saved on the account. Unknown codes are ignored.
    language = serializers.CharField(required=False, allow_blank=True)

    def validate_phone_number(self, value):
        return validate_legacy_phone(value)

    def validate(self, attrs):
        try:
            attrs["user"] = authentication_service.authenticate_with_mpin(
                attrs["phone_number"], attrs["mpin"], apk_type=attrs.get("apk_type")
            )
        except authentication_service.LoginFailed as exc:
            raise serializers.ValidationError(str(exc)) from exc
        return attrs


# ---------------------------------------------------------------------------
# Farmer login: trusted phone + optional MPIN / pattern
# ---------------------------------------------------------------------------
class PatternField(serializers.ListField):
    """Pattern = list of dots on a 3x3 grid (0..8) in drawing order, 4 to 9 dots, no repeats."""

    child = serializers.IntegerField(min_value=0, max_value=8)

    def __init__(self, **kwargs):
        kwargs.setdefault("min_length", 4)
        kwargs.setdefault("max_length", 9)
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        nodes = super().to_internal_value(data)
        if len(set(nodes)) != len(nodes):
            raise serializers.ValidationError(_("A dot can be used only once."))
        return nodes


class FarmerPhoneSerializer(serializers.Serializer):
    phone_number = serializers.CharField()

    def validate_phone_number(self, value):
        return normalize_indian_mobile(value)


class FarmerLoginStatusSerializer(FarmerPhoneSerializer):
    device_token = serializers.CharField(required=False, allow_blank=True)
    device_id = serializers.CharField(max_length=64, required=False, allow_blank=True)


class FarmerLoginSerializer(FarmerPhoneSerializer):
    device_id = serializers.CharField(max_length=64)
    # Empty on a phone that has not done OTP yet: login then replies needs_otp and sends the OTP.
    device_token = serializers.CharField(required=False, allow_blank=True)
    mpin = serializers.CharField(required=False, trim_whitespace=False)
    pattern = PatternField(required=False)
    fcm_token = serializers.CharField(required=False, allow_blank=True)
    # Optional app language ("en", "ml", "ta", "hi"); saved on the account. Unknown codes are ignored.
    language = serializers.CharField(required=False, allow_blank=True)


class SetLoginLockSerializer(serializers.Serializer):
    method = serializers.ChoiceField(choices=CustomUser.LOGIN_METHOD_CHOICES)
    mpin = serializers.RegexField(
        r"^\d{4,6}$", required=False, write_only=True, error_messages={"invalid": gettext_lazy("MPIN must be 4 to 6 digits.")}
    )
    confirm_mpin = serializers.CharField(required=False, write_only=True)
    pattern = PatternField(required=False)
    # The lock in use now. Lets a logged-in farmer change it without a fresh OTP.
    current_mpin = serializers.CharField(required=False, write_only=True, trim_whitespace=False)
    current_pattern = PatternField(required=False)

    def validate(self, attrs):
        method = attrs["method"]
        if method == CustomUser.LOGIN_MPIN:
            if not attrs.get("mpin"):
                raise serializers.ValidationError({"mpin": _("MPIN is required.")})
            if attrs["mpin"] != attrs.get("confirm_mpin"):
                raise serializers.ValidationError({"confirm_mpin": _("MPINs do not match.")})
        elif method == CustomUser.LOGIN_PATTERN and not attrs.get("pattern"):
            raise serializers.ValidationError({"pattern": _("Draw a pattern.")})
        return attrs
