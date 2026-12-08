"""
Crops of the secretary's quick entry (harvest/admin/offline-submit/).

A farmer the secretary registered may never log in, so quick entry does not need the farmer to
register crops first:

    check_lines    every line must be on the secretary's SunValley crop list. Reads only, so a
                   refused entry saves nothing.
    farmer_crop    the farmer's crop for a checked line; added to the farmer's crop list when the
                   farmer does not have it yet.

Organization admins have no crop list, so their quick entry does not use this.
"""
from django.db.models import Q
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from rest_framework import serializers

from accounts.models import CustomUser
from crops.models import Crop, CropMaster, CropVariety
from sunvalley_secretary.models import SunValleyCrop
from sunvalley_secretary.models.crop import local_display_name

from . import booking_rules as rules
from .booking_service import BookingError, _family_crop, _int_or_none


def check_lines(farmer, sunvalley, crops_data):
    """
    [(line, list crop)], each line with "crop" and "crop_variety" filled in from the list crop.
    Raises BookingError (or a ValidationError for a wrong variety) for the first bad line.
    """
    return [_check_line(farmer, sunvalley, line) for line in crops_data]


def farmer_crop(farmer, line, item):
    """(the farmer's Crop for a line from check_lines, True when it was added now). Needs a transaction."""
    crop = _find_farmer_crop(farmer, line, item)
    if crop is not None:
        return crop, False

    # Two quick entries at the same time must not both add it: wait for the other, then look again.
    CustomUser.objects.select_for_update().get(pk=farmer.pk)
    crop = _find_farmer_crop(farmer, line, item)
    if crop is not None:
        return crop, False

    main = item.parent or item  # Nendran idiv: the farmer's list gets Nendran
    return Crop.objects.create(
        created_by=farmer,
        master_crop=main.crop_master,
        variety=main.variety,
        sunvalley_crop=main,
        is_other_crop=False,
    ), True


def _check_line(farmer, sunvalley, line):
    if not isinstance(line, dict):
        raise BookingError(_("each crop must be an object"))

    items = SunValleyCrop.objects.filter(sunvalley=sunvalley).select_related(
        "crop_master", "variety", "parent__crop_master", "parent__variety"
    )
    if line.get("sunvalley_crop") not in (None, ""):
        item_id = _int_or_none(line["sunvalley_crop"], "sunvalley_crop")
        item = items.filter(id=item_id).first()
        if item is None:
            raise BookingError(_("Crop %(sunvalley_crop_id)s is not on your SunValley list") % {"sunvalley_crop_id": item_id})
    else:
        master, variety = _master_and_variety(farmer, line)
        item = items.filter(crop_master=master, variety=variety).first()
        if item is None:
            raise _not_on_list(local_display_name(get_language(), "", {}, master, variety))

    line = {**line, "crop": item.crop_master_id, "crop_variety": item.variety_id}

    # A crop removed from the list is only hidden: farmers who have it go on as before, but it is
    # not added to anyone else's crop list.
    hidden = next((i for i in (item, item.parent) if i is not None and not i.is_active), None)
    if hidden is not None and _find_farmer_crop(farmer, line, item) is None:
        raise _not_on_list(hidden.translated_display_name)
    return line, item


def _master_and_variety(farmer, line):
    """The CropMaster and CropVariety (or None) of a {"crop", "crop_variety"} line."""
    master_id = line.get("crop")
    if not master_id:
        raise BookingError(_("crop required"))
    not_registered = BookingError(_("Crop %(master_crop_id)s not registered") % {"master_crop_id": master_id})
    master = CropMaster.objects.filter(id=_int_or_none(master_id, "crop")).first()
    if master is None:
        raise not_registered

    variety_id = line.get("crop_variety")
    if not variety_id:
        return master, None
    variety = CropVariety.objects.filter(id=_int_or_none(variety_id, "crop_variety"), crop_master=master).first()
    if variety is None:
        # the same answers as before the list check
        if not Crop.objects.filter(created_by=farmer, master_crop=master).exists():
            raise not_registered
        if rules.is_banana(master):
            raise BookingError(_("Invalid variety %(variety_id)s for Banana") % {"variety_id": variety_id})
        raise serializers.ValidationError(
            _("Invalid variety %(variety_id)s for selected crop") % {"variety_id": variety_id}
        )
    return master, variety


def _not_on_list(crop_name):
    return BookingError(
        _("%(crop_name)s is not on your SunValley crop list. Only SunValley list crops can be sold through SunValley. Add it to the SunValley crop list first. Nothing was saved.") % {"crop_name": crop_name}
    )


def _find_farmer_crop(farmer, line, item):
    """
    The crop quick entry has always used for this line; None where it used to stop with
    "Register ... first" / "Crop ... not registered".
    """
    main = item.parent or item
    mine = Crop.objects.filter(created_by=farmer)
    if line.get("sunvalley_crop") not in (None, ""):
        # chosen from the list: the farmer must have that crop (or, for a type, its main crop)
        wanted = Q()
        for i in {item, main}:
            wanted |= Q(sunvalley_crop=i) | Q(master_crop_id=i.crop_master_id, variety_id=i.variety_id)
        if not mine.filter(wanted).exists():
            return None

    crops = list(mine.filter(master_crop_id=item.crop_master_id).select_related("master_crop").order_by("id"))
    if item.variety_id is None:
        # a crop added from this list crop is used again, even when the farmer has an older variety
        same = next((c for c in crops if c.variety_id is None and c.sunvalley_crop_id == item.id), None)
    else:
        same = next((c for c in crops if c.variety_id == item.variety_id), None)
    if same is None and item.parent_id:
        return _family_crop(crops, main)
    return same or next(iter(crops), None)
