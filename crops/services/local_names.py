"""
Local crop names for the secretary screens.

A SunValley's crop list gives a crop master + variety a local name,
e.g. Banana + Njali poovan -> "Njali poovan". Harvest, stock and sales
rows store only the crop master and variety, so screens look the name up here.

Names come in the active language: in ml / ta / hi the local name in that script, else the
master crop's translated name (see SunValleyCrop.translated_display_name); in English as typed.

Use one LocalNames() per request: it loads each SunValley's list once.
"""
from django.utils import translation

from crops.models.translated import TRANSLATED_LANGUAGES
from sunvalley_secretary.models import SunValleyCrop
from sunvalley_secretary.models.crop import local_display_name


class LocalNames:
    def __init__(self):
        self._by_sunvalley = {}

    def _names(self, sunvalley_id):
        if sunvalley_id not in self._by_sunvalley:
            rows = (
                SunValleyCrop.objects.filter(sunvalley_id=sunvalley_id)
                .exclude(local_name="")
                .select_related("crop_master", "variety")
            )
            self._by_sunvalley[sunvalley_id] = {(row.crop_master_id, row.variety_id): row for row in rows}
        return self._by_sunvalley[sunvalley_id]

    def get(self, sunvalley_id, crop_master_id, variety_id=None):
        """The local name in the active language, or None when the crop is not on that SunValley's list
        (or has no local name)."""
        if not sunvalley_id or not crop_master_id:
            return None
        row = self._names(sunvalley_id).get((crop_master_id, variety_id))
        return row.translated_display_name if row is not None else None


def local_names_from(context):
    """One shared LocalNames for a serializer context (so a list makes one query per SunValley)."""
    if context is None:
        return LocalNames()
    return context.setdefault("_local_names", LocalNames())


def crop_label(crop, names=None, sunvalley_id=None):
    """
    A farmer's crop (crops.Crop) by name, in the active language, for answers and notifications:
    its SunValley list crop's name, else the master crop (and variety) name in that language,
    else the name the farmer typed.
    """
    if crop is None:
        return ""
    if crop.sunvalley_crop_id:
        return crop.sunvalley_crop.translated_display_name
    if names is not None and sunvalley_id:
        local = names.get(sunvalley_id, crop.master_crop_id, crop.variety_id)
        if local:
            return local
    language = (translation.get_language() or "en").split("-")[0]
    if language in TRANSLATED_LANGUAGES and crop.master_crop_id:
        name = local_display_name(language, "", {}, crop.master_crop, crop.variety if crop.variety_id else None)
        if name and name != crop.master_crop.name:  # it has a translation
            return name
    return crop.crop_name or (crop.master_crop.name if crop.master_crop_id else "")
