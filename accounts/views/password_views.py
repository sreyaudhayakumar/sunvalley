"""Legacy "forgot MPIN" flow: request OTP -> verify OTP -> set new MPIN. Plus the generic resend."""
from django.utils.translation import gettext as _
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.serializers import RequestOTPForResetPasswordSerializer
from accounts.services import authentication_service, otp_service
from accounts.services.exceptions import ServiceError
from accounts.validators import validate_mpin

from .base import error_response, phone_from_request, service_error_response


class RequestOTPForPasswordResetView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = RequestOTPForResetPasswordSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        try:
            authentication_service.request_mpin_reset_otp(serializer.validated_data["phone_number"])
        except ServiceError as exc:
            return service_error_response(exc)
        return Response({"message": _("OTP sent successfully.")}, status=status.HTTP_200_OK)


class VerifyOTPForPasswordResetView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        phone_number = phone_from_request(request)
        if not phone_number:
            return error_response(_("Phone number is required."))

        try:
            authentication_service.verify_mpin_reset_otp(phone_number, request.data.get("otp"))
        except ServiceError as exc:
            return service_error_response(exc)
        return Response({"message": _("OTP verified successfully.")}, status=status.HTTP_200_OK)


class ResetPasswordAfterOTPVerificationView(APIView):
    """Allowed only within 10 minutes of a successful otp/verify-password/ (or for your own account)."""

    permission_classes = [AllowAny]

    def post(self, request):
        phone_number = phone_from_request(request)
        if not phone_number:
            return error_response(_("Phone number is required."))

        new_mpin = request.data.get("new_mpin")
        confirm_new_mpin = request.data.get("confirm_new_mpin")
        if not new_mpin or not confirm_new_mpin:
            return error_response(_("New MPIN and Confirm MPIN are required."))
        if new_mpin != confirm_new_mpin:
            return error_response(_("MPINs do not match."))
        try:
            validate_mpin(str(new_mpin))
        except serializers.ValidationError as exc:
            return error_response(exc.detail[0])

        try:
            authentication_service.reset_mpin(phone_number, str(new_mpin), request_user=request.user)
        except ServiceError as exc:
            return service_error_response(exc)
        return Response({"message": _("MPIN reset successfully.")}, status=status.HTTP_200_OK)


class ResendOTPView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        phone_number = phone_from_request(request)
        if not phone_number:
            return error_response(_("Phone number is required."))

        try:
            otp_service.resend_legacy_otp(phone_number)
        except ServiceError as exc:
            return service_error_response(exc)
        return Response({"message": _("OTP resent successfully.")}, status=status.HTTP_200_OK)
