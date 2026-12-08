"""The secretary registers and manages the farmers of their SunValley."""
from django.utils.translation import gettext as _
from django.db import IntegrityError, transaction
from rest_framework import serializers

from accounts.models import CustomUser, FarmerProfile
from accounts.services import authentication_service, device_service

PROFILE_FIELDS = ("aadhar_number", "pan_number", "alternate_phone_number")


def register_farmer(sunvalley, registered_by, data):
    """
    Create the farmer account and profile. The farmer has no MPIN yet and is
    unverified until their first OTP login. `data` is SecretaryFarmerSerializer.validated_data.
    """
    user = CustomUser(
        name=data["name"],
        phone_number=data.get("phone_number"),  # optional: None = no phone yet
        user_type=CustomUser.FARMER,
        is_verified=False,
        needs_onboarding=True,
        registered_by=registered_by,
    )
    user.set_unusable_password()
    try:
        with transaction.atomic():
            user.save()
            FarmerProfile.objects.update_or_create(
                user=user,
                defaults={"sunvalley": sunvalley, **{field: data.get(field) for field in PROFILE_FIELDS}},
            )
    except IntegrityError:
        raise serializers.ValidationError(
            _("That phone number was just used by another registration. Please check and retry.")
        ) from None
    return user


def update_farmer(user, data):
    """
    Edit name / phone / profile fields. A new phone number is a new identity:
    the farmer must log in with OTP on it and choose a login method again.
    """
    profile = user.farmer_profile
    new_phone = data.get("phone_number")
    phone_changed = new_phone is not None and new_phone != user.phone_number

    try:
        with transaction.atomic():
            if "name" in data:
                user.name = data["name"]
            if phone_changed:
                user.phone_number = new_phone
                user.is_verified = False
                user.needs_onboarding = True
                user.login_method = None
                user.pattern_hash = None
                user.set_unusable_password()
                device_service.revoke_all_devices(user)
                authentication_service.revoke_all_tokens(user)
            user.save()

            for field in PROFILE_FIELDS:
                if field in data:
                    setattr(profile, field, data[field])
            profile.save()
    except IntegrityError:
        raise serializers.ValidationError(_("That phone number is already in use.")) from None
    return user


def deactivate_farmer(user):
    """'Delete' from the secretary app: the account is deactivated and logged out, data is kept."""
    user.is_active = False
    user.save(update_fields=["is_active"])
    authentication_service.revoke_all_tokens(user)


def reset_farmer_login(user):
    """Farmer lost their phone / forgot the pattern: OTP first-login again."""
    authentication_service.reset_farmer_login(user, keep_verified=True)
