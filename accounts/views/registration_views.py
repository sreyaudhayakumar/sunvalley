from django.utils.translation import gettext as _
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.serializers import ManagerSignUpSerializer
from accounts.services import authentication_service, registration_service
from accounts.services.exceptions import ServiceError

from .base import error_response, phone_from_request, service_error_response


class ManagerSignUpView(APIView):
    """POST signup/manager/ — create an unverified account and send a 4-digit OTP."""

    permission_classes = [AllowAny]

    def post(self, request):
        serializer = ManagerSignUpSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        try:
            result = registration_service.start_signup(serializer.validated_data)
        except ServiceError as exc:
            return service_error_response(exc)

        if result.resent:
            return Response(
                {"message": _("OTP resent successfully. Please verify the OTP to complete sign-up.")},
                status=status.HTTP_200_OK,
            )
        return Response(
            {
                "message": _("OTP sent successfully. Please verify the OTP to complete sign-up."),
                "user_id": result.user.id,
            },
            status=status.HTTP_201_CREATED,
        )


class VerifyOTPForManagerSignUpView(APIView):
    """POST signup/manager/verify/ — activate the account and return a login token."""

    permission_classes = [AllowAny]

    def post(self, request):
        phone_number = phone_from_request(request)
        if not phone_number:
            return error_response(_("Phone number is required."))

        try:
            user = registration_service.verify_signup(phone_number, request.data.get("otp"))
        except ServiceError as exc:
            return service_error_response(exc)

        return Response(
            {
                "message": _("OTP verified successfully. Account created."),
                **authentication_service.create_auth_tokens(user),
                "user_id": user.id,
            },
            status=status.HTTP_200_OK,
        )
