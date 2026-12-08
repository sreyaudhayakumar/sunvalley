from django.utils.translation import gettext as _
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.serializers import RequestPhoneChangeOTPSerializer, VerifyPhoneChangeOTPSerializer
from accounts.services import phone_change_service
from accounts.services.exceptions import ServiceError

from .base import service_error_response


class RequestPhoneChangeOTPView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = RequestPhoneChangeOTPSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        try:
            phone_change_service.request_phone_change(request.user, serializer.validated_data["phone_number"])
        except ServiceError as exc:
            return service_error_response(exc)
        return Response({"message": _("OTP sent successfully.")})


class VerifyPhoneChangeOTPView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = VerifyPhoneChangeOTPSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        try:
            old_number = phone_change_service.confirm_phone_change(request.user, serializer.validated_data["otp"])
        except ServiceError as exc:
            return service_error_response(exc)
        return Response(
            {
                "message": _("Phone number updated successfully."),
                "old_phone_number": old_number,
                "new_phone_number": request.user.phone_number,
            }
        )
