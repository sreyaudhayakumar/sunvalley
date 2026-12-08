"""Zones, sub-zones and zone types."""
from django.utils.translation import gettext as _
from rest_framework import viewsets, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.decorators import action, permission_classes
from rest_framework.response import Response
from django.contrib.gis.geos import GEOSGeometry
from django.core.exceptions import PermissionDenied
import json
from farmzone.models import Farm, Zone, ZoneType
from farmzone.serializers import (
    ZoneSerializer,
    ZoneGeoSerializer,
    SubZoneSerializer,
    ZoneTypeSerializer,
    SoilDataSerializer,
)
from farmzone.services.external_data import fetch_soil_data_for_zone
from farmzone.models import SubZone
from accounts.utils import get_effective_farmer


class ZoneViewSet(viewsets.ModelViewSet):
    """API endpoint for managing zones"""
    queryset = Zone.objects.all()
    serializer_class = ZoneSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        qs = Zone.objects.all()

        farm_id = self.request.query_params.get("farm")
        if farm_id:
            qs = qs.filter(farm_id=farm_id)

        if not self.request.user.is_staff:
            user = get_effective_farmer(self.request)
            qs = qs.filter(farm__owner=user)

        return qs.prefetch_related("subzones", "crops")
    
    def get_serializer_class(self):
        """Return appropriate serializer class based on action."""
        if self.action == 'geo_json':
            return ZoneGeoSerializer
        return ZoneSerializer
    
    @action(detail=True, methods=['get'])
    def geo_json(self, request, pk=None):
        """Return GeoJSON representation of the zone."""
        zone = self.get_object()
        serializer = self.get_serializer(zone)
        return Response(serializer.data)
    
    @action(detail=True, methods=['post'])
    def upload_boundary(self, request, pk=None):
        """Upload and update zone boundary from GeoJSON."""
        zone = self.get_object()
        try:
            geojson = request.data.get('geojson')
            if not geojson:
                return Response({'error':_('GeoJSON data is required')},status=status.HTTP_400_BAD_REQUEST)
            
            #convert GeoJSON to polygon
            geometry = GEOSGeometry(json.dumps(geojson))
            if geometry.geom_type != 'Polygon':
                return Response({'error':_("Unsupported geometry type: %(geometry_geom_type)s. Expected Polygon.") % {"geometry_geom_type": geometry.geom_type}},
                                status=status.HTTP_400_BAD_REQUEST)
                
            zone.boundary = geometry
            zone.save()
            return Response(ZoneSerializer(zone).data)
            
        except Exception as e:
            return Response({'error':str(e)}, status=status.HTTP_400_BAD_REQUEST)
        
    @action(detail=True, methods=['post'])
    def fetch_soil_data(self, request, pk=None):
        """Fetch soil data for this zone using SoilGrids API."""
        zone = self.get_object()
        try:
            soil_data = fetch_soil_data_for_zone(zone)
            return Response(SoilDataSerializer(soil_data).data)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
    def perform_create(self, serializer):

        user = self.request.user
        effective_user = get_effective_farmer(self.request)

        # 🚫 Admin must pass header
        if user.user_type == "sunvalley_admin":
            if not self.request.headers.get("X-FARMER-ID"):
                raise PermissionDenied(_("X-FARMER-ID header is required"))

        farm_id = self.request.data.get("farm")

        if not farm_id:
            raise PermissionDenied(_("Farm is required"))

        try:
            farm = Farm.objects.get(id=farm_id)
        except Farm.DoesNotExist:
            raise PermissionDenied(_("Invalid farm"))

        # 🚨 CRITICAL SECURITY CHECK
        if farm.owner != effective_user:
            raise PermissionDenied(_("You cannot add zone to this farm"))

        serializer.save()


class SubZoneViewSet(viewsets.ModelViewSet):
    queryset = SubZone.objects.all()
    serializer_class = SubZoneSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        qs = SubZone.objects.all()

        zone_id = self.request.query_params.get("zone")
        if zone_id:
            qs = qs.filter(zone_id=zone_id)

        if not self.request.user.is_staff:
            user = get_effective_farmer(self.request)
            qs = qs.filter(zone__farm__owner=user)

        return qs

    def create(self, request, *args, **kwargs):
        user = request.user
        effective_user = get_effective_farmer(request)

        # 🚫 SunValley Admin must pass header
        if user.user_type == "sunvalley_admin":
            if not request.headers.get("X-FARMER-ID"):
                raise PermissionDenied(_("X-FARMER-ID header is required"))

        zone_id = request.data.get("zone")
        boundary = request.data.get("boundary")

        if not zone_id or not boundary:
            return Response(
                {"error": _("zone and boundary are required")},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            zone = Zone.objects.get(id=zone_id)
        except Zone.DoesNotExist:
            raise PermissionDenied(_("Invalid zone"))

        # 🚨 CRITICAL: ownership check
        if zone.farm.owner != effective_user:
            raise PermissionDenied(_("You cannot add subzone to this zone"))

        # ✅ Geometry validation (your existing logic)
        geom = GEOSGeometry(json.dumps(boundary), srid=4326)

        if not zone.boundary.contains(geom):
            return Response(
                {"error": _("SubZone boundary must be fully inside Zone boundary")},
                status=status.HTTP_400_BAD_REQUEST
            )

        return super().create(request, *args, **kwargs)


class ZoneTypeViewSet(viewsets.ModelViewSet):
    """API endpoint for managing zone types."""
    queryset = ZoneType.objects.all()
    serializer_class = ZoneTypeSerializer
    permission_classes = [IsAuthenticated]
