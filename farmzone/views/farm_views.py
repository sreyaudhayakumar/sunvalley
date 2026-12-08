"""Farms and the polygon area calculator."""
from django.utils.translation import gettext as _
import logging
from rest_framework import viewsets, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response
from django.contrib.gis.geos import GEOSGeometry
from django.contrib.gis.db.models.functions import Area
from django.core.exceptions import PermissionDenied
import json
from farmzone.models import Farm, WeatherData, calculate_area_hectares
from farmzone.serializers import (
    FarmSerializer,
    farmGeoserializer,
    FarmDashboardSerializer,
    SoilDataSerializer,
    WeatherDataSerializer,
)
from farmzone.services.external_data import fetch_soil_data, fetch_weather_data_for_farm, fetch_satellite_data
from django.utils import timezone
from accounts.utils import get_effective_farmer

logger = logging.getLogger(__name__)


class FarmViewSet(viewsets.ModelViewSet):
    """api endpoint for managing farms."""
    queryset = Farm.objects.all()
    serializer_class = FarmSerializer
    permission_classes = [IsAuthenticated]
    
    
    def get_queryset(self):
        user = get_effective_farmer(self.request)
        qs = Farm.objects.all()

        if not user.is_staff:
            qs = qs.filter(owner=user)

        return qs.prefetch_related(
            "zones",
            "zones__subzones",
            "zones__crops"
        ).annotate(area_m2=Area("boundary"))
    
    def get_serializer_class(self):
        """Return appropriate serializer class based on action."""
        if self.action == 'geo_json':
            return farmGeoserializer
        elif self.action == 'dashboard':
            return FarmDashboardSerializer
        return  FarmSerializer

    @action(detail=False, methods=['get'], url_path='my-farms')
    def my_farms(self, request):
        farms = Farm.objects.filter(owner=get_effective_farmer(request)).annotate(area_m2=Area("boundary"))
        today = timezone.localdate()

        for farm in farms:
            latest = WeatherData.objects.filter(
                farm=farm,
                date__gte=today
            ).order_by("-date").first()

            if not latest or latest.created_at.date() < today:
                try:
                    WeatherData.objects.filter(
                        farm=farm,
                        date__lt=today
                    ).delete()

                    fetch_weather_data_for_farm(farm)
                except Exception as e:
                    logger.warning("Weather refresh failed for farm %s: %s", farm.id, e)

        serializer = FarmSerializer(farms, many=True)
        return Response(serializer.data)



    @action(detail=False, methods=['patch'], url_path='update-my-farm')
    def update_my_farm(self, request):
        """Update a farm belonging to the authenticated user using ?id=..."""
        farm_id = request.query_params.get("id")
        if not farm_id:
            return Response({"error": _("id query parameter is required")}, status=status.HTTP_400_BAD_REQUEST)

        try:
            user = get_effective_farmer(self.request)
            farm = Farm.objects.get(id=farm_id, owner=user)
        except Farm.DoesNotExist:
            return Response({"error": _("Farm not found or not owned by you")}, status=status.HTTP_404_NOT_FOUND)

        serializer = FarmSerializer(farm, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    @action(detail=True, methods=['get'])
    def geo_json(self, request, pk=None):
        """Return GeoJSON representation of the farm."""
        farm = self.get_object()
        serializer = self.get_serializer(farm)
        return Response(serializer.data)
    
    @action(detail=True, methods=['get'])
    def dashboard(self, request, pk=None):
        """Return all data needed for farm dashboard"""
        farm = self.get_object()
        serializer = self.get_serializer(farm)
        return Response(serializer.data)
    
    @action(detail=True, methods=['post'])
    def upload_boundary(self, request, pk=None):
        """Upload and update farm boundary from GeoJSON."""
        farm = self.get_object()
        try:
            geojson = request.data.get('geojson')
            if not geojson:
                return Response({'error':_('GeoJSON data is required')}, status=status.HTTP_400_BAD_REQUEST)
            
            #convert GeoJSON to multipolygon
            geometry = GEOSGeometry(json.dumps(geojson))
            if geometry.geom_type != 'MultiPolygon':
                if geometry.geom_type == 'Polygon':
                    #convert polygon to multipolygon
                    geometry = GEOSGeometry(f'MULTIPOLYGON((({geometry.wkt})))')
                else:
                    return Response({'error':_("unsupported geometry type: %(geometry_geom_type)s") % {"geometry_geom_type": geometry.geom_type}},
                                    status=status.HTTP_400_BAD_REQUEST)
            
            farm.boundary = geometry
            farm.save()
            return Response(FarmSerializer(farm).data)
        except Exception as e:
            return Response({'error':str(e)}, status=status.HTTP_400_BAD_REQUEST)
        
    @action(detail=True, methods=['post'])
    def fetch_environmental_data(self, request, pk=None):
        """Fetch soil, weather, and satellite data for a farm."""
        farm = self.get_object()
        try:
            soil_data = fetch_soil_data(farm)  # This loops through zones
            weather_data = fetch_weather_data_for_farm(farm)
            satellite_image = fetch_satellite_data(farm)

            return Response({
                'soil_data': [SoilDataSerializer(obj).data for obj in soil_data],
                'weather_data': WeatherDataSerializer(weather_data, many=True).data,
                'satellite_image': satellite_image  # Return image path
            })
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
    #--- weather section to refresh on retrieve ---  
    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["request"] = self.request
        return context

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        today = timezone.localdate()

        latest = WeatherData.objects.filter(
            farm=instance,
            date__gte=today
        ).order_by("-date").first()

        if not latest or latest.created_at.date() < today:
            try:
                WeatherData.objects.filter(
                    farm=instance,
                    date__lt=today
                ).delete()

                fetch_weather_data_for_farm(instance)
            except Exception as e:
                logger.warning("Weather refresh failed for farm %s: %s", instance.id, e)

        serializer = self.get_serializer(instance)
        return Response(serializer.data)
    def perform_create(self, serializer):
        from django.core.exceptions import PermissionDenied

        user = self.request.user
        effective_user = get_effective_farmer(self.request)

        # 🚫 If SunValley Admin → must pass header
        if user.user_type == "sunvalley_admin":
            farmer_id = self.request.headers.get("X-FARMER-ID")
            if not farmer_id:
                raise PermissionDenied(_("X-FARMER-ID header is required"))

        # Save using effective farmer
        serializer.save(owner=effective_user)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def calculate_area_view(request):
    """
    Accepts GeoJSON (Polygon or MultiPolygon)
    and returns calculated area_value + area_unit.
    Works for both Farm and Zone.
    """
    try:
        geojson = request.data.get("geojson")
        if not geojson:
            return Response({"error": _("GeoJSON data is required")}, status=400)

        # Convert input to GEOSGeometry with SRID=4326
        geometry = GEOSGeometry(json.dumps(geojson), srid=4326)

        if geometry.geom_type not in ["Polygon", "MultiPolygon"]:
            return Response({"error": _("Unsupported geometry type: %(geometry_geom_type)s") % {"geometry_geom_type": geometry.geom_type}}, status=400)

        # Calculate area in hectares
        area_ha = calculate_area_hectares(geometry)

        return Response({
            "coordinates": geojson.get("coordinates"),
            "area_value": round(area_ha, 2),
            "area_unit": "hectare"
        })
    except Exception as e:
        return Response({"error": str(e)}, status=400)
