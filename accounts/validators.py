"""Input normalisation and validation shared by every accounts serializer."""
from django.utils.translation import gettext as _
import re

from rest_framework import serializers

AADHAAR_RE = re.compile(r"\d{12}")
AGRISTACK_RE = re.compile(r"\d{11}")
PINCODE_RE = re.compile(r"\d{6}")
PAN_RE = re.compile(r"[A-Z]{5}[0-9]{4}[A-Z]")
IFSC_RE = re.compile(r"[A-Z]{4}0[A-Z0-9]{6}")
MPIN_MIN_LENGTH = 4


def clean_phone_number(value):
    """
    Legacy rule used by the original signup/login/OTP endpoints:
    strip spaces and dashes and add +91. Returns the cleaned value without validating it.
    """
    phone = str(value or "").replace(" ", "").replace("-", "")
    if not phone.startswith("+91"):
        phone = f"+91{phone}"
    return phone


def validate_legacy_phone(value, message="Invalid phone number format."):
    """Legacy rule: +91 followed by exactly 10 digits. `message` keeps each endpoint's original error text."""
    phone = clean_phone_number(value)
    if len(phone) != 13 or not phone[3:].isdigit():
        raise serializers.ValidationError(message)
    return phone


def normalize_indian_mobile(value):
    """
    Stricter rule for the new flows (secretary registration, farmer OTP login):
    accepts 98xxxxxxxx, 098xxxxxxxx, 9198xxxxxxxx or +9198xxxxxxxx and must start with 6-9.
    """
    if value is None or str(value).strip() == "":
        raise serializers.ValidationError(_("Phone number is required."))

    phone = re.sub(r"[\s\-()]", "", str(value))
    if phone.startswith("+91"):
        pass
    elif phone.startswith("91") and len(phone) == 12:
        phone = f"+{phone}"
    elif phone.startswith("0") and len(phone) == 11:
        phone = f"+91{phone[1:]}"
    else:
        phone = f"+91{phone}"

    if len(phone) != 13 or not phone[3:].isdigit() or phone[3] not in "6789":
        raise serializers.ValidationError(_("Enter a valid 10-digit Indian mobile number."))
    return phone


def validate_mpin(mpin):
    if not mpin or len(mpin) < MPIN_MIN_LENGTH or not mpin.isdigit():
        raise serializers.ValidationError(_("MPIN must be at least 4 digits."))
    return mpin


def validate_aadhaar(value, message="Aadhar number must be exactly 12 digits."):
    if not value:
        return value
    value = re.sub(r"\s", "", value)
    if not AADHAAR_RE.fullmatch(value):
        raise serializers.ValidationError(message)
    return value


def validate_pan(value):
    if not value:
        return value
    value = value.strip().upper()
    if not PAN_RE.fullmatch(value):
        raise serializers.ValidationError(_("Enter a valid PAN, e.g. ABCDE1234F."))
    return value


def mask_aadhaar(value):
    return f"XXXX-XXXX-{value[-4:]}" if value else None
