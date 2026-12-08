"""Shared helpers for the crops views (same {"error": ...} format as accounts)."""
from accounts.views.base import error_response, service_error_response

__all__ = ["error_response", "service_error_response"]
