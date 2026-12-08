"""
How a harvest crop is counted: by bunches (banana, cut-off from bunches) or by weight (kg).

The SunValley list crop decides it ("Counted by", SunValleyCrop.quantity_mode):

    bunch   farmer books bunch_count; secretary weighs, kg = gross - bunches x cut
    weight  farmer books expected_quantity (kg); secretary's kg is final, no cut
            (e.g. Nendran idiv, dropped bananas)
    either  farmer books bunches OR kg; at verify the secretary sends whatever came that day
            (e.g. Nendrapazham, ripe bananas)

Empty setting (every list crop until the secretary sets it) = the old rule:
Banana -> bunch, every other crop -> weight. So old bookings behave exactly as before.

A "type" (SunValleyCrop.parent set, e.g. Nendran idiv -> Nendran) has its own variety, so its
stock, lots and sales stay separate from the main crop.
"""
from . import booking_rules as rules

BUNCH = "bunch"
WEIGHT = "weight"
EITHER = "either"


def mode_for(master_crop, item=None):
    """bunch / weight / either for a crop master and its SunValley list item (item may be None)."""
    if item is not None:
        if item.quantity_mode:
            return item.quantity_mode
        if item.parent_id and item.parent.quantity_mode:
            return item.parent.quantity_mode
    return BUNCH if rules.is_banana(master_crop) else WEIGHT


def counted_by(mode, harvest_crop):
    """
    How this one row is counted: bunch or weight.
    'either' rows: once weighed, bunch if the secretary gave a cut type; before that,
    bunch if the farmer booked bunches.
    """
    if mode != EITHER:
        return mode
    if harvest_crop.submitted_quantity is not None:
        return BUNCH if harvest_crop.cut_type not in (None, "") else WEIGHT
    return BUNCH if harvest_crop.bunch_count else WEIGHT


def quantity_fields(mode):
    """Booking body field(s) the app should show for this mode."""
    if mode == BUNCH:
        return ["bunch_count"]
    if mode == WEIGHT:
        return ["expected_quantity"]
    return ["bunch_count", "expected_quantity"]


class ListCrops:
    """SunValley list crops by (crop master, variety), loaded once per SunValley. Use one per request."""

    def __init__(self):
        self._by_sunvalley = {}

    def _items(self, sunvalley_id):
        if sunvalley_id not in self._by_sunvalley:
            from sunvalley_secretary.models import SunValleyCrop

            rows = SunValleyCrop.objects.filter(sunvalley_id=sunvalley_id).select_related("parent", "crop_master")
            self._by_sunvalley[sunvalley_id] = {(row.crop_master_id, row.variety_id): row for row in rows}
        return self._by_sunvalley[sunvalley_id]

    def item(self, sunvalley_id, master_id, variety_id):
        if not sunvalley_id or not master_id:
            return None
        return self._items(sunvalley_id).get((master_id, variety_id))

    def mode(self, harvest_crop):
        master = harvest_crop.crop.master_crop
        item = self.item(harvest_crop.harvest.sunvalley_id, getattr(master, "id", None), harvest_crop.crop_variety_id)
        return mode_for(master, item)

    def counted_by(self, harvest_crop):
        return counted_by(self.mode(harvest_crop), harvest_crop)

    def type_of(self, harvest_crop):
        """Local name of the main crop when this row is a type (e.g. 'Nendran'), else None."""
        master = harvest_crop.crop.master_crop
        item = self.item(harvest_crop.harvest.sunvalley_id, getattr(master, "id", None), harvest_crop.crop_variety_id)
        if item is None or not item.parent_id:
            return None
        return item.parent.translated_display_name


def list_crops_from(context):
    """One shared ListCrops for a serializer context."""
    if context is None:
        return ListCrops()
    return context.setdefault("_list_crops", ListCrops())
