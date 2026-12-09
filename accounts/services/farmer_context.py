"""
Which farmer a request acts on.

* A farmer always acts on themselves.
* A SunValley secretary or an organization admin acts on a farmer named in the
  X-FARMER-ID header, and only on farmers of their own SunValley / organization.
"""
from django.utils.translation import gettext as _
from django.core.exceptions import PermissionDenied

from accounts.models import CustomUser

FARMER_ID_HEADER = "X-FARMER-ID"
_CACHE_ATTR = "_effective_farmer"


def _load_farmer(farmer_id):
    if not str(farmer_id).isdigit():
        raise PermissionDenied(_("Invalid farmer"))
    farmer = (
        CustomUser.objects.select_related("farmer_profile__sunvalley")
        .filter(id=farmer_id, user_type=CustomUser.FARMER)
        .first()
    )
    if farmer is None:
        raise PermissionDenied(_("Invalid farmer"))
    return farmer


def _check_sunvalley_admin(user, farmer):
    admin_link = getattr(user, "sunvalleyadmin", None)
    if admin_link is None:
        raise PermissionDenied(_("Admin not linked to SunValley"))
    profile = getattr(farmer, "farmer_profile", None)
    if profile is None or profile.sunvalley_id != admin_link.sunvalley_id:
        raise PermissionDenied(_("Farmer not in your SunValley"))


def _check_organization_admin(user, farmer):
    org_profile = getattr(user, "organization_profile", None)
    if org_profile is None:
        raise PermissionDenied(_("Admin not linked to Organization"))
    if farmer.organization_id != org_profile.organization_id:
        raise PermissionDenied(_("Farmer not in your Organization"))


_ROLE_CHECKS = {
    CustomUser.SUNVALLEY_ADMIN: _check_sunvalley_admin,
    CustomUser.ORGANIZATION_ADMIN: _check_organization_admin,
}


def get_effective_farmer(request):
    """Return the farmer this request acts on, or raise django PermissionDenied (-> HTTP 403)."""
    cached = getattr(request, _CACHE_ATTR, None)
    if cached is not None:
        return cached

    user = request.user
    if user.user_type == CustomUser.FARMER:
        farmer = user
    else:
        farmer_id = request.headers.get(FARMER_ID_HEADER)
        if not farmer_id:
            raise PermissionDenied(_("X-FARMER-ID header is required"))
        farmer = _load_farmer(farmer_id)

        role_check = _ROLE_CHECKS.get(user.user_type)
        if role_check is None:
            raise PermissionDenied(_("Invalid user role"))
        role_check(user, farmer)

    setattr(request, _CACHE_ATTR, farmer)
    return farmer


def farmer_or_self(request):
    """
    The farmer when the caller is a farmer or sends X-FARMER-ID, otherwise the
    caller. For endpoints that other roles also use for their own records, so
    they keep working unchanged when no header is sent.
    """
    if request.user.user_type == CustomUser.FARMER or request.headers.get(FARMER_ID_HEADER):
        return get_effective_farmer(request)
    return request.user
