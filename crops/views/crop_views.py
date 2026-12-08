"""A farmer's own crops: get-crop/, crop/<pk>/ and zone-crops/."""
from django.utils.translation import gettext as _
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.services.exceptions import ServiceError
from accounts.services.farmer_context import get_effective_farmer
from crops.serializers import CropSerializer
from crops.services import crop_service, crop_switch
from sunvalley_secretary.models import SunValleyCrop

from .base import error_response, service_error_response


class CropAPIView(APIView):
    """
    GET    get-crop/?crop_id=1,2   list my crops (optionally only these ids)
    POST   get-crop/               create a crop
    PUT    crop/<pk>/              update
    PATCH  crop/<pk>/              partial update
           Phase 2: {"sunvalley_crop": <SunValley list crop id>} moves an old crop to the SunValley list
           (old bookings, lots and payments are not changed)
    DELETE crop/<pk>/              refused when the crop has harvest bookings or payments
    A secretary acts on a farmer with the X-FARMER-ID header.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        crops = crop_service.crops_for_farmer(get_effective_farmer(request))
        crop_ids = request.query_params.get("crop_id")
        if crop_ids:
            crops = crops.filter(id__in=crop_service.parse_id_list(crop_ids))
        return Response(CropSerializer(crops, many=True).data)

    def post(self, request):
        serializer = CropSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        farmer = get_effective_farmer(request)
        crop = crop_service.create_crop(serializer, farmer)
        return Response(CropSerializer(crop).data, status=status.HTTP_201_CREATED)

    def put(self, request, pk=None):
        return self._update(request, pk, partial=False)

    def patch(self, request, pk=None):
        return self._update(request, pk, partial=True)

    def delete(self, request, pk=None):
        try:
            crop = crop_service.get_farmer_crop(get_effective_farmer(request), pk)
        except ServiceError as exc:
            return service_error_response(exc)
        try:
            crop_switch.assert_can_delete(crop)  # keeps old bookings / payments (CASCADE would delete them)
        except ServiceError as exc:
            return service_error_response(exc)
        crop.delete()
        return Response({"message": _("Crop deleted successfully")}, status=status.HTTP_204_NO_CONTENT)

    def _update(self, request, pk, *, partial):
        try:
            crop = crop_service.get_farmer_crop(get_effective_farmer(request), pk)
        except ServiceError as exc:
            return service_error_response(exc)
        # Phase 2: move an old crop to a SunValley list crop (only the crop record changes)
        sunvalley_crop_id = request.data.get("sunvalley_crop")
        if sunvalley_crop_id not in (None, ""):
            sunvalley = crop_service.farmer_sunvalley(crop.created_by)
            sunvalley_crop = SunValleyCrop.objects.filter(pk=sunvalley_crop_id, sunvalley=sunvalley).select_related(
                "crop_master", "variety"
            ).first() if sunvalley else None
            if sunvalley_crop is None:
                return error_response(_("This crop is not on your SunValley list."))
            try:
                crop = crop_switch.switch_to_sunvalley_crop(crop, sunvalley_crop, request.data.get("crop_name"))
            except ServiceError as exc:
                return service_error_response(exc)
            return Response(CropSerializer(crop).data)


        data = crop_service.clean_update_data(request.data, partial=partial)
        if "variety" in data or "master_crop" in data:
            master = data.get("master_crop", crop.master_crop_id)
            variety = data.get("variety", crop.variety_id)
            try:
                crop_switch.assert_not_duplicate(
                    crop, int(master) if master not in (None, "") else None, int(variety) if variety not in (None, "", "null") else None
                )
            except (ServiceError, ValueError) as exc:
                if isinstance(exc, ServiceError):
                    return service_error_response(exc)
        serializer = CropSerializer(crop, data=data, partial=partial)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        return Response(CropSerializer(serializer.save()).data)


class ZoneCropAPIView(APIView):
    """GET zone-crops/?zone_id=  my crops that have a crop plan in this zone."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        zone_id = request.query_params.get("zone_id")
        if not zone_id:
            return error_response(_("zone_id parameter is required."))
        farmer = get_effective_farmer(request)
        crops = crop_service.crops_for_farmer(farmer).filter(usercropplan__zone_id=zone_id).distinct()
        return Response(CropSerializer(crops, many=True).data, status=status.HTTP_200_OK)
