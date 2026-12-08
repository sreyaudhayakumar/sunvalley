"""Look up the SunValley of a user / by id."""
from django.utils.translation import gettext as _
from accounts.services.exceptions import NotFound
from sunvalley_secretary.models import SunValley


def secretary_sunvalley(user):
    """The SunValley this user is secretary of, or None."""
    admin_link = getattr(user, "sunvalleyadmin", None)
    return admin_link.sunvalley if admin_link else None


def user_sunvalley(user):
    """The SunValley a secretary manages, or the SunValley a farmer belongs to, or None."""
    sunvalley = secretary_sunvalley(user)
    if sunvalley:
        return sunvalley
    profile = getattr(user, "farmer_profile", None)
    return profile.sunvalley if profile else None


def get_sunvalley(sunvalley_id):
    sunvalley = SunValley.objects.filter(pk=sunvalley_id).first() if str(sunvalley_id).isdigit() else None
    if sunvalley is None:
        raise NotFound(_("SunValley not found"))
    return sunvalley
