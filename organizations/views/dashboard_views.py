"""
Dashboard, map, summary and crop distribution for the farmers the caller may see:
organization admin (their organization), secretary (their SunValley) or
deputy manager (their SunValleys, optional ?sunvalley_id=).
"""
from django.db.models import Count
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from crops.models import Crop
from farmzone.models import Farm, SubZone, Zone
from organizations.serializers import (
    OrganizationCropDistributionSerializer,
    OrganizationDashboardSummarySerializer,
    OrganizationFarmMapSerializer,
)
from organizations.services import activity
from organizations.services.scope import IsFarmerViewer, ScopeError, farmers_for


def _scope_error(exc):
    return Response({"error": exc.message}, status=exc.status_code)


class OrganizationDashboardView(APIView):
    """GET dashboard/ : farmer, farm, zone, sub-zone and crop counts."""

    permission_classes = [IsAuthenticated, IsFarmerViewer]

    def get(self, request):
        try:
            farmers = farmers_for(request)
        except ScopeError as exc:
            return _scope_error(exc)

        farms = Farm.objects.filter(owner__in=farmers)
        zones = Zone.objects.filter(farm__in=farms)
        subzones = SubZone.objects.filter(zone__in=zones)
        crops = Crop.objects.filter(created_by__in=farmers)

        return Response({
            "total_farmers": farmers.count(),
            "total_farms": farms.count(),
            "total_zones": zones.count(),
            "total_subzones": subzones.count(),
            "total_crops": crops.count(),
        })


class OrganizationDashboardMapView(APIView):
    """GET dashboard-map/ : every farm with its boundary and owner."""

    permission_classes = [IsAuthenticated, IsFarmerViewer]

    def get(self, request):
        try:
            farmers = farmers_for(request)
        except ScopeError as exc:
            return _scope_error(exc)

        farms = Farm.objects.filter(owner__in=farmers).select_related("owner", "owner__farmer_profile")

        serializer = OrganizationFarmMapSerializer(farms, many=True, context={"request": request})

        return Response({
            "total_farms": farms.count(),
            "farms": serializer.data,
        })


class OrganizationDashboardSummaryView(APIView):
    """
    GET dashboard-summary/
    Active / inactive from harvest bookings (last 7 days or upcoming); phase from the crop plan.
    """

    permission_classes = [IsAuthenticated, IsFarmerViewer]

    def get(self, request):
        try:
            farmers = farmers_for(request)
        except ScopeError as exc:
            return _scope_error(exc)

        today = activity.today()
        last_dates = activity.last_booking_dates(farmers)

        active = inactive = 0
        upcoming_harvests = recent_harvests = 0
        phase_counts = {}

        for farmer in farmers:
            if activity.is_active(last_dates.get(farmer.id)):
                active += 1
            else:
                inactive += 1

            stage_row = activity.current_stage_row(farmer)
            phase = stage_row.translated_stage if stage_row else "Unknown"
            phase_counts[phase] = phase_counts.get(phase, 0) + 1

            if stage_row and activity.is_harvest_stage(stage_row.stage):
                recent_harvests += 1

            harvest_row = activity.next_harvest_row(farmer)
            if harvest_row and 0 <= (harvest_row.date - today).days <= 15:
                upcoming_harvests += 1

        serializer = OrganizationDashboardSummarySerializer({
            "total_farmers": farmers.count(),
            "active_farmers": active,
            "inactive_farmers": inactive,
            "upcoming_harvests": upcoming_harvests,
            "recent_harvests": recent_harvests,
            "on_track": 0,
            "delayed": 0,
            "ahead": 0,
            "phase_counts": phase_counts,
        })

        return Response(serializer.data)


class OrganizationCropDistributionView(APIView):
    """GET dashboard/crop-distribution/ : farmers per master crop, with percentages."""

    permission_classes = [IsAuthenticated, IsFarmerViewer]

    def get(self, request):
        try:
            farmers = farmers_for(request)
        except ScopeError as exc:
            return _scope_error(exc)

        crops = (
            Crop.objects.filter(created_by__in=farmers, master_crop__isnull=False)
            .values("master_crop_id", "master_crop__name", "master_crop__image")
            .annotate(farmer_count=Count("created_by", distinct=True))
            .order_by("-farmer_count")
        )

        total = sum(item["farmer_count"] for item in crops)

        results = [
            {
                "crop_master_id": item["master_crop_id"],
                "crop_name": item["master_crop__name"],
                "farmer_count": item["farmer_count"],
                "percentage": round((item["farmer_count"] / total) * 100, 2) if total else 0,
            }
            for item in crops
        ]

        serializer = OrganizationCropDistributionSerializer({
            "total_crop_records": total,
            "crop_distribution": results,
        })

        return Response(serializer.data)
