"""The SunValley's approved crop list, managed by the secretary."""
from django.db import IntegrityError, transaction
from django.utils.translation import gettext_lazy
from django.db.models import Prefetch
from rest_framework import serializers

from crops.models import CropMaster, CropVariety
from sunvalley_secretary.models import SunValleyCrop

from .farmer_directory import sunvalley_farmer_crops

ALREADY_LISTED = gettext_lazy("This crop is already in your SunValley list.")


def image_url(request, image):
    if not image:
        return None
    return request.build_absolute_uri(image.url) if request else image.url


def crop_catalogue(sunvalley, request=None):
    """Master crops with varieties, each flagged if it is already on this SunValley's list."""
    taken = set(SunValleyCrop.objects.filter(sunvalley=sunvalley).values_list("crop_master_id", "variety_id"))
    masters = CropMaster.objects.order_by("name").prefetch_related(
        Prefetch("varieties", queryset=CropVariety.objects.order_by("name"))
    )
    return [
        {
            "id": master.id,
            "name": master.translated_name,
            "image": image_url(request, master.image),
            "in_sunvalley_list": (master.id, None) in taken,
            "varieties": [
                {"id": variety.id, "name": variety.translated_name, "in_sunvalley_list": (master.id, variety.id) in taken}
                for variety in master.varieties.all()
            ],
        }
        for master in masters
    ]


def add_sunvalley_crop(serializer, sunvalley, added_by):
    """
    Save a validated SunValleyCropSerializer. Approving a crop also links farmers' matching
    "Other" crops to it.
    """
    try:
        with transaction.atomic():
            sunvalley_crop = serializer.save(sunvalley=sunvalley, added_by=added_by)
            sunvalley_farmer_crops(sunvalley).filter(
                is_other_crop=True,
                master_crop=sunvalley_crop.crop_master,
                variety=sunvalley_crop.variety,
            ).update(sunvalley_crop=sunvalley_crop, is_other_crop=False)
    except IntegrityError:
        raise serializers.ValidationError(ALREADY_LISTED) from None
    return sunvalley_crop


def remove_sunvalley_crop(sunvalley_crop):
    """
    Delete the crop from the list. If farmers already registered it, it is only
    hidden from new registrations. Returns True when it was deleted.
    """
    if sunvalley_crop.farmer_crops.exists():
        sunvalley_crop.is_active = False
        sunvalley_crop.save(update_fields=["is_active"])
        return False
    sunvalley_crop.delete()
    return True
