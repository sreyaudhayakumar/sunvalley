"""
Farmer side of crop registration from the SunValley crop list.

  GET  farmer/sunvalley-crops/       crops the secretary approved for my SunValley
  POST farmer/crops/register/    {sunvalley_crop}  OR  {master_crop, variety?}  ("Other")

Works for a secretary acting on a farmer too (X-FARMER-ID header).
"""
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.services.exceptions import ServiceError
from accounts.services.farmer_context import get_effective_farmer
from crops.serializers import CropSerializer, FarmerCropRegisterSerializer
from crops.services import crop_service
from sunvalley_secretary.models import SunValleyCrop
from sunvalley_secretary.secretary import SunValleyCropSerializer

from .base import service_error_response


class FarmerSunValleyCropListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        sunvalley = crop_service.farmer_sunvalley(get_effective_farmer(request))
        if not sunvalley:
            return Response({"sunvalley_id": None, "sunvalley_crops": [], "other_allowed": True})

        # main crops only: types (e.g. Nendran idiv) are listed under their main crop's "types"
        # and chosen when booking
        crops = SunValleyCrop.objects.filter(sunvalley=sunvalley, is_active=True, parent__isnull=True).select_related(
            "crop_master", "variety"
        )
        # read_only_names: local names in the farmer's language (Malayalam script in ml)
        context = {"request": request, "sunvalley": sunvalley, "read_only_names": True}
        return Response({
            "sunvalley_id": sunvalley.id,
            "sunvalley_name": sunvalley.name,
            "sunvalley_crops": SunValleyCropSerializer(crops, many=True, context=context).data,
            "other_allowed": True,  # "Other" -> the app shows master-crop/ and crop-varieties/
        })


class FarmerCropRegisterView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        farmer = get_effective_farmer(request)
        sunvalley = crop_service.farmer_sunvalley(farmer)

        serializer = FarmerCropRegisterSerializer(data=request.data, context={"request": request, "sunvalley": sunvalley})
        serializer.is_valid(raise_exception=True)
        try:
            crop = crop_service.register_farmer_crop(farmer, serializer.validated_data)
        except ServiceError as exc:  # the farmer already has this crop + variety
            return service_error_response(exc)

        payload = CropSerializer(crop, context={"request": request}).data
        payload["sunvalley_crop"] = crop.sunvalley_crop_id
        payload["is_other_crop"] = crop.is_other_crop
        return Response(payload, status=status.HTTP_201_CREATED)
