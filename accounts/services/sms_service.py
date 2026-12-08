"""Sending OTP SMS through 2factor.in. The OTP itself is never logged."""
import logging
import secrets
from urllib.parse import quote

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

# Without a DLT-approved template name at the end, 2factor delivers the OTP
# as a voice call instead of a text message.
SMS_API_URL = "https://2factor.in/API/V1/{api_key}/SMS/{phone}/{code}"
SMS_API_URL_WITH_TEMPLATE = SMS_API_URL + "/{template}"
SMS_TIMEOUT_SECONDS = 10


def generate_numeric_code(length):
    """Cryptographically random code with exactly `length` digits (no leading-zero loss)."""
    return f"{secrets.randbelow(10 ** length):0{length}d}"


def generate_legacy_code():
    """4-digit code (1000-9999) used by the original signup / reset / phone-change endpoints."""
    return str(1000 + secrets.randbelow(9000))


def send_otp_sms(phone_number, code):
    """Send `code` to `phone_number` (+91...). Returns True when the provider accepted it."""
    params = {"api_key": settings.OTP_API_KEY, "phone": phone_number.lstrip("+"), "code": code}
    template = getattr(settings, "OTP_SMS_TEMPLATE", None)
    if template:
        # Template names may contain spaces ("OTP FOR LOGIN VERIFICATION"), so encode them for the URL path.
        url = SMS_API_URL_WITH_TEMPLATE.format(template=quote(template, safe=""), **params)
    else:
        logger.warning("OTP_SMS_TEMPLATE is not set; 2factor will deliver the OTP as a voice call")
        url = SMS_API_URL.format(**params)

    try:
        response = requests.get(url, timeout=SMS_TIMEOUT_SECONDS)
    except requests.RequestException:
        logger.exception("OTP SMS request failed")
        return False

    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code != 200 or body.get("Status") != "Success":
        # body["Details"] is 2factor's reason (e.g. unknown template); it never contains the OTP.
        logger.warning("OTP SMS rejected: HTTP %s, %s", response.status_code, body.get("Details"))
        return False
    return True
