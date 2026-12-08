"""Self sign-up from the apps (manager/farmer apps): send OTP, then verify it to activate the account."""
from django.utils.translation import gettext as _
from dataclasses import dataclass

from django.db import IntegrityError, transaction

from accounts.models import CustomUser
from organizations.models import OrganizationAdminProfile

from . import otp_service
from .exceptions import ServiceError, SMSFailed


@dataclass(frozen=True)
class SignupResult:
    user: CustomUser
    resent: bool  # True when an unfinished sign-up for this number was found and its OTP resent


def start_signup(data):
    """
    `data` is ManagerSignUpSerializer.validated_data. The account stays unverified,
    with the number in unverified_phone_number, until verify_signup() succeeds.
    """
    phone_number = data["phone_number"]
    user_type = data["user_type"]

    pending = CustomUser.objects.filter(unverified_phone_number=phone_number, is_verified=False).first()
    if pending is not None:
        return _resend_pending_signup(pending, data)

    code = otp_service.send_legacy_otp(phone_number)
    if code is None:
        raise SMSFailed()

    with transaction.atomic():
        user = CustomUser(
            name=data["name"],
            email=data.get("email"),
            fcm_token=data.get("fcm_token"),
            user_type=user_type,
            phone_number=None,
            unverified_phone_number=phone_number,
            is_verified=False,
        )
        user.set_password(data["mpin"])
        user.set_legacy_otp(code)
        user.save()

        if user_type == CustomUser.ORGANIZATION_ADMIN:
            OrganizationAdminProfile.objects.create(user=user, organization_id=data["organization_id"])

    return SignupResult(user=user, resent=False)


def _resend_pending_signup(pending, data):
    if pending.user_type != data["user_type"]:
        raise ServiceError(
            _("This phone number is already registered with a different user type (%(pending_user_type)s).") % {"pending_user_type": pending.user_type}
        )

    code = otp_service.send_legacy_otp(data["phone_number"])
    if code is None:
        raise SMSFailed()

    pending.set_password(data["mpin"])
    pending.set_legacy_otp(code)
    pending.save(update_fields=["otp", "otp_created_at", "password"])
    return SignupResult(user=pending, resent=True)


def verify_signup(phone_number, otp):
    """Activate the account. Returns the user; raises ServiceError for a wrong or expired code."""
    invalid = ServiceError(_("Invalid OTP or phone number."))
    if not otp:
        raise invalid

    user = (
        CustomUser.objects.filter(unverified_phone_number=phone_number, otp=otp, is_verified=False)
        .order_by("-id")
        .first()
    )
    if user is None:
        raise invalid
    if not user.is_otp_valid():
        raise ServiceError(_("OTP has expired."))

    user.phone_number = user.unverified_phone_number
    user.unverified_phone_number = None
    user.is_verified = True
    user.clear_legacy_otp()
    try:
        with transaction.atomic():
            user.save()
    except IntegrityError:
        # Another account took this number after the OTP was sent.
        raise ServiceError(_("User with this phone number already exists and is verified.")) from None
    return user
