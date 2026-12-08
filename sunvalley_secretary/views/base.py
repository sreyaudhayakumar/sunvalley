"""Shared helpers for the sunvalley views (same {"error": ...} format as accounts)."""
from accounts.views.base import error_response, service_error_response

NOT_SUNVALLEY_ADMIN = "User is not a SunValley admin"
ONLY_SUNVALLEY_ADMIN = "Only SunValley admin allowed"

__all__ = ["NOT_SUNVALLEY_ADMIN", "ONLY_SUNVALLEY_ADMIN", "error_response", "service_error_response"]
