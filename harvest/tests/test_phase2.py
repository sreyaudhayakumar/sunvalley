"""
Phase 2 tests: harvest booking (cutoff, banana bunches, varieties, cancel), secretary lists,
verify with cancelled crops, farmer sales / payments, secretary cutoff setting.

Copy to harvest/tests_phase2.py and run:  python manage.py test harvest.tests_phase2
Push notifications and the websocket layer are patched out, so no Redis / FCM is needed.
Assumes harvest/ and sunvalley/ are mounted at those paths in your project urls.py.
"""
import datetime
from decimal import Decimal
from unittest import mock
from zoneinfo import ZoneInfo

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import CustomUser, FarmerProfile
from crops.models import Crop, CropMaster, CropVariety
from harvest.models import Harvest, HarvestCrop
from inventory.models import Lot, LotAllocation
from Traders.models import FarmerPayment, FarmerSettlement, Settlement, Trader
from sunvalley_secretary.models import SunValley, SunValleyAdmin, SunValleyCrop

IST = ZoneInfo("Asia/Kolkata")


def _route(path):
    """Use the path as written if the project serves it there, else under /api/v1/."""
    from django.urls import Resolver404, resolve

    try:
        resolve(path.split("?")[0])
        return path
    except Resolver404:
        return "/api/v1" + path


class APIClient(APIClient):  # noqa: F811  same client, works with or without the api/v1/ prefix
    def generic(self, method, path, *args, **kwargs):
        return super().generic(method, _route(path), *args, **kwargs)


def at(y, m, d, hh, mm=0):
    return datetime.datetime(y, m, d, hh, mm, tzinfo=IST)


class Phase2Base(TestCase):
    NOW = at(2026, 11, 7, 15, 0)  # Saturday 3 PM

    def setUp(self):
        self.clock = mock.patch("django.utils.timezone.now", side_effect=lambda: self.NOW)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        for target in (
            "harvest.views.realtime.async_to_sync",
            "notifications.harvest_triggers.notify_admins_harvest_submitted",
            "notifications.harvest_triggers.notify_farmer_harvest_verified",
        ):
            patcher = mock.patch(target, return_value=lambda *a, **k: None)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.sunvalley = SunValley.objects.create(name="Test SunValley")
        self.banana = CropMaster.objects.create(name="Banana")
        self.tomato = CropMaster.objects.create(name="Tomato")
        self.nendran = CropVariety.objects.create(name="Nendran", crop_master=self.banana)
        self.njali = CropVariety.objects.create(name="Njali poovan", crop_master=self.banana)
        self.list_njali = SunValleyCrop.objects.create(sunvalley=self.sunvalley, crop_master=self.banana, variety=self.njali, local_name="Njali poovan")

        self.farmer = CustomUser.objects.create_user("+919000000001", password="1234", name="Ravi", user_type="farmer")
        FarmerProfile.objects.create(user=self.farmer, sunvalley=self.sunvalley)
        self.c_nendran = Crop.objects.create(created_by=self.farmer, master_crop=self.banana, variety=self.nendran)
        self.c_njali = Crop.objects.create(created_by=self.farmer, master_crop=self.banana, variety=self.njali, sunvalley_crop=self.list_njali)
        self.c_tomato = Crop.objects.create(created_by=self.farmer, master_crop=self.tomato)

        self.secretary = CustomUser.objects.create_user("+919000000009", password="1234", name="Sec", user_type="sunvalley_admin")
        SunValleyAdmin.objects.create(user=self.secretary, sunvalley=self.sunvalley)

        self.api = APIClient()
        self.api.force_authenticate(self.farmer)
        self.sec = APIClient()
        self.sec.force_authenticate(self.secretary)

    def set_now(self, dt):
        self.NOW = dt

    def book(self, date="2026-11-08", **body):
        data = {"harvest_date": date, **body}
        return self.api.post("/harvest/farmer/submit/", data, format="json")


class BookingTests(Phase2Base):
    def test_booking_options(self):
        r = self.api.get("/harvest/farmer/booking-options/")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["cutoff_time"], "06:00")
        self.assertEqual(r.data["grades"], ["A", "B", "C"])
        crops = {c["display_name"]: c for c in r.data["crops"]}
        self.assertEqual(crops["Njali poovan"]["crop"], self.banana.id)
        self.assertEqual(crops["Njali poovan"]["crop_variety"], self.njali.id)
        self.assertEqual(crops["Njali poovan"]["quantity_field"], "bunch_count")
        self.assertEqual(crops["Tomato"]["quantity_field"], "expected_quantity")
        # 3 PM on 7 Nov: today closed at 6 AM, only tomorrow (8 Nov) is open, until 6 AM on 8 Nov
        self.assertEqual([d["open"] for d in r.data["days"]], [False, True])
        self.assertEqual(r.data["booking_date"], datetime.date(2026, 11, 8))
        self.assertEqual(r.data["earliest_future_date"], datetime.date(2026, 11, 8))

    def test_banana_by_bunches_single_body(self):
        r = self.book(crop=self.banana.id, crop_variety=self.njali.id, grade="A", bunch_count=40)
        self.assertEqual(r.status_code, 200, r.data)
        hc = HarvestCrop.objects.get()
        self.assertEqual(hc.bunch_count, Decimal("40"))
        self.assertEqual(hc.crop_id, self.c_njali.id)  # exact variety crop, not first banana crop
        row = r.data["crops"][0]
        self.assertEqual(row["local_name"], "Njali poovan")
        self.assertEqual(row["booking_status"], "booked")
        self.assertTrue(row["can_edit"])
        self.assertTrue(row["edit_until"].startswith("2026-11-08T06:00"))

    def test_redis_down_does_not_fail_booking(self):
        with mock.patch("harvest.views.realtime.get_channel_layer", side_effect=ConnectionError("Error 10061 connecting to 127.0.0.1:6379")):
            r = self.book(crop=self.tomato.id, grade="A", expected_quantity=50)
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["message"], "Crops added successfully")
        self.assertEqual(HarvestCrop.objects.count(), 1)

    def test_amount_rules(self):
        r = self.book(crop=self.banana.id, crop_variety=self.njali.id, grade="A")
        self.assertEqual(r.status_code, 400)
        self.assertIn("bunch_count", r.data["error"])
        # old app: banana with expected_quantity only still works
        self.assertEqual(self.book(crop=self.banana.id, grade="A", expected_quantity=100).status_code, 200)
        r = self.book(crop=self.tomato.id, grade="A")
        self.assertEqual(r.status_code, 400)
        r = self.book(crop=self.tomato.id, expected_quantity=10)
        self.assertEqual(r.data["error"], "grade is required")
        r = self.book(crop=self.tomato.id, grade="A", expected_quantity=-5)
        self.assertEqual(r.status_code, 400)

    def test_dates_and_cutoff(self):
        tomato = {"crop": self.tomato.id, "grade": "A", "expected_quantity": 5}
        self.assertIn("past", self.book(date="2026-11-06", **tomato).data["error"])
        # 3 PM on 7 Nov: today (7 Nov) closed at 6 AM today
        r = self.book(date="2026-11-07", **tomato)
        self.assertEqual(r.status_code, 400)
        self.assertIn("closed", r.data["error"])
        # future dates are open too, editable until 6 AM on their own harvest day
        r = self.book(date="2026-11-20", **tomato)
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(r.data["crops"][0]["edit_until"].startswith("2026-11-20T06:00"))
        # tomorrow: open, editable until 6 AM on the harvest day
        r = self.book(date="2026-11-08", **tomato)
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(r.data["crops"][0]["edit_until"].startswith("2026-11-08T06:00"))
        # 5:30 AM on 8 Nov: 8 Nov still open
        self.set_now(at(2026, 11, 8, 5, 30))
        self.assertEqual(self.book(date="2026-11-08", **tomato).status_code, 200)
        self.assertEqual(self.book(date="2026-11-09", **tomato).status_code, 200)
        # 6:01 AM on 8 Nov: 8 Nov closed, 9 Nov still open
        self.set_now(at(2026, 11, 8, 6, 1))
        self.assertEqual(self.book(date="2026-11-08", **tomato).status_code, 400)
        self.assertEqual(self.book(date="2026-11-09", **tomato).status_code, 200)

    def test_list_filter_upcoming_future(self):
        # now: 7 Nov 3 PM -> today 7 Nov, tomorrow 8 Nov
        for d in ("2026-11-05", "2026-11-07"):
            Harvest.objects.create(farmer=self.farmer, sunvalley=self.sunvalley, harvest_date=d, status="submitted")
        tomato = {"crop": self.tomato.id, "grade": "A", "expected_quantity": 5}
        for d in ("2026-11-08", "2026-11-09", "2026-11-20"):
            self.assertEqual(self.book(date=d, **tomato).status_code, 200)

        def dates(query=""):
            r = self.api.get("/harvest/farmer/submit/" + query)
            self.assertEqual(r.status_code, 200)
            return [str(h["harvest_date"]) for h in r.data] if isinstance(r.data, list) else []

        self.assertEqual(dates(), ["2026-11-20", "2026-11-09", "2026-11-08", "2026-11-07", "2026-11-05"])
        self.assertEqual(dates("?filter=upcoming"), ["2026-11-08", "2026-11-07"])
        self.assertEqual(dates("?filter=future"), ["2026-11-20", "2026-11-09"])
        self.assertEqual(dates("?filter=FUTURE"), ["2026-11-20", "2026-11-09"])
        # old ?upcoming=true is unchanged: today and later
        self.assertEqual(dates("?upcoming=true"), ["2026-11-20", "2026-11-09", "2026-11-08", "2026-11-07"])
        self.assertEqual(self.api.get("/harvest/farmer/submit/?filter=past").status_code, 400)

    def test_list_filter_upcoming_hides_received_crops(self):
        # now: 7 Nov 3 PM -> upcoming = 7 and 8 Nov
        tomato = {"crop": self.tomato.id, "grade": "A", "expected_quantity": 5}
        self.set_now(at(2026, 11, 6, 15))  # booked the day before (today's booking closes at 6 AM)
        for d in ("2026-11-07", "2026-11-08"):
            self.assertEqual(self.book(date=d, **tomato).status_code, 200)
        self.set_now(at(2026, 11, 7, 15))
        received = HarvestCrop.objects.get(harvest__harvest_date="2026-11-07")
        received.submitted_quantity = 5  # weighed at the SunValley -> booking_status "received"
        received.save()
        self.assertEqual(HarvestCrop.objects.get(pk=received.pk).booking_status, HarvestCrop.RECEIVED)

        def dates(query):
            r = self.api.get("/harvest/farmer/submit/" + query)
            return [str(h["harvest_date"]) for h in r.data] if isinstance(r.data, list) else []

        self.assertEqual(dates("?filter=upcoming"), ["2026-11-08"])
        self.assertEqual(dates("?filter=upcoming&booking_status=received"), ["2026-11-07"])
        self.assertEqual(dates(""), ["2026-11-08", "2026-11-07"])

    def test_list_is_atomic(self):
        r = self.book(crops=[
            {"crop": self.tomato.id, "grade": "A", "expected_quantity": 5},
            {"crop": 9999, "grade": "A", "expected_quantity": 5},
        ])
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Harvest.objects.exists())
        self.assertFalse(HarvestCrop.all_objects.exists())

    def test_two_banana_varieties_edit(self):
        r = self.book(crops=[
            {"crop": self.banana.id, "crop_variety": self.nendran.id, "grade": "A", "bunch_count": 10},
            {"crop": self.banana.id, "crop_variety": self.njali.id, "grade": "A", "bunch_count": 20},
        ])
        hid = r.data["harvest_id"]
        r = self.api.put(f"/harvest/farmer/submit/{hid}/", {"crops": [
            {"crop": self.banana.id, "crop_variety": self.nendran.id, "bunch_count": 11},
            {"crop": self.banana.id, "crop_variety": self.njali.id, "bunch_count": 22, "grade": "B"},
        ]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        rows = {hc.crop_variety_id: hc for hc in HarvestCrop.objects.all()}
        self.assertEqual(rows[self.nendran.id].bunch_count, Decimal("11"))
        self.assertEqual(rows[self.njali.id].bunch_count, Decimal("22"))
        self.assertEqual(rows[self.njali.id].grade, "B")
        self.assertEqual(rows[self.nendran.id].grade, "A")
        # change variety by id -> farmer crop row follows
        hc = rows[self.nendran.id]
        r = self.api.put(f"/harvest/farmer/submit/{hid}/", {"crops": [{"harvest_crop_id": hc.id, "crop_variety": self.njali.id}]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        hc.refresh_from_db()
        self.assertEqual((hc.crop_variety_id, hc.crop_id), (self.njali.id, self.c_njali.id))

    def test_edit_after_cutoff(self):
        hid = self.book(crop=self.tomato.id, grade="A", expected_quantity=5).data["harvest_id"]
        hc = HarvestCrop.objects.get()
        self.set_now(at(2026, 11, 8, 6, 1))
        body = {"crops": [{"harvest_crop_id": hc.id, "expected_quantity": 7}]}
        r = self.api.put(f"/harvest/farmer/submit/{hid}/", body, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Editing closed", r.data["error"])
        r = self.api.get("/harvest/farmer/submit/")
        self.assertFalse(r.data[0]["crops"][0]["can_edit"])
        self.assertEqual(r.data[0]["crops"][0]["locked_reason"], "cutoff_passed")
        # secretary acting for the farmer is not held to the cutoff
        r = self.sec.put(f"/harvest/farmer/submit/{hid}/", body, format="json", HTTP_X_FARMER_ID=str(self.farmer.id))
        self.assertEqual(r.status_code, 200, r.data)


class EditOneCropTests(Phase2Base):
    def _three(self):
        r = self.book(crops=[
            {"crop": self.banana.id, "crop_variety": self.nendran.id, "grade": "A", "bunch_count": 10},
            {"crop": self.banana.id, "crop_variety": self.njali.id, "grade": "A", "bunch_count": 20},
            {"crop": self.tomato.id, "grade": "A", "expected_quantity": 30},
        ])
        self.assertEqual(r.status_code, 200, r.data)
        return r.data["harvest_id"], {row["id"]: row for row in r.data["crops"]}

    def test_edit_two_of_three_by_crop_id(self):
        hid, rows = self._three()
        nendran, njali, tomato = sorted(rows)
        r = self.api.put(f"/harvest/farmer/submit/crop/{nendran}/", {"bunch_count": 55, "grade": "B"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["message"], "Crop updated successfully")
        self.assertEqual(r.data["harvest_id"], hid)
        self.assertEqual(r.data["crop"]["id"], nendran)
        r = self.api.put(f"/harvest/farmer/submit/crop/{tomato}/", {"expected_quantity": 45}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        got = {hc.id: hc for hc in HarvestCrop.objects.all()}
        self.assertEqual((got[nendran].bunch_count, got[nendran].grade), (Decimal("55"), "B"))
        self.assertEqual(got[tomato].expected_quantity, Decimal("45"))
        self.assertEqual((got[njali].bunch_count, got[njali].grade), (Decimal("20"), "A"))  # untouched

    def test_other_farmers_crop_and_rules(self):
        hid, rows = self._three()
        crop_id = min(rows)
        other = CustomUser.objects.create_user("+919000000002", password="1234", name="Other", user_type="farmer")
        FarmerProfile.objects.create(user=other, sunvalley=self.sunvalley)
        api = APIClient()
        api.force_authenticate(other)
        self.assertEqual(api.put(f"/harvest/farmer/submit/crop/{crop_id}/", {"bunch_count": 5}, format="json").status_code, 404)
        self.assertEqual(self.api.put("/harvest/farmer/submit/crop/999999/", {"bunch_count": 5}, format="json").status_code, 404)
        # cutoff applies to the farmer, not to the secretary acting for them
        self.set_now(at(2026, 11, 8, 6, 1))
        r = self.api.put(f"/harvest/farmer/submit/crop/{crop_id}/", {"bunch_count": 5}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Editing closed", r.data["error"])
        r = self.sec.put(f"/harvest/farmer/submit/crop/{crop_id}/", {"bunch_count": 5}, format="json", HTTP_X_FARMER_ID=str(self.farmer.id))
        self.assertEqual(r.status_code, 200, r.data)
        # cancelled crop cannot be edited
        self.sec.post(f"/harvest/farmer/submit/{hid}/cancel/", {"harvest_crop_id": crop_id}, format="json", HTTP_X_FARMER_ID=str(self.farmer.id))
        r = self.sec.put(f"/harvest/farmer/submit/crop/{crop_id}/", {"bunch_count": 6}, format="json", HTTP_X_FARMER_ID=str(self.farmer.id))
        self.assertEqual(r.status_code, 400)
        self.assertIn("cancelled", r.data["error"])


class CancelTests(Phase2Base):
    def _two(self):
        r = self.book(crops=[
            {"crop": self.tomato.id, "grade": "A", "expected_quantity": 5},
            {"crop": self.banana.id, "crop_variety": self.njali.id, "grade": "A", "bunch_count": 20},
        ])
        return r.data["harvest_id"], list(HarvestCrop.objects.order_by("id"))

    def test_cancel_one_then_all(self):
        hid, (tom, ban) = self._two()
        r = self.api.post(f"/harvest/farmer/submit/{hid}/cancel/", {"harvest_crop_id": tom.id, "reason": "rain"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        tom = HarvestCrop.all_objects.get(id=tom.id)
        self.assertEqual((tom.booking_status, tom.cancel_reason, tom.cancelled_by_id), ("cancelled", "rain", self.farmer.id))
        # farmer list hides it unless asked
        self.assertEqual(len(self.api.get("/harvest/farmer/submit/").data[0]["crops"]), 1)
        crops = self.api.get("/harvest/farmer/submit/?include_cancelled=true").data[0]["crops"]
        self.assertEqual({c["booking_status"] for c in crops}, {"booked", "cancelled"})
        # secretary list shows only the live crop
        upd = self.sec.get("/harvest/admin/updated/?date=2026-11-08").data
        self.assertEqual([c["id"] for c in upd[0]["crops"]], [ban.id])
        # cancel again -> error
        self.assertEqual(self.api.post(f"/harvest/farmer/submit/{hid}/cancel/", {"harvest_crop_id": tom.id}, format="json").status_code, 400)
        # cancel the rest of the day
        r = self.api.post(f"/harvest/farmer/submit/{hid}/cancel/", {}, format="json")
        self.assertEqual(r.data["status"], "cancelled")
        self.assertEqual(self.sec.get("/harvest/admin/updated/?date=2026-11-08").data, [])
        nu = self.sec.get("/harvest/admin/not-updated/?date=2026-11-08").data
        self.assertIn(self.farmer.id, [f["farmer_id"] for f in nu])
        self.assertEqual(self.api.get("/harvest/farmer/submit/").data, {"message": "No harvest found for this date"})
        # rebook the same date -> day is live again
        self.book(crop=self.tomato.id, grade="B", expected_quantity=3)
        self.assertEqual(Harvest.objects.get(id=hid).status, "submitted")
        self.assertEqual(HarvestCrop.all_objects.count(), 3)

    def test_old_delete_is_soft(self):
        hid, (tom, ban) = self._two()
        r = self.api.delete(f"/harvest/farmer/submit/{hid}/", {"harvest_crop_id": tom.id}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["message"], "Crop cancelled successfully")
        self.assertEqual(len(r.data["remaining_crops"]), 1)
        r = self.api.delete(f"/harvest/farmer/submit/{hid}/")
        self.assertEqual(r.data["message"], "Harvest cancelled successfully")
        self.assertEqual(HarvestCrop.all_objects.filter(harvest_id=hid).count(), 2)
        self.assertTrue(Harvest.objects.filter(id=hid, status="cancelled").exists())

    def test_cancel_after_cutoff_blocked(self):
        hid, (tom, ban) = self._two()
        self.set_now(at(2026, 11, 8, 7, 0))
        r = self.api.post(f"/harvest/farmer/submit/{hid}/cancel/", {"harvest_crop_id": tom.id}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("closed", r.data["error"])


class VerifyAndMoneyTests(Phase2Base):
    def _verify_banana_with_cancelled_tomato(self):
        r = self.book(crops=[
            {"crop": self.tomato.id, "grade": "A", "expected_quantity": 5},
            {"crop": self.banana.id, "crop_variety": self.njali.id, "grade": "A", "bunch_count": 20},
        ])
        hid = r.data["harvest_id"]
        tom, ban = list(HarvestCrop.objects.order_by("id"))
        self.api.post(f"/harvest/farmer/submit/{hid}/cancel/", {"harvest_crop_id": tom.id}, format="json")
        # cancelled crop cannot be verified (404, not a crash)
        r = self.sec.post(f"/harvest/admin/verify/{hid}/", {"crops": [{"harvest_crop_id": tom.id, "submitted_quantity": 5}]}, format="json")
        self.assertEqual(r.status_code, 404, r.data)
        r = self.sec.post(f"/harvest/admin/verify/{hid}/", {"crops": [
            {"harvest_crop_id": ban.id, "actual_quantity": 230, "bunch_count": 20, "cut_type": "1.5", "grade": "A"}
        ]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        return hid, tom, ban

    def test_verify_with_cancelled_crop(self):
        hid, tom, ban = self._verify_banana_with_cancelled_tomato()
        self.assertEqual(Harvest.objects.get(id=hid).status, "verified")  # cancelled tomato does not block it
        ban.refresh_from_db()
        self.assertEqual(ban.booking_status, "received")
        lot = Lot.objects.get()
        self.assertEqual(lot.total_quantity, Decimal("200.00"))
        r = self.api.post(f"/harvest/farmer/submit/{hid}/cancel/", {"harvest_crop_id": ban.id}, format="json")
        self.assertIn("already verified", r.data["error"])
        r = self.api.put(f"/harvest/farmer/submit/{hid}/", {"crops": [{"harvest_crop_id": ban.id, "bunch_count": 3}]}, format="json")
        self.assertIn("already verified", r.data["error"])
        # a new crop on the verified day reopens it for the secretary
        self.book(crop=self.tomato.id, grade="B", expected_quantity=4)
        self.assertEqual(Harvest.objects.get(id=hid).status, "submitted")

    def test_secretary_edit_banana_via_crops_list(self):
        hid, tom, ban = self._verify_banana_with_cancelled_tomato()  # 230 - 20*1.5 = 200
        body = {"crops": [{"harvest_crop_id": ban.id, "actual_quantity": 530, "bunch_count": 65, "cut_type": "1.5", "grade": "A"}]}
        r = self.sec.put(f"/harvest/admin/{hid}/", body, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        ban.refresh_from_db()
        self.assertEqual((ban.actual_quantity, ban.bunch_count), (Decimal("530"), Decimal("65")))
        self.assertEqual(ban.submitted_quantity, Decimal("432.50"))
        lot = Lot.objects.get()
        self.assertEqual((lot.total_quantity, lot.remaining_quantity), (Decimal("432.50"), Decimal("432.50")))
        from inventory.models import StockEntry
        self.assertEqual(StockEntry.objects.get(reference_id=f"HARVEST_{ban.id}").quantity, Decimal("432.50"))

    def test_secretary_grade_edit_keeps_booking_unverified(self):
        hid = self.book(crop=self.banana.id, crop_variety=self.njali.id, grade="A", bunch_count=20).data["harvest_id"]
        hc = HarvestCrop.objects.get()
        r = self.sec.put(f"/harvest/admin/{hid}/", {"crops": [{"harvest_crop_id": hc.id, "grade": "B"}]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        hc.refresh_from_db()
        self.assertEqual((hc.grade, hc.submitted_quantity, hc.booking_status), ("B", None, "booked"))
        r = self.sec.put(f"/harvest/admin/{hid}/", {"harvest_crop_id": hc.id, "grade": "C"}, format="json")  # flat body
        hc.refresh_from_db()
        self.assertEqual((hc.grade, hc.submitted_quantity), ("C", None))

    def test_verify_twice_makes_one_lot(self):
        hid, tom, ban = self._verify_banana_with_cancelled_tomato()
        r = self.sec.post(f"/harvest/admin/verify/{hid}/", {"crops": [
            {"harvest_crop_id": ban.id, "actual_quantity": 230, "bunch_count": 20, "cut_type": "1.5", "grade": "A"}
        ]}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("already verified", r.data["error"])
        from inventory.models import StockEntry
        self.assertEqual(Lot.objects.filter(harvest_crop=ban).count(), 1)
        self.assertEqual(StockEntry.objects.filter(reference_id=f"HARVEST_{ban.id}").count(), 1)

    def test_sales_and_payments(self):
        hid, tom, ban = self._verify_banana_with_cancelled_tomato()
        lot = Lot.objects.get()
        trader = Trader.objects.create(name="T", phone_number="+919111111111")
        st = Settlement.objects.create(
            sunvalley=self.sunvalley, crop=self.banana, settlement_date=datetime.date(2026, 11, 9),
            total_yield=200, total_sold=150, avg_price_per_kg=40, total_revenue=6000,
            commission_percentage=5, commission_amount=300, net_payable=5700,
        )
        LotAllocation.objects.create(lot=lot, trader=trader, settlement=st, quantity=150, price_per_kg=40)
        lot.remaining_quantity = Decimal("50")
        lot.save()
        fs = FarmerSettlement.objects.create(
            settlement=st, farmer=self.farmer, crop=self.c_njali, quantity_contributed=150,
            amount_payable=Decimal("5700"), gross_amount=Decimal("6000"), commission_amount=Decimal("300"),
            paid_amount=Decimal("800"),
        )
        FarmerPayment.objects.create(farmer_settlement=fs, amount=500, payment_method="cash", paid_date=datetime.date(2026, 11, 9))
        FarmerPayment.objects.create(farmer_settlement=fs, amount=300, payment_method="upi", paid_date=datetime.date(2026, 11, 10))

        r = self.api.get("/harvest/farmer/sales/")
        self.assertEqual(r.status_code, 200, r.data)
        sale = next(l for l in r.data["results"] if l["line_type"] == "sale")
        self.assertEqual(sale["lot_id"], lot.id)
        self.assertEqual(sale["local_name"], "Njali poovan")
        self.assertEqual(sale["crop_name"], "Banana")
        self.assertEqual(sale["grade"], "A")
        self.assertEqual(sale["bunch_count"], Decimal("20.00"))
        self.assertEqual(sale["sunvalley_weight"], Decimal("200.00"))
        self.assertEqual(sale["gross_amount"], Decimal("6000.00"))
        self.assertEqual(sale["commission_amount"], Decimal("300.00"))
        self.assertEqual(sale["amount_payable"], Decimal("5700.00"))
        self.assertEqual(sale["paid_amount"], Decimal("800.00"))
        self.assertEqual(sale["balance"], Decimal("4900.00"))
        self.assertEqual(sale["status"], "partial")
        self.assertEqual(sale["payment_methods"], ["cash", "upi"])
        unsold = next(l for l in r.data["results"] if l["line_type"] == "unsold")
        self.assertEqual(unsold["remaining_quantity"], Decimal("50.00"))
        self.assertEqual(r.data["totals"]["balance"], Decimal("4900.00"))
        self.assertEqual(len(self.api.get("/harvest/farmer/sales/?status=paid").data["results"]), 0)

        s = self.api.get("/harvest/farmer/payments/summary/").data
        self.assertEqual(s["total_payable"], Decimal("5700.00"))
        self.assertEqual(s["total_received"], Decimal("800.00"))
        self.assertEqual(s["total_pending"], Decimal("4900.00"))
        self.assertEqual(s["received_by_method"]["cash"], Decimal("500.00"))
        self.assertEqual(s["received_by_method"]["upi"], Decimal("300.00"))
        self.assertEqual(s["received_by_method"]["bank"], Decimal("0.00"))
        self.assertEqual(s["unsold_quantity"], Decimal("50.00"))
        self.assertEqual(s["total_commission"], Decimal("300.00"))

        h = self.api.get("/harvest/farmer/payments/").data
        self.assertEqual(h["count"], 2)
        self.assertEqual(h["results"][0]["payment_method"], "upi")  # newest first
        self.assertEqual(h["results"][0]["lots"][0]["lot_id"], lot.id)
        self.assertEqual(self.api.get("/harvest/farmer/payments/?method=cash").data["total_amount"], Decimal("500.00"))

        # manual settlement with no lot allocations still shows up
        st2 = Settlement.objects.create(
            sunvalley=self.sunvalley, crop=self.tomato, settlement_date=datetime.date(2026, 11, 11),
            total_yield=10, total_sold=10, avg_price_per_kg=20, total_revenue=200,
            commission_percentage=5, commission_amount=10, net_payable=190, mode="manual",
        )
        FarmerSettlement.objects.create(settlement=st2, farmer=self.farmer, crop=self.c_tomato, quantity_contributed=10,
                                        amount_payable=190, gross_amount=200, commission_amount=10, paid_amount=190,
                                        payment_method="bank", paid_date=datetime.date(2026, 11, 11))
        lines = self.api.get("/harvest/farmer/sales/?line_type=settlement").data["results"]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["status"], "paid")
        s = self.api.get("/harvest/farmer/payments/summary/").data
        self.assertEqual(s["received_by_method"]["bank"], Decimal("190.00"))
        self.assertEqual(s["total_pending"], Decimal("4900.00"))

    def test_empty_ledger(self):
        s = self.api.get("/harvest/farmer/payments/summary/").data
        self.assertEqual(s["total_received"], Decimal("0"))
        self.assertEqual(self.api.get("/harvest/farmer/sales/").data["count"], 0)


class SettingsAndCompatTests(Phase2Base):
    def test_secretary_cutoff_setting(self):
        self.assertEqual(self.sec.get("/sunvalley/secretary/booking-settings/").data["booking_cutoff_time"], "06:00")
        self.assertEqual(self.sec.patch("/sunvalley/secretary/booking-settings/", {"booking_cutoff_time": "7pm"}, format="json").status_code, 400)
        r = self.sec.patch("/sunvalley/secretary/booking-settings/", {"booking_cutoff_time": "16:00"}, format="json")
        self.assertEqual(r.data["booking_cutoff_time"], "16:00")
        self.assertEqual(self.api.get("/harvest/farmer/booking-options/").data["cutoff_time"], "16:00")
        # 3 PM is before today's 4 PM cutoff -> today is still open (and later dates too)
        self.assertEqual(self.book(date="2026-11-07", crop=self.tomato.id, grade="A", expected_quantity=1).status_code, 200)
        self.assertEqual(self.book(date="2026-11-08", crop=self.tomato.id, grade="A", expected_quantity=1).status_code, 200)
        self.assertEqual(self.api.get("/sunvalley/secretary/booking-settings/").status_code, 403)

    def test_old_response_keys_kept(self):
        self.book(crop=self.tomato.id, grade="A", expected_quantity=5)
        row = self.api.get("/harvest/farmer/submit/").data[0]["crops"][0]
        old = {"id", "crop_id", "crop_name", "grade", "expected_quantity", "submitted_quantity",  # crop_variety: omitted by DRF when null (unchanged behaviour)

               "crop_image", "type", "bunch_count", "cut_type", "actual_quantity", "cut_loss", "calculated_kg",
               "sold_quantity", "remaining_quantity", "sale_status", "gross_amount", "commission_amount",
               "amount_payable", "paid_amount", "balance", "status", "is_paid", "payment_reference", "sales"}
        self.assertTrue(old <= set(row), old - set(row))

    def test_legacy_row_without_created_at(self):
        """A booking from before Phase 2 (created_at null) locks at 6 AM on the harvest day too."""
        hid = self.book(date="2026-11-08", crop=self.tomato.id, grade="A", expected_quantity=5).data["harvest_id"]
        HarvestCrop.all_objects.update(created_at=None)
        row = self.api.get(f"/harvest/farmer/submit/{hid}/").data["crops"][0]
        self.assertTrue(row["edit_until"].startswith("2026-11-08T06:00"))


class OldCropToLocalNameTests(Phase2Base):
    """Old farmer crop (Banana, no variety) moves to the SunValley list; old booking data stays as it was."""

    def setUp(self):
        super().setUp()
        self.old = CustomUser.objects.create_user("+919000000002", password="1234", name="Old Farmer", user_type="farmer")
        FarmerProfile.objects.create(user=self.old, sunvalley=self.sunvalley)
        self.old_crop = Crop.objects.create(created_by=self.old, master_crop=self.banana, crop_name="Banana")
        self.oldapi = APIClient()
        self.oldapi.force_authenticate(self.old)
        # an old booking, already weighed into a lot, with no variety
        self.set_now(at(2026, 11, 1, 10, 0))
        r = self.oldapi.post("/harvest/farmer/submit/", {"harvest_date": "2026-11-02", "crop": self.banana.id, "grade": "A", "expected_quantity": 100}, format="json")
        self.old_hid = r.data["harvest_id"]
        self.old_hc = HarvestCrop.objects.get(harvest_id=self.old_hid)
        self.sec.post(f"/harvest/admin/verify/{self.old_hid}/", {"crops": [{"harvest_crop_id": self.old_hc.id, "actual_quantity": 100, "bunch_count": 0, "cut_type": "1.3"}]}, format="json")
        self.set_now(self.NOW_DEFAULT)

    NOW_DEFAULT = at(2026, 11, 7, 15, 0)

    def test_farmer_switches_old_crop(self):
        lot_before = Lot.objects.get(farmer=self.old)
        r = self.oldapi.patch(f"/crops/crop/{self.old_crop.id}/", {"sunvalley_crop": self.list_njali.id}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.old_crop.refresh_from_db()
        self.assertEqual((self.old_crop.variety_id, self.old_crop.sunvalley_crop_id, self.old_crop.crop_name), (self.njali.id, self.list_njali.id, "Njali poovan"))
        # old booking and old lot unchanged
        old_hc = HarvestCrop.all_objects.get(id=self.old_hc.id)
        self.assertIsNone(old_hc.crop_variety_id)
        self.assertEqual(old_hc.grade, "A")
        lot = Lot.objects.get(id=lot_before.id)
        self.assertEqual((lot.variety_id, lot.grade, lot.total_quantity), (lot_before.variety_id, lot_before.grade, lot_before.total_quantity))
        old_row = self.oldapi.get(f"/harvest/farmer/submit/{self.old_hid}/").data["crops"][0]
        self.assertIsNone(old_row["local_name"])  # old booking still shows as plain Banana
        # booking options now offer the local name, new bookings carry the variety
        crops = self.oldapi.get("/harvest/farmer/booking-options/").data["crops"]
        self.assertEqual([c["display_name"] for c in crops], ["Njali poovan"])
        r = self.oldapi.post("/harvest/farmer/submit/", {"harvest_date": "2026-11-08", "crop": self.banana.id, "crop_variety": self.njali.id, "grade": "A", "bunch_count": 30}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["crops"][0]["local_name"], "Njali poovan")

    def test_secretary_switches_old_crop(self):
        r = self.sec.patch(f"/sunvalley/secretary/farmer-crops/{self.old_crop.id}/", {"sunvalley_crop": self.list_njali.id}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.old_crop.refresh_from_db()
        self.assertEqual((self.old_crop.variety_id, self.old_crop.crop_name), (self.njali.id, "Njali poovan"))
        self.assertIsNone(HarvestCrop.all_objects.get(id=self.old_hc.id).crop_variety_id)

    def test_delete_blocked_when_bookings_exist(self):
        r = self.oldapi.delete(f"/crops/crop/{self.old_crop.id}/")
        self.assertEqual(r.status_code, 400)
        self.assertIn("cannot be deleted", r.data["error"])
        r = self.sec.delete(f"/sunvalley/secretary/farmer-crops/{self.old_crop.id}/")
        self.assertEqual(r.status_code, 400)
        self.assertTrue(Crop.objects.filter(id=self.old_crop.id).exists())
        self.assertTrue(HarvestCrop.all_objects.filter(id=self.old_hc.id).exists())
        # a crop with no bookings can still be deleted
        spare = Crop.objects.create(created_by=self.old, master_crop=self.tomato)
        self.assertEqual(self.oldapi.delete(f"/crops/crop/{spare.id}/").status_code, 204)

    def test_no_duplicate_list_crop(self):
        Crop.objects.create(created_by=self.old, master_crop=self.banana, variety=self.njali, sunvalley_crop=self.list_njali)
        r = self.oldapi.patch(f"/crops/crop/{self.old_crop.id}/", {"sunvalley_crop": self.list_njali.id}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("already have", r.data["error"])
        r = self.sec.patch(f"/sunvalley/secretary/farmer-crops/{self.old_crop.id}/", {"sunvalley_crop": self.list_njali.id}, format="json")
        self.assertEqual(r.status_code, 400)


class BookBySunValleyListIdTests(Phase2Base):
    """New app: book with the SunValley list crop id (crops/farmer/sunvalley-crops/ "id")."""

    def test_book_edit_cancel_by_list_id(self):
        opts = {c["display_name"]: c for c in self.api.get("/harvest/farmer/booking-options/").data["crops"]}
        self.assertEqual(opts["Njali poovan"]["sunvalley_crop"], self.list_njali.id)
        self.assertIsNone(opts["Tomato"]["sunvalley_crop"])
        r = self.book(sunvalley_crop=self.list_njali.id, grade="A", bunch_count=40)
        self.assertEqual(r.status_code, 200, r.data)
        hc = HarvestCrop.objects.get()
        self.assertEqual((hc.crop_id, hc.crop_variety_id, hc.bunch_count), (self.c_njali.id, self.njali.id, Decimal("40")))
        self.assertEqual(r.data["crops"][0]["local_name"], "Njali poovan")
        hid = r.data["harvest_id"]
        # list form, and edit by list id
        r = self.api.put(f"/harvest/farmer/submit/{hid}/", {"crops": [{"sunvalley_crop": self.list_njali.id, "bunch_count": 45, "grade": "B"}]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        hc.refresh_from_db()
        self.assertEqual((hc.bunch_count, hc.grade, HarvestCrop.objects.count()), (Decimal("45"), "B", 1))
        self.set_now(at(2026, 11, 8, 10, 0))  # next day after 6 AM: 9 Nov is the open date
        r = self.api.post("/harvest/farmer/submit/", {"harvest_date": "2026-11-09", "crops": [
            {"sunvalley_crop": self.list_njali.id, "grade": "A", "bunch_count": 10},
            {"crop": self.tomato.id, "grade": "A", "expected_quantity": 50},  # old style still works
        ]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)

    def test_list_id_registered_without_link(self):
        # farmer registered Nendran the old way (no sunvalley_crop link); list item with same crop+variety still books it
        list_nendran = SunValleyCrop.objects.create(sunvalley=self.sunvalley, crop_master=self.banana, variety=self.nendran, local_name="Nendran")
        r = self.book(sunvalley_crop=list_nendran.id, grade="A", bunch_count=5)
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(HarvestCrop.objects.get().crop_id, self.c_nendran.id)

    def test_list_id_errors(self):
        other = SunValley.objects.create(name="Other")
        foreign = SunValleyCrop.objects.create(sunvalley=other, crop_master=self.banana, variety=self.njali, local_name="X")
        r = self.book(sunvalley_crop=foreign.id, grade="A", bunch_count=5)
        self.assertEqual(r.status_code, 400)
        self.assertIn("not on your SunValley list", r.data["error"])
        robusta = CropVariety.objects.create(name="Robusta", crop_master=self.banana)
        not_registered = SunValleyCrop.objects.create(sunvalley=self.sunvalley, crop_master=self.banana, variety=robusta, local_name="Robusta")
        r = self.book(sunvalley_crop=not_registered.id, grade="A", bunch_count=5)
        self.assertEqual(r.status_code, 400)
        self.assertIn("Register Robusta first", r.data["error"])
        self.assertFalse(HarvestCrop.all_objects.exists())


class SecretaryCancelledListTests(Phase2Base):
    def test_secretary_sees_cancelled(self):
        r = self.book(crops=[
            {"sunvalley_crop": self.list_njali.id, "grade": "A", "bunch_count": 20},
            {"crop": self.tomato.id, "grade": "A", "expected_quantity": 50},
        ])
        hid = r.data["harvest_id"]
        tom = HarvestCrop.objects.get(harvest_id=hid, crop=self.c_tomato)
        self.api.post(f"/harvest/farmer/submit/{hid}/cancel/", {"harvest_crop_id": tom.id, "reason": "Rain"}, format="json")
        self.set_now(at(2026, 11, 8, 10, 0))  # next day after 6 AM: 9 Nov is the open date
        r2 = self.book(date="2026-11-09", crop=self.tomato.id, grade="B", expected_quantity=10)
        hid2 = r2.data["harvest_id"]
        self.sec.post(f"/harvest/farmer/submit/{hid2}/cancel/", {"reason": "Called office"}, format="json", HTTP_X_FARMER_ID=str(self.farmer.id))

        r = self.sec.get("/harvest/admin/cancelled/?date=2026-11-08")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["count"], r.data["cancelled_crops"]), (1, 1))
        day = r.data["results"][0]
        self.assertEqual((day["harvest_id"], day["farmer_name"], day["whole_day_cancelled"]), (hid, "Ravi", False))
        crop = day["crops"][0]
        self.assertEqual((crop["id"], crop["booking_status"], crop["cancel_reason"]), (tom.id, "cancelled", "Rain"))
        self.assertEqual(crop["cancelled_by"]["role"], "farmer")
        # default = today and later: both days
        r = self.sec.get("/harvest/admin/cancelled/")
        self.assertEqual(r.data["count"], 2)
        whole = next(d for d in r.data["results"] if d["harvest_id"] == hid2)
        self.assertTrue(whole["whole_day_cancelled"])
        self.assertEqual(whole["crops"][0]["cancelled_by"]["role"], "secretary")
        # range + farmer filter
        r = self.sec.get(f"/harvest/admin/cancelled/?from=2026-11-09&to=2026-11-09&farmer={self.farmer.id}")
        self.assertEqual([d["harvest_id"] for d in r.data["results"]], [hid2])
        # the normal secretary list still hides them
        r = self.sec.get("/harvest/admin/updated/?date=2026-11-08")
        self.assertEqual([c["id"] for c in r.data[0]["crops"]], [HarvestCrop.objects.get(harvest_id=hid, crop=self.c_njali).id])
        # errors
        self.assertEqual(self.sec.get("/harvest/admin/cancelled/?date=08-11-2026").status_code, 400)
        self.assertEqual(self.api.get("/harvest/admin/cancelled/").status_code, 403)


class QuickEntryByLocalNameTests(Phase2Base):
    def setUp(self):
        super().setUp()
        SunValleyCrop.objects.create(sunvalley=self.sunvalley, crop_master=self.tomato)  # quick entry takes only list crops

    def test_offline_submit_with_sunvalley_crop(self):
        body = {"farmer_id": self.farmer.id, "harvest_date": "2026-11-07", "crops": [
            {"sunvalley_crop": self.list_njali.id, "grade": "A", "bunch_count": 20, "cut_type": "1.5", "submitted_quantity": 250},
            {"crop": self.tomato.id, "grade": "B", "submitted_quantity": 40},  # old body still works
        ]}
        r = self.sec.post("/harvest/admin/offline-submit/", body, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        ban = r.data["crops"][0]
        self.assertEqual((ban["crop_variety"], ban["local_name"], ban["calculated_kg"]), ("Njali poovan", "Njali poovan", 220.0))
        hc = HarvestCrop.objects.get(id=ban["harvest_crop_id"])
        self.assertEqual((hc.crop_id, hc.crop_variety_id, hc.booking_status), (self.c_njali.id, self.njali.id, "received"))
        lot = Lot.objects.get(harvest_crop=hc)
        self.assertEqual((lot.crop_id, lot.variety_id, lot.grade, lot.total_quantity), (self.banana.id, self.njali.id, "A", Decimal("220.00")))
        self.assertEqual(Lot.objects.get(harvest_crop_id=r.data["crops"][1]["harvest_crop_id"]).variety_id, None)

    def test_offline_submit_auto_registers_list_crop(self):
        robusta = CropVariety.objects.create(name="Robusta", crop_master=self.banana)
        item = SunValleyCrop.objects.create(sunvalley=self.sunvalley, crop_master=self.banana, variety=robusta, local_name="Robusta")
        r = self.sec.post("/harvest/admin/offline-submit/", {"farmer_id": self.farmer.id, "harvest_date": "2026-11-07",
                          "crops": [{"sunvalley_crop": item.id, "grade": "A", "bunch_count": 5, "cut_type": "1", "submitted_quantity": 60}]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        crop = Crop.objects.get(created_by=self.farmer, master_crop=self.banana, variety=robusta)
        self.assertEqual(r.data["crops"][0]["farmer_crop_id"], crop.id)
        self.assertTrue(r.data["crops"][0]["crop_auto_registered"])


class QuickEntryEditDeleteTests(Phase2Base):
    def setUp(self):
        super().setUp()
        SunValleyCrop.objects.create(sunvalley=self.sunvalley, crop_master=self.tomato)  # quick entry takes only list crops

    def _enter(self):
        body = {"farmer_id": self.farmer.id, "harvest_date": "2026-11-07", "crops": [
            {"sunvalley_crop": self.list_njali.id, "grade": "A", "bunch_count": 20, "cut_type": "1.5", "submitted_quantity": 250},
            {"crop": self.tomato.id, "grade": "B", "submitted_quantity": 40},
        ]}
        r = self.sec.post("/harvest/admin/offline-submit/", body, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        return r.data["harvest_id"], r.data["crops"][0]["harvest_crop_id"], r.data["crops"][1]["harvest_crop_id"]

    def test_get_lists_quick_entries(self):
        hid, ban, tom = self._enter()
        r = self.sec.get("/harvest/admin/offline-submit/?date=2026-11-07")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["count"], 1)
        self.assertEqual(r.data["results"][0]["harvest_id"], hid)
        self.assertEqual({c["id"] for c in r.data["results"][0]["crops"]}, {ban, tom})
        self.assertEqual(self.sec.get("/harvest/admin/offline-submit/?date=2026-11-06").data["count"], 0)
        self.assertEqual(self.sec.get("/harvest/admin/offline-submit/?date=7-11-2026").status_code, 400)

    def test_put_banana_and_normal(self):
        hid, ban, tom = self._enter()
        r = self.sec.put("/harvest/admin/offline-submit/", {"crops": [
            {"harvest_crop_id": ban, "submitted_quantity": 300, "bunch_count": 20, "cut_type": "1.5", "grade": "B"},
            {"harvest_crop_id": tom, "submitted_quantity": 55},
        ]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        b = HarvestCrop.objects.get(id=ban)
        self.assertEqual((b.actual_quantity, b.submitted_quantity, b.grade), (Decimal("300"), Decimal("270.00"), "B"))
        self.assertEqual(Lot.objects.get(harvest_crop_id=ban).total_quantity, Decimal("270.00"))
        self.assertEqual(Lot.objects.get(harvest_crop_id=tom).total_quantity, Decimal("55.00"))
        from inventory.models import StockEntry
        self.assertEqual(StockEntry.objects.get(reference_id=f"OFFLINE_{tom}").quantity, Decimal("55.00"))
        # flat body works too
        r = self.sec.put("/harvest/admin/offline-submit/", {"harvest_crop_id": tom, "grade": "C"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["crops"][0]["grade"], "C")

    def test_put_errors(self):
        hid, ban, tom = self._enter()
        self.assertEqual(self.sec.put("/harvest/admin/offline-submit/", {"harvest_crop_id": 999999, "grade": "A"}, format="json").status_code, 404)
        self.assertEqual(self.sec.put("/harvest/admin/offline-submit/", {"grade": "A"}, format="json").status_code, 400)
        r = self.sec.put("/harvest/admin/offline-submit/", {"harvest_crop_id": tom, "submitted_quantity": "abc"}, format="json")
        self.assertEqual(r.status_code, 400)
        # a farmer booking that is not weighed yet is not edited here
        self.book(date="2026-11-08", crop=self.tomato.id, grade="A", expected_quantity=5)
        booked = HarvestCrop.objects.get(submitted_quantity__isnull=True)
        r = self.sec.put("/harvest/admin/offline-submit/", {"harvest_crop_id": booked.id, "submitted_quantity": 5}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("verify", r.data["error"])

    def test_delete(self):
        from inventory.models import StockEntry
        hid, ban, tom = self._enter()
        r = self.sec.delete("/harvest/admin/offline-submit/", {"harvest_crop_id": tom}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertFalse(r.data["harvest_deleted"])
        self.assertFalse(HarvestCrop.all_objects.filter(id=tom).exists())
        self.assertFalse(Lot.objects.filter(harvest_crop_id=tom).exists())
        self.assertFalse(StockEntry.objects.filter(reference_id=f"OFFLINE_{tom}").exists())
        # sold lot cannot be deleted
        lot = Lot.objects.get(harvest_crop_id=ban)
        lot.remaining_quantity = lot.total_quantity - 10
        lot.save()
        r = self.sec.delete("/harvest/admin/offline-submit/", {"harvest_crop_id": ban}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("sold", r.data["error"])
        lot.remaining_quantity = lot.total_quantity
        lot.save()
        # last crop removed -> the empty harvest goes too
        r = self.sec.delete("/harvest/admin/offline-submit/", {"harvest_crop_id": ban}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(r.data["harvest_deleted"])
        self.assertFalse(Harvest.objects.filter(id=hid).exists())
        # farmer cannot use it
        self.assertEqual(self.api.delete("/harvest/admin/offline-submit/", {"harvest_crop_id": ban}, format="json").status_code, 404)

    def test_get_includes_quick_entry_on_booked_day(self):
        hid = self.book(date="2026-11-08", crop=self.tomato.id, grade="A", expected_quantity=5).data["harvest_id"]
        r = self.sec.post("/harvest/admin/offline-submit/", {"farmer_id": self.farmer.id, "harvest_date": "2026-11-08", "crops": [
            {"sunvalley_crop": self.list_njali.id, "grade": "A", "bunch_count": 10, "cut_type": "1", "submitted_quantity": 100},
        ]}, format="json")
        self.assertEqual(r.data["harvest_id"], hid)  # added to the farmer's booked day
        ban = r.data["crops"][0]["harvest_crop_id"]
        r = self.sec.get("/harvest/admin/offline-submit/?date=2026-11-08")
        self.assertEqual(r.data["count"], 1)
        row = r.data["results"][0]
        self.assertEqual((row["harvest_id"], row["source"]), (hid, "farmer_app"))
        self.assertEqual([c["id"] for c in row["crops"]], [ban])  # the booked tomato is not listed


class QuickEntryOwnSunValleyTests(Phase2Base):
    """A secretary's quick entry always puts the stock and lot in the secretary's own SunValley."""

    DAY = "2026-11-07"

    def setUp(self):
        super().setUp()
        self.other = SunValley.objects.create(name="Other SunValley")
        SunValleyCrop.objects.create(sunvalley=self.sunvalley, crop_master=self.tomato)

    def enter(self):
        return self.sec.post("/harvest/admin/offline-submit/", {
            "farmer_id": self.farmer.id, "harvest_date": self.DAY,
            "crops": [{"crop": self.tomato.id, "grade": "A", "submitted_quantity": 40}],
        }, format="json")

    def old_harvest(self, **kwargs):
        return Harvest.objects.create(farmer=self.farmer, harvest_date=self.DAY, status="submitted",
                                      source="farmer_app", **kwargs)

    def test_farmer_of_another_sunvalley_refused(self):
        # the farmer was moved to another SunValley; his old harvest that day is still in this one
        old = self.old_harvest(sunvalley=self.sunvalley)
        FarmerProfile.objects.filter(user=self.farmer).update(sunvalley=self.other)
        r = self.enter()
        self.assertEqual(r.status_code, 400)
        self.assertIn("is a farmer of Other SunValley", r.data["error"])
        self.assertFalse(HarvestCrop.objects.filter(harvest=old).exists())
        self.assertFalse(Lot.objects.exists())

    def test_reused_harvest_of_another_sunvalley_refused_and_not_moved(self):
        old = self.old_harvest(sunvalley=self.other)
        r = self.enter()
        self.assertEqual(r.status_code, 400)
        self.assertIn("belongs to Other SunValley", r.data["error"])
        old.refresh_from_db()
        self.assertEqual(old.sunvalley_id, self.other.id)
        self.assertFalse(HarvestCrop.objects.filter(harvest=old).exists())
        self.assertFalse(Lot.objects.exists())

    def test_reused_harvest_of_an_organization_refused(self):
        from organizations.models import Organization

        org = Organization.objects.create(name="Some Org", code="SORG")
        old = self.old_harvest(organization=org)
        r = self.enter()
        self.assertEqual(r.status_code, 400)
        self.assertIn("belongs to Some Org", r.data["error"])
        old.refresh_from_db()
        self.assertEqual((old.sunvalley_id, old.organization_id), (None, org.id))
        self.assertFalse(Lot.objects.exists())

    def test_reused_harvest_without_sunvalley_gets_the_secretarys(self):
        old = self.old_harvest()
        r = self.enter()
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(set(r.data), {"message", "harvest_id", "status", "crops"})  # answer unchanged
        self.assertEqual(r.data["harvest_id"], old.id)
        old.refresh_from_db()
        self.assertEqual(old.sunvalley_id, self.sunvalley.id)
        lot = Lot.objects.get(harvest_crop_id=r.data["crops"][0]["harvest_crop_id"])
        self.assertEqual(lot.sunvalley_id, self.sunvalley.id)

    def test_reused_harvest_of_own_sunvalley_still_works(self):
        old = self.old_harvest(sunvalley=self.sunvalley)
        r = self.enter()
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["harvest_id"], old.id)
        self.assertEqual(Lot.objects.get().sunvalley_id, self.sunvalley.id)
