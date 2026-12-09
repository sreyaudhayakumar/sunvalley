"""
Recorded responses for the /api/v1/farmzone/ endpoints (see common_testing/snapshot.py):
farms, zones and sub-zones with GeoJSON boundaries, zone types, soil, weather, satellite images,
third-party API keys and calculate-area. The network is blocked, so weather / satellite / soil
fetching records the code's offline path. Files go to memory; the clock ticks.
"""
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import CustomUser
from common_testing.fixtures import (
    block_network, build_farm_world, build_sunvalley_world, freeze_time, make_user, memory_storage, plan_excel,
)
from common_testing.snapshot import SnapshotMixin
from farmzone.models import SoilType

API = "/api/v1/farmzone/"


def polygon(x0, y0, size):
    ring = [[x0, y0], [x0 + size, y0], [x0 + size, y0 + size], [x0, y0 + size], [x0, y0]]
    return {"type": "Polygon", "coordinates": [ring]}


def multipolygon(x0, y0, size):
    return {"type": "MultiPolygon", "coordinates": [polygon(x0, y0, size)["coordinates"]]}


class FarmzoneSnapshotTests(SnapshotMixin, TestCase):
    def setUp(self):
        freeze_time(self, tick=True)
        block_network(self)
        memory_storage(self)
        self.w = build_farm_world(build_sunvalley_world())
        self.staff = make_user("+919888000001", "Staff", CustomUser.SUNVALLEY_ADMIN, is_staff=True)
        self.soil_type = SoilType.objects.create(name="Laterite")

    def client_for(self, user=None):
        client = APIClient(raise_request_exception=False)
        if user is not None:
            client.force_authenticate(user)
        return client

    def snap(self, name, response):
        self.assert_snapshot(name, response)
        return response

    def test_farms(self):
        f, w = self.client_for(self.w.farmer), self.w
        fid = str(w.farm.id)
        self.snap("farms", f.get(API + "farms/"))
        self.snap("my_farms", f.get(API + "farms/my-farms/"))
        self.snap("farm_detail", f.get(API + f"farms/{fid}/"))
        self.snap("farm_dashboard", f.get(API + f"farms/{fid}/dashboard/"))
        self.snap("farm_geo_json", f.get(API + f"farms/{fid}/geo_json/"))
        self.snap("farm_create_invalid", f.post(API + "farms/", {}, format="json"))
        created = self.snap("farm_create", f.post(API + "farms/", {
            "name": "Hill Farm", "boundary": multipolygon(76.40, 10.10, 0.004), "ownership_type": "leased",
            "lease_cost": "5000.00", "lease_duration_value": 2, "lease_duration_unit": "years", "address": "Palakkad"},
            format="json"))
        new_id = created.json().get("id", "x")
        self.snap("farm_patch", f.patch(API + f"farms/{new_id}/", {"ownership_type": "owned"}, format="json"))
        self.snap("update_my_farm_no_id", f.patch(API + "farms/update-my-farm/", {"name": "x"}, format="json"))
        self.snap("update_my_farm", f.patch(API + f"farms/update-my-farm/?id={new_id}", {"name": "Hill Farm 2"}, format="json"))
        self.snap("farm_upload_boundary", f.post(API + f"farms/{new_id}/upload_boundary/", {"geojson": multipolygon(76.40, 10.10, 0.005)}, format="json"))
        self.snap("farm_upload_boundary_empty", f.post(API + f"farms/{new_id}/upload_boundary/", {}, format="json"))
        self.snap("farm_fetch_env", f.post(API + f"farms/{fid}/fetch_environmental_data/"))
        self.snap("farm_other_farmer", self.client_for(w.farmer2).get(API + f"farms/{fid}/"))
        self.snap("farm_secretary_header", self.client_for(w.admin).get(API + "farms/", HTTP_X_FARMER_ID=str(w.farmer.id)))
        self.snap("farm_secretary_no_header", self.client_for(w.admin).get(API + "farms/"))
        self.snap("farms_anon", self.client_for().get(API + "farms/"))
        self.snap("farm_delete", f.delete(API + f"farms/{new_id}/"))
        self.snap("calc_area_empty", f.post(API + "calculate-area/", {}, format="json"))
        self.snap("calc_area_polygon", f.post(API + "calculate-area/", {"geojson": polygon(76.30, 10.00, 0.01)}, format="json"))
        self.snap("calc_area_point", f.post(API + "calculate-area/", {"geojson": {"type": "Point", "coordinates": [76.3, 10.0]}}, format="json"))

    def test_zones_and_subzones(self):
        f, w = self.client_for(self.w.farmer), self.w
        zid = str(w.zone.id)
        self.snap("zones", f.get(API + "zones/"))
        self.snap("zone_detail", f.get(API + f"zones/{zid}/"))
        self.snap("zone_geo_json", f.get(API + f"zones/{zid}/geo_json/"))
        self.snap("zone_fetch_soil", f.post(API + f"zones/{zid}/fetch_soil_data/"))
        self.snap("zone_create_invalid", f.post(API + "zones/", {}, format="json"))
        created = self.snap("zone_create", f.post(API + "zones/", {
            "name": "Zone 2", "farm": str(w.farm.id), "boundary": polygon(76.305, 10.00, 0.004), "crops": [w.crop.id]},
            format="json"))
        new_zone = created.json().get("id", "x")
        self.snap("zone_patch", f.patch(API + f"zones/{new_zone}/", {"description": "East side"}, format="json"))
        self.snap("zone_upload_boundary", f.post(API + f"zones/{new_zone}/upload_boundary/", {"geojson": polygon(76.305, 10.00, 0.003)}, format="json"))
        self.snap("zone_other_farmer", self.client_for(w.farmer2).get(API + f"zones/{zid}/"))
        self.snap("subzones", f.get(API + "subzones/"))
        self.snap("subzone_detail", f.get(API + f"subzones/{w.subzone.id}/"))
        self.snap("subzone_create_missing", f.post(API + "subzones/", {}, format="json"))
        self.snap("subzone_create", f.post(API + "subzones/", {
            "name": "Sub 2", "zone": zid, "boundary": polygon(76.300, 10.005, 0.002), "crops": [w.crop.id]}, format="json"))
        self.snap("subzone_other_farmers_zone", self.client_for(w.farmer2).post(API + "subzones/", {
            "name": "Intruder", "zone": zid, "boundary": polygon(76.300, 10.005, 0.001)}, format="json"))
        self.snap("subzone_secretary_no_header", self.client_for(w.admin).post(API + "subzones/", {
            "name": "x", "zone": zid, "boundary": polygon(76.300, 10.005, 0.001)}, format="json"))
        self.snap("zone_delete", f.delete(API + f"zones/{new_zone}/"))
        self.snap("zone_types", f.get(API + "zone-types/"))
        self.snap("zone_type_create", f.post(API + "zone-types/", {"name": "Orchard", "description": "Fruit trees"}, format="json"))

    def test_soil_weather_keys(self):
        f, w = self.client_for(self.w.farmer), self.w
        self.snap("soil_types", f.get(API + "soil-types/"))
        self.snap("soil_type_create", f.post(API + "soil-types/", {"name": "Alluvial"}, format="json"))
        self.snap("soil_data", f.get(API + "soil-data/"))
        self.snap("soil_data_create", f.post(API + "soil-data/", {"zone": str(w.zone.id), "soil_type": self.soil_type.id}, format="json"))
        self.snap("soil_tests", f.get(API + "soil-tests/"))
        self.snap("soil_test_missing_file", f.post(API + "soil-tests/", {"zone": str(w.zone.id), "crop": w.crop.id}, format="multipart"))
        report = plan_excel()
        report.name = "soil-report.xlsx"
        self.snap("soil_test_upload", f.post(API + "soil-tests/", {"zone": str(w.zone.id), "crop": w.crop.id, "soil_test": report}, format="multipart"))
        self.snap("soil_tests_after", f.get(API + "soil-tests/"))
        self.snap("weather", f.get(API + "weather-data/"))
        self.snap("weather_fetch_missing", f.post(API + "weather-data/fetch_weather/", {}, format="json"))
        self.snap("weather_fetch", f.post(API + "weather-data/fetch_weather/", {"farm_id": str(w.farm.id)}, format="json"))
        self.snap("weather_create", f.post(API + "weather-data/", {"farm": str(w.farm.id), "date": "2026-01-20", "temperature": 30}, format="json"))
        self.snap("satellite", f.get(API + "satellite-images/"))
        self.snap("satellite_fetch_missing", f.post(API + "satellite-images/fetch_satellite_imagery/", {}, format="json"))
        self.snap("satellite_fetch", f.post(API + "satellite-images/fetch_satellite_imagery/", {"farm_id": str(w.farm.id)}, format="json"))
        self.snap("api_keys_farmer", f.get(API + "api-keys/"))
        staff = self.client_for(self.staff)
        self.snap("api_keys_staff", staff.get(API + "api-keys/"))
        created = self.snap("api_key_create", staff.post(API + "api-keys/", {
            "service_name": "openweather", "api_url": "https://api.example.test/", "api_key": "secret-key", "is_active": True},
            format="json"))
        kid = created.json().get("id", 0)
        self.snap("api_key_patch", staff.patch(API + f"api-keys/{kid}/", {"is_active": False, "api_key": "new-secret"}, format="json"))
        self.snap("api_key_detail", staff.get(API + f"api-keys/{kid}/"))

    def test_secretary_soil_test(self):
        """X-FARMER-ID: a secretary uploads a soil test for the farmer; a second upload is the farmer's duplicate."""
        w = self.w
        sec = self.client_for(w.admin)
        hdr = {"HTTP_X_FARMER_ID": str(w.farmer.id)}
        for name in ("sec_soil_test_upload", "sec_soil_test_duplicate"):
            report = plan_excel()
            report.name = "soil-report.xlsx"
            self.snap(name, sec.post(API + "soil-tests/", {"zone": str(w.zone.id), "crop": w.crop.id, "soil_test": report},
                                     format="multipart", **hdr))
