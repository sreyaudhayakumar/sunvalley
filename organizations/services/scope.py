"""
Which farmers the organization screens show, by role:

- organization admin -> farmers of their organization
- secretary (SunValley admin) -> farmers of their SunValley
- deputy manager -> active farmers of their assigned SunValleys
  (optional ?sunvalley_id=<id> narrows it to one of them)
"""
from django.utils.translation import gettext as _
from rest_framework import status
from rest_framework.permissions import BasePermission

from accounts.models import CustomUser
from organizations.models import OrganizationAdminProfile
from sunvalley_secretary.services import farmer_directory, group_service

ALLOWED_ROLES = (CustomUser.ORGANIZATION_ADMIN, CustomUser.SUNVALLEY_ADMIN, CustomUser.DEPUTY_MANAGER)


class IsFarmerViewer(BasePermission):
    """Organization admin, SunValley secretary or deputy manager."""

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.user_type in ALLOWED_ROLES)


class ScopeError(Exception):
    def __init__(self, message, status_code=status.HTTP_404_NOT_FOUND):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def farmers_for(request):
    """The farmers queryset the requesting user may see. Raises ScopeError."""
    user = request.user

    if user.user_type == CustomUser.ORGANIZATION_ADMIN:
        profile = OrganizationAdminProfile.objects.filter(user=user).select_related("organization").first()
        if profile is None:
            raise ScopeError(_("Organization admin profile not found."))
        return CustomUser.objects.filter(user_type=CustomUser.FARMER, organization=profile.organization)

    if user.user_type == CustomUser.SUNVALLEY_ADMIN:
        sunvalley = group_service.secretary_sunvalley(user)
        if sunvalley is None:
            raise ScopeError(_("You are not assigned to any SunValley."))
        return farmer_directory.sunvalley_farmers(sunvalley)

    if user.user_type == CustomUser.DEPUTY_MANAGER:
        profile = getattr(user, "deputy_manager", None)
        if profile is None:
            raise ScopeError(_("Deputy Manager profile not found."))
        sunvalleys = profile.sunvalleys.all()
        sunvalley_id = request.GET.get("sunvalley_id")
        if sunvalley_id:
            sunvalleys = sunvalleys.filter(pk=sunvalley_id) if str(sunvalley_id).isdigit() else sunvalleys.none()
            if not sunvalleys.exists():
                raise ScopeError(_("SunValley not found."))
        return farmer_directory.active_farmers_of(sunvalleys).distinct()

    raise ScopeError(_("You are not allowed to view these farmers."), status.HTTP_403_FORBIDDEN)
