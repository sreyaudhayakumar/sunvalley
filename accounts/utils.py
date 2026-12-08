"""
Backwards-compatible imports. Other apps import these names from accounts.utils;
the code now lives in accounts/services. New code should import from there.
"""
from .services.farmer_context import get_effective_farmer
from .services.land_tax_ocr import extract_land_tax_data, parse_land_tax_fields

__all__ = ["get_effective_farmer", "extract_land_tax_data", "parse_land_tax_fields"]
