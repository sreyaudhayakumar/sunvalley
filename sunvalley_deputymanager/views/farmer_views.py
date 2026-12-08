"""Farmers under the deputy manager: list, detail list and history."""
from sunvalley_secretary.models import DeputyManagerProfile
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from accounts.models import CustomUser
from sunvalley_deputymanager.services.deputy_common import (
    deputy_not_found_response, get_deputy_manager, get_deputy_manager_safe, scoped_sunvalleys, sunvalley_forbidden_response,
)
from sunvalley_deputymanager.services.farmer_activity import build_status_map
from sunvalley_secretary.services.farmer_status import DEFAULT_FARMER_STATUS, FARMER_STATUS_FILTERS, registration_counts
from sunvalley_secretary.serializers.farmer_serializers import secretary_farmer_row
from django.db.models import Count, Q
from django.utils.translation import gettext as _
from sunvalley_deputymanager.permissions import IsDeputyManager
from sunvalley_deputymanager.serializers import (
    DeputyFarmerHistorySerializer,
    DeputyFarmerListSerializer,
    DeputyFarmerSerializer,
)
from .base import DeputyScopeMixin, _filter_by_params


class DeputyManagerFarmersView(APIView):
    """Filterable, paginated farmer directory for a deputy manager's
    assigned SunValleys, including per-farmer activity status."""

    permission_classes = [IsAuthenticated, IsDeputyManager]

    ICONTAINS_FILTERS = {
        "name": "name__icontains",
        "phone_number": "phone_number__icontains",
        "district": "farmer_profile__district__icontains",
        "state": "farmer_profile__state__icontains",
        "farm_name": "farms__name__icontains",
    }
    EXACT_FILTERS = {
        "gender": "farmer_profile__gender",
        "sunvalley_id": "farmer_profile__sunvalley_id",
        "crop_master": "farms__zones__crops__master_crop_id",
        "crop_variety": "farms__zones__crops__variety_id",
        "ownership_type": "farms__ownership_type",
    }
    RANGE_FILTERS = {
        "min_area": "farms__area_value__gte",
        "max_area": "farms__area_value__lte",
    }
    ECHOED_FILTERS = ("name", "district", "sunvalley_id", "crop_master", "farm_name", "registration_status")

    def get(self, request):
        try:
            deputy = get_deputy_manager(request.user)
        except DeputyManagerProfile.DoesNotExist:
            return deputy_not_found_response()

        farmers = (
            CustomUser.objects.filter(
                user_type=CustomUser.FARMER,
                farmer_profile__sunvalley__in=deputy.sunvalleys.all(),
            )
            .select_related(
                "farmer_profile",
                "farmer_profile__sunvalley",
            )
            .distinct()
        )

        farmers, _ = _filter_by_params(
            farmers,
            request.GET,
            {**self.ICONTAINS_FILTERS, **self.EXACT_FILTERS, **self.RANGE_FILTERS},
        )
        if request.GET.get("has_farm") == "true":
            farmers = farmers.filter(farms__isnull=False)
        farmers = farmers.distinct()

        # pending (registered by the SunValley, first login not done) / active / inactive (deactivated)
        counts = registration_counts(farmers)
        registration = request.GET.get("registration_status")
        if registration in FARMER_STATUS_FILTERS:
            farmers = farmers.filter(FARMER_STATUS_FILTERS[registration])

        status_map = self._build_status_map(farmers)

        
        serializer = DeputyFarmerSerializer(
            farmers,
            many=True,
            context={
                "request": request,
                "status_map": status_map,
            },
        )

        return Response({
            "count": farmers.count(),
            "results": {
                "total_farmers": farmers.count(),
                "registration_counts": counts,
                "filters_applied": {
                    param: request.GET.get(param)
                    for param in self.ECHOED_FILTERS
                },
                "farmers": serializer.data,
            },
        }, status=status.HTTP_200_OK)

    @staticmethod
    def _build_status_map(farmers):
        """ACTIVE / INACTIVE per farmer: login or harvest activity in the last 7 days."""
        return build_status_map(farmers)


class DeputyFarmerListAPIView(DeputyScopeMixin, APIView):
    """Lightweight farmer id/name/sunvalley list (no pagination, no farm tree)."""

    permission_classes = [IsDeputyManager]

    def get(self, request):
        farmers = CustomUser.objects.filter(
            user_type=CustomUser.FARMER,
            farmer_profile__sunvalley__in=self.get_sunvalleys(request),
        ).select_related("farmer_profile", "farmer_profile__sunvalley")

        farmers, filters = _filter_by_params(farmers, request.query_params, {
            "sunvalley_id": "farmer_profile__sunvalley_id",
            "farmer_id": "id",
            "farmer_name": "name__icontains",
        })

        serializer = DeputyFarmerListSerializer(farmers.distinct(), many=True)

        return Response({
            "count": farmers.count(),
            "filters": filters,
            "farmers": serializer.data,
        })


class DeputyFarmerHistoryAPIView(DeputyScopeMixin, APIView):
    """Per-farmer harvest/sale/payment history, filtered and totalled by
    `DeputyFarmerHistorySerializer`."""

    permission_classes = [IsDeputyManager]

    def get(self, request):
        farmers = CustomUser.objects.filter(
            user_type="farmer", is_active=True, farmer_profile__sunvalley__in=self.get_sunvalleys(request)
        ).select_related("farmer_profile").distinct()

        qp = request.query_params
        farmers, _ = _filter_by_params(farmers, qp, {
            "farmer_id": "id",
            "sunvalley_id": "farmer_profile__sunvalley_id",
        })

        serializer = DeputyFarmerHistorySerializer(
            farmers, many=True, context={"request": request}
        )
        results = [row for row in serializer.data if row["history"]]

        return Response({
            "filters": {
                param: qp.get(param)
                for param in ("farmer_id", "sunvalley_id", "trader_id", "crop_id", "start_date", "end_date")
            },
            "count": len(results),
            "results": results,
        }, status=status.HTTP_200_OK)


class DeputySunValleyFarmersAPIView(APIView):
    """
    GET deputy-manager/sunvalley-farmers/  the secretary's farmer list, across the deputy manager's SunValleys:
    same rows as sunvalley/secretary/farmers/ (registered_by_secretary, status pending_first_login /
    active / inactive, lock, crop_count, masked Aadhaar ...) plus sunvalley_id / sunvalley_name.

    ?status=pending|active|inactive|all (default: active + pending), ?q=<name / phone>,
    ?sunvalley_id= / ?sunvalley_ids=1,2
    """

    permission_classes = [IsDeputyManager]

    def get(self, request):
        deputy = get_deputy_manager_safe(request.user)
        if deputy is None:
            return deputy_not_found_response()
        params = request.query_params
        try:
            sunvalleys = scoped_sunvalleys(deputy, params)
        except ValueError:
            raw = params.get("sunvalley_id") or params.get("sunvalley_ids")
            return Response({"error": _("Invalid SunValley id: %(value)s") % {"value": raw}}, status=status.HTTP_400_BAD_REQUEST)
        if sunvalleys is None:
            return sunvalley_forbidden_response()

        farmers = (
            CustomUser.objects.filter(user_type=CustomUser.FARMER, farmer_profile__sunvalley__in=sunvalleys)
            .select_related("farmer_profile", "farmer_profile__sunvalley")
            .annotate(crop_count=Count("crop", distinct=True))
            .filter(FARMER_STATUS_FILTERS.get(params.get("status"), DEFAULT_FARMER_STATUS))
            .order_by("farmer_profile__sunvalley__name", "name")
        )
        q = params.get("q")
        if q:
            farmers = farmers.filter(
                Q(name__icontains=q) | Q(phone_number__icontains=q)
            )

        rows = []
        for farmer in farmers:
            row = secretary_farmer_row(farmer)
            profile = farmer.farmer_profile
            row["sunvalley_id"] = profile.sunvalley_id
            row["sunvalley_name"] = profile.sunvalley.name if profile.sunvalley_id else None
            rows.append(row)
        return Response(rows)
