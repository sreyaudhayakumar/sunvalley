"""Master crop list and varieties: master-crop/, crop-varieties/, default-crop-plans/."""
from django.utils.translation import gettext as _
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.services.exceptions import ServiceError
from crops.models import CropMaster, CropVariety, DefaultCropPlan
from crops.serializers import CropMasterSerializer, CropVarietySerializer, DefaultCropPlanSerializer
from crops.services import crop_service

from .base import error_response, service_error_response


class CropMasterAPIView(APIView):
    """
    GET    master-crop/        all master crops, by name
    POST   master-crop/
    PUT    master-crop/<pk>/   partial update; a new image replaces the old file
    DELETE master-crop/<pk>/
    Uses the project's default permission classes (unchanged).
    """

    def get(self, request):
        masters = CropMaster.objects.order_by("name")
        return Response(CropMasterSerializer(masters, many=True).data)

    def post(self, request):
        serializer = CropMasterSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    def put(self, request, pk):
        try:
            master = crop_service.get_master_crop(pk)
        except ServiceError as exc:
            return service_error_response(exc)

        serializer = CropMasterSerializer(master, data=request.data, partial=True)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        crop_service.update_master_crop(serializer)
        return Response(serializer.data)

    def delete(self, request, pk):
        try:
            crop_service.delete_master_crop(crop_service.get_master_crop(pk))
        except ServiceError as exc:
            return service_error_response(exc)
        return Response({"message": _("Crop Deleted successfully")}, status=status.HTTP_204_NO_CONTENT)


class CropVarietyAPIView(APIView):
    """GET crop-varieties/?crop_master_id=   POST crop-varieties/"""

    def get(self, request):
        crop_master_id = request.query_params.get("crop_master_id")
        if not crop_master_id:
            return error_response(_("crop_master_id is required"))
        varieties = CropVariety.objects.filter(crop_master_id=crop_master_id)
        return Response(CropVarietySerializer(varieties, many=True).data)

    def post(self, request):
        serializer = CropVarietySerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class DefaultCropPlanAPIView(APIView):
    """GET default-crop-plans/?crop_master_id=&plan_type=organic|inorganic"""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        plans = DefaultCropPlan.objects.select_related("crop_master")
        crop_master_id = request.query_params.get("crop_master_id")
        plan_type = request.query_params.get("plan_type")
        if crop_master_id:
            plans = plans.filter(crop_master_id=crop_master_id)
        if plan_type:
            plans = plans.filter(plan_type=plan_type)
        return Response(DefaultCropPlanSerializer(plans, many=True, context={"request": request}).data)
