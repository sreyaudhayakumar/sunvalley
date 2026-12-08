"""Farm and the area helper shared by farms, zones and sub-zones."""
import logging
from django.contrib.gis.db import models
from django.conf import settings
import uuid
from shapely.geometry import shape, Polygon
from shapely.validation import make_valid
from pyproj import Geod, CRS, Transformer
import json

logger = logging.getLogger(__name__)


AREA_UNITS = [
        ("hectare", "Hectare"),
        ("acre", "Acre"),
        ("cent", "Cent"),
    ]


def calculate_area_hectares(geometry):
    """
    Calculate farm area in hectares.
    - Uses local UTM projection for small parcels (< 10 ha)
    - Uses geodesic method (WGS84 ellipsoid) for larger parcels
    """
    geod = Geod(ellps="WGS84")

    # Convert GEOSGeometry → Shapely
    shapely_geom = shape(json.loads(geometry.geojson))
    shapely_geom = make_valid(shapely_geom)

    # --- Step 1: Geodesic area (always safe globally)
    geod_area, _ = geod.geometry_area_perimeter(shapely_geom)
    geod_area_ha = abs(geod_area) / 10000

    # --- Step 2: UTM-based area (better for small parcels)
    centroid = shapely_geom.centroid
    lon, lat = centroid.x, centroid.y

    # Pick UTM zone dynamically
    utm_zone = (int((lon + 180) / 6) % 60) + 1
    utm_crs = CRS.from_proj4(f"+proj=utm +zone={utm_zone} +datum=WGS84 +units=m +no_defs")
    wgs84 = CRS.from_epsg(4326)

    transformer = Transformer.from_crs(wgs84, utm_crs, always_xy=True)

    def transform_coords(coords):
        return [transformer.transform(x, y) for x, y in coords]

    if shapely_geom.geom_type == "Polygon":
        exterior = transform_coords(shapely_geom.exterior.coords)
        interiors = [transform_coords(ring.coords) for ring in shapely_geom.interiors]
        utm_poly = Polygon(exterior, interiors)
        utm_area_ha = abs(utm_poly.area) / 10000
    elif shapely_geom.geom_type == "MultiPolygon":
        utm_area_ha = 0
        for poly in shapely_geom.geoms:
            exterior = transform_coords(poly.exterior.coords)
            interiors = [transform_coords(ring.coords) for ring in poly.interiors]
            utm_poly = Polygon(exterior, interiors)
            utm_area_ha += abs(utm_poly.area) / 10000
    else:
        return geod_area_ha  # fallback

    # --- Decision: pick UTM for small parcels, geod for large
    if geod_area_ha < 10:  # threshold in hectares
        return utm_area_ha
    return geod_area_ha


class Farm(models.Model):
    """model representing a farm entity"""
    OWNERSHIP_TYPES = [
        ("owned", "Owned"),
        ("leased", "Leased"),
    ]
    DURATION_UNITS = [
        ("months", "Months"),
        ("years", "Years"),
    ]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True,null=True)
    boundary = models.MultiPolygonField(srid=4326, geography=True)
    area_value = models.DecimalField(max_digits=25, decimal_places=2, blank=True, null=True)
    area_unit = models.CharField(max_length=25, choices=AREA_UNITS, default="hectare")
    address = models.TextField(blank=True, null=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='farms')
    elevation = models.FloatField(blank=True,null=True)
    
    ownership_type = models.CharField(max_length=10, choices=OWNERSHIP_TYPES, null=False, blank=False)
    lease_cost = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True)
    lease_duration_value = models.PositiveIntegerField(blank=True, null=True)  # number
    lease_duration_unit = models.CharField(max_length=10, choices=DURATION_UNITS, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    
    
    def __str__(self):
        return self.name
    def save(self, *args, **kwargs):
        if self.boundary:
            try:
                if self.area_value is None:
                    self.area_value = calculate_area_hectares(self.boundary)
            except Exception as e:
                if self.area_value is None:
                    self.area_value = None
                logger.warning("Area calculation failed: %s", e)

    # clear lease fields if ownership is owned
        if self.ownership_type == "owned":
            self.lease_cost = None
            self.lease_duration_value = None
            self.lease_duration_unit = None

        super().save(*args, **kwargs)   
