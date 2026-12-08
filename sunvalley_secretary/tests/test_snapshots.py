"""
Recorded responses for every /api/v1/sunvalley/ endpoint (see common_testing/snapshot.py):
SunValley list, secretary farmer register / edit / reset login, SunValley crop list,
farmer crops, booking cut-off, role assignment (secretary, deputy manager),
"my farmers" lists per role.
"""
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import CustomUser
from common_testing.fixtures import build_sunvalley_world, freeze_time, make_user
from common_testing.snapshot import SnapshotMixin
from crops.models import CropMaster
from sunvalley_secretary.models import DeputyManagerProfile

API = "/api/v1/sunvalley/"


class SunValleySnapshotTests(SnapshotMixin, TestCase):
    def setUp(self):
        freeze_time(self)
        self.w = build_sunvalley_world()
        self.staff = make_user("+919844000001", "Platform Staff", CustomUser.SUNVALLEY_ADMIN, is_staff=True)
        self.deputy = make_user("+919844000002", "Deputy", CustomUser.DEPUTY_MANAGER)
        DeputyManagerProfile.objects.create(user=self.deputy).sunvalleys.add(self.w.sunvalley)
        self.new_user = make_user("+919844000004", "New Person", CustomUser.DEPUTY_MANAGER)

    def client_for(self, user=None):
        client = APIClient(raise_request_exception=False)
        if user is not None:
            client.force_authenticate(user)
        return client

    def snap(self, name, response):
        self.assert_snapshot(name, response)
        return response

    def test_sunvalley(self):
        anon, sec, farmer = self.client_for(), self.client_for(self.w.admin), self.client_for(self.w.farmer)
        self.snap("anon_list", anon.get(API + "list/"))
        self.snap("list", sec.get(API + "list/"))
        self.snap("detail", sec.get(API + f"list/{self.w.sunvalley.id}/"))
        self.snap("detail_missing", sec.get(API + "list/999999/"))
        self.snap("create", self.client_for(self.staff).post(API + "list/", {"name": "New SunValley"}, format="json"))
        self.snap("create_by_farmer", farmer.post(API + "list/", {"name": "Farmer SunValley"}, format="json"))
        self.snap("my_sunvalley_secretary", sec.get(API + "my-sunvalley/"))
        self.snap("my_sunvalley_farmer", farmer.get(API + "my-sunvalley/"))

    def test_secretary_farmers(self):
        sec = self.client_for(self.w.admin)
        url = API + "secretary/farmers/"
        body = {"name": "Registered Farmer", "phone_number": "9844000050",
                "aadhar_number": "123412341234", "pan_number": "ABCDE1234F"}
        self.snap("farmers_list", sec.get(url))
        self.snap("farmer_register_missing", sec.post(url, {}, format="json"))
        self.snap("farmer_register_bad", sec.post(url, {**body, "phone_number": "12", "aadhar_number": "1", "pan_number": "x"}, format="json"))
        self.snap("farmer_register_taken_phone", sec.post(url, {**body, "phone_number": "9822000002"}, format="json"))
        self.snap("farmer_register_same_alternate", sec.post(url, {**body, "alternate_phone_number": "9844000050"}, format="json"))
        created = self.snap("farmer_register", sec.post(url, body, format="json"))
        fid = created.json()["id"]
        self.snap("farmers_list_after", sec.get(url))
        self.snap("farmer_detail", sec.get(url + f"{fid}/"))
        self.snap("farmer_detail_missing", sec.get(url + "999999/"))
        self.snap("farmer_patch", sec.patch(url + f"{fid}/", {"name": "Renamed Farmer", "alternate_phone_number": "9844000052"}, format="json"))
        self.snap("farmer_reset_login", sec.post(url + f"{fid}/reset-login/"))
        self.snap("farmer_reset_login_existing", sec.post(url + f"{self.w.farmer.id}/reset-login/"))
        self.snap("farmer_reset_missing", sec.post(url + "999999/reset-login/"))
        self.snap("farmer_delete", sec.delete(url + f"{fid}/"))
        self.snap("farmers_list_end", sec.get(url))
        self.snap("farmers_as_farmer", self.client_for(self.w.farmer).get(url))
        self.snap("farmers_as_other_secretary", self.client_for(self.w.other_admin).get(url + f"{self.w.farmer.id}/"))

    def test_secretary_crops_and_settings(self):
        sec = self.client_for(self.w.admin)
        tomato = CropMaster.objects.create(name="Tomato")
        self.snap("catalogue", sec.get(API + "secretary/crop-catalogue/"))
        self.snap("crops", sec.get(API + "secretary/crops/"))
        created = self.snap("crop_add", sec.post(API + "secretary/crops/", {"crop_master": tomato.id, "local_name": "Thakkali"}, format="json"))
        self.snap("crop_add_duplicate", sec.post(API + "secretary/crops/", {"crop_master": tomato.id, "local_name": "Thakkali"}, format="json"))
        self.snap("crop_add_invalid", sec.post(API + "secretary/crops/", {}, format="json"))
        cid = created.json().get("id", 0)
        self.snap("crop_detail", sec.get(API + f"secretary/crops/{cid}/"))
        self.snap("crop_patch", sec.patch(API + f"secretary/crops/{cid}/", {"local_name": "Thakkali 2", "is_active": False}, format="json"))
        self.snap("crops_after", sec.get(API + "secretary/crops/"))
        self.snap("farmer_crops", sec.get(API + "secretary/farmer-crops/"))
        self.snap("farmer_crop_detail", sec.get(API + f"secretary/farmer-crops/{self.w.crop.id}/"))
        self.snap("farmer_crop_patch", sec.patch(API + f"secretary/farmer-crops/{self.w.crop.id}/", {"sunvalley_crop": self.w.sunvalley_crop.id}, format="json"))
        self.snap("farmer_crop_missing", sec.get(API + "secretary/farmer-crops/999999/"))
        self.snap("crop_delete", sec.delete(API + f"secretary/crops/{cid}/"))
        self.snap("crop_delete_in_use", sec.delete(API + f"secretary/crops/{self.w.sunvalley_crop.id}/"))
        self.snap("booking_settings", sec.get(API + "secretary/booking-settings/"))
        self.snap("booking_settings_bad", sec.patch(API + "secretary/booking-settings/", {"booking_cutoff_time": "25:99"}, format="json"))
        self.snap("booking_settings_empty", sec.patch(API + "secretary/booking-settings/", {}, format="json"))
        self.snap("booking_settings_ok", sec.patch(API + "secretary/booking-settings/", {"booking_cutoff_time": "07:30"}, format="json"))
        self.snap("booking_settings_after", sec.get(API + "secretary/booking-settings/"))
        self.snap("settings_as_farmer", self.client_for(self.w.farmer).get(API + "secretary/booking-settings/"))

    def test_roles_and_my_farmers(self):
        staff, sec = self.client_for(self.staff), self.client_for(self.w.admin)
        self.snap("assign_admin_missing", staff.post(API + "assign-admin/", {}, format="json"))
        self.snap("assign_admin_bad_user", staff.post(API + "assign-admin/", {"user_id": 999999, "sunvalley_id": self.w.sunvalley.id}, format="json"))
        self.snap("assign_admin_by_secretary", sec.post(API + "assign-admin/", {"user_id": self.new_user.id, "sunvalley_id": self.w.sunvalley.id}, format="json"))
        self.snap("deputy_get_self", self.client_for(self.deputy).get(API + "assign-deputy-manager/"))
        self.snap("deputy_get_staff", staff.get(API + "assign-deputy-manager/"))
        self.snap("deputy_get_staff_by_sunvalley", staff.get(API + "assign-deputy-manager/", {"sunvalley_id": self.w.sunvalley.id}))
        self.snap("deputy_get_staff_by_user", staff.get(API + "assign-deputy-manager/", {"user_id": self.deputy.id}))
        self.snap("deputy_get_secretary", sec.get(API + "assign-deputy-manager/"))
        self.snap("deputy_assign", staff.post(API + "assign-deputy-manager/", {"user_id": self.new_user.id, "sunvalley_ids": [self.w.sunvalley.id]}, format="json"))
        self.snap("deputy_assign_missing", staff.post(API + "assign-deputy-manager/", {}, format="json"))
        self.snap("my_farmers_secretary", sec.get(API + "my-farmers/"))
        self.snap("my_farmers_farmer", self.client_for(self.w.farmer).get(API + "my-farmers/"))
        self.snap("my_deputy_farmers", self.client_for(self.deputy).get(API + "my-deputy-farmers/"))
        self.snap("my_deputy_farmers_by_sunvalley", self.client_for(self.deputy).get(API + "my-deputy-farmers/", {"sunvalley_id": self.w.sunvalley.id}))
        self.snap("my_deputy_farmers_as_secretary", sec.get(API + "my-deputy-farmers/"))
        # last: actually moves the user, so it runs after the reads above
        self.snap("assign_admin", staff.post(API + "assign-admin/", {"user_id": self.new_user.id, "sunvalley_id": self.w.sunvalley.id}, format="json"))
