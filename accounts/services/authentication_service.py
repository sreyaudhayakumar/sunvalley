"""
Login, MPIN reset and farmer login-lock rules. Views call these functions and
only turn the results into HTTP responses.
"""
from django.utils.translation import gettext as _
from dataclasses import dataclass
from datetime import timedelta

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from django.contrib.auth.models import update_last_login
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import CustomUser

from . import device_service, otp_service
from .exceptions import Forbidden, NotFound, ServiceError, SMSFailed

# After an OTP login the farmer may set or change the MPIN/pattern for this long.
LOCK_SETUP_WINDOW = timedelta(minutes=15)
# After /otp/verify-password/ succeeds, /reset-password/ is allowed for this long.
MPIN_RESET_WINDOW_SECONDS = 10 * 60


class LoginFailed(Exception):
    """MPIN login refused. The message is shown to the user."""


# ---------------------------------------------------------------------------
# Lookups and tokens
# ---------------------------------------------------------------------------
def authenticate_with_mpin(phone_number, mpin, *, apk_type=None):
    """Legacy /login/: return the user or raise LoginFailed."""
    user = CustomUser.objects.filter(phone_number=phone_number).first()
    if user is None:
        raise LoginFailed(_("Phone number does not exist."))
    if not user.check_password(mpin):
        raise LoginFailed(_("Invalid MPIN."))
    if apk_type and user.user_type != apk_type:
        raise LoginFailed(_("Cannot log in as %(user_type)s on the %(apk_type)s APK.") % {"user_type": user.user_type, "apk_type": apk_type})
    return user


def get_active_farmer(phone_number):
    return CustomUser.objects.filter(
        phone_number=phone_number, user_type=CustomUser.FARMER, is_active=True
    ).first()


def get_sunvalley_farmer(phone_number):
    """Active farmer whose profile is linked to a SunValley, or None."""
    return (
        CustomUser.objects.filter(
            phone_number=phone_number,
            user_type=CustomUser.FARMER,
            is_active=True,
            farmer_profile__sunvalley__isnull=False,
        )
        .select_related("farmer_profile__sunvalley")
        .first()
    )


# JWT claim holding the TrustedDevice id, so removing a phone ends its session.
DEVICE_CLAIM = "tdev"


def create_auth_tokens(user, device=None):
    """
    New JWT pair for `user`: a short-lived `access` token for the Authorization
    header and a long-lived `refresh` token for /token/refresh/.
    `token` repeats the access token for app builds that still read that key.
    With `device` (farmer login on a trusted phone) both tokens carry its id,
    so removing that phone logs it out (see revoke_device_tokens and accounts/authentication.py).
    """
    refresh = RefreshToken.for_user(user)
    if device is not None:
        refresh[DEVICE_CLAIM] = device.pk
        # for_user() already saved the token without the claim; store the final one
        OutstandingToken.objects.filter(jti=refresh[api_settings.JTI_CLAIM]).update(token=str(refresh))
    access = str(refresh.access_token)
    update_last_login(None, user)
    return {"token": access, "access": access, "refresh": str(refresh)}


def revoke_refresh_token(raw_refresh):
    """Logout: blacklist one refresh token. Returns False if it was invalid or already revoked."""
    try:
        RefreshToken(raw_refresh).blacklist()
    except TokenError:
        return False
    return True


def revoke_all_tokens(user):
    """
    Blacklist every refresh token issued to `user`, so no session can be renewed.
    Access tokens already issued stay valid until they expire
    (SIMPLE_JWT['ACCESS_TOKEN_LIFETIME']).
    """
    for outstanding in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=outstanding)

def revoke_device_tokens(device):
    """Blacklist the refresh tokens issued to one trusted phone (its other phones stay logged in)."""
    outstanding = OutstandingToken.objects.filter(user=device.user, expires_at__gt=timezone.now()).exclude(
        blacklistedtoken__isnull=False
    )
    for token in outstanding:
        try:
            device_id = RefreshToken(token.token, verify=False).get(DEVICE_CLAIM)
        except TokenError:
            continue
        if device_id == device.pk:
            BlacklistedToken.objects.get_or_create(token=token)




def update_fcm_token(user, fcm_token):
    if fcm_token:
        user.fcm_token = fcm_token
        user.save(update_fields=["fcm_token"])


def update_language(user, language):
    """Save the app's language (optional `language` at login). Empty or unknown codes are ignored."""
    from accounts.services.i18n import normalize_language

    code = normalize_language(language)
    if code and code != user.preferred_language:
        user.preferred_language = code
        user.save(update_fields=["preferred_language"])


# ---------------------------------------------------------------------------
# MPIN reset (legacy flow): reset is only allowed right after the OTP was verified
# ---------------------------------------------------------------------------
def _mpin_reset_key(phone_number):
    return f"mpin-reset-allowed:{phone_number}"


def request_mpin_reset_otp(phone_number):
    """Farmer app "forgot MPIN": send a 4-digit OTP to a verified farmer."""
    user = CustomUser.objects.filter(phone_number=phone_number).first()
    if user is None:
        raise NotFound(_("Phone number not found."))
    if not user.is_verified:
        raise Forbidden(_("User is not verified. Please verify your account before resetting MPIN."))
    if user.user_type != CustomUser.FARMER:
        raise ServiceError(_("Cannot reset MPIN for user_type %(user_user_type)s in farmer app.") % {"user_user_type": user.user_type})
    if not otp_service.issue_legacy_otp(user, phone_number):
        raise SMSFailed()


def verify_mpin_reset_otp(phone_number, otp):
    """Check the OTP and allow reset_mpin() for this number for MPIN_RESET_WINDOW_SECONDS."""
    user = CustomUser.objects.filter(phone_number=phone_number).first()
    if user is None:
        raise ServiceError(_("Invalid OTP or phone number."))
    if not user.is_otp_valid():
        raise ServiceError(_("OTP has expired. Please request a new one."))
    if user.otp != otp:
        raise ServiceError(_("Invalid OTP or phone number."))

    user.clear_legacy_otp()
    user.save(update_fields=["otp", "otp_created_at"])
    cache.set(_mpin_reset_key(phone_number), True, MPIN_RESET_WINDOW_SECONDS)


def reset_mpin(phone_number, new_mpin, *, request_user=None):
    """
    Set a new MPIN. Allowed only right after verify_mpin_reset_otp() for this number,
    or when a logged-in user changes their own MPIN.
    """
    user = CustomUser.objects.filter(phone_number=phone_number).first()
    if user is None:
        raise NotFound(_("User not found."))

    own_account = request_user is not None and request_user.is_authenticated and request_user.pk == user.pk
    if not own_account and not cache.get(_mpin_reset_key(phone_number)):
        raise ServiceError(_("Please verify the OTP before resetting your MPIN."))

    user.set_password(new_mpin)
    user.save(update_fields=["password"])
    cache.delete(_mpin_reset_key(phone_number))


# ---------------------------------------------------------------------------
# Farmer login: trusted phone + optional MPIN / pattern lock
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LockCheck:
    ok: bool
    lock: str
    missing: bool = False  # the lock value was not sent at all


def otp_login_needs_lock(user, purpose="login"):
    """
    After a correct OTP, must the farmer still enter their MPIN / pattern?
    Yes on a normal login when they have one. No for the first login, lock "none",
    or Forgot MPIN / pattern (purpose "reset_lock").
    """
    return purpose != "reset_lock" and user.effective_lock in (CustomUser.LOGIN_MPIN, CustomUser.LOGIN_PATTERN)


def complete_otp_login(user, *, device_id, device_name="", fcm_token=None, open_lock_window=True):
    """
    OTP passed: mark the farmer verified and trust this phone. Returns (device, raw device token).
    open_lock_window: allow setting / changing the lock for LOCK_SETUP_WINDOW without the current one
    (first login, or Forgot MPIN / pattern). Not opened when the farmer still has to enter their lock.
    """
    with transaction.atomic():
        user.is_verified = True
        user.needs_onboarding = False
        fields = ["is_verified", "needs_onboarding"]
        if open_lock_window:
            user.login_setup_expires_at = timezone.now() + LOCK_SETUP_WINDOW
            fields.append("login_setup_expires_at")
        if fcm_token:
            user.fcm_token = fcm_token
            fields.append("fcm_token")
        user.save(update_fields=fields)
        return device_service.register_device(user, device_id, device_name)


def can_change_lock(user):
    return bool(user.login_setup_expires_at and user.login_setup_expires_at >= timezone.now())


def set_login_lock(user, method, *, mpin=None, pattern=None):
    if method == CustomUser.LOGIN_MPIN:
        user.set_password(mpin)
    elif method == CustomUser.LOGIN_PATTERN:
        user.set_pattern(pattern)
    user.login_method = method
    user.login_setup_expires_at = None
    user.save()


def check_login_lock(user, *, mpin=None, pattern=None):
    lock = user.effective_lock
    if lock == CustomUser.LOGIN_MPIN:
        if not mpin:
            return LockCheck(ok=False, lock=lock, missing=True)
        return LockCheck(ok=user.check_password(mpin), lock=lock)
    if lock == CustomUser.LOGIN_PATTERN:
        if not pattern:
            return LockCheck(ok=False, lock=lock, missing=True)
        return LockCheck(ok=user.check_pattern(pattern), lock=lock)
    return LockCheck(ok=True, lock=lock)


def reset_farmer_login(user, *, keep_verified=True):
    """
    Force the farmer back to "first login": OTP again, then choose a lock again.
    Revokes every trusted phone and logs out every session. Used by the secretary.
    """
    with transaction.atomic():
        user.needs_onboarding = True
        user.login_method = None
        user.pattern_hash = None
        user.login_setup_expires_at = None
        if not keep_verified:
            user.is_verified = False
        user.set_unusable_password()
        user.save()
        device_service.revoke_all_devices(user)
        revoke_all_tokens(user)
