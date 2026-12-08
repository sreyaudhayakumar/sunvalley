"""Small helpers shared by the harvest views."""
from rest_framework.response import Response
from accounts.models import CustomUser
from harvest.models import HarvestCrop


def _booking_error(exc):
    return Response({"error": exc.message}, status=exc.status)


def _farmer_acts(request):
    """The cutoff applies when the farmer acts; a secretary acting with X-FARMER-ID is not held to it."""
    return request.user.user_type == CustomUser.FARMER


def _truthy(value):
    return str(value).lower() in ("1", "true", "yes")


def _farmer_crop_rows(harvest, include_cancelled):
    manager = HarvestCrop.all_objects if include_cancelled else HarvestCrop.objects
    return manager.filter(harvest=harvest).select_related(
        "harvest", "harvest__sunvalley", "crop", "crop__master_crop", "crop_variety"
    ).order_by("id")
