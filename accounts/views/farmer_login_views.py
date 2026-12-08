"""
Farmer login: trusted phone + optional MPIN / pattern lock.

  App start, no Authorization (which screen to show):
    POST farmer/login-status/ {phone_number, device_token?, device_id?}
      * 404 {registered: false}            -> not a SunValley farmer
      * 200 {needs_otp: true, ...}         -> OTP screen
      * 200 {needs_otp: false, lock, ...}  -> MPIN / pattern screen, or log in straight away

  First login on a phone (or any new phone):
    1. POST farmer/otp/request/  {phone_number}
    2. POST farmer/otp/verify/   {phone_number, otp, device_id, device_name?}
         -> token, device_token (app stores it), needs_login_setup
    3. Optional, within 15 minutes of the OTP: POST farmer/login-method/
         {method: "mpin", mpin, confirm_mpin} | {method: "pattern", pattern} | {method: "none"}

  Change the lock while logged in (Settings > Change MPIN / pattern):
    POST farmer/login-method/ with the new lock plus the current one:
      {method, mpin/confirm_mpin | pattern, current_mpin | current_pattern}
    GET farmer/login-method/ -> change_lock_needs tells the app what to ask for.

  Forgot MPIN / pattern (login screen):
    farmer/otp/request/ -> farmer/otp/verify/ -> POST farmer/login-method/ (no current lock needed)

  Same phone, after logout:
    POST farmer/login/ {phone_number, device_id, device_token, mpin? | pattern?}
      * lock "none"            -> logged in straight away
      * lock "mpin"/"pattern"  -> 401 {lock_required}; the app asks and calls again
      * phone not trusted      -> 400 {needs_otp: true, otp_sent}: the OTP is sent
                                  automatically; go straight to step 2 (otp/verify)

OTP login always works, so it is also "forgot MPIN/pattern" and the way to
change the lock (allowed for 15 minutes after an OTP).
"""
from django.utils.translation import gettext as _
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from accounts.models import PhoneOTP, TrustedDevice
from accounts.permissions import IsFarmer
from accounts.serializers import (
    FarmerLoginSerializer,
    FarmerLoginStatusSerializer,
    FarmerOTPVerifySerializer,
    FarmerPhoneSerializer,
    SetLoginLockSerializer,
)
from accounts.services import authentication_service, device_service, login_guard, otp_service

from .base import error_response

OTP_RESEND_SECONDS = int(otp_service.OTP_RESEND_COOLDOWN.total_seconds())


def _login_response(user, extra=None, device=None):
    data = {
        **authentication_service.create_auth_tokens(user, device=device),
        "user_id": user.id,
        "user_type": user.user_type,
        "lock": user.effective_lock,
        "needs_login_setup": user.needs_login_setup,
        **(extra or {}),
    }
    return Response(data, status=status.HTTP_200_OK)


class FarmerOTPRequestView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "otp"

    def post(self, request):
        serializer = FarmerPhoneSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        phone_number = serializer.validated_data["phone_number"]

        if authentication_service.get_active_farmer(phone_number):
            try:
                otp_service.issue_otp(phone_number, PhoneOTP.PURPOSE_FARMER_LOGIN)
            except otp_service.OTPCooldown:
                pass  # same answer either way; the app shows its own timer
            except otp_service.OTPSendFailed:
                return error_response(_("Could not send OTP. Please try again."), status.HTTP_503_SERVICE_UNAVAILABLE)

        # Same reply for unknown numbers, so this can't be used to list farmers.
        return Response(
            {
                "message": _("If this number is registered with a SunValley, an OTP has been sent."),
                "resend_after_seconds": OTP_RESEND_SECONDS,
            }
        )


class FarmerOTPVerifyView(APIView):
    """OTP passed -> log in and trust this phone from now on."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "farmer_login"

    def post(self, request):
        serializer = FarmerOTPVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        phone_number = data["phone_number"]

        if login_guard.is_locked(login_guard.SCOPE_OTP, phone_number):
            return error_response(_("Too many wrong OTPs. Try again in 15 minutes."), status.HTTP_429_TOO_MANY_REQUESTS)

        user = authentication_service.get_active_farmer(phone_number)
        if user is None or not otp_service.verify_otp(phone_number, PhoneOTP.PURPOSE_FARMER_LOGIN, data["otp"]):
            login_guard.record_failure(login_guard.SCOPE_OTP, phone_number)
            return error_response(_("Invalid or expired OTP."))

        login_guard.clear_failures(login_guard.SCOPE_OTP, phone_number)
        login_guard.clear_failures(login_guard.SCOPE_OTP, phone_number)

        purpose = data.get("purpose", "login")
        needs_lock = authentication_service.otp_login_needs_lock(user, purpose)
        device, device_token = authentication_service.complete_otp_login(
            user,
            device_id=data["device_id"],
            device_name=data.get("device_name", ""),
            fcm_token=data.get("fcm_token"),
            open_lock_window=not needs_lock,
        )
        authentication_service.update_language(user, data.get("language"))

        if needs_lock:
            return Response(
                {
                    "message": _("Phone verified. Enter your MPIN or pattern to continue."),
                    "lock_required": user.effective_lock,
                    "device_token": device_token,
                    "user_id": user.id,
                },
                status=status.HTTP_200_OK,
            )

        login_guard.clear_failures(login_guard.SCOPE_LOGIN, phone_number)
        return _login_response(
            user,
            {
                "device_token": device_token,
                "can_change_lock_until": user.login_setup_expires_at,
            },
            device=device,
        )


def _change_lock_needs(user):
    """
    What the app must ask for before POST farmer/login-method/:
      "nothing"         within 15 minutes of an OTP login
      "mpin"/"pattern"  the current lock
      "otp"             no lock set: verify with OTP first
    """
    if authentication_service.can_change_lock(user):
        return "nothing"
    if user.effective_lock in (user.LOGIN_MPIN, user.LOGIN_PATTERN):
        return user.effective_lock
    return "otp"


class FarmerLoginMethodView(APIView):
    """
    GET: current lock, what changing it needs, trusted phones.
    POST: set MPIN / pattern / none. Allowed within 15 minutes of an OTP login,
    or at any time with the current MPIN / pattern.
    """

    permission_classes = [IsAuthenticated, IsFarmer]

    def get(self, request):
        user = request.user
        return Response(
            {
                "lock": user.effective_lock,
                "needs_login_setup": user.needs_login_setup,
                "change_lock_needs": _change_lock_needs(user),
                "devices": device_service.list_active_devices(user),
            }
        )

    def post(self, request):
        user = request.user
        serializer = SetLoginLockSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        needs = _change_lock_needs(user)
        if needs == "otp":
            return Response(
                {
                    "error": _("For your safety, verify with OTP before setting a lock."),
                    "change_lock_needs": needs,
                },
                status=status.HTTP_403_FORBIDDEN,
            )
        if needs != "nothing":
            denied = self._check_current_lock(user, data)
            if denied:
                return denied

        authentication_service.set_login_lock(user, data["method"], mpin=data.get("mpin"), pattern=data.get("pattern"))
        return Response({"message": _("Saved."), "lock": user.effective_lock})

    @staticmethod
    def _check_current_lock(user, data):
        """None if the current MPIN / pattern is right, else the error response. Shares the 5-tries lockout with login."""
        phone_number = user.phone_number
        if login_guard.is_locked(login_guard.SCOPE_LOGIN, phone_number):
            return Response(
                {
                    "error": _("Too many failed attempts. Try again in 15 minutes, or use Forgot MPIN."),
                    "change_lock_needs": "otp",
                },
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        check = authentication_service.check_login_lock(
            user, mpin=data.get("current_mpin"), pattern=data.get("current_pattern")
        )
        if check.missing:
            field = "current_mpin" if check.lock == user.LOGIN_MPIN else "current_pattern"
            return Response(
                {"error": _("%(field)s is required.") % {"field": field}, "change_lock_needs": check.lock},
                status=status.HTTP_403_FORBIDDEN,
            )
        if not check.ok:
            login_guard.record_failure(login_guard.SCOPE_LOGIN, phone_number)
            wrong = "Current MPIN is wrong." if check.lock == user.LOGIN_MPIN else "Current pattern is wrong."
            return Response({"error": wrong, "change_lock_needs": check.lock}, status=status.HTTP_403_FORBIDDEN)

        login_guard.clear_failures(login_guard.SCOPE_LOGIN, phone_number)
        return None


NOT_REGISTERED = "This number is not registered with any SunValley. Please contact your SunValley secretary."


class FarmerLoginStatusView(APIView):
    """
    Public: is this number a SunValley farmer, and what must the app ask for next?
    Farmer details, lock and device are returned only with a valid device_token.
    Read-only: never counts as a failed login and never stamps the device.
    """

    permission_classes = [AllowAny]
    authentication_classes = []  # a stale Bearer header must not turn this into a 401
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "farmer_login"

    def post(self, request):
        serializer = FarmerLoginStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        user = authentication_service.get_sunvalley_farmer(data["phone_number"])
        if user is None:
            return Response({"registered": False, "error": NOT_REGISTERED}, status=status.HTTP_404_NOT_FOUND)

        profile = user.farmer_profile
        device = None
        if user.is_verified and not user.needs_onboarding:
            device = device_service.find_trusted_device(user, data.get("device_token"), data.get("device_id") or None)

        body = {
            "registered": True,
            "otp_verified": user.is_verified,
            "needs_login_setup": user.needs_login_setup,
            "device_trusted": device is not None,
            "needs_otp": device is None,
            "sunvalley": {"id": profile.sunvalley_id, "name": profile.sunvalley.name},
        }
        if device is not None:
            body.update(
                {
                    "lock": user.effective_lock,
                    "farmer": {
                        "id": user.id,
                        "name": user.name,
                    },
                    "device": {"id": device.id, "name": device.name, "last_used_at": device.last_used_at},
                }
            )
        return Response(body)


class FarmerLoginView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "farmer_login"

    def post(self, request):
        serializer = FarmerLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        phone_number = data["phone_number"]

        if login_guard.is_locked(login_guard.SCOPE_LOGIN, phone_number):
            return error_response(
                _("Too many failed attempts. Try again in 15 minutes, or log in with OTP."),
                status.HTTP_429_TOO_MANY_REQUESTS,
            )

        user = authentication_service.get_active_farmer(phone_number)
        device = None
        if user and user.is_verified and not user.needs_onboarding:
            device = device_service.verify_device(user, data["device_id"], data.get("device_token"))

        if device is None:
            # Unknown number, first login, new phone, or reset by the secretary: all go to OTP.
            # The OTP is sent right away, so the app can open the OTP screen directly.
            login_guard.record_failure(login_guard.SCOPE_LOGIN, phone_number)
            return Response(
                {
                    "error": _("Please verify this phone with OTP."),
                    "needs_otp": True,
                    "otp_sent": self._send_login_otp(user, phone_number),
                    "resend_after_seconds": OTP_RESEND_SECONDS,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        check = authentication_service.check_login_lock(user, mpin=data.get("mpin"), pattern=data.get("pattern"))
        if check.missing:
            return Response({"lock_required": check.lock}, status=status.HTTP_401_UNAUTHORIZED)
        if not check.ok:
            login_guard.record_failure(login_guard.SCOPE_LOGIN, phone_number)
            wrong = "Wrong MPIN." if check.lock == user.LOGIN_MPIN else "Wrong pattern."
            return Response({"error": wrong, "lock_required": check.lock}, status=status.HTTP_401_UNAUTHORIZED)

        login_guard.clear_failures(login_guard.SCOPE_LOGIN, phone_number)
        authentication_service.update_fcm_token(user, data.get("fcm_token"))
        authentication_service.update_language(user, data.get("language"))
        return _login_response(user, device=device)
    @staticmethod
    def _send_login_otp(user, phone_number):
        """
        Send the farmer-login OTP. False when the number is not a farmer, a code was sent
        less than a minute ago (that code still works), or the SMS failed.
        """
        if user is None:
            return False
        try:
            otp_service.issue_otp(phone_number, PhoneOTP.PURPOSE_FARMER_LOGIN)
        except (otp_service.OTPCooldown, otp_service.OTPSendFailed):
            return False
        return True


class FarmerDeviceRevokeView(APIView):
    """DELETE farmer/devices/<id>/ — the farmer removes a trusted phone."""

    permission_classes = [IsAuthenticated, IsFarmer]

    def delete(self, request, pk):
        device = get_object_or_404(TrustedDevice, pk=pk, user=request.user, revoked=False)
        device_service.revoke_device(device)
        return Response({"message": _("Phone removed. It will need OTP next time.")})
