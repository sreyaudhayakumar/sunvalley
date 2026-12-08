"""Farmer lists for the secretary and deputy managers."""
from rest_framework import status
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.models import CustomUser
from sunvalley_secretary.serializers import MySunValleyFarmerSerializer
from sunvalley_secretary.services import farmer_directory, group_service

from .base import NOT_SUNVALLEY_ADMIN, error_response


class MySunValleyFarmersView(ListAPIView):
    """
    GET my-farmers/
    Active farmers of the secretary's SunValley.
    """

    permission_classes = [IsAuthenticated]
    serializer_class = MySunValleyFarmerSerializer

    def get_queryset(self):
        sunvalley = group_service.secretary_sunvalley(self.request.user)
        if sunvalley is None:
            return CustomUser.objects.none()
        return farmer_directory.active_farmers_of([sunvalley])

    def list(self, request, *args, **kwargs):
        sunvalley = group_service.secretary_sunvalley(request.user)
        if sunvalley is None:
            return error_response(NOT_SUNVALLEY_ADMIN, status.HTTP_403_FORBIDDEN)

        farmers = self.get_queryset()
        data = self.get_serializer(farmer_directory.with_farmer_details(farmers), many=True).data
        return Response({
            "sunvalley_id": sunvalley.id,
            "sunvalley_name": sunvalley.name,
            "total_farmers": len(data),
            "farmers": data,
        })


class _ManagerFarmersView(ListAPIView):
    """Active farmers of every SunValley assigned to the logged-in manager (empty list for others)."""

    permission_classes = [IsAuthenticated]
    serializer_class = MySunValleyFarmerSerializer
    profile_attr = None  # e.g. "deputy_manager"

    def get_queryset(self):
        profile = getattr(self.request.user, self.profile_attr, None)
        if profile is None:
            return CustomUser.objects.none()
        farmers = farmer_directory.active_farmers_of(profile.sunvalleys.all()).distinct()
        return farmer_directory.with_farmer_details(farmers)


class MyDeputyManagerFarmersView(_ManagerFarmersView):
    """GET my-deputy-farmers/"""

    profile_attr = "deputy_manager"

