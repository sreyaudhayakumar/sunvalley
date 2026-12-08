"""
Moving old farmer crops to the SunValley list, without touching old booking data.

From Phase 2, farmers book by the SunValley list crop (local name, e.g. "Njali poovan").
An old farmer crop (e.g. "Banana" with no variety) can be edited to point at a SunValley
list crop. Only the farmer's crop record changes:

* old harvest bookings (HarvestCrop) keep their own crop_variety and grade,
* old lots, sales, settlements and payments keep their crop + variety + grade,
so old stock stays in its old group and old screens show exactly what they showed before.
New bookings made after the edit use the new variety.

A crop that has bookings or payments cannot be deleted, because deleting a Crop row
would also delete its HarvestCrop and FarmerSettlement rows (on_delete=CASCADE).
"""
from django.utils.translation import gettext as _
from django.db import transaction

from accounts.services.exceptions import ServiceError
from crops.models import Crop


def crop_history(crop):
    """How many harvest bookings and farmer settlements point at this crop."""
    from harvest.models import HarvestCrop
    from Traders.models import FarmerSettlement

    return {
        "bookings": HarvestCrop.all_objects.filter(crop=crop).count(),
        "settlements": FarmerSettlement.objects.filter(crop=crop).count(),
    }


def assert_can_delete(crop):
    history = crop_history(crop)
    if history["bookings"] or history["settlements"]:
        raise ServiceError(
            _("This crop has %(bookings)s harvest booking(s) and %(settlements)s payment record(s), so it cannot be deleted (old data is kept). Edit it instead, for example pick the SunValley list crop.") % {"bookings": history['bookings'], "settlements": history['settlements']}
        )


def assert_not_duplicate(crop, master_crop_id, variety_id):
    """The farmer must not end up with two crops for the same crop + variety."""
    if master_crop_id is None:
        return
    clash = (
        Crop.objects.filter(created_by_id=crop.created_by_id, master_crop_id=master_crop_id, variety_id=variety_id)
        .exclude(pk=crop.pk)
        .first()
    )
    if clash is not None:
        raise ServiceError(
            _("You already have this crop (%(clash_crop_name)s). Book with that one, or delete it first if it has no bookings.") % {"clash_crop_name": clash.crop_name}
        )


def switch_to_sunvalley_crop(crop, sunvalley_crop, crop_name=None):
    """
    Point a farmer's crop at a SunValley list crop (sets crop master, variety, sunvalley_crop).
    The crop name becomes the local name unless the farmer gives one.
    Old bookings, lots and payments are not changed.
    """
    if not sunvalley_crop.is_active:
        raise ServiceError(_("This crop is no longer on your SunValley list."))
    if sunvalley_crop.parent_id:
        from crops.serializers.farmer_crop_serializers import type_not_registrable

        raise ServiceError(type_not_registrable(sunvalley_crop))
    assert_not_duplicate(crop, sunvalley_crop.crop_master_id, sunvalley_crop.variety_id)
    with transaction.atomic():
        crop.master_crop = sunvalley_crop.crop_master
        crop.variety = sunvalley_crop.variety
        crop.sunvalley_crop = sunvalley_crop
        crop.is_other_crop = False
        crop.crop_name = crop_name or sunvalley_crop.local_name or None
        if not crop.crop_name:
            crop.crop_name = crop.default_name()
        crop.save()
    return crop
