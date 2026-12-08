
from django.utils.text import format_lazy
from django.utils.translation import gettext as _, gettext_lazy
from rest_framework import serializers

from accounts.services.otp_service import OTP_LENGTH as FARMER_OTP_LENGTH
from accounts.validators import validate_legacy_phone

from .login_serializers import FarmerPhoneSerializer

LEGACY_OTP_LENGTH = 4


class RequestOTPForResetPasswordSerializer(serializers.Serializer):
    phone_number = serializers.CharField()

    def validate_phone_number(self, value):
        return validate_legacy_phone(
            value, "Invalid phone number. It must be a 10-digit number with the +91 country code."
        )


class RequestPhoneChangeOTPSerializer(serializers.Serializer):
    phone_number = serializers.CharField()

    def validate_phone_number(self, value):
        return validate_legacy_phone(value, "Invalid phone number.")


class VerifyPhoneChangeOTPSerializer(serializers.Serializer):
    otp = serializers.CharField(max_length=LEGACY_OTP_LENGTH)

    def validate_otp(self, value):
        if len(value) != LEGACY_OTP_LENGTH or not value.isdigit():
            raise serializers.ValidationError(_("OTP must be a 4 digit number."))
        return value


class FarmerOTPVerifySerializer(FarmerPhoneSerializer):
    otp = serializers.RegexField(
        rf"^\d{{{FARMER_OTP_LENGTH}}}$", error_messages={"invalid": format_lazy(gettext_lazy("Enter the {length}-digit OTP."), length=FARMER_OTP_LENGTH)}
    )
    device_id = serializers.CharField(max_length=64)
    device_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    fcm_token = serializers.CharField(required=False, allow_blank=True)
    # Optional app language ("en", "ml", "ta", "hi"); saved on the account. Unknown codes are ignored.
    language = serializers.CharField(required=False, allow_blank=True)
    # "login": normal login; on a phone the farmer has a lock for, the lock is asked next.
    # "reset_lock": Forgot MPIN / pattern; logs in and allows setting a new lock.
    purpose = serializers.ChoiceField(choices=["login", "reset_lock"], default="login", required=False)