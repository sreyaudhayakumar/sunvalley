"""Farmers of an organization: list, detail and crop phases."""
from django.utils.translation import gettext as _
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from farmzone.models import Zone
from organizations.serializers import (
    OrganizationFarmerDetailSerializer,
    OrganizationFarmerListSerializer,
    OrganizationFarmerPhaseSerializer,
)
from organizations.services import activity
from organizations.services.scope import IsFarmerViewer, ScopeError, farmers_for


def _scope_error(exc):
    return Response({"error": exc.message}, status=exc.status_code)


class OrganizationFarmerListView(APIView):
    """
    GET farmers-list/
    Filters: name, phone_number, district, state, gender, crop_master, crop_variety,
    farm_name, ownership_type, min_area, max_area, has_farm=true.
    Status is ACTIVE when the farmer has a harvest booking in the last 7 days (or upcoming).
    """

    permission_classes = [IsAuthenticated, IsFarmerViewer]

    def get(self, request):
        try:
            farmers = farmers_for(request).select_related("farmer_profile")
        except ScopeError as exc:
            return _scope_error(exc)

        params = request.GET

        # Farmer filters
        name = params.get("name")
        if name:
            farmers = farmers.filter(name__icontains=name)
        phone_number = params.get("phone_number")
        if phone_number:
            farmers = farmers.filter(phone_number__icontains=phone_number)
        district = params.get("district")
        if district:
            farmers = farmers.filter(farmer_profile__district__icontains=district)
        state = params.get("state")
        if state:
            farmers = farmers.filter(farmer_profile__state__icontains=state)
        gender = params.get("gender")
        if gender:
            farmers = farmers.filter(farmer_profile__gender=gender)

        # Crop filters
        crop_master = params.get("crop_master")
        if crop_master:
            farmers = farmers.filter(crop__master_crop_id=crop_master)
        crop_variety = params.get("crop_variety")
        if crop_variety:
            farmers = farmers.filter(crop__variety_id=crop_variety)

        # Farm filters
        farm_name = params.get("farm_name")
        if farm_name:
            farmers = farmers.filter(farms__name__icontains=farm_name)
        ownership_type = params.get("ownership_type")
        if ownership_type:
            farmers = farmers.filter(farms__ownership_type=ownership_type)

        # Area filters
        min_area = params.get("min_area")
        if min_area:
            farmers = farmers.filter(farms__area_value__gte=min_area)
        max_area = params.get("max_area")
        if max_area:
            farmers = farmers.filter(farms__area_value__lte=max_area)

        if params.get("has_farm") == "true":
            farmers = farmers.filter(farms__isnull=False)

        farmers = farmers.distinct()

        last_dates = activity.last_booking_dates(farmers)
        status_map = {farmer.id: activity.status_of(last_dates.get(farmer.id)) for farmer in farmers}

        serializer = OrganizationFarmerListSerializer(
            farmers,
            many=True,
            context={"request": request, "status_map": status_map},
        )

        return Response({
            "total_farmers": farmers.count(),
            "filters_applied": {
                "name": name,
                "district": district,
                "crop_master": crop_master,
                "farm_name": farm_name,
            },
            "farmers": serializer.data,
        })


class OrganizationFarmerDetailView(APIView):
    """GET farmers/<farmer_id>/ (only a farmer the caller may see)."""

    permission_classes = [IsAuthenticated, IsFarmerViewer]

    def get(self, request, farmer_id):
        try:
            farmer = farmers_for(request).filter(id=farmer_id).first()
        except ScopeError as exc:
            return _scope_error(exc)

        if not farmer:
            return Response(
                {
                    "error": _("Farmer not found.")
                },
                status=status.HTTP_404_NOT_FOUND
            )

        serializer = OrganizationFarmerDetailSerializer(
            farmer,
            context={"request": request}
        )

        return Response(serializer.data)


class OrganizationFarmerPhaseView(APIView):
    """
    GET farmer-progress/
    Filters: phase, crop_id, zone_id, subzone_id, status (ACTIVE / INACTIVE).
    Per crop: status from harvest bookings, phase / stage from the crop plan.
    """

    permission_classes = [IsAuthenticated, IsFarmerViewer]

    def get_crop_combinations(self, farmer):
        combinations = []
        zones = Zone.objects.filter(farm__owner=farmer).prefetch_related("crops", "subzones__crops")
        for zone in zones:
            for crop in zone.crops.all():
                combinations.append({"crop": crop, "zone": zone, "subzone": None})
            for subzone in zone.subzones.all():
                for crop in subzone.crops.all():
                    combinations.append({"crop": crop, "zone": zone, "subzone": subzone})
        return combinations

    def get(self, request):
        try:
            farmers = farmers_for(request)
        except ScopeError as exc:
            return _scope_error(exc)

        phase_filter = request.GET.get("phase")
        crop_id = request.GET.get("crop_id")
        zone_id = request.GET.get("zone_id")
        subzone_id = request.GET.get("subzone_id")
        status_filter = request.GET.get("status")

        today = activity.today()
        results = []
        active_count = 0
        inactive_count = 0
        harvest_count = 0

        for farmer in farmers:
            farmer_status = activity.INACTIVE
            latest_activity = None
            farmer_crops = []
            has_harvest = False

            for combo in self.get_crop_combinations(farmer):
                crop, zone, subzone = combo["crop"], combo["zone"], combo["subzone"]

                last_activity = activity.last_booking_date(farmer, crop)

                stage_row = activity.current_stage_row(farmer, crop)
                raw_stage = stage_row.stage if stage_row else None
                current_stage = stage_row.translated_stage if stage_row else None
                current_phase = current_stage

                harvest_row = activity.next_harvest_row(farmer, crop)
                expected_harvest_date = harvest_row.date if harvest_row else None
                days_to_harvest = (harvest_row.date - today).days if harvest_row else None

                # Farmer-level status and last activity look at every crop, before filters.
                if last_activity and (latest_activity is None or last_activity > latest_activity):
                    latest_activity = last_activity
                if activity.is_active(last_activity):
                    farmer_status = activity.ACTIVE
                if activity.is_harvest_stage(raw_stage):
                    has_harvest = True

                if last_activity is None:
                    crop_status = activity.NOT_STARTED
                else:
                    crop_status = activity.status_of(last_activity)

                # Filters
                if phase_filter and current_phase and phase_filter.lower() not in (
                    (raw_stage or "").lower(),
                    current_phase.lower(),
                ):
                    continue
                if crop_id and str(crop.id) != str(crop_id):
                    continue
                if zone_id and str(zone.id) != str(zone_id):
                    continue
                if subzone_id and (subzone is None or str(subzone.id) != str(subzone_id)):
                    continue

                farmer_crops.append({
                    "crop_id": crop.id,
                    "crop_name": crop.crop_name,
                    "zone_name": zone.name,
                    "subzone_name": subzone.name if subzone else None,
                    "Crop_status": crop_status,
                    "last_activity_date": last_activity,
                    "current_phase": current_phase,
                    "current_stage": current_stage,
                    "expected_harvest_date": expected_harvest_date,
                    "days_to_harvest": days_to_harvest,
                })

            if status_filter and farmer_status.lower() != status_filter.lower():
                continue

            if farmer_status == activity.ACTIVE:
                active_count += 1
            else:
                inactive_count += 1
            if has_harvest:
                harvest_count += 1

            results.append({
                "farmer_id": farmer.id,
                "farmer_name": farmer.name,
                "status": farmer_status,
                "last_activity_date": latest_activity,
                "crops": farmer_crops,
            })

        serializer = OrganizationFarmerPhaseSerializer(results, many=True)

        return Response({
            "summary": {
                "total_farmers": farmers.count(),
                "active_farmers": active_count,
                "inactive_farmers": inactive_count,
                "harvesting_farmers": harvest_count,
            },
            "results": serializer.data,
        })
