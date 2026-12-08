"""Weather data and satellite images."""
from django.utils.translation import gettext as _
from rest_framework import viewsets, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.decorators import action, permission_classes
from rest_framework.response import Response
from farmzone.models import Farm, WeatherData, SatelliteImage
from farmzone.serializers import WeatherDataSerializer, SatelliteImageSerializer
from farmzone.services.external_data import fetch_weather_data_for_farm, fetch_satellite_data
from accounts.utils import get_effective_farmer


class WeatherDataViewSet(viewsets.ModelViewSet):
    """API endpoint for managing weather data."""
    queryset = WeatherData.objects.all()
    serializer_class = WeatherDataSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        """Filter weather data by farm if specified."""
        queryset = WeatherData.objects.all()
        farm_id = self.request.query_params.get('farm', None)
        
        if farm_id:
            queryset = queryset.filter(farm_id=farm_id)
        
        # Check if user has access to the farm
        user = get_effective_farmer(self.request)
        if not user.is_staff:
            queryset = queryset.filter(farm__owner=user)
        
        start_date = self.request.query_params.get('start_date', None)
        end_date = self.request.query_params.get('end_date', None)
        
        if start_date:
            queryset = queryset.filter(date__gte=start_date)
        if end_date:
            queryset = queryset.filter(date__lte=end_date)
        
        return queryset
    
    @action(detail=False, methods=['post'])
    def fetch_weather(self, request):
        farm_id = request.data.get('farm_id')
        if not farm_id:
            return Response({'error': _('Farm ID is required')}, status=status.HTTP_400_BAD_REQUEST)

        try:
            farm = Farm.objects.get(id=farm_id)
            weather_objs = fetch_weather_data_for_farm(farm)

            return Response({
                'forecast': WeatherDataSerializer(weather_objs, many=True).data
            })

        except Farm.DoesNotExist:
            return Response({'error': _('Farm not found')}, status=status.HTTP_404_NOT_FOUND)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


class SatelliteImageViewSet(viewsets.ModelViewSet):
    """API endpoint for managing satellite images."""
    queryset = SatelliteImage.objects.all()
    serializer_class = SatelliteImageSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        """Filter satellite images by farm and date range."""
        queryset = SatelliteImage.objects.all()
        farm_id = self.request.query_params.get('farm')
        start_date = self.request.query_params.get('start_date')
        end_date = self.request.query_params.get('end_date')

        if farm_id:
            queryset = queryset.filter(farm_id=farm_id)
        if start_date:
            queryset = queryset.filter(image_date__gte=start_date)
        if end_date:
            queryset = queryset.filter(image_date__lte=end_date)

        return queryset

    @action(detail=False, methods=['post'])
    def fetch_satellite_imagery(self, request):
        farm_id = request.data.get('farm_id')
        if not farm_id:
            return Response({'error': _('Farm ID is required')}, status=400)

        try:
            farm = Farm.objects.get(id=farm_id)
            image_path = fetch_satellite_data(farm)
            return Response({'message': _('Image fetched'), 'image_path': image_path})
        except Farm.DoesNotExist:
            return Response({'error': _('Farm not found')}, status=404)
        except Exception as e:
            return Response({'error': str(e)}, status=500)
