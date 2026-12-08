from rest_framework.permissions import BasePermission


class IsDeputyManager(BasePermission):
    """Allows access only to authenticated users with user_type
    'deputy_manager'."""

    def has_permission(self, request, view):
        return (
            request.user.is_authenticated
            and request.user.user_type == "deputy_manager"
        )