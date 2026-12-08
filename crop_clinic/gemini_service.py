"""Old import path. The code now lives in crop_clinic.services.gemini_service; this name is an alias of that module."""
import sys

from crop_clinic.services import gemini_service as _module

sys.modules[__name__] = _module
