"""
Per-phone lockout after repeated login failures.

Separate scopes ("login" and "otp") mean an attacker who locks a farmer's MPIN
login cannot also block the farmer's OTP login.

Needs a shared cache (Redis) in production: LocMemCache is per process, so each
gunicorn worker would keep its own counter.
"""
from django.core.cache import cache

SCOPE_LOGIN = "login"
SCOPE_OTP = "otp"

MAX_FAILURES = 5
LOCK_SECONDS = 15 * 60


def _key(scope, phone_number):
    return f"farmer-{scope}-fail:{phone_number}"


def is_locked(scope, phone_number):
    return cache.get(_key(scope, phone_number), 0) >= MAX_FAILURES


def record_failure(scope, phone_number):
    key = _key(scope, phone_number)
    if not cache.add(key, 1, LOCK_SECONDS):
        try:
            cache.incr(key)
        except ValueError:  # expired between add() and incr()
            cache.set(key, 1, LOCK_SECONDS)


def clear_failures(scope, phone_number):
    cache.delete(_key(scope, phone_number))
