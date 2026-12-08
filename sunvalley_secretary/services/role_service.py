"""Platform staff assign secretaries (SunValley admins) and deputy managers."""
from django.utils.translation import gettext as _
from django.db import transaction

from accounts.models import CustomUser
from accounts.services.exceptions import NotFound, ServiceError
from sunvalley_secretary.models import SunValley, DeputyManagerProfile, SunValleyAdmin


def get_user(user_id):
    user = CustomUser.objects.filter(pk=user_id).first() if str(user_id).isdigit() else None
    if user is None:
        raise NotFound(_("User not found"))
    return user


def get_sunvalleys(sunvalley_ids):
    """All ids must exist; returns the SunValley list."""
    ids = []
    for value in sunvalley_ids or []:
        if not str(value).isdigit():
            raise ServiceError(_("Invalid SunValley id: %(value)s") % {"value": value})
        ids.append(int(value))
    sunvalleys = list(SunValley.objects.filter(pk__in=ids))
    missing = sorted(set(ids) - {v.pk for v in sunvalleys})
    if missing:
        raise ServiceError(_("SunValley not found: %(missing)s") % {"missing": ', '.join(map(str, missing))})
    return sunvalleys


def assign_sunvalley_admin(user_id, sunvalley_id):
    user = get_user(user_id)
    sunvalley = SunValley.objects.filter(pk=sunvalley_id).first() if str(sunvalley_id).isdigit() else None
    if sunvalley is None:
        raise NotFound(_("SunValley not found"))
    admin, _created = SunValleyAdmin.objects.update_or_create(user=user, defaults={"sunvalley": sunvalley})
    return admin


def assign_deputy_manager(user_id, sunvalley_ids):
    user = get_user(user_id)
    sunvalleys = get_sunvalleys(sunvalley_ids)
    with transaction.atomic():
        user.user_type = CustomUser.DEPUTY_MANAGER
        user.save(update_fields=["user_type"])
        profile, _created = DeputyManagerProfile.objects.get_or_create(user=user)
        profile.sunvalleys.set(sunvalleys)
    return profile

