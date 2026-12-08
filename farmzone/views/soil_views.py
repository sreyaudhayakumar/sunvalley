"""Soil types, soil data and soil tests."""
from django.utils.translation import gettext as _
from rest_framework import viewsets, permissions
from rest_framework.permissions import IsAuthenticated
from rest_framework.decorators import permission_classes
from farmzone.models import SoilType, SoilData
from farmzone.serializers import SoilTypeSerializer, SoilDataSerializer
from farmzone.serializers import SoilTestSerializer
from farmzone.models import SoilTest
from rest_framework import serializers
from accounts.utils import get_effective_farmer


class SoilTypeViewSet(viewsets.ModelViewSet):
    """API endpoint for managing soil types."""
    queryset = SoilType.objects.all()
    serializer_class = SoilTypeSerializer
    permission_classes = [IsAuthenticated]


class SoilDataViewSet(viewsets.ModelViewSet):
    """API endpoint for managing soil data."""
    queryset = SoilData.objects.all()
    serializer_class = SoilDataSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        """Filter soil data by zone or farm if specified."""
        queryset = SoilData.objects.all()
        zone_id = self.request.query_params.get('zone', None)
        farm_id = self.request.query_params.get('farm', None)  
        
        if zone_id:
            queryset = queryset.filter(zone_id=zone_id)
        elif farm_id:
            queryset = queryset.filter(farm_id=farm_id)
            
        #check if user has access to farm
        user = get_effective_farmer(self.request)
        if not user.is_staff:
            queryset = queryset.filter(zone__farm__owner=user)
        
        return queryset


class SoilTestViewSet(viewsets.ModelViewSet):
    serializer_class = SoilTestSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = get_effective_farmer(self.request)
        return SoilTest.objects.filter(user=user)

    def perform_create(self, serializer):
        user = get_effective_farmer(self.request)
        zone = self.request.data.get("zone")
        crop = self.request.data.get("crop")
        user = get_effective_farmer(self.request)
        if SoilTest.objects.filter(user=user, zone=zone, crop=crop).exists():
            raise serializers.ValidationError(
                {"error": _("Soil test already exists for this user, zone and crop. Please delete it before uploading a new one.")}
            )

        serializer.save(user=user)

    def perform_update(self, serializer):
        user = get_effective_farmer(self.request)
        if serializer.instance.user != user:
            raise serializers.ValidationError({"error": _("You cannot update this soil test.")})
        serializer.save(user=user)

    def perform_destroy(self, instance):
        user = get_effective_farmer(self.request)
        if instance.user != user:
            raise serializers.ValidationError({"error": _("You cannot delete this soil test.")})
        instance.delete()
