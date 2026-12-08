#harvest/access.py
from accounts.models import CustomUser
from harvest.models import Harvest

def get_admin_farmer_queryset(user):

    if user.user_type == CustomUser.SUNVALLEY_ADMIN:
        return CustomUser.objects.filter(
            farmer_profile__sunvalley=user.sunvalleyadmin.sunvalley,
            user_type=CustomUser.FARMER,
            is_active=True
        )

    elif user.user_type == CustomUser.ORGANIZATION_ADMIN:
        return CustomUser.objects.filter(
            organization=user.organization_profile.organization,
            user_type=CustomUser.FARMER,
            is_active=True
        )

    return CustomUser.objects.none()

# def get_admin_harvest_queryset(user):

#     if hasattr(user, "sunvalleyadmin"):

#         return Harvest.objects.filter(
#             sunvalley=user.sunvalleyadmin.sunvalley
#         )

#     if hasattr(user, "organizationadminprofile"):

#         return Harvest.objects.filter(
#             farmer__farmer_profile__organization=
#             user.organizationadminprofile.organization
#         )

#     return Harvest.objects.none()
def get_admin_harvest_queryset(user):
    # Phase 2: a day the farmer cancelled completely is not work for the secretary,
    # so it is left out here (updated / not-updated lists, verify, detail, graph...).
    # Cancelled crops inside a live day are hidden by HarvestCrop.objects.
    active = Harvest.objects.exclude(status="cancelled")

    if user.user_type == CustomUser.SUNVALLEY_ADMIN:
        return active.filter(
            sunvalley=user.sunvalleyadmin.sunvalley
        )

    elif user.user_type == CustomUser.ORGANIZATION_ADMIN:
        return active.filter(
            organization=user.organization_profile.organization
        )

    return Harvest.objects.none()
