"""
Recorded responses for every /api/v1/organizations/ endpoint (see common_testing/snapshot.py).
An organization admin with one farmer who has a farm, zone, sub-zone and crop plan
(common_testing.fixtures.build_farm_world). The same screens are open to the SunValley
secretary and to deputy managers, scoped to their SunValley(s). Clock frozen, network blocked.
"""
import datetime

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import CustomUser
from common_testing.fixtures import block_network, build_farm_world, build_sunvalley_world, freeze_time, make_user
from common_testing.snapshot import SnapshotMixin
from harvest.models import Harvest, HarvestCrop
from sunvalley_secretary.models import DeputyManagerProfile

API = "/api/v1/organizations/"
READS = ("admin-profile/", "dashboard/", "dashboard-map/", "dashboard-summary/",
         "dashboard/crop-distribution/", "farmers-list/", "farmer-progress/")


def slug(path):
    return path.strip("/").replace("/", "_").replace("-", "_")


class OrganizationSnapshotTests(SnapshotMixin, TestCase):
    def setUp(self):
        freeze_time(self)
        block_network(self)
        self.w = build_farm_world(build_sunvalley_world())
        # Farmer one booked a harvest 3 days ago (ACTIVE). Farmer two (same SunValley, not in the
        # organization, so only the secretary / deputy see them) has no booking (INACTIVE).
        booking = Harvest.objects.create(farmer=self.w.farmer, sunvalley=self.w.sunvalley,
                                         harvest_date=datetime.date(2026, 1, 17))
        HarvestCrop.objects.create(harvest=booking, crop=self.w.crop, expected_quantity=50, grade="A")
        self.deputy = make_user("+919822000030", "Deputy", CustomUser.DEPUTY_MANAGER)
        DeputyManagerProfile.objects.create(user=self.deputy).sunvalleys.add(self.w.sunvalley)

    def client_for(self, user=None):
        client = APIClient(raise_request_exception=False)
        if user is not None:
            client.force_authenticate(user)
        return client

    def test_reads(self):
        admin = self.client_for(self.w.org_admin)
        for path in READS:
            self.assert_snapshot(slug(path), admin.get(API + path))
        self.assert_snapshot("farmer_detail", admin.get(API + f"farmers/{self.w.farmer.id}/"))
        self.assert_snapshot("farmer_detail_not_in_org", admin.get(API + f"farmers/{self.w.farmer2.id}/"))
        self.assert_snapshot("farmer_detail_missing", admin.get(API + "farmers/999999/"))

    def test_progress_filters(self):
        admin, w = self.client_for(self.w.org_admin), self.w
        filters = {
            "phase_vegetative": {"phase": "Vegetative"},
            "phase_harvesting": {"phase": "harvesting"},
            "crop": {"crop_id": w.crop.id},
            "zone": {"zone_id": str(w.zone.id)},
            "subzone": {"subzone_id": str(w.subzone.id)},
            "status_active": {"status": "ACTIVE"},
            "status_inactive": {"status": "INACTIVE"},
        }
        for name, params in filters.items():
            self.assert_snapshot(f"progress__{name}", admin.get(API + "farmer-progress/", params))

    def test_access(self):
        for who, user in (("anon", None), ("farmer", self.w.farmer), ("secretary", self.w.admin), ("deputy", self.deputy)):
            client = self.client_for(user)
            for path in READS:
                self.assert_snapshot(f"access_{who}_{slug(path)}", client.get(API + path))
            self.assert_snapshot(f"access_{who}_farmer_detail", client.get(API + f"farmers/{self.w.farmer.id}/"))

    def test_deputy_sunvalley_filter(self):
        deputy = self.client_for(self.deputy)
        self.assert_snapshot("deputy_progress_by_sunvalley", deputy.get(API + "farmer-progress/", {"sunvalley_id": self.w.sunvalley.id}))
        self.assert_snapshot("deputy_progress_other_sunvalley", deputy.get(API + "farmer-progress/", {"sunvalley_id": self.w.other_sunvalley.id}))
        # farmer two is in the deputy's SunValley but not in the organization
        self.assert_snapshot("deputy_farmer2_detail", deputy.get(API + f"farmers/{self.w.farmer2.id}/"))
