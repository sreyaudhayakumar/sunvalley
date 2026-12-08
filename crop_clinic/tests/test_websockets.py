"""WebSockets wired in sunvalley_project/asgi.py: crop clinic chat (ws/query/<id>/) and farmer live
updates (ws/settlement/ and the bare path), with the same JWT login as the API."""
from types import SimpleNamespace
from unittest import mock

from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from accounts.models import CustomUser, TrustedDevice
from accounts.services.authentication_service import DEVICE_CLAIM
from common_testing.fixtures import build_sunvalley_world, make_user
from crop_clinic.models import ExpertQuery
from harvest.views.realtime import _push_harvest_update
from sunvalley_project.asgi import application

IN_MEMORY = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}


def token(user, device=None):
    access = AccessToken.for_user(user)
    if device is not None:
        access[DEVICE_CLAIM] = device.pk
    return str(access)


@override_settings(CHANNEL_LAYERS=IN_MEMORY)
class WebsocketTests(TestCase):
    def setUp(self):
        for target in (
            "crop_clinic.services.notification_service.send_notification_push",
            # Channels closes "old" DB connections around each DB call; inside a TestCase that
            # would close the test's own connection, so it is switched off here (tests only).
            "channels.db.close_old_connections",
        ):
            patcher = mock.patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.w = build_sunvalley_world()
        self.query = ExpertQuery.objects.create(farmer=self.w.farmer, crop=self.w.crop, query_title="Leaf spots")
        self.clinic_admin = make_user("+919877000101", "Clinic Admin", CustomUser.CROP_CLINIC_ADMIN)

    # ---- helpers
    def connects(self, path):
        async def run():
            communicator = WebsocketCommunicator(application, path)
            connected, code = await communicator.connect()
            await communicator.disconnect()
            return connected, code
        return async_to_sync(run)()

    def chat_path(self, user=None, raw=None):
        path = f"/ws/query/{self.query.id}/"
        if raw is not None:
            return path + f"?token={raw}"
        return path + (f"?token={token(user)}" if user else "")

    # ---- crop clinic chat
    def test_farmer_receives_admin_reply_live(self):
        admin = APIClient()
        admin.force_authenticate(self.clinic_admin)

        async def run():
            communicator = WebsocketCommunicator(application, self.chat_path(self.w.farmer))
            connected, _code = await communicator.connect()
            self.assertTrue(connected)
            await communicator.send_to(text_data="ping")
            self.assertEqual(await communicator.receive_from(timeout=5), "pong")
            r = await database_sync_to_async(admin.post)(
                f"/api/v1/crop-clinic/admin/expert-queries/{self.query.id}/respond/",
                {"response_text": "Spray copper oxychloride"}, format="multipart",
            )
            self.assertEqual(r.status_code, 201, r.content)
            message = await communicator.receive_json_from(timeout=5)
            await communicator.disconnect()
            return message

        message = async_to_sync(run)()
        self.assertEqual(message["data"]["response_text"], "Spray copper oxychloride")

    def test_allowed_admins_can_join(self):
        self.assertTrue(self.connects(self.chat_path(self.clinic_admin))[0])
        self.assertTrue(self.connects(self.chat_path(self.w.admin))[0])  # secretary of the farmer's SunValley

    def test_refused_without_login_or_access(self):
        self.assertEqual(self.connects(self.chat_path()), (False, 4403))
        self.assertEqual(self.connects(self.chat_path(raw="not-a-token")), (False, 4403))
        self.assertEqual(self.connects(self.chat_path(self.w.farmer2)), (False, 4403))      # another farmer
        self.assertEqual(self.connects(self.chat_path(self.w.other_admin)), (False, 4403))  # other SunValley
        self.assertEqual(self.connects("/ws/query/00000000-0000-0000-0000-000000000000/?token="
                                       + token(self.w.farmer)), (False, 4403))

    def test_removed_phone_is_refused(self):
        device = TrustedDevice.objects.create(user=self.w.farmer, device_id="phone-1", token_hash="x", revoked=True)
        self.assertEqual(self.connects(self.chat_path(raw=token(self.w.farmer, device))), (False, 4403))

    def test_authorization_header_works_too(self):
        async def run():
            communicator = WebsocketCommunicator(
                application, f"/ws/query/{self.query.id}/",
                headers=[(b"authorization", f"Bearer {token(self.w.farmer)}".encode())],
            )
            connected, _code = await communicator.connect()
            await communicator.disconnect()
            return connected
        self.assertTrue(async_to_sync(run)())

    def test_reply_still_saved_when_live_push_fails(self):
        admin = APIClient()
        admin.force_authenticate(self.clinic_admin)
        with mock.patch("crop_clinic.views.admin_query_views.get_channel_layer", side_effect=ConnectionError("redis down")):
            r = admin.post(f"/api/v1/crop-clinic/admin/expert-queries/{self.query.id}/respond/",
                           {"response_text": "Water less"}, format="multipart")
        self.assertEqual(r.status_code, 201, r.content)

    # ---- farmer live updates
    def test_farmer_settlement_socket_both_paths(self):
        for path in ("/ws/settlement/", "/"):
            async def run(path=path):
                communicator = WebsocketCommunicator(application, f"{path}?token={token(self.w.farmer)}")
                connected, _code = await communicator.connect()
                self.assertTrue(connected, path)
                await database_sync_to_async(_push_harvest_update)(self.w.farmer, SimpleNamespace(id=42))
                message = await communicator.receive_json_from(timeout=5)
                await communicator.disconnect()
                return message
            message = async_to_sync(run)()
            self.assertEqual(message, {"type": "settlement_update", "data": {"action": "harvest_update", "harvest_id": "42"}})

    def test_settlement_socket_only_for_farmers(self):
        self.assertEqual(self.connects("/ws/settlement/"), (False, 4403))
        self.assertEqual(self.connects(f"/ws/settlement/?token={token(self.w.admin)}"), (False, 4403))
