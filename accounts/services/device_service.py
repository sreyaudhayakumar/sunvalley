"""Trusted phones for the farmer login: register after OTP, verify on later logins, revoke."""
import hashlib
import hmac
import secrets

from django.utils import timezone

from accounts.models import TrustedDevice

DEVICE_TOKEN_BYTES = 32


def hash_device_token(raw_token):
    return hashlib.sha256(raw_token.encode()).hexdigest()


def register_device(user, device_id, name=""):
    """Create or refresh the device. Returns (device, raw_token); the app sees the token only once."""
    raw_token = secrets.token_urlsafe(DEVICE_TOKEN_BYTES)
    device, _ = TrustedDevice.objects.update_or_create(
        user=user,
        device_id=device_id,
        defaults={
            "token_hash": hash_device_token(raw_token),
            "name": name or "",
            "revoked": False,
            "last_used_at": None,
        },
    )
    return device,raw_token


def verify_device(user, device_id, raw_token):
    """Return the matching active device (and stamp last_used_at), or None."""
    if not device_id or not raw_token:
        return None

    device = TrustedDevice.objects.filter(user=user, device_id=device_id, revoked=False).first()
    if device is None or not hmac.compare_digest(device.token_hash, hash_device_token(raw_token)):
        return None

    device.last_used_at = timezone.now()
    device.save(update_fields=["last_used_at"])
    return device


def find_trusted_device(user, raw_token, device_id=None):
    """
    Read-only check for the public login-status API: the active device whose token
    matches, or None. Does not stamp last_used_at. `device_id`, if given, must match too.
    """
    if not raw_token:
        return None
    devices = TrustedDevice.objects.filter(user=user, revoked=False)
    if device_id:
        devices = devices.filter(device_id=device_id)
    token_hash = hash_device_token(raw_token)
    for device in devices:
        if hmac.compare_digest(device.token_hash, token_hash):
            return device
    return None


def list_active_devices(user):
    return list(
        user.trusted_devices.filter(revoked=False).values("id", "device_id", "name", "created_at", "last_used_at")
    )


def revoke_device(device):
    """Remove a trusted phone and end its open session (its refresh tokens are blacklisted)."""
    device.revoked = True
    device.save(update_fields=["revoked"])
    from . import authentication_service  # avoid a circular import

    authentication_service.revoke_device_tokens(device)

def revoke_all_devices(user):
    user.trusted_devices.update(revoked=True)
