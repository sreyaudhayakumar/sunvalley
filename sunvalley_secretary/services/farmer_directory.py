"""Who can see which farmers: querysets scoped to a SunValley or to a manager's SunValleys."""
from django.db.models import Prefetch

from accounts.models import CustomUser
from crops.models import Crop
from farmzone.models import Farm


def sunvalley_farmers(sunvalley):
    """Every farmer of the SunValley, active or not (secretary screens)."""
    return CustomUser.objects.filter(user_type=CustomUser.FARMER, farmer_profile__sunvalley=sunvalley)


def sunvalley_farmer_crops(sunvalley):
    return Crop.objects.filter(
        created_by__user_type=CustomUser.FARMER,
        created_by__farmer_profile__sunvalley=sunvalley,
    )


def with_farmer_details(queryset):
    """Load profile, crops and farms in a fixed number of queries (MySunValleyFarmerSerializer)."""
    return queryset.select_related(
        "farmer_profile", "farmer_profile__sunvalley"
    ).prefetch_related(
        Prefetch("crop_set", queryset=Crop.objects.order_by("id")),
        Prefetch("farms", queryset=Farm.objects.order_by("id")),
    )


def active_farmers_of(sunvalleys):
    """Active farmers of one SunValley or several (deputy manager)."""
    return CustomUser.objects.filter(
        user_type=CustomUser.FARMER,
        farmer_profile__sunvalley__in=sunvalleys,
        is_active=True,
    )

