"""
OTP issue and verification.

Two schemes live side by side:

* Legacy (signup, MPIN reset, phone change): 4-digit code stored on CustomUser.otp,
  10-minute life. Kept as-is because the installed apps expect it.
* Farmer login: 4-digit code stored hashed in PhoneOTP, 5-minute life,
  5 wrong tries per code, 60-second resend cooldown.
"""
from django.utils.translation import gettext as _
from datetime import timedelta

from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone

from accounts.models import CustomUser, PhoneOTP

from . import sms_service
from .exceptions import NotFound, SMSFailed

OTP_LENGTH = 4  # must match the "XXXX" placeholder in the 2factor DLT SMS template
OTP_TTL = timedelta(minutes=5)
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_COOLDOWN = timedelta(seconds=60)


class OTPCooldown(Exception):
    """A code was sent to this number less than OTP_RESEND_COOLDOWN ago."""


class OTPSendFailed(Exception):
    """The SMS provider did not accept the message."""


# ---------------------------------------------------------------------------
# Legacy 4-digit OTP
# ---------------------------------------------------------------------------
def send_legacy_otp(phone_number):
    """Send a 4-digit code. Returns the code, or None when the SMS could not be sent."""
    code = sms_service.generate_legacy_code()
    return code if sms_service.send_otp_sms(phone_number, code) else None


def issue_legacy_otp(user, phone_number, *, extra_update_fields=()):
    """Send a code to `phone_number` and store it on `user`. Returns False when sending failed."""
    code = send_legacy_otp(phone_number)
    if code is None:
        return False
    user.set_legacy_otp(code)
    user.save(update_fields=["otp", "otp_created_at", *extra_update_fields])
    return True


def resend_legacy_otp(phone_number):
    """/resend-otp/: works for verified numbers and for unfinished sign-ups."""
    user = (
        CustomUser.objects.filter(phone_number=phone_number).first()
        or CustomUser.objects.filter(unverified_phone_number=phone_number).first()
    )
    if user is None:
        raise NotFound(_("User not found."))
    if not issue_legacy_otp(user, phone_number):
        raise SMSFailed()


# ---------------------------------------------------------------------------
# Hashed 4-digit OTP (farmer login)
# ---------------------------------------------------------------------------
def issue_otp(phone_number, purpose):
    """Send a new code and invalidate older ones. Raises OTPCooldown or OTPSendFailed."""
    last = (
        PhoneOTP.objects.filter(phone_number=phone_number, purpose=purpose)
        .order_by("-created_at")
        .first()
    )
    if last and timezone.now() - last.created_at < OTP_RESEND_COOLDOWN:
        raise OTPCooldown(_("Please wait a minute before requesting another OTP."))

    code = sms_service.generate_numeric_code(OTP_LENGTH)
    if not sms_service.send_otp_sms(phone_number, code):
        raise OTPSendFailed()

    with transaction.atomic():
        PhoneOTP.objects.filter(phone_number=phone_number, purpose=purpose, consumed=False).update(consumed=True)
        PhoneOTP.objects.create(
            phone_number=phone_number,
            purpose=purpose,
            code_hash=make_password(code),
            expires_at=timezone.now() + OTP_TTL,
        )


def verify_otp(phone_number, purpose, code):
    """True once per valid code. Wrong codes count against the attempt limit."""
    with transaction.atomic():
        otp = (
            PhoneOTP.objects.select_for_update()
            .filter(phone_number=phone_number, purpose=purpose, consumed=False)
            .order_by("-created_at")
            .first()
        )
        if otp is None or otp.expires_at < timezone.now() or otp.attempts >= OTP_MAX_ATTEMPTS:
            return False

        if not check_password(code, otp.code_hash):
            otp.attempts += 1
            otp.save(update_fields=["attempts"])
            return False

        otp.consumed = True
        otp.save(update_fields=["consumed"])
        return True
