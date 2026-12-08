"""
SunValley crop (local name + its id) on stock and lot screens.

A lot / stock entry stores crop master + variety + grade. The SunValley crop list gives a crop master +
variety a local name and an id, e.g. Banana + Njali Poovan -> id 2, "Njali poovan".
Here we look that id up when the answer is built (nothing new is stored, old rows are not changed):

  SunValleyCrops().id(sunvalley_id, crop_id, variety_id)   -> SunValley crop id, or None when not on the list
  sunvalley_crop_filter(sunvalley, params, prefix)         -> ?sunvalley_crop=<id>  ->  filter on crop + variety

The same id is what POST traders/settlements/ takes as "sunvalley_crop", so a screen can show stock
by local name and sell exactly that stock.
"""
from django.utils.translation import gettext as _
from rest_framework.exceptions import ValidationError

from sunvalley_secretary.models import SunValleyCrop


class SunValleyCrops:
    """Use one per request: it loads each SunValley's crop list once."""

    def __init__(self):
        self._by_sunvalley = {}

    def id(self, sunvalley_id, crop_id, variety_id=None):
        if not sunvalley_id or not crop_id:
            return None
        if sunvalley_id not in self._by_sunvalley:
            self._by_sunvalley[sunvalley_id] = {
                (master, variety): pk
                for pk, master, variety in SunValleyCrop.objects.filter(sunvalley_id=sunvalley_id).values_list(
                    "id", "crop_master_id", "variety_id"
                )
            }
        return self._by_sunvalley[sunvalley_id].get((crop_id, variety_id))


def sunvalley_crop_filter(sunvalley, params, prefix=""):
    """
    ?sunvalley_crop=<id>  ->  filter kwargs for that exact crop + variety ({} when not sent).
    A list crop without variety matches only stock without variety.
    prefix: "" for Lot / StockEntry, "lot__" for LotAllocation.
    """
    raw = params.get("sunvalley_crop")
    if not raw:
        return {}
    list_crop = None
    if str(raw).isdigit():
        list_crop = SunValleyCrop.objects.filter(pk=int(raw), sunvalley=sunvalley).first()
    if list_crop is None:
        raise ValidationError({"sunvalley_crop": [_("Crop %(raw)s is not on your SunValley crop list.") % {"raw": raw}]})
    kwargs = {f"{prefix}crop_id": list_crop.crop_master_id}
    if list_crop.variety_id:
        kwargs[f"{prefix}variety_id"] = list_crop.variety_id
    else:
        kwargs[f"{prefix}variety__isnull"] = True
    return kwargs
