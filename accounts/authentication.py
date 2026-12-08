"""
JWT authentication that also checks the farmer's trusted phone.
Tokens from the farmer login carry the TrustedDevice id (claim "tdev"). When that
phone is removed, its tokens stop working at once. Other tokens work as before.

A `language` header is also saved as the user's language, so notifications (written when
there is no request) come in the language the app is using. The saved language never changes
the language of an answer: without the header every answer is English (LanguageHeaderMiddleware).
"""
from django.utils.translation import gettext as _
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import AuthenticationFailed

from accounts.models import TrustedDevice
from accounts.services.authentication_service import DEVICE_CLAIM, update_language
from accounts.services.i18n import has_explicit_language


class TrustedDeviceJWTAuthentication(JWTAuthentication):
    def authenticate(self, request):
        result = super().authenticate(request)
        if result is None:
            return result
        if has_explicit_language(request):
            # Writes only when the language changed; unknown codes are ignored.
            update_language(result[0], request.META.get("HTTP_LANGUAGE"))
        return result

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        device_id = validated_token.get(DEVICE_CLAIM)
        if device_id is not None and not TrustedDevice.objects.filter(
            pk=device_id, user=user, revoked=False
        ).exists():
            raise AuthenticationFailed(_("This phone was removed. Please log in again with OTP."), code="device_removed")
        return user
