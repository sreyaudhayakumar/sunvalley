from django.utils.translation import gettext as _
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.serializers import LoginSerializer, UserSerializer
from accounts.services import authentication_service

from .base import error_response


class LoginAPIView(APIView):
    """POST login/ — phone + MPIN login used by every app. Returns a JWT pair."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = LoginSerializer

    def post(self, request, format=None):
        serializer = self.serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]

        if not user.is_verified:
            return error_response(_("User is not verified. Please verify OTP."))

        authentication_service.update_fcm_token(user, serializer.validated_data.get("fcm_token"))
        authentication_service.update_language(user, serializer.validated_data.get("language"))
        return Response(
            {
                "message": _("Login successful"),
                "user_id": user.id,
                "user_type": user.user_type,
                **authentication_service.create_auth_tokens(user),
                "user": UserSerializer(user, context={"request": request}).data,
            },
            status=status.HTTP_200_OK,
        )


class LogoutView(APIView):
    """
    POST logout/  {"refresh": "<refresh token>"}  -> ends that session (refresh token blacklisted).
    Always answers 200 "Logged out successfully!", also without a body or with an old /
    invalid token, so the app can always finish logging out. No auth needed.
    """

    permission_classes = [AllowAny]
    authentication_classes = []  # an expired Bearer header must not turn logout into a 401

    def post(self, request, *args, **kwargs):
        refresh = request.data.get("refresh")
        if refresh:
            authentication_service.revoke_refresh_token(refresh)  # False for invalid / already used: ignored
        return Response({"message": _("Logged out successfully!")}, status=status.HTTP_200_OK)


class UpdateFCMTokenView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        fcm_token = request.data.get("fcm_token")
        if not fcm_token:
            return error_response(_("fcm_token is required"))

        authentication_service.update_fcm_token(request.user, fcm_token)
        return Response({"message": _("FCM token updated successfully")}, status=status.HTTP_200_OK)
