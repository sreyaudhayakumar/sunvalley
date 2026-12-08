"""All farmzone views; urls.py registers them from `farmzone.views`."""

from .farm_views import FarmViewSet, calculate_area_view
from .zone_views import ZoneViewSet, SubZoneViewSet, ZoneTypeViewSet
from .soil_views import SoilTypeViewSet, SoilDataViewSet, SoilTestViewSet
from .weather_views import WeatherDataViewSet, SatelliteImageViewSet
from .api_key_views import ThirdPartyAPIKeyViewSet

__all__ = [
    "FarmViewSet",
    "calculate_area_view",
    "ZoneViewSet",
    "SubZoneViewSet",
    "ZoneTypeViewSet",
    "SoilTypeViewSet",
    "SoilDataViewSet",
    "SoilTestViewSet",
    "WeatherDataViewSet",
    "SatelliteImageViewSet",
    "ThirdPartyAPIKeyViewSet",
]
