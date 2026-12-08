"""manage.py link_old_crops: old master-list crops move into the SunValley crop-list scheme."""
import io

from django.core.management import call_command
from django.test import TestCase

from accounts.models import CustomUser
from common_testing.fixtures import DAY, build_sunvalley_world, make_user
from crops.models import Crop, CropMaster, CropVariety
from harvest.models import Harvest, HarvestCrop


def run(*args):
    out = io.StringIO()
    call_command("link_old_crops", *args, stdout=out)
    return out.getvalue()


class LinkOldCropsTests(TestCase):
    def setUp(self):
        w = self.w = build_sunvalley_world()
        # w.crop: farmer one's old "Banana" with no variety; the SunValley list only has Banana / Nendran.
        self.exact = Crop.objects.create(
            master_crop=w.master, variety=w.variety, created_by=w.farmer2, crop_name="My Nendran", color="#112233"
        )
        tomato = CropMaster.objects.create(name="Tomato")
        self.not_listed = Crop.objects.create(master_crop=tomato, created_by=w.farmer, crop_name="Tomato")
        self.already = Crop.objects.create(
            master_crop=w.master, variety=w.variety, created_by=w.farmer, crop_name="New one", sunvalley_crop=w.sunvalley_crop
        )
        loner = make_user("+919822000077", "No SunValley", CustomUser.FARMER)
        self.no_sunvalley = Crop.objects.create(master_crop=w.master, variety=w.variety, created_by=loner, crop_name="Loner")
        # an old booking on the exact-match crop, with its own variety and grade
        harvest = Harvest.objects.create(farmer=w.farmer2, sunvalley=w.sunvalley, harvest_date=DAY, status="submitted")
        self.booking = HarvestCrop.objects.create(
            harvest=harvest, crop=self.exact, crop_variety=CropVariety.objects.create(name="Old", crop_master=w.master),
            grade="B", expected_quantity=10,
        )

    def state(self):
        return {
            c.pk: (c.sunvalley_crop_id, c.is_other_crop, c.crop_name, c.color, c.crop_id, c.variety_id)
            for c in Crop.objects.all()
        }

    def test_dry_run_changes_nothing(self):
        before = self.state()
        out = run()
        self.assertIn("Dry run: 1 to link, 2 to mark Other, 1 skipped", out)
        self.assertEqual(self.state(), before)

    def test_apply(self):
        before = self.state()
        out = run("--apply")
        self.assertIn("Done: 1 to link, 2 to mark Other, 1 skipped", out)
        after = self.state()

        # exact crop + variety -> linked; name, colour, code, variety unchanged
        self.assertEqual(after[self.exact.pk][0], self.w.sunvalley_crop.pk)
        self.assertFalse(after[self.exact.pk][1])
        self.assertEqual(after[self.exact.pk][2:], before[self.exact.pk][2:])
        # no variety while the list has one, and a crop not on the list -> Other
        for crop in (self.w.crop, self.not_listed):
            self.assertEqual(after[crop.pk][:2], (None, True))
            self.assertEqual(after[crop.pk][2:], before[crop.pk][2:])
        # already linked and farmer without a SunValley -> untouched
        self.assertEqual(after[self.already.pk], before[self.already.pk])
        self.assertEqual(after[self.no_sunvalley.pk], before[self.no_sunvalley.pk])
        # the old booking keeps its crop, variety and grade
        booking = HarvestCrop.all_objects.get(pk=self.booking.pk)
        self.assertEqual((booking.crop_id, booking.crop_variety_id, booking.grade),
                         (self.booking.crop_id, self.booking.crop_variety_id, "B"))

        # second run: nothing left to do
        again = self.state()
        self.assertIn("Done: 0 to link, 0 to mark Other, 1 skipped", run("--apply"))
        self.assertEqual(self.state(), again)

    def test_other_crop_is_linked_when_secretary_adds_it_to_list(self):
        """After the command, the existing secretary flow picks up the old crop."""
        from rest_framework.test import APIClient

        run("--apply")
        client = APIClient()
        client.force_authenticate(self.w.admin)
        tomato = self.not_listed.master_crop
        response = client.post("/api/v1/sunvalley/secretary/crops/", {"crop_master": tomato.pk, "local_name": "Thakkali"}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.not_listed.refresh_from_db()
        self.assertIsNotNone(self.not_listed.sunvalley_crop_id)
        self.assertFalse(self.not_listed.is_other_crop)
        self.assertEqual(self.not_listed.crop_name, "Tomato")
