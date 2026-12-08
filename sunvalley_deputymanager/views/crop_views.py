"""The SunValley crop lists (local names) of the deputy manager's SunValleys, read only."""
from django.db.models import Count
from django.utils.translation import gettext as _
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from sunvalley_deputymanager.permissions import IsDeputyManager
from sunvalley_deputymanager.services.deputy_common import (
    deputy_not_found_response,
    get_deputy_manager_safe,
    scoped_sunvalleys,
    sunvalley_forbidden_response,
)
from sunvalley_secretary.models import SunValleyCrop
from sunvalley_secretary.serializers import SunValleyCropSerializer


class DeputySunValleyCropListAPIView(APIView):
    """
    GET deputy-manager/sunvalley-crops/  each assigned SunValley's crop list, as the secretary sees it
    (local name, crop and variety names, type of, counted by, farmer count).
    ?sunvalley_id= / ?sunvalley_ids=1,2 to narrow; ?active=true for only the crops open for registration
    (hidden crops come with is_active false).

    -> [{"sunvalley_id", "sunvalley_name", "crops": [...]}]
    """

    permission_classes = [IsDeputyManager]

    def get(self, request):
        deputy = get_deputy_manager_safe(request.user)
        if deputy is None:
            return deputy_not_found_response()
        try:
            sunvalleys = scoped_sunvalleys(deputy, request.query_params)
        except ValueError:
            raw = request.query_params.get("sunvalley_id") or request.query_params.get("sunvalley_ids")
            return Response({"error": _("Invalid SunValley id: %(value)s") % {"value": raw}}, status=status.HTTP_400_BAD_REQUEST)
        if sunvalleys is None:
            return sunvalley_forbidden_response()

        crops = (
            SunValleyCrop.objects.filter(sunvalley__in=sunvalleys)
            .select_related("sunvalley", "crop_master", "variety", "parent")
            .annotate(farmer_count=Count("farmer_crops__created_by", distinct=True))
            .order_by("sunvalley__name", "crop_master__name", "local_name", "id")
        )
        if request.query_params.get("active") == "true":
            crops = crops.filter(is_active=True)

        groups = {sunvalley.id: {"sunvalley_id": sunvalley.id, "sunvalley_name": sunvalley.name, "crops": []}
                  for sunvalley in sunvalleys.order_by("name")}
        context = {"request": request, "read_only_names": True}
        for crop in crops:
            groups[crop.sunvalley_id]["crops"].append(SunValleyCropSerializer(crop, context=context).data)
        return Response(list(groups.values()))
