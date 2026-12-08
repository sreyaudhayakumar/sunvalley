"""Phase 2 secretary: bookings the farmers cancelled (read only)."""
from django.utils.translation import gettext as _
import datetime
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from accounts.models import CustomUser
from harvest.models import Harvest, HarvestCrop
from harvest.serializers import HarvestCropDetailSerializer


def _admin_harvests(user):
    """Every harvest day of the secretary's SunValley (or organization), cancelled days included."""
    if user.user_type == CustomUser.SUNVALLEY_ADMIN and hasattr(user, "sunvalleyadmin"):
        return Harvest.objects.filter(sunvalley=user.sunvalleyadmin.sunvalley)
    if user.user_type == CustomUser.ORGANIZATION_ADMIN and hasattr(user, "organization_profile"):
        return Harvest.objects.filter(organization=user.organization_profile.organization)
    return None


def _date(value, field):
    try:
        return datetime.datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be YYYY-MM-DD")


def _who(user, farmer_id):
    if user is None:
        return None
    return {
        "id": user.id,
        "name": user.name,
        "role": "farmer" if user.id == farmer_id else "secretary",
    }


class SecretaryCancelledBookingsView(APIView):
    """
    GET harvest/admin/cancelled/  bookings the farmers cancelled (read only).
    ?date= | ?from=&to= (default: today and later), ?farmer=<id>.
    deputy-manager/cancelled-bookings/ reuses this view (see get_harvests / show_sunvalley).
    """
    permission_classes = [IsAuthenticated]
    show_sunvalley = False  # True: each day also says which SunValley it belongs to

    def get_harvests(self, request):
        """The harvest days this user may see, or a Response when they may not."""
        harvests = _admin_harvests(request.user)
        if harvests is None:
            return Response({"error": _("Only SunValley admin allowed")}, status=403)
        return harvests

    def get(self, request):
        harvests = self.get_harvests(request)
        if isinstance(harvests, Response):
            return harvests

        params = request.query_params
        try:
            if params.get("date"):
                day = _date(params.get("date"), "date")
                harvests = harvests.filter(harvest_date=day)
            elif params.get("from") or params.get("to"):
                if params.get("from"):
                    harvests = harvests.filter(harvest_date__gte=_date(params.get("from"), "from"))
                if params.get("to"):
                    harvests = harvests.filter(harvest_date__lte=_date(params.get("to"), "to"))
            else:
                harvests = harvests.filter(harvest_date__gte=timezone.localdate())
        except ValueError as exc:
            return Response({"error": str(exc)}, status=400)
        if params.get("farmer"):
            harvests = harvests.filter(farmer_id=params.get("farmer"))

        rows = (
            HarvestCrop.all_objects.filter(harvest__in=harvests, booking_status="cancelled")
            .select_related("harvest", "harvest__farmer", "harvest__sunvalley", "crop", "crop__master_crop", "crop_variety", "cancelled_by")
            .order_by("harvest__harvest_date", "harvest__farmer__name", "harvest_id", "id")
        )

        context = {"request": request}
        days = {}
        for row in rows:
            harvest = row.harvest
            if harvest.id not in days:
                farmer = harvest.farmer
                days[harvest.id] = {
                    "harvest_id": harvest.id,
                    "harvest_date": harvest.harvest_date,
                    "farmer_id": farmer.id,
                    "farmer_name": farmer.name,
                    "phone": farmer.phone_number,
                    "day_status": harvest.status,
                    "whole_day_cancelled": harvest.status == "cancelled",
                    "crops": [],
                }
                if self.show_sunvalley:
                    days[harvest.id]["sunvalley_id"] = harvest.sunvalley_id
                    days[harvest.id]["sunvalley_name"] = harvest.sunvalley.name if harvest.sunvalley_id else None
            data = HarvestCropDetailSerializer(row, context=context).data
            data["cancelled_by"] = _who(row.cancelled_by, harvest.farmer_id)
            days[harvest.id]["crops"].append(data)

        results = list(days.values())
        return Response({
            "count": len(results),
            "cancelled_crops": sum(len(d["crops"]) for d in results),
            "results": results,
        })
