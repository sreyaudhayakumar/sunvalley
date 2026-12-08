"""Farmer live updates (payments, harvest changes) - group farmer_<id>, see crop_clinic/consumers.py."""
from django.urls import re_path

from crop_clinic.consumers import FarmerSettlementConsumer

websocket_urlpatterns = [
    re_path(r"^ws/settlement/$", FarmerSettlementConsumer.as_asgi()),
    # older path: the bare host (wss://<host>/), kept for app builds that already connect there
    re_path(r"^$", FarmerSettlementConsumer.as_asgi()),
]
