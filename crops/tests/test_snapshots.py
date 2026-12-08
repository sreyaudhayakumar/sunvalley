"""
Recorded responses for every /api/v1/crops/ endpoint (see common_testing/snapshot.py):
master crops and varieties, default plans, farmer crops (register, edit, move to SunValley list,
delete), zone crops, user crop plans built from an Excel default plan, plan rows.
Files go to in-memory storage; clock frozen; network blocked.
"""
from django.core.files.base import ContentFile
from django.test import TestCase
from rest_framework.test import APIClient

from common_testing.fixtures import (
    block_network, build_farm_world, build_sunvalley_world, freeze_time, memory_storage, plan_excel,
)
from common_testing.snapshot import SnapshotMixin
from crops.models import CropMaster, DefaultCropPlan
from sunvalley_secretary.models import SunValleyCrop

API = "/api/v1/crops/"


class CropsSnapshotTests(SnapshotMixin, TestCase):
    def setUp(self):
        freeze_time(self)
        block_network(self)
        memory_storage(self)
        self.w = build_farm_world(build_sunvalley_world())
        self.tomato = CropMaster.objects.create(name="Tomato")
        self.list_tomato = SunValleyCrop.objects.create(sunvalley=self.w.sunvalley, crop_master=self.tomato, local_name="Thakkali")
        self.default_plan = DefaultCropPlan(name="Banana 12 months", crop_master=self.w.master, plan_type=self._plan_type())
        self.default_plan.plan_file.save("banana.xlsx", ContentFile(plan_excel().read()), save=True)

    @staticmethod
    def _plan_type():
        return DefaultCropPlan._meta.get_field("plan_type").choices[0][0]

    def client_for(self, user=None):
        client = APIClient(raise_request_exception=False)
        if user is not None:
            client.force_authenticate(user)
        return client

    def snap(self, name, response):
        self.assert_snapshot(name, response)
        return response

    def test_masters_and_varieties(self):
        f = self.client_for(self.w.farmer)
        self.snap("anon_master", self.client_for().get(API + "master-crop/"))
        self.snap("master_list", f.get(API + "master-crop/"))
        created = self.snap("master_create", f.post(API + "master-crop/", {"name": "Pepper"}, format="json"))
        self.snap("master_create_invalid", f.post(API + "master-crop/", {}, format="json"))
        mid = created.json().get("id", 0)
        self.snap("master_update", f.put(API + f"master-crop/{mid}/", {"name": "Black Pepper"}, format="json"))
        self.snap("master_update_missing", f.put(API + "master-crop/999999/", {"name": "x"}, format="json"))
        self.snap("varieties", f.get(API + "crop-varieties/"))
        self.snap("varieties_by_master", f.get(API + "crop-varieties/", {"crop_master_id": self.w.master.id}))
        self.snap("variety_create", f.post(API + "crop-varieties/", {"name": "Karimunda", "crop_master": mid}, format="json"))
        self.snap("variety_create_invalid", f.post(API + "crop-varieties/", {}, format="json"))
        self.snap("master_delete", f.delete(API + f"master-crop/{mid}/"))
        self.snap("default_plans", f.get(API + "default-crop-plans/"))
        self.snap("default_plans_filtered", f.get(
            API + "default-crop-plans/", {"crop_master_id": self.w.master.id, "plan_type": self._plan_type()}))
        self.snap("default_plans_other", f.get(API + "default-crop-plans/", {"crop_master_id": self.tomato.id}))

    def test_farmer_crops(self):
        f, w = self.client_for(self.w.farmer), self.w
        register = API + "farmer/crops/register/"
        self.snap("my_crops", f.get(API + "get-crop/"))
        self.snap("my_crops_filtered", f.get(API + "get-crop/", {"crop_id": f"{w.crop.id},999999"}))
        self.snap("sunvalley_crops", f.get(API + "farmer/sunvalley-crops/"))
        self.snap("register_from_list", f.post(register, {"sunvalley_crop": self.list_tomato.id}, format="json"))
        self.snap("register_from_list_again", f.post(register, {"sunvalley_crop": self.list_tomato.id}, format="json"))
        self.snap("register_other", f.post(
            register, {"master_crop": w.master.id, "variety": w.variety.id, "crop_name": "My Nendran"}, format="json"))
        self.snap("register_empty", f.post(register, {}, format="json"))
        self.snap("register_bad_color", f.post(register, {"master_crop": self.tomato.id, "color": "red"}, format="json"))
        created = self.snap("create_crop", f.post(
            API + "get-crop/", {"crop_name": "Ginger patch", "master_crop": self.tomato.id}, format="json"))
        cid = created.json().get("id", 0)
        self.snap("patch_crop", f.patch(API + f"crop/{cid}/", {"crop_name": "Ginger patch 2", "color": "#00FF00"}, format="json"))
        self.snap("put_crop", f.put(API + f"crop/{cid}/", {"crop_name": "Ginger patch 3"}, format="json"))
        self.snap("move_to_list_bad", f.patch(API + f"crop/{cid}/", {"sunvalley_crop": 999999}, format="json"))
        self.snap("move_to_list", f.patch(API + f"crop/{cid}/", {"sunvalley_crop": self.list_tomato.id}, format="json"))
        self.snap("patch_missing", f.patch(API + "crop/999999/", {"crop_name": "x"}, format="json"))
        self.snap("delete_crop", f.delete(API + f"crop/{cid}/"))
        self.snap("delete_missing", f.delete(API + "crop/999999/"))
        self.snap("zone_crops", f.get(API + "zone-crops/", {"zone_id": str(w.zone.id)}))
        self.snap("zone_crops_no_zone", f.get(API + "zone-crops/"))
        sec = self.client_for(w.admin)
        self.snap("secretary_crops_for_farmer", sec.get(API + "get-crop/", HTTP_X_FARMER_ID=str(w.farmer.id)))
        self.snap("secretary_crops_no_header", sec.get(API + "get-crop/"))
        self.snap("other_farmer_patch", self.client_for(w.farmer2).patch(
            API + f"crop/{w.crop.id}/", {"crop_name": "x"}, format="json"))

    def test_crop_plans(self):
        f, w = self.client_for(self.w.farmer), self.w
        zone = str(w.zone.id)
        self.snap("plans", f.get(API + "user-crop-plan/"))
        self.snap("plan_create_no_source", f.post(
            API + "user-crop-plan/", {"crop": w.crop.id, "zone": zone, "start_date": "2026-01-01"}, format="json"))
        created = self.snap("plan_create_default", f.post(API + "user-crop-plan/", {
            "crop": w.crop.id, "zone": zone, "subzone": str(w.subzone.id),
            "default_plan_id": self.default_plan.id, "start_date": "2026-01-10"}, format="json"))
        self.snap("plan_create_upload", f.post(API + "user-crop-plan/", {
            "crop": w.crop.id, "zone": zone, "start_date": "2026-01-12", "crop_plan": plan_excel()}, format="multipart"))
        self.snap("plan_create_other_farmers_crop", self.client_for(w.farmer2).post(API + "user-crop-plan/", {
            "crop": w.crop.id, "zone": zone, "default_plan_id": self.default_plan.id, "start_date": "2026-01-10"},
            format="json"))
        self.snap("plans_after", f.get(API + "user-crop-plan/"))
        pid = created.json().get("id", 0)
        rows_params = {"zone_id": zone, "crop_id": w.crop.id}
        self.snap("rows", f.get(API + "cropplan-row-create/", rows_params))
        self.snap("rows_no_params", f.get(API + "cropplan-row-create/"))
        self.snap("row_create", f.post(API + "cropplan-row-create/", {
            "user_crop_plan": pid, "date": "2026-01-25", "day": 15, "stage": "Vegetative", "action": "Irrigate"},
            format="json"))
        self.snap("row_create_invalid", f.post(API + "cropplan-row-create/", {}, format="json"))
        url = API + "cropplan-row-update/"
        self.snap("row_update_no_plan", f.patch(url, {"action": "x"}, format="json"))
        self.snap("row_update_by_day", f.patch(url + f"?user_crop_plan_id={pid}&day=10", {"action": "Apply compost"}, format="json"))
        self.snap("row_update_by_number", f.patch(url + f"?user_crop_plan_id={pid}&row_number=1", {"stage": "Planted"}, format="json"))
        self.snap("row_update_by_date", f.patch(url + f"?user_crop_plan_id={pid}&date=2026-02-09", {"action": "Harvest now"}, format="json"))
        self.snap("row_update_missing_row", f.patch(url + f"?user_crop_plan_id={pid}&day=999", {"action": "x"}, format="json"))
        self.snap("row_update_other_farmer", self.client_for(w.farmer2).patch(
            url + f"?user_crop_plan_id={pid}&day=10", {"action": "x"}, format="json"))
        self.snap("rows_after", f.get(API + "cropplan-row-create/", rows_params))
        self.snap("plan_delete_other_farmer", self.client_for(w.farmer2).delete(API + f"user-crop-plan/{pid}/"))
        self.snap("plan_delete", f.delete(API + f"user-crop-plan/{pid}/"))
        self.snap("plan_delete_missing", f.delete(API + "user-crop-plan/999999/"))
