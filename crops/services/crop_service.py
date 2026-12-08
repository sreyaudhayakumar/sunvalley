"""A farmer's crops (create / update / delete) and the master crop list."""
from django.utils.translation import gettext as _
from django.db import transaction
from django.db.models import ProtectedError
from rest_framework import serializers

from accounts.services.exceptions import NotFound, ServiceError
from crops.models import Crop, CropMaster

EMPTY_VALUES = (None, "", "null")


# ---- farmer crops ---------------------------------------------------------

def crops_for_farmer(farmer):
    return Crop.objects.filter(created_by=farmer).select_related("master_crop")


def get_farmer_crop(farmer, pk):
    crop = crops_for_farmer(farmer).filter(pk=pk).first()
    if crop is None:
        raise NotFound(_("Crop not found"))
    return crop


def parse_id_list(value):
    """'1,2,abc' -> [1, 2] (non-numbers are ignored)."""
    return [int(part) for part in value.split(",") if part.isdigit()]


def create_crop(serializer, farmer):
    """Save a validated CropSerializer for `farmer`."""
    return serializer.save(created_by=farmer)


def clean_update_data(data, *, partial):
    """
    The apps send image=""/null when the image is unchanged, and on PUT master_crop=""
    when it is unchanged; drop those so they don't clear the stored value.
    """
    data = data.copy()
    if data.get("image") in EMPTY_VALUES:
        data.pop("image", None)
    if not partial and data.get("master_crop") in EMPTY_VALUES:
        data.pop("master_crop", None)
    return data


def register_farmer_crop(farmer, data):
    """
    `data` is FarmerCropRegisterSerializer.validated_data.
    Refused (ServiceError) when the farmer already has a crop with the same crop + variety.
    """
    from crops.services.crop_switch import assert_not_duplicate

    variety = data.get("variety")
    assert_not_duplicate(Crop(created_by=farmer), data["master_crop"].id, variety.id if variety else None)
    with transaction.atomic():
        crop = Crop(
            created_by=farmer,
            master_crop=data["master_crop"],
            variety=data.get("variety"),
            sunvalley_crop=data.get("sunvalley_crop"),
            is_other_crop=data["is_other_crop"],
            crop_name=data.get("crop_name") or None,  # empty -> Crop.save() builds a name
            image=data.get("image"),
        )
        if data.get("color"):
            crop.color = data["color"]
        crop.save()
    return crop


def farmer_sunvalley(farmer):
    profile = getattr(farmer, "farmer_profile", None)
    return profile.sunvalley if profile else None


# ---- master crops ---------------------------------------------------------

def get_master_crop(pk):
    master = CropMaster.objects.filter(pk=pk).first()
    if master is None:
        raise NotFound(_("Not found"))
    return master


def update_master_crop(serializer):
    """Save a validated CropMasterSerializer; a newly uploaded image replaces (and deletes) the old file."""
    master = serializer.instance
    old_image = master.image.name if master.image else None
    master = serializer.save()
    if old_image and master.image.name != old_image:
        master.image.storage.delete(old_image)
    return master


def delete_master_crop(master):
    image = master.image.name if master.image else None
    storage = master.image.storage
    try:
        with transaction.atomic():
            master.delete()
    except ProtectedError:
        raise ServiceError(
            _("This crop is on a SunValley crop list, so it cannot be deleted. Remove it from those lists first.")
        ) from None
    if image:
        storage.delete(image)
