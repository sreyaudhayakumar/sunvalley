"""Crop clinic live chat: wss://<host>/ws/query/<query_id>/?token=<access> (see consumers.py)."""
from django.urls import re_path

from .consumers import ExpertQueryConsumer

websocket_urlpatterns = [
    re_path(r"^ws/query/(?P<query_id>[0-9a-f-]+)/$", ExpertQueryConsumer.as_asgi()),
]
