# notifications/sender_labels.py
"""
Maps a Django user (the person who performed an admin-side action that
triggers a notification) to a role label for display, instead of exposing
their personal name. Used only for staff/admin-originated notifications —
farmer-originated notifications (e.g. a farmer's chat message) should
continue to use the farmer's real name directly, not this resolver.
"""


from django.utils.translation import gettext as _


def get_sender_label(user):
    """Role label in the active language (call it inside `for_user(recipient)`)."""
    if user is None:
        return ""

    from accounts.models import CustomUser

    if getattr(user, "is_superuser", False):
        return _("Admin")

    mapping = {
        CustomUser.SUNVALLEY_ADMIN: _("SunValley Admin"),
        CustomUser.ORGANIZATION_ADMIN: _("Organization Admin"),
        CustomUser.CROP_CLINIC_ADMIN: _("CropClinic Admin"),
        CustomUser.DEPUTY_MANAGER: _("Deputy Manager"),
    }

    return mapping.get(getattr(user, "user_type", None), _("Admin"))
