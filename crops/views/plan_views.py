"""Farmer crop plans and their rows."""
from django.utils.translation import gettext as _
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.services.exceptions import ServiceError
from accounts.services.farmer_context import get_effective_farmer
from crops.models import CropPlanRow, UserCropPlan
from crops.serializers import CropPlanRowSerializer, UserCropPlanSerializer
from crops.serializers.plan_serializers import row_numbers_for_plan
from crops.services import crop_plan_service, plan_row_service

from .base import error_response, service_error_response

OTHER_USERS_PLAN = "You cannot add rows to another user's crop plan"


class UserCropPlanAPIView(APIView):
    """
    GET  user-crop-plan/   my crop plans
    POST user-crop-plan/   {crop, zone, subzone?, start_date} + default_plan_id OR crop_plan (Excel)
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            farmer = get_effective_farmer(request)
        except DjangoPermissionDenied as exc:
            return error_response(str(exc), status.HTTP_403_FORBIDDEN)
        plans = crop_plan_service.plans_for_farmer(farmer)
        return Response(UserCropPlanSerializer(plans, many=True).data)

    def post(self, request):
        serializer = UserCropPlanSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        try:
            crop_plan_service.create_user_crop_plan(serializer, get_effective_farmer(request))
        except ServiceError as exc:
            return service_error_response(exc)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class UserCropPlanDeleteAPIView(APIView):
    """DELETE user-crop-plan/<pk>/"""

    permission_classes = [IsAuthenticated]

    def delete(self, request, pk):
        plan = UserCropPlan.objects.filter(pk=pk, user=get_effective_farmer(request)).first()
        if plan is None:
            return error_response(_("Crop plan not found"), status.HTTP_404_NOT_FOUND)
        plan.delete()
        return Response({"message": _("Crop plan deleted successfully")}, status=status.HTTP_204_NO_CONTENT)


def _farmer_or_403(request, prefix=""):
    try:
        return get_effective_farmer(request)
    except DjangoPermissionDenied as exc:
        raise PermissionDenied(f"{prefix}{exc}") from None


class CropPlanRowListCreateView(generics.ListCreateAPIView):
    """
    GET  cropplan-row-create/?zone_id=&crop_id=   rows of my latest plan for this crop in this zone
    POST cropplan-row-create/                     add a row to one of my plans
    """

    serializer_class = CropPlanRowSerializer
    permission_classes = [IsAuthenticated]

    def list(self, request, *args, **kwargs):
        farmer = _farmer_or_403(request, "Farmer context required: ")
        zone_id = request.query_params.get("zone_id")
        crop_id = request.query_params.get("crop_id")

        plan = plan_row_service.latest_plan(farmer, zone_id, crop_id) if zone_id and crop_id else None
        rows = list(plan_row_service.rows_for_plan(plan)) if plan else []
        if not rows:
            return Response({"crop": None, "zone": None, "rows": []})

        context = {**self.get_serializer_context(), "row_numbers": row_numbers_for_plan(plan.id)}
        crop, zone = plan.crop, plan.zone
        return Response({
            "crop": {"id": crop.id, "name": crop.crop_name} if crop else None,
            "zone": {"id": zone.id, "name": zone.name} if zone else None,
            "user_crop_plan_id": plan.id,
            "rows": CropPlanRowSerializer(rows, many=True, context=context).data,
        })

    def get_queryset(self):
        return CropPlanRow.objects.none()  # list() above builds the response

    def perform_create(self, serializer):
        farmer = _farmer_or_403(self.request)
        if serializer.validated_data["user_crop_plan"].user_id != farmer.id:
            raise PermissionDenied(OTHER_USERS_PLAN)
        serializer.save()


class CropPlanRowFlexibleUpdateView(APIView):
    """
    PATCH cropplan-row-update/?user_crop_plan_id=&(row_id=|row_number=|date=|day=)
    Partial update of one row of one of my plans.
    """

    permission_classes = [IsAuthenticated]

    def patch(self, request, *args, **kwargs):
        params = request.query_params
        if not params.get("user_crop_plan_id"):
            return error_response(_("user_crop_plan_id is required."))

        farmer = _farmer_or_403(request)
        try:
            row = plan_row_service.find_row(
                farmer,
                params.get("user_crop_plan_id"),
                row_id=params.get("row_id"),
                row_number=params.get("row_number"),
                date=params.get("date"),
                day=params.get("day"),
            )
        except ServiceError as exc:
            return service_error_response(exc)

        serializer = CropPlanRowSerializer(row, data=request.data, partial=True)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        new_plan = serializer.validated_data.get("user_crop_plan")
        if new_plan is not None and new_plan.user_id != farmer.id:
            raise PermissionDenied(OTHER_USERS_PLAN)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_200_OK)
