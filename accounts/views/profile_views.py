from django.utils.translation import gettext as _
import logging

from django.core.exceptions import PermissionDenied
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import CustomUser
from accounts.serializers import FarmerProfileSerializer, UserSerializer
from accounts.serializers.farmer_serializers import locked_fields
from accounts.services import profile_service
from accounts.services.farmer_context import get_effective_farmer

from .base import error_response

logger = logging.getLogger(__name__)


class FarmerProfileUpdateView(APIView):
    """
    manager/profile/ — the farmer's own profile, or a farmer's profile for a
    secretary / organization admin (X-FARMER-ID header).

    GET returns it, PUT and PATCH update it partially. PUT also reads the land
    tax receipt (if uploaded) to fill thandaper_number and survey_number.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        farmer, denied = self._farmer_or_403(request)
        if denied:
            return denied

        profile = profile_service.get_or_create_profile(farmer)
        is_farmer = request.user.user_type == CustomUser.FARMER
        return Response(
            {
                "profile": FarmerProfileSerializer(profile, context={"request": request}).data,
                "user": UserSerializer(farmer).data,
                # Fields set by the SunValley that the farmer can't change (show them read-only).
                "locked_fields": locked_fields(profile) if is_farmer else [],
            },
            status=status.HTTP_200_OK,
        )

    def put(self, request):
        return self._update(request, read_receipt=True)

    def patch(self, request):
        return self._update(request, read_receipt=False)

    # ---------------------------------------------------------------------
    def _update(self, request, *, read_receipt):
        farmer, denied = self._farmer_or_403(request)
        if denied:
            return denied

        profile = profile_service.get_or_create_profile(farmer)
        serializer = FarmerProfileSerializer(profile, data=request.data, partial=True, context={"request": request})
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        receipt = request.FILES.get("land_tax_receipt") if read_receipt else None
        try:
            profile = profile_service.save_profile(serializer, receipt=receipt)
        except Exception as exc:  # OCR libraries raise many different error types
            if receipt is None:
                raise
            logger.exception("Land tax receipt OCR failed for farmer %s", farmer.pk)
            return error_response(_("OCR processing failed: %(exc)s") % {"exc": exc}, status.HTTP_500_INTERNAL_SERVER_ERROR)

        return Response(
            {
                "message": _("Profile updated successfully."),
                "profile": FarmerProfileSerializer(profile, context={"request": request}).data,
            }
        )

    @staticmethod
    def _farmer_or_403(request):
        try:
            return get_effective_farmer(request), None
        except PermissionDenied as exc:
            return None, error_response(str(exc), status.HTTP_403_FORBIDDEN)
