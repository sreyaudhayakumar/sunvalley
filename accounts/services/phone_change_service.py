"""A logged-in user moves their account to a new phone number (OTP sent to the new number)."""
from django.utils.translation import gettext as _
from django.db import IntegrityError, transaction

from accounts.models import CustomUser

from . import otp_service
from .exceptions import ServiceError, SMSFailed

NUMBER_TAKEN = "Phone number already exists."


def _number_taken(phone_number, user):
    return CustomUser.objects.filter(phone_number=phone_number, is_verified=True).exclude(pk=user.pk).exists()


def request_phone_change(user, new_phone_number):
    if new_phone_number == user.phone_number:
        raise ServiceError(_("This is already your current phone number."))
    if _number_taken(new_phone_number, user):
        raise ServiceError(NUMBER_TAKEN)

    user.unverified_phone_number = new_phone_number
    if not otp_service.issue_legacy_otp(user, new_phone_number, extra_update_fields=["unverified_phone_number"]):
        raise SMSFailed()


def confirm_phone_change(user, otp):
    """Returns the old number."""
    if not user.unverified_phone_number:
        raise ServiceError(_("No phone number change request found."))
    if not user.is_otp_valid():
        raise ServiceError(_("OTP has expired."))
    if user.otp != otp:
        raise ServiceError(_("Invalid OTP."))
    if _number_taken(user.unverified_phone_number, user):
        raise ServiceError(NUMBER_TAKEN)

    old_number = user.phone_number
    user.phone_number = user.unverified_phone_number
    user.unverified_phone_number = None
    user.clear_legacy_otp()
    try:
        with transaction.atomic():
            user.save(update_fields=["phone_number", "unverified_phone_number", "otp", "otp_created_at"])
    except IntegrityError:
        raise ServiceError(NUMBER_TAKEN) from None
    return old_number
