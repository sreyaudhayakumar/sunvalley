"""
Recorded responses for every accounts endpoint (see common_testing/snapshot.py).

These tests pin what the apps / Postman receive today. A failure means a response changed:
fix the code, don't re-record, unless the change is wanted.
"""
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import CustomUser, FarmerProfile
from common_testing.snapshot import SnapshotMixin
from sunvalley_secretary.models import SunValley, SunValleyAdmin

API = "/api/v1/accounts/"
OTP = "1234"


@patch("accounts.services.sms_service.send_otp_sms", return_value=True)
@patch("accounts.services.sms_service.generate_legacy_code", return_value=OTP)
@patch("accounts.services.sms_service.generate_numeric_code", return_value=OTP)
class AccountsSnapshotTests(SnapshotMixin, TestCase):
    def setUp(self):
        cache.clear()  # login lockouts, throttles, MPIN-reset window
        self.client = APIClient(raise_request_exception=False)
        self.sunvalley = SunValley.objects.create(name="Snapshot SunValley")
        self.secretary = CustomUser.objects.create_user(
            phone_number="+919800000001", password="1111", name="Secretary",
            user_type=CustomUser.SUNVALLEY_ADMIN, is_verified=True,
        )
        SunValleyAdmin.objects.create(user=self.secretary, sunvalley=self.sunvalley)
        self.farmer = CustomUser.objects.create_user(
            phone_number="+919800000002", password="2222", name="Farmer One",
            user_type=CustomUser.FARMER, is_verified=True,
        )
        FarmerProfile.objects.create(user=self.farmer, sunvalley=self.sunvalley)
        self.unverified = CustomUser.objects.create_user(
            phone_number="+919800000003", password="3333", name="Unverified",
            user_type=CustomUser.FARMER, is_verified=False,
        )

    def post(self, path, data=None, **extra):
        return self.client.post(API + path, data or {}, format="json", **extra)

    # ------------------------------------------------------------------ MPIN login
    def test_login(self, *_):
        self.assert_snapshot("login_ok", self.post("login/", {"phone_number": "9800000002", "mpin": "2222"}))
        self.assert_snapshot("login_wrong_mpin", self.post("login/", {"phone_number": "9800000002", "mpin": "9999"}))
        self.assert_snapshot("login_unknown_phone", self.post("login/", {"phone_number": "9800000099", "mpin": "2222"}))
        self.assert_snapshot("login_bad_phone", self.post("login/", {"phone_number": "12", "mpin": "2222"}))
        self.assert_snapshot("login_missing_fields", self.post("login/", {}))
        self.assert_snapshot("login_unverified", self.post("login/", {"phone_number": "9800000003", "mpin": "3333"}))
        self.assert_snapshot(
            "login_wrong_apk",
            self.post("login/", {"phone_number": "9800000002", "mpin": "2222", "apk_type": "sunvalley_admin"}),
        )
        self.assert_snapshot("login_get_not_allowed", self.client.get(API + "login/"))

    def test_tokens_and_logout(self, *_):
        tokens = self.post("login/", {"phone_number": "9800000002", "mpin": "2222"}).json()
        self.assert_snapshot("token_refresh_ok", self.post("token/refresh/", {"refresh": tokens["refresh"]}))
        self.assert_snapshot("token_refresh_bad", self.post("token/refresh/", {"refresh": "nope"}))
        self.assert_snapshot("token_verify_ok", self.post("token/verify/", {"token": tokens["access"]}))
        self.assert_snapshot("token_verify_bad", self.post("token/verify/", {"token": "nope"}))
        self.assert_snapshot(
            "bearer_request_ok",
            self.client.get(API + "manager/profile/", HTTP_AUTHORIZATION=f"Bearer {tokens['access']}"),
        )
        self.assert_snapshot("logout_ok", self.post("logout/", {"refresh": tokens["refresh"]}))
        self.assert_snapshot("logout_again", self.post("logout/", {"refresh": tokens["refresh"]}))
        self.assert_snapshot("logout_empty", self.post("logout/"))

    def test_update_fcm_token(self, *_):
        self.assert_snapshot("fcm_unauthenticated", self.post("update-fcm-token/", {"fcm_token": "x"}))
        self.client.force_authenticate(self.farmer)
        self.assert_snapshot("fcm_missing", self.post("update-fcm-token/"))
        self.assert_snapshot("fcm_ok", self.post("update-fcm-token/", {"fcm_token": "abc"}))

    # ------------------------------------------------------------------ sign-up
    def test_signup(self, *_):
        body = {
            "name": "New Manager", "phone_number": "9800000010", "user_type": CustomUser.FARMER,
            "mpin": "4444", "confirm_mpin": "4444",
        }
        self.assert_snapshot("signup_ok", self.post("signup/manager/", body))
        self.assert_snapshot("signup_resend", self.post("signup/manager/", body))
        self.assert_snapshot(
            "signup_other_type", self.post("signup/manager/", {**body, "user_type": CustomUser.DEPUTY_MANAGER})
        )
        self.assert_snapshot("signup_mpin_mismatch", self.post("signup/manager/", {**body, "confirm_mpin": "5555"}))
        self.assert_snapshot(
            "signup_short_mpin", self.post("signup/manager/", {**body, "mpin": "1", "confirm_mpin": "1"})
        )
        self.assert_snapshot(
            "signup_existing_phone", self.post("signup/manager/", {**body, "phone_number": "9800000002"})
        )
        self.assert_snapshot(
            "signup_org_admin_no_org",
            self.post(
                "signup/manager/",
                {**body, "phone_number": "9800000011", "user_type": CustomUser.ORGANIZATION_ADMIN},
            ),
        )
        self.assert_snapshot("signup_missing_fields", self.post("signup/manager/"))
        self.assert_snapshot(
            "signup_verify_wrong_otp",
            self.post("signup/manager/verify/", {"phone_number": "9800000010", "otp": "0000"}),
        )
        self.assert_snapshot("signup_verify_no_phone", self.post("signup/manager/verify/", {"otp": OTP}))
        self.assert_snapshot(
            "signup_verify_ok", self.post("signup/manager/verify/", {"phone_number": "9800000010", "otp": OTP})
        )
        self.assert_snapshot("signup_after_verify", self.post("signup/manager/", body))

    # ------------------------------------------------------------------ forgot MPIN
    def test_mpin_reset(self, *_):
        phone = {"phone_number": "9800000002"}
        new = {"new_mpin": "5678", "confirm_new_mpin": "5678"}
        self.assert_snapshot("reset_request_ok", self.post("otp/request-password/", phone))
        self.assert_snapshot(
            "reset_request_unknown", self.post("otp/request-password/", {"phone_number": "9800000099"})
        )
        self.assert_snapshot(
            "reset_request_unverified", self.post("otp/request-password/", {"phone_number": "9800000003"})
        )
        self.assert_snapshot(
            "reset_request_not_farmer", self.post("otp/request-password/", {"phone_number": "9800000001"})
        )
        self.assert_snapshot("reset_request_bad_phone", self.post("otp/request-password/", {"phone_number": "12"}))
        self.assert_snapshot("reset_before_verify", self.post("reset-password/", {**phone, **new}))
        self.assert_snapshot("reset_verify_wrong", self.post("otp/verify-password/", {**phone, "otp": "0000"}))
        self.assert_snapshot("reset_verify_no_phone", self.post("otp/verify-password/", {"otp": OTP}))
        self.assert_snapshot("reset_verify_ok", self.post("otp/verify-password/", {**phone, "otp": OTP}))
        self.assert_snapshot("reset_missing_mpin", self.post("reset-password/", phone))
        self.assert_snapshot(
            "reset_mismatch", self.post("reset-password/", {**phone, "new_mpin": "5678", "confirm_new_mpin": "5679"})
        )
        self.assert_snapshot(
            "reset_short", self.post("reset-password/", {**phone, "new_mpin": "12", "confirm_new_mpin": "12"})
        )
        self.assert_snapshot("reset_ok", self.post("reset-password/", {**phone, **new}))
        self.assert_snapshot("reset_login_new_mpin", self.post("login/", {**phone, "mpin": "5678"}))
        self.assert_snapshot("resend_ok", self.post("resend-otp/", phone))
        self.assert_snapshot("resend_unknown", self.post("resend-otp/", {"phone_number": "9800000099"}))
        self.assert_snapshot("resend_no_phone", self.post("resend-otp/"))

    # ------------------------------------------------------------------ phone change
    def test_phone_change(self, *_):
        self.assert_snapshot(
            "phone_change_unauthenticated",
            self.post("change-phone/request-otp/", {"phone_number": "9800000050"}),
        )
        self.client.force_authenticate(self.farmer)
        self.assert_snapshot("phone_change_bad_phone", self.post("change-phone/request-otp/", {"phone_number": "12"}))
        self.assert_snapshot(
            "phone_change_taken", self.post("change-phone/request-otp/", {"phone_number": "9800000001"})
        )
        self.assert_snapshot(
            "phone_change_request_ok", self.post("change-phone/request-otp/", {"phone_number": "9800000050"})
        )
        self.assert_snapshot("phone_change_verify_bad_format", self.post("change-phone/verify/", {"otp": "12a"}))
        self.assert_snapshot("phone_change_verify_wrong", self.post("change-phone/verify/", {"otp": "0000"}))
        self.assert_snapshot("phone_change_verify_ok", self.post("change-phone/verify/", {"otp": OTP}))

    # ------------------------------------------------------------------ profile
    def test_profile(self, *_):
        url = API + "manager/profile/"
        self.assert_snapshot("profile_unauthenticated", self.client.get(url))
        self.client.force_authenticate(self.farmer)
        self.assert_snapshot("profile_farmer_get", self.client.get(url))
        self.assert_snapshot(
            "profile_farmer_patch", self.client.patch(url, {"house_name": "Snapshot House"}, format="json")
        )
        self.assert_snapshot("profile_farmer_patch_bad", self.client.patch(url, {"aadhar_number": "12"}, format="json"))
        self.client.force_authenticate(self.secretary)
        self.assert_snapshot("profile_secretary_no_header", self.client.get(url))
        self.assert_snapshot(
            "profile_secretary_with_header", self.client.get(url, HTTP_X_FARMER_ID=str(self.farmer.id))
        )
        self.assert_snapshot("profile_secretary_bad_header", self.client.get(url, HTTP_X_FARMER_ID="abc"))

    # ------------------------------------------------------------------ farmer trusted-phone login
    def test_farmer_login_flow(self, *_):
        phone = "9800000002"
        self.assert_snapshot(
            "farmer_status_unknown", self.post("farmer/login-status/", {"phone_number": "9800000099"})
        )
        self.assert_snapshot("farmer_status_new_phone", self.post("farmer/login-status/", {"phone_number": phone}))
        self.assert_snapshot("farmer_status_bad_phone", self.post("farmer/login-status/", {"phone_number": "12"}))
        self.assert_snapshot(
            "farmer_login_untrusted", self.post("farmer/login/", {"phone_number": phone, "device_id": "dev-1"})
        )
        cache.clear()  # the failure counter from the login above
        self.assert_snapshot("farmer_otp_request_cooldown", self.post("farmer/otp/request/", {"phone_number": phone}))
        self.assert_snapshot(
            "farmer_otp_request_unknown", self.post("farmer/otp/request/", {"phone_number": "9800000099"})
        )
        self.assert_snapshot(
            "farmer_otp_verify_wrong",
            self.post("farmer/otp/verify/", {"phone_number": phone, "otp": "0000", "device_id": "dev-1"}),
        )
        self.assert_snapshot(
            "farmer_otp_verify_bad_format",
            self.post("farmer/otp/verify/", {"phone_number": phone, "otp": "12", "device_id": "dev-1"}),
        )
        verified = self.post(
            "farmer/otp/verify/", {"phone_number": phone, "otp": OTP, "device_id": "dev-1", "device_name": "Phone"}
        )
        self.assert_snapshot("farmer_otp_verify_ok_lock_required", verified)
        device_token = verified.json()["device_token"]

        trusted = {"phone_number": phone, "device_id": "dev-1", "device_token": device_token}
        self.assert_snapshot("farmer_status_trusted", self.post("farmer/login-status/", trusted))
        self.assert_snapshot("farmer_login_needs_mpin", self.post("farmer/login/", trusted))
        self.assert_snapshot("farmer_login_wrong_mpin", self.post("farmer/login/", {**trusted, "mpin": "9999"}))
        login = self.post("farmer/login/", {**trusted, "mpin": "2222"})
        self.assert_snapshot("farmer_login_ok", login)

        auth = {"HTTP_AUTHORIZATION": f"Bearer {login.json()['access']}"}
        pattern = {"method": "pattern", "pattern": [0, 1, 2, 5]}
        self.assert_snapshot("farmer_method_get", self.client.get(API + "farmer/login-method/", **auth))
        self.assert_snapshot("farmer_method_missing_current", self.post("farmer/login-method/", pattern, **auth))
        self.assert_snapshot(
            "farmer_method_wrong_current",
            self.post("farmer/login-method/", {**pattern, "current_mpin": "9999"}, **auth),
        )
        self.assert_snapshot(
            "farmer_method_bad_pattern",
            self.post(
                "farmer/login-method/",
                {"method": "pattern", "pattern": [0, 0, 1, 2], "current_mpin": "2222"},
                **auth,
            ),
        )
        self.assert_snapshot(
            "farmer_method_mpin_mismatch",
            self.post("farmer/login-method/", {"method": "mpin", "mpin": "1234", "confirm_mpin": "4321"}, **auth),
        )
        self.assert_snapshot(
            "farmer_method_set_pattern",
            self.post("farmer/login-method/", {**pattern, "current_mpin": "2222"}, **auth),
        )
        self.assert_snapshot(
            "farmer_login_pattern_ok", self.post("farmer/login/", {**trusted, "pattern": [0, 1, 2, 5]})
        )
        self.assert_snapshot(
            "farmer_login_pattern_wrong", self.post("farmer/login/", {**trusted, "pattern": [0, 1, 2, 4]})
        )

        device_id = self.client.get(API + "farmer/login-method/", **auth).json()["devices"][0]["id"]
        self.assert_snapshot(
            "farmer_device_revoke_missing", self.client.delete(API + "farmer/devices/999999/", **auth)
        )
        self.assert_snapshot(
            "farmer_device_revoke_ok", self.client.delete(API + f"farmer/devices/{device_id}/", **auth)
        )
        self.assert_snapshot("farmer_after_revoke", self.client.get(API + "farmer/login-method/", **auth))

    def test_farmer_reset_lock_flow(self, *_):
        phone = "9800000002"
        self.assert_snapshot("farmer_otp_request_ok", self.post("farmer/otp/request/", {"phone_number": phone}))
        verified = self.post(
            "farmer/otp/verify/",
            {"phone_number": phone, "otp": OTP, "device_id": "dev-2", "purpose": "reset_lock"},
        )
        self.assert_snapshot("farmer_otp_verify_reset_lock", verified)
        auth = {"HTTP_AUTHORIZATION": f"Bearer {verified.json()['access']}"}
        self.assert_snapshot("farmer_reset_method_get", self.client.get(API + "farmer/login-method/", **auth))
        self.assert_snapshot("farmer_reset_set_none", self.post("farmer/login-method/", {"method": "none"}, **auth))
        trusted = {"phone_number": phone, "device_id": "dev-2", "device_token": verified.json()["device_token"]}
        self.assert_snapshot("farmer_login_no_lock", self.post("farmer/login/", trusted))

    def test_farmer_endpoints_wrong_role(self, *_):
        self.client.force_authenticate(self.secretary)
        self.assert_snapshot("farmer_method_as_secretary", self.client.get(API + "farmer/login-method/"))
        self.assert_snapshot("farmer_revoke_as_secretary", self.client.delete(API + "farmer/devices/1/"))
