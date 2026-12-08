from django.contrib import admin
from leaflet.admin import LeafletGeoAdmin

from .models import (
    Farm, Zone, SubZone, ZoneType, SoilType, SoilData, SoilTest,
    WeatherData, SatelliteImage, ThirdPartyAPIKey
)


def _crop_names(obj):
    return ", ".join(crop.crop_name or "-" for crop in obj.crops.all())


@admin.register(Farm)
class FarmAdmin(LeafletGeoAdmin):
    list_display = ('name', 'owner', 'area_value', 'area_unit', 'ownership_type', 'created_at')
    list_select_related = ('owner',)
    search_fields = ('name', 'owner__name', 'owner__phone_number')
    list_filter = ('ownership_type', 'area_unit', 'created_at')
    readonly_fields = ('area_value', 'area_unit', 'created_at', 'updated_at')
    autocomplete_fields = ('owner',)
    date_hierarchy = 'created_at'
    ordering = ('-created_at',)


@admin.register(Zone)
class ZoneAdmin(LeafletGeoAdmin):
    list_display = ('name', 'farm', 'get_crops', 'area_value', 'area_unit', 'active')
    list_select_related = ('farm',)
    search_fields = ('name', 'farm__name', 'farm__owner__name', 'farm__owner__phone_number')
    list_filter = ('active', 'created_at')
    readonly_fields = ('area_value', 'area_unit', 'created_at', 'updated_at')
    autocomplete_fields = ('farm', 'crops')

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('crops')

    @admin.display(description="Crops")
    def get_crops(self, obj):
        return _crop_names(obj)


@admin.register(SubZone)
class SubZoneAdmin(LeafletGeoAdmin):
    list_display = ('name', 'zone', 'farm_name', 'get_crops', 'area_value', 'area_unit', 'active')
    list_select_related = ('zone__farm',)
    search_fields = ('name', 'zone__name', 'zone__farm__name', 'zone__farm__owner__name', 'zone__farm__owner__phone_number')
    list_filter = ('active', 'created_at')
    readonly_fields = ('area_value', 'area_unit', 'created_at', 'updated_at')
    autocomplete_fields = ('zone', 'crops')

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('crops')

    @admin.display(description="Farm", ordering="zone__farm__name")
    def farm_name(self, obj):
        return obj.zone.farm.name if obj.zone and obj.zone.farm else "-"

    @admin.display(description="Crops")
    def get_crops(self, obj):
        return _crop_names(obj)


@admin.register(ZoneType)
class ZoneTypeAdmin(admin.ModelAdmin):
    list_display = ('name', 'description')
    search_fields = ('name',)


@admin.register(SoilType)
class SoilTypeAdmin(admin.ModelAdmin):
    list_display = ('name', 'texture', 'ph_min', 'ph_max', 'drainage_rate')
    search_fields = ('name', 'texture')


@admin.register(SoilData)
class SoilDataAdmin(admin.ModelAdmin):
    list_display = ('zone', 'soil_type', 'ph_value', 'nitrogen', 'phosphorus', 'potassium', 'created_at', 'data_source')
    list_select_related = ('zone', 'soil_type')
    search_fields = ('zone__name', 'zone__farm__name')
    list_filter = ('soil_type', 'data_source', 'created_at')
    autocomplete_fields = ('zone', 'soil_type')
    readonly_fields = ('created_at', 'updated_at')
    date_hierarchy = 'created_at'


@admin.register(SoilTest)
class SoilTestAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'zone', 'crop', 'soil_test', 'uploaded_at')
    list_select_related = ('user', 'zone', 'crop')
    list_filter = ('uploaded_at',)
    search_fields = ('user__name', 'user__phone_number', 'crop__crop_name', 'zone__name')
    autocomplete_fields = ('user', 'zone', 'crop')
    readonly_fields = ('uploaded_at',)
    date_hierarchy = 'uploaded_at'
    ordering = ('-uploaded_at',)


@admin.register(WeatherData)
class WeatherDataAdmin(admin.ModelAdmin):
    list_display = ('farm', 'date', 'temperature_min', 'temperature_max', 'humidity', 'precipitation', 'weather_main', 'data_source')
    list_select_related = ('farm',)
    search_fields = ('farm__name',)
    list_filter = ('date', 'data_source', 'weather_main')
    autocomplete_fields = ('farm',)
    readonly_fields = ('created_at', 'updated_at')
    date_hierarchy = 'date'
    ordering = ('-date',)


@admin.register(SatelliteImage)
class SatelliteImageAdmin(admin.ModelAdmin):
    list_display = ('farm', 'image_date', 'satellite_name', 'cloud_cover_percentage', 'ndvi_avg', 'evi_avg')
    list_select_related = ('farm',)
    search_fields = ('farm__name', 'satellite_name')
    list_filter = ('satellite_name', 'data_source')
    autocomplete_fields = ('farm',)
    readonly_fields = ('created_at', 'updated_at')


@admin.register(ThirdPartyAPIKey)
class ThirdPartyAPIKeyAdmin(admin.ModelAdmin):
    list_display = ('service_name', 'api_url', 'is_active', 'created_at', 'updated_at')
    search_fields = ('service_name',)
    list_filter = ('is_active', 'service_name')
    readonly_fields = ('created_at', 'updated_at')

    def get_exclude(self, request, obj=None):
        # The key can be entered when adding a service; it is never shown or changed afterwards.
        return ('api_key',) if obj else ()
