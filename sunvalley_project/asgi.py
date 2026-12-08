"""
ASGI entry point: normal HTTP requests go to Django; WebSocket connections go to the
Channels routes below, after the JWT login in accounts/ws_auth.py.

  wss://<host>/ws/query/<query_id>/?token=<access>   crop clinic chat (crop_clinic/ws_query_routing.py)
  wss://<host>/ws/settlement/?token=<access>         farmer live payment / harvest updates
  wss://<host>/?token=<access>                       same as ws/settlement/ (older path)

Needs an ASGI server (daphne / uvicorn) and the channel layer (Redis, settings.CHANNEL_LAYERS).
"""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'sunvalley_project.settings')

# Django must be set up before the routes (which import models) are loaded.
django_asgi_app = get_asgi_application()

from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402

from accounts.ws_auth import JWTAuthMiddleware  # noqa: E402
from crop_clinic.ws_query_routing import websocket_urlpatterns as crop_clinic_ws  # noqa: E402
from Traders.ws_routing import websocket_urlpatterns as traders_ws  # noqa: E402

# No Origin check: the phone apps send no Origin header and the web app is on another domain.
# Every socket logs in with the JWT token (accounts/ws_auth.py), not cookies, so a page on
# another site cannot borrow a user's login.
application = ProtocolTypeRouter({
    "http": django_asgi_app,
    "websocket": JWTAuthMiddleware(URLRouter(crop_clinic_ws + traders_ws)),
})
