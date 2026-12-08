"""
Log in a WebSocket connection with the same JWT access token as the API.

The token is read from the query string (`wss://.../ws/query/<id>/?token=<access>`, which
browsers need because they cannot set headers on a WebSocket) or from an
`Authorization: Bearer <access>` header (the phone apps can send it).
It is checked exactly like an API request (TrustedDeviceJWTAuthentication), so an expired
token or a removed phone is refused. scope["user"] is the user, or AnonymousUser.
"""
from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from django.contrib.auth.models import AnonymousUser


def _token_from_scope(scope):
    query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
    if query.get("token"):
        return query["token"][0]
    for name, value in scope.get("headers", []):
        if name == b"authorization":
            parts = value.decode("latin-1").split()
            if len(parts) == 2 and parts[0].lower() == "bearer":
                return parts[1]
    return None


@database_sync_to_async
def _user_for_token(raw_token):
    from accounts.authentication import TrustedDeviceJWTAuthentication
    from rest_framework_simplejwt.exceptions import AuthenticationFailed, InvalidToken

    auth = TrustedDeviceJWTAuthentication()
    try:
        return auth.get_user(auth.get_validated_token(raw_token))
    except (InvalidToken, AuthenticationFailed):
        return AnonymousUser()


class JWTAuthMiddleware:
    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        token = _token_from_scope(scope)
        user = await _user_for_token(token) if token else AnonymousUser()
        if not getattr(user, "is_active", False):
            user = AnonymousUser()
        return await self.inner({**scope, "user": user}, receive, send)
