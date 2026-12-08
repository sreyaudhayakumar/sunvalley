"""Role-based DRF permissions shared by all apps."""
from rest_framework.permissions import BasePermission

from .models import CustomUser


def _is_logged_in(user):
    return bool(user and user.is_authenticated)


class IsFarmer(BasePermission):
    message = "Only farmers can do this."

    def has_permission(self, request, view):
        return _is_logged_in(request.user) and request.user.user_type == CustomUser.FARMER


class IsSunValleySecretary(BasePermission):
    """SunValley admin == secretary. Must also be linked to a SunValley."""

    message = "Only the SunValley secretary can do this."

    def has_permission(self, request, view):
        user = request.user
        return _is_logged_in(user) and user.user_type == CustomUser.SUNVALLEY_ADMIN and hasattr(user, "sunvalleyadmin")


class IsPlatformStaff(BasePermission):
    """For platform-wide admin actions (assigning secretaries / managers, SunValley CRUD)."""

    message = "Only platform staff can do this."

    def has_permission(self, request, view):
        user = request.user
        return _is_logged_in(user) and (user.is_staff or user.is_superuser)
