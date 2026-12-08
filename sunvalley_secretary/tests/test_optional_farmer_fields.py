"""Secretary registers a farmer: phone_number is optional (stored as null when empty)."""
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import CustomUser
from sunvalley_secretary.models import SunValley, SunValleyAdmin

URL = "/api/v1/sunvalley/secretary/farmers/"


class OptionalPhoneTests(TestCase):
    def setUp(self):
        self.sunvalley = SunValley.objects.create(name="V1")
        sec = CustomUser.objects.create_user(phone_number="+919800000101", password="x", name="Sec",
                                             user_type=CustomUser.SUNVALLEY_ADMIN)
        SunValleyAdmin.objects.create(user=sec, sunvalley=self.sunvalley)
        self.c = APIClient()
        self.c.force_authenticate(sec)

    def register(self, **body):
        return self.c.post(URL, {"name": "Farmer", **body}, format="json")

    def test_without_phone(self):
        r = self.register(name="abhishek")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertIsNone(r.data["phone_number"])
        self.assertEqual(r.data["status"], "pending_first_login")
        user = CustomUser.objects.get(pk=r.data["id"])
        self.assertIsNone(user.phone_number)

    def test_blank_phone_is_stored_as_null_so_many_farmers_can_have_none(self):
        for name in ("A", "B"):
            r = self.register(name=name, phone_number="")
            self.assertEqual(r.status_code, 201, r.data)
        r = self.register(name="C", phone_number=None)
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(CustomUser.objects.filter(user_type=CustomUser.FARMER, phone_number__isnull=True).count(), 3)

    def test_given_phone_is_still_checked(self):
        self.assertEqual(self.register(phone_number="9947942405").status_code, 201)
        r = self.register(phone_number="9947942405")
        self.assertEqual(r.status_code, 400)
        self.assertIn("phone_number", r.data)
        r = self.register(phone_number="12345")
        self.assertEqual(r.status_code, 400)
        self.assertIn("phone_number", r.data)

    def test_name_still_required(self):
        r = self.c.post(URL, {}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(set(r.data), {"name"})

    def test_add_phone_later(self):
        fid = self.register(name="abhishek").data["id"]
        r = self.c.patch(URL + f"{fid}/", {"phone_number": "9947942405"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(r.data["phone_number"].endswith("9947942405"))
