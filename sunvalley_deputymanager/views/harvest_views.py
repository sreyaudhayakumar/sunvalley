"""Harvest list, traceability, forecast and recent harvests."""
from django.utils.translation import gettext as _
from datetime import datetime, timedelta
from django.utils import timezone
from rest_framework import status
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework.filters import OrderingFilter, SearchFilter
from accounts.models import CustomUser
from crops.models import Crop, CropPlanRow, UserCropPlan
from harvest.models import Harvest
from harvest.serializers import UpdatedFarmerSerializer
from harvest.services.plan_rows import is_harvest_row
from sunvalley_deputymanager.filters import HarvestFilter
from sunvalley_deputymanager.paginations import DeputyPagination
from sunvalley_deputymanager.permissions import IsDeputyManager
from sunvalley_deputymanager.serializers import DeputyHarvestListSerializer, HarvestTraceabilitySerializer
from harvest.views.cancelled_booking_views import SecretaryCancelledBookingsView
from sunvalley_deputymanager.services.deputy_common import deputy_not_found_response, get_deputy_manager_safe, scoped_sunvalleys, sunvalley_forbidden_response
from .base import DeputyScopeMixin, _filter_by_params


class DeputyHarvestListAPIView(DeputyScopeMixin, ListAPIView):
    """Filterable/searchable/paginated harvest list for a deputy manager."""

    serializer_class = DeputyHarvestListSerializer
    permission_classes = [IsDeputyManager]
    pagination_class = DeputyPagination

    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_class = HarvestFilter

    # farmer name / phone or SunValley name (CustomUser has no "username"; that made ?search= answer 500)
    search_fields = ["farmer__name", "farmer__phone_number", "sunvalley__name"]
    ordering_fields = ["harvest_date", "status"]

    def get_queryset(self):
        return Harvest.objects.filter(
            sunvalley__in=self.get_sunvalleys(self.request)
        ).select_related("farmer", "sunvalley").prefetch_related(
            "crops",
            "crops__crop",
            "crops__crop__master_crop",
            "crops__crop_variety",
            "crops__lot_set",  # optimizes remaining-quantity calculation
        ).order_by("-harvest_date")


class HarvestTraceabilityAPIView(DeputyScopeMixin, APIView):
    """Full traceability (crops, lots, allocations) for a single harvest."""

    permission_classes = [IsDeputyManager]

    def get(self, request, pk):
        harvest = Harvest.objects.select_related(
            "farmer", "sunvalley"
        ).prefetch_related("crops").filter(
            sunvalley__in=self.get_sunvalleys(request), id=pk
        ).first()

        if not harvest:
            return Response(
                {"message": _("Harvest not found.")}, status=status.HTTP_404_NOT_FOUND
            )

        return Response(HarvestTraceabilitySerializer(harvest).data)


class DeputyHarvestForecastAPIView(DeputyScopeMixin, APIView):
    """Upcoming (next 7 days) harvests grouped by urgency, plus farmers
    with no crop plan at all."""

    permission_classes = [IsDeputyManager]

    def get(self, request):
        sunvalleys = self.get_sunvalleys(request)

        date_param = request.query_params.get("date")

        if date_param:
            try:
                selected_date = datetime.strptime(date_param, "%Y-%m-%d").date()
            except ValueError:
                return Response({"error": _("Invalid date. Use YYYY-MM-DD")}, status=400)
        else:
            selected_date = timezone.localdate()

        end_date = selected_date + timedelta(days=7)

        response = {
            "start_date": selected_date,
            "end_date": end_date,
            "high_priority": [],
            "medium_priority": [],
            "low_priority": [],
            "no_crop_plan": [],
        }

        self._populate_upcoming_harvests(sunvalleys, selected_date, end_date, response)
        self._populate_missing_crop_plans(sunvalleys, response)

        return Response(response)

    def _populate_upcoming_harvests(self, sunvalleys, selected_date, end_date, response):
        rows = CropPlanRow.objects.filter(
            user_crop_plan__user__farmer_profile__sunvalley__in=sunvalleys,
            date__gte=selected_date,
            date__lte=end_date,
        ).select_related(
            "user_crop_plan__user",
            "user_crop_plan__crop",
            "user_crop_plan__crop__master_crop",
            "user_crop_plan__user__farmer_profile__sunvalley",
        )

        # nearest harvest row per (farmer, crop)
        nearest = {}
        for row in rows:
            if not is_harvest_row(row):
                continue

            key = (row.user_crop_plan.user.id, row.user_crop_plan.crop.id)
            if key not in nearest or row.date < nearest[key].date:
                nearest[key] = row

        for row in nearest.values():
            farmer = row.user_crop_plan.user
            crop = row.user_crop_plan.crop
            master = crop.master_crop
            days = (row.date - selected_date).days

            if days <= 2:
                priority = "HIGH"
            elif days <= 7:
                priority = "MEDIUM"
            else:
                priority = "LOW"

            response[f"{priority.lower()}_priority"].append({
                **self._farmer_fields(farmer),
                "crop_id": master.id if master else crop.id,
                "crop_name": master.translated_name if master else crop.crop_name,
                "harvest_date": row.date,
                "days_to_harvest": days,
                "stage": row.stage,
                "priority": priority,
                "source": "crop_plan",
            })

    def _populate_missing_crop_plans(self, sunvalleys, response):
        farmers_with_plan = UserCropPlan.objects.filter(
            user__farmer_profile__sunvalley__in=sunvalleys
        ).values_list("user_id", flat=True)

        farmers_without_plan = CustomUser.objects.filter(
            farmer_profile__sunvalley__in=sunvalleys, user_type="farmer", is_active=True
        ).exclude(id__in=farmers_with_plan)

        for farmer in farmers_without_plan:
            crops = Crop.objects.filter(created_by=farmer)

            response["no_crop_plan"].append({
                **self._farmer_fields(farmer),
                "priority": "UNKNOWN",
                "crops": [{"crop_id": c.id, "crop_name": c.crop_name} for c in crops],
            })

    @staticmethod
    def _farmer_fields(farmer):
        sunvalley = farmer.farmer_profile.sunvalley
        return {
            "farmer_id": farmer.id,
            "farmer_name": farmer.name,
            "phone": farmer.phone_number,
            "sunvalley_id": sunvalley.id,
            "sunvalley_name": sunvalley.name,
        }


class DeputyRecentHarvestAPIView(DeputyScopeMixin, APIView):
    """Recent harvests for the deputy's SunValleys, filterable by
    date/farmer/status/sunvalley."""

    permission_classes = [IsDeputyManager]

    def get(self, request):
        queryset = Harvest.objects.filter(
            sunvalley__in=self.get_sunvalleys(request)
        ).select_related("farmer", "sunvalley").prefetch_related(
            "crops", "crops__crop", "crops__crop__master_crop", "crops__crop_variety"
        ).order_by("-harvest_date", "-id")

        queryset, _unused = _filter_by_params(queryset, request.query_params, {
            "date": "harvest_date",
            "farmer_id": "farmer_id",
            "status": "status",
            "sunvalley_id": "sunvalley_id",
        })

        serializer = UpdatedFarmerSerializer(
            queryset, many=True, context={"request": request}
        )

        return Response({"count": queryset.count(), "results": serializer.data})


class DeputyCancelledBookingsAPIView(SecretaryCancelledBookingsView):
    """
    GET deputy-manager/cancelled-bookings/  bookings farmers cancelled, across the deputy
    manager's SunValleys. Same filters and rows as the secretary's harvest/admin/cancelled/
    (?date= | ?from=&to=, default today and later; ?farmer=), plus ?sunvalley_id= / ?sunvalley_ids=,
    and each day says which SunValley it belongs to.
    """

    permission_classes = [IsDeputyManager]
    show_sunvalley = True

    def get_harvests(self, request):
        deputy = get_deputy_manager_safe(request.user)
        if deputy is None:
            return deputy_not_found_response()
        try:
            sunvalleys = scoped_sunvalleys(deputy, request.query_params)
        except ValueError:
            return Response({"error": _("Invalid SunValley id: %(value)s") % {"value": request.query_params.get("sunvalley_id") or request.query_params.get("sunvalley_ids")}}, status=status.HTTP_400_BAD_REQUEST)
        if sunvalleys is None:
            return sunvalley_forbidden_response()
        return Harvest.objects.filter(sunvalley__in=sunvalleys)
