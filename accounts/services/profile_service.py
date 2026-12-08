"""Farmer profile reads and updates (including land tax receipt OCR)."""
from django.db import transaction

from accounts.models import FarmerProfile

from .land_tax_ocr import extract_land_tax_data


def get_or_create_profile(farmer):
    profile, _ = FarmerProfile.objects.get_or_create(user=farmer)
    return profile


def save_profile(serializer, *, receipt=None):
    """
    Save a validated FarmerProfileSerializer. When a land tax receipt is uploaded,
    its OCR result is saved in the same transaction, so an OCR failure changes nothing.
    """
    with transaction.atomic():
        profile = serializer.save()
        if receipt is not None:
            ocr = extract_land_tax_data(receipt)
            profile.thandaper_number = ocr.get("thandaper_number", "")
            profile.survey_number = ocr.get("survey_number", "")
            profile.save(update_fields=["thandaper_number", "survey_number"])
    return profile
