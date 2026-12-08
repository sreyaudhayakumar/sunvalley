"""Small helpers shared by the accounts views."""
from rest_framework import status
from rest_framework.response import Response

from accounts.validators import clean_phone_number


def error_response(message, status_code=status.HTTP_400_BAD_REQUEST):
    return Response({"error": message}, status=status_code)


def service_error_response(exc):
    """Turn a services.exceptions.ServiceError into the {"error": ...} format the apps expect."""
    return error_response(exc.message, exc.status_code)


def phone_from_request(request):
    """Raw `phone_number` from the body, cleaned with the legacy rule, or None when missing."""
    raw = request.data.get("phone_number")
    return clean_phone_number(raw) if raw else None
