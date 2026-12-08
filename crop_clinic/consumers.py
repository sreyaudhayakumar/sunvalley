# crop_clinic/consumers.py
"""
WebSocket consumers. The user comes from the JWT login in accounts/ws_auth.py.

ExpertQueryConsumer       ws/query/<query_id>/   live crop clinic chat: each new message of the
                          query arrives as {"data": <QueryResponse>}. Only the query's farmer and
                          the admins who can see the query (same rule as the admin list) may join.
FarmerSettlementConsumer  ws/settlement/         a farmer's live payment / harvest updates:
                          {"type": "settlement_update", "data": {...}}.
Both answer the text "ping" with "pong". A refused connection is closed with code 4403.
"""
import json
import logging

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.core.exceptions import ValidationError

from .models import ExpertQuery

logger = logging.getLogger(__name__)

FORBIDDEN = 4403


@database_sync_to_async
def _can_join_query(user, query_id):
    from crop_clinic.services.notification_service import get_admins_for_farmer

    try:
        query = ExpertQuery.objects.select_related("farmer").get(id=query_id)
    except (ExpertQuery.DoesNotExist, ValidationError, ValueError):
        return False
    if query.farmer_id == user.id:
        return True
    return get_admins_for_farmer(query.farmer).filter(pk=user.pk).exists()


class ExpertQueryConsumer(AsyncWebsocketConsumer):

    async def connect(self):
        user = self.scope.get("user")
        self.query_id = self.scope["url_route"]["kwargs"]["query_id"]
        if not user or user.is_anonymous or not await _can_join_query(user, self.query_id):
            await self.close(code=FORBIDDEN)
            return

        self.room_group_name = f"query_{self.query_id}"
        await self.channel_layer.group_add(self.room_group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if hasattr(self, "room_group_name"):  # not set when the connection was refused
            await self.channel_layer.group_discard(self.room_group_name, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        if text_data == "ping":
            await self.send(text_data="pong")

    async def chat_message(self, event):
        await self.send(text_data=json.dumps({"data": event["data"]}))


class FarmerSettlementConsumer(AsyncWebsocketConsumer):

    async def connect(self):
        from accounts.models import CustomUser

        user = self.scope.get("user")
        if not user or user.is_anonymous or user.user_type != CustomUser.FARMER:
            await self.close(code=FORBIDDEN)
            return

        self.group_name = f"farmer_{user.id}"
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if hasattr(self, "group_name"):  # guard if close() called before group_add
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        # Handle client pings
        if text_data == "ping":
            await self.send(text_data="pong")

    async def settlement_update(self, event):
        await self.send(text_data=json.dumps({
            "type": "settlement_update",
            "data": event["data"]
        }))
