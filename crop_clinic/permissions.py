from accounts.services.farmer_context import farmer_or_self
from rest_framework.permissions import BasePermission


class IsCropClinicAdmin(BasePermission):
    def has_permission(self, request, view):
        return (
            request.user.is_authenticated
            and request.user.user_type == "crop_clinic_admin"
        )


class IsFarmerOwner(BasePermission):
    def has_object_permission(self, request, view, obj):
        return obj.farmer == farmer_or_self(request)


class IsSunValleyAdmin(BasePermission):
    def has_permission(self, request, view):
        return (
            request.user.is_authenticated
            and request.user.user_type == "sunvalley_admin"
        )
    
class IsOrganizationAdmin(BasePermission):

    def has_permission(self, request, view):

        return (
            request.user.is_authenticated
            and request.user.user_type
            == "organization_admin"
        )