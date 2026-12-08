"""Farmer activity status on GET deputy-manager/farmers/: login or harvest activity in the last 7 days."""
import datetime

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import CustomUser
from common_testing.fixtures import NOW, build_sunvalley_world, freeze_time, make_user
from harvest.models import Harvest, HarvestCrop
from sunvalley_deputymanager.services.farmer_activity import build_status_map
from sunvalley_secretary.models import DeputyManagerProfile

TODAY = timezone.localtime(NOW).date()  # 20 Jan 2026


def days_ago(n):
    return NOW - datetime.timedelta(days=n)


class FarmerActivityTests(TestCase):
    def setUp(self):
        freeze_time(self)
        self.w = build_sunvalley_world()
        self.farmers = CustomUser.objects.filter(pk__in=[self.w.farmer.pk, self.w.farmer2.pk])

    def status(self):
        return build_status_map(self.farmers, today=TODAY)

    def harvest(self, farmer, harvest_date, changed_at):
        harvest = Harvest.objects.create(farmer=farmer, sunvalley=self.w.sunvalley, harvest_date=harvest_date, status="submitted")
        crop = HarvestCrop(harvest=harvest, crop=self.w.crop, grade="A", expected_quantity=10)
        crop.save()
        HarvestCrop.all_objects.filter(pk=crop.pk).update(updated_at=changed_at)

    def test_login_in_last_7_days_is_active(self):
        CustomUser.objects.filter(pk=self.w.farmer.pk).update(last_login=days_ago(2))
        entry = self.status()[self.w.farmer.pk]
        self.assertEqual(entry, {"status": "ACTIVE", "last_active_date": TODAY - datetime.timedelta(days=2), "inactive_since": None})

    def test_booking_without_login_is_active(self):
        self.harvest(self.w.farmer, TODAY + datetime.timedelta(days=1), days_ago(3))  # booked 3 days ago for tomorrow
        entry = self.status()[self.w.farmer.pk]
        self.assertEqual((entry["status"], entry["last_active_date"]), ("ACTIVE", TODAY - datetime.timedelta(days=3)))

    def test_old_activity_is_inactive(self):
        CustomUser.objects.filter(pk=self.w.farmer.pk).update(last_login=days_ago(10))
        entry = self.status()[self.w.farmer.pk]
        last = TODAY - datetime.timedelta(days=10)
        self.assertEqual(entry, {"status": "INACTIVE", "last_active_date": last, "inactive_since": last + datetime.timedelta(days=7)})

    def test_latest_of_login_and_harvest(self):
        CustomUser.objects.filter(pk=self.w.farmer.pk).update(last_login=days_ago(20))
        self.harvest(self.w.farmer, TODAY - datetime.timedelta(days=5), None)  # old row without timestamps: harvest date
        self.assertEqual(self.status()[self.w.farmer.pk]["last_active_date"], TODAY - datetime.timedelta(days=5))

    def test_no_activity_not_in_map(self):
        CustomUser.objects.filter(pk__in=self.farmers).update(last_login=None)
        self.assertEqual(self.status(), {})

    def test_endpoint_answers_with_status(self):
        dm = make_user("+919811100050", "Deputy", CustomUser.DEPUTY_MANAGER)
        DeputyManagerProfile.objects.create(user=dm).sunvalleys.add(self.w.sunvalley)
        CustomUser.objects.filter(pk=self.w.farmer.pk).update(last_login=days_ago(1))
        client = APIClient()
        client.force_authenticate(dm)
        r = client.get("/api/v1/deputy-manager/farmers/")
        self.assertEqual(r.status_code, 200, r.content)
        farmers = {f["farmer_id"]: f for f in r.json()["results"]["farmers"]}
        self.assertEqual(farmers[self.w.farmer.pk]["status"], "ACTIVE")
        self.assertEqual(farmers[self.w.farmer.pk]["last_active_date"], str(TODAY - datetime.timedelta(days=1)))
