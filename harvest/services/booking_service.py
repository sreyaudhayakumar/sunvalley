"""
Book, edit and cancel harvest crops for a farmer.

Used by the old farmer endpoints (harvest/farmer/submit/...) and the new cancel endpoint,
so the old app and the new app follow the same rules. Request bodies are unchanged:

    {"harvest_date": "2026-11-08", "crop": <crop master id>, "crop_variety": <variety id>,
     "grade": "A", "expected_quantity": 100}                          # normal crop
    {"harvest_date": "2026-11-08", "crop": 1, "crop_variety": 4,
     "grade": "A", "bunch_count": 40}                                 # banana
    or {"harvest_date": ..., "crops": [ {...}, {...} ]}

New app (Phase 2): instead of crop + crop_variety, send the SunValley list crop id the farmer
registered from (the "id" in crops/farmer/sunvalley-crops/):

    {"harvest_date": "2026-11-08", "sunvalley_crop": 2, "grade": "A", "bunch_count": 40}

Every check runs before anything is written, and writes happen in one transaction,
so a bad crop in a list no longer leaves half a booking behind.
"""
from django.utils.translation import gettext as _
from decimal import Decimal, InvalidOperation

from django.db import models, transaction
from django.utils import timezone

from crops.models import Crop, CropVariety
from harvest.models import Harvest, HarvestCrop

from . import booking_rules as rules
from . import quantity_modes as qm

MAX_QUANTITY = Decimal("99999999.99")  # DecimalField(max_digits=10, decimal_places=2)


class BookingError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


# ---- small parsers -------------------------------------------------------------

def _int_or_none(value, field):
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise BookingError(_("%(field)s must be a number") % {"field": field})


def _positive_decimal(value, field):
    """None when missing; BookingError when not a number > 0."""
    if value in (None, ""):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise BookingError(_("%(field)s must be a number") % {"field": field})
    if not number.is_finite() or number <= 0:
        raise BookingError(_("%(field)s must be more than 0") % {"field": field})
    if number > MAX_QUANTITY:
        raise BookingError(_("%(field)s is too large") % {"field": field})
    return number.quantize(Decimal("0.01"))


def _grade(value):
    grade = str(value).strip() if value not in (None,) else ""
    if not grade:
        raise BookingError(_("grade is required"))
    if len(grade) > rules.GRADE_MAX_LENGTH:
        raise BookingError(_("grade can be at most %(rules_grade_max_length)s characters") % {"rules_grade_max_length": rules.GRADE_MAX_LENGTH})
    return grade


def _check_amount(master_crop, expected_quantity, bunch_count, item=None):
    """
    The amount the booking needs, by the SunValley list crop's "Counted by" (see quantity_modes):
    bunch -> bunch_count, weight -> expected_quantity (kg), either -> one of the two.
    No setting: Banana is booked by bunches, other crops by estimated kg (old rule, old messages).
    """
    mode = qm.mode_for(master_crop, item)
    # the list crop's own name only when the new setting is in use, so old messages stay the same
    new_rule = item is not None and bool(item.quantity_mode or item.parent_id)
    name = item.translated_display_name if new_rule else master_crop.translated_name
    if mode == qm.BUNCH:
        # New app sends bunch_count. Old app versions sent only expected_quantity for banana,
        # so that is still accepted.
        if not bunch_count and not expected_quantity:
            if new_rule or not rules.is_banana(master_crop):
                raise BookingError(_("bunch_count is required for %(name)s") % {"name": name})
            raise BookingError(_("bunch_count is required for banana"))
    elif mode == qm.WEIGHT:
        if bunch_count:
            raise BookingError(_("%(name)s is booked by weight. Send expected_quantity (kg), not bunch_count") % {"name": name})
        if not expected_quantity:
            raise BookingError(_("expected_quantity is required for %(name)s") % {"name": name})
    elif not bunch_count and not expected_quantity:
        raise BookingError(_("Send bunch_count (bunches) or expected_quantity (kg) for %(name)s") % {"name": name})


def list_item(farmer, master_crop_id, variety_id):
    """The farmer's SunValley list crop for crop master + variety (None if not on the list)."""
    from sunvalley_secretary.models import SunValleyCrop

    sunvalley = farmer_sunvalley(farmer)
    if sunvalley is None or master_crop_id is None:
        return None
    return (
        SunValleyCrop.objects.filter(sunvalley=sunvalley, crop_master_id=master_crop_id, variety_id=variety_id)
        .select_related("parent", "crop_master", "variety")
        .first()
    )


def _family_crop(crops, parent):
    """The farmer's registered main crop (e.g. Nendran) for a type (e.g. Nendran idiv)."""
    return next((c for c in crops if c.sunvalley_crop_id == parent.id), None) or next(
        (c for c in crops if c.master_crop_id == parent.crop_master_id and c.variety_id == parent.variety_id), None
    )


# ---- crop lookup ---------------------------------------------------------------

def resolve_farmer_crop(farmer, master_crop_id, variety_id):
    """
    The farmer's registered crop for crop master + variety, and the variety object.

    Prefers the crop registered with exactly that variety (e.g. "Njali poovan"), then the
    farmer's crop of that master with no variety (old registrations), then any crop of that master
    (what the old code did). So the old app keeps working, and two banana varieties no longer
    get attached to the same crop row.
    """
    master_crop_id = _int_or_none(master_crop_id, "crop")
    if master_crop_id is None:
        raise BookingError(_("crop is required"))
    variety_id = _int_or_none(variety_id, "crop_variety")

    crops = Crop.objects.filter(created_by=farmer, master_crop_id=master_crop_id).select_related(
        "master_crop", "variety"
    )
    crops = list(crops.order_by("id"))
    if not crops:
        raise BookingError(_("Crop master %(master_crop_id)s not registered by farmer") % {"master_crop_id": master_crop_id})

    variety = None
    if variety_id is not None:
        variety = CropVariety.objects.filter(id=variety_id, crop_master_id=master_crop_id).first()
        if variety is None:
            raise BookingError(_("Invalid variety %(variety_id)s for selected crop") % {"variety_id": variety_id})

    exact = next((c for c in crops if c.variety_id == variety_id), None)
    if exact is None and variety_id is not None:
        # A type of a main crop (Nendran idiv -> Nendran): book it on the farmer's Nendran crop,
        # with the type's variety, so its stock stays separate.
        item = list_item(farmer, master_crop_id, variety_id)
        if item is not None and item.parent_id:
            family = _family_crop(crops, item.parent)
            if family is None:
                raise BookingError(_("Register %(item_parent_display_name)s first, then book %(item_display_name)s") % {"item_parent_display_name": item.parent.translated_display_name, "item_display_name": item.translated_display_name})
            return family, variety
    no_variety = next((c for c in crops if c.variety_id is None), None)
    return exact or no_variety or crops[0], variety


def sunvalley_crop_ids(farmer, sunvalley_crop_id):
    """
    (crop master id, variety id) for a SunValley list crop of the farmer's SunValley.
    The farmer must have registered that crop (from the list, or the same crop + variety).
    """
    from sunvalley_secretary.models import SunValleyCrop

    sunvalley_crop_id = _int_or_none(sunvalley_crop_id, "sunvalley_crop")
    sunvalley = farmer_sunvalley(farmer)
    item = SunValleyCrop.objects.filter(id=sunvalley_crop_id, sunvalley=sunvalley).first() if sunvalley else None
    if item is None:
        raise BookingError(_("Crop %(sunvalley_crop_id)s is not on your SunValley list") % {"sunvalley_crop_id": sunvalley_crop_id})
    registered = Crop.objects.filter(created_by=farmer).filter(
        models.Q(sunvalley_crop=item) | models.Q(master_crop_id=item.crop_master_id, variety_id=item.variety_id)
    )
    if item.parent_id:
        # a type (e.g. Nendran idiv): the farmer registers only the main crop (Nendran)
        parent = item.parent
        main = Crop.objects.filter(created_by=farmer).filter(
            models.Q(sunvalley_crop=parent) | models.Q(master_crop_id=parent.crop_master_id, variety_id=parent.variety_id)
        )
        if not (registered.exists() or main.exists()):
            raise BookingError(_("Register %(parent_display_name)s first, then book %(item_display_name)s") % {"parent_display_name": parent.translated_display_name, "item_display_name": item.translated_display_name})
        return item.crop_master_id, item.variety_id
    if not registered.exists():
        raise BookingError(_("Register %(item_local_name)s first, then book it") % {"item_local_name": item.translated_display_name or _("this crop")})
    return item.crop_master_id, item.variety_id


def crop_ids(farmer, data):
    """(crop master id, variety id) from a booking item: sunvalley_crop (new app) or crop + crop_variety (old app)."""
    if data.get("sunvalley_crop") not in (None, ""):
        return sunvalley_crop_ids(farmer, data.get("sunvalley_crop"))
    return data.get("crop"), data.get("crop_variety")


def _prepare_new_crop(farmer, data):
    if not isinstance(data, dict):
        raise BookingError(_("each crop must be an object"))
    master_id, variety_id = crop_ids(farmer, data)
    crop, variety = resolve_farmer_crop(farmer, master_id, variety_id)
    expected = _positive_decimal(data.get("expected_quantity"), "expected_quantity")
    bunches = _positive_decimal(data.get("bunch_count"), "bunch_count")
    grade = _grade(data.get("grade"))
    _check_amount(crop.master_crop, expected, bunches, list_item(farmer, crop.master_crop_id, variety.id if variety else None))
    return {
        "crop": crop,
        "crop_variety": variety,
        "grade": grade,
        "expected_quantity": expected,
        "bunch_count": bunches,
    }


def _harvest_defaults(farmer, actor):
    defaults = {"status": "submitted", "source": "farmer_app", "created_by": actor}
    profile = getattr(farmer, "farmer_profile", None)
    if profile is not None and profile.sunvalley_id:
        defaults["sunvalley"] = profile.sunvalley
    elif getattr(farmer, "organization_id", None):
        defaults["organization"] = farmer.organization
    else:
        raise BookingError(_("Farmer is not assigned to any SunValley or Organization"))
    return defaults


def farmer_sunvalley(farmer):
    profile = getattr(farmer, "farmer_profile", None)
    return profile.sunvalley if profile is not None and profile.sunvalley_id else None


# ---- book ----------------------------------------------------------------------

def create_bookings(farmer, actor, harvest_date, crops_data, enforce_cutoff=True):
    """Add crops to the farmer's harvest for harvest_date (creating it if needed). Returns the Harvest."""
    defaults = _harvest_defaults(farmer, actor)
    if not isinstance(crops_data, list) or not crops_data:
        raise BookingError(_("crops must be non-empty list"))

    if enforce_cutoff:
        ok, message = rules.can_book(harvest_date, rules.cutoff_time_for(farmer_sunvalley(farmer)))
        if not ok:
            raise BookingError(message)

    prepared = [_prepare_new_crop(farmer, data) for data in crops_data]

    with transaction.atomic():
        harvest, _created = Harvest.objects.get_or_create(farmer=farmer, harvest_date=harvest_date, defaults=defaults)
        for item in prepared:
            HarvestCrop.objects.create(harvest=harvest, **item)
        harvest.refresh_from_db(fields=["status"])
    return harvest


# ---- edit ----------------------------------------------------------------------

def _check_editable(hc, enforce_cutoff, cutoff):
    if hc.booking_status == HarvestCrop.CANCELLED:
        raise BookingError(_("Crop %(hc_id)s is cancelled") % {"hc_id": hc.id})
    if hc.submitted_quantity is not None:
        raise BookingError(_("Crop %(hc_id)s already verified") % {"hc_id": hc.id})
    if enforce_cutoff:
        state = rules.edit_state(hc, cutoff)
        if not state["can_edit"]:
            raise BookingError(_("Editing closed at %(describe_deadline)s") % {"describe_deadline": rules.describe_deadline(state['edit_until'])})


def update_bookings(farmer, actor, harvest, crops_data, enforce_cutoff=True):
    """
    Edit crops of one harvest. Each item names a crop by harvest_crop_id (preferred) or by
    crop (+ crop_variety). An item for a crop not booked yet adds it, like the old PUT did.
    """
    if not isinstance(crops_data, list) or not crops_data:
        raise BookingError(_("crops list required"))

    cutoff = rules.cutoff_time_for(harvest.sunvalley or farmer_sunvalley(farmer))

    # duplicates: the same booking row twice, or the same crop + variety twice
    keys = []
    for data in crops_data:
        if not isinstance(data, dict):
            raise BookingError(_("each crop must be an object"))
        if data.get("harvest_crop_id"):
            keys.append(("id", str(data.get("harvest_crop_id"))))
        elif data.get("sunvalley_crop") not in (None, ""):
            master_id, variety_id = sunvalley_crop_ids(farmer, data.get("sunvalley_crop"))
            keys.append(("crop", str(master_id), str(variety_id)))
        else:
            keys.append(("crop", str(data.get("crop")), str(data.get("crop_variety", "*"))))
    if len(keys) != len(set(keys)):
        raise BookingError(_("Duplicate crop in request"))

    edits, creations = [], []
    for data in crops_data:
        harvest_crop_id = data.get("harvest_crop_id")
        if harvest_crop_id:
            hc = (
                HarvestCrop.all_objects.select_related("crop__master_crop", "harvest")
                .filter(id=_int_or_none(harvest_crop_id, "harvest_crop_id"), harvest=harvest)
                .first()
            )
            if hc is None:
                raise BookingError(_("Invalid harvest_crop_id %(harvest_crop_id)s") % {"harvest_crop_id": harvest_crop_id}, status=404)
        elif data.get("crop") or data.get("sunvalley_crop") not in (None, ""):
            by_list = data.get("sunvalley_crop") not in (None, "")
            master_id, variety_id = crop_ids(farmer, data)
            master_id = _int_or_none(master_id, "crop")
            open_rows = HarvestCrop.objects.select_related("crop__master_crop", "harvest").filter(
                harvest=harvest, crop__master_crop_id=master_id, submitted_quantity__isnull=True
            )
            if by_list or "crop_variety" in data:
                variety_id = _int_or_none(variety_id, "crop_variety")
                open_rows = open_rows.filter(crop_variety_id=variety_id)
            hc = open_rows.order_by("-id").first()
            if hc is None:
                if enforce_cutoff:
                    ok, message = rules.can_book(harvest.harvest_date, cutoff)
                    if not ok:
                        raise BookingError(message)
                creations.append(_prepare_new_crop(farmer, data))
                continue
        else:
            raise BookingError(_("sunvalley_crop, crop or harvest_crop_id required"))

        _check_editable(hc, enforce_cutoff, cutoff)

        changes = {}
        if harvest_crop_id and data.get("sunvalley_crop") not in (None, ""):
            # switch the type of a booked crop, e.g. Nendran -> Nendran idiv
            master_id, variety_id = sunvalley_crop_ids(farmer, data.get("sunvalley_crop"))
            crop, variety = resolve_farmer_crop(farmer, master_id, variety_id)
            changes["crop"], changes["crop_variety"] = crop, variety
        elif "crop_variety" in data:
            crop, variety = resolve_farmer_crop(farmer, hc.crop.master_crop_id, data.get("crop_variety"))
            changes["crop"], changes["crop_variety"] = crop, variety
        if "grade" in data:
            changes["grade"] = _grade(data.get("grade"))
        expected = _positive_decimal(data.get("expected_quantity"), "expected_quantity")
        if expected is not None:
            changes["expected_quantity"] = expected
        bunches = _positive_decimal(data.get("bunch_count"), "bunch_count")
        if bunches is not None:
            changes["bunch_count"] = bunches
        new_crop = changes.get("crop", hc.crop)
        new_variety = changes["crop_variety"] if "crop_variety" in changes else hc.crop_variety
        item = list_item(farmer, new_crop.master_crop_id, new_variety.id if new_variety else None)
        if qm.mode_for(new_crop.master_crop, item) == qm.WEIGHT and bunches is None and hc.bunch_count:
            changes["bunch_count"] = None  # switched to a crop counted by weight: drop the old bunches
        _check_amount(
            new_crop.master_crop,
            changes.get("expected_quantity", hc.expected_quantity),
            changes.get("bunch_count", hc.bunch_count),
            item,
        )
        edits.append((hc, changes))

    with transaction.atomic():
        for hc, changes in edits:
            for field, value in changes.items():
                setattr(hc, field, value)
            hc.save()
        for item in creations:
            HarvestCrop.objects.create(harvest=harvest, **item)
    harvest.refresh_from_db(fields=["status"])
    return harvest


# ---- cancel --------------------------------------------------------------------

def cancel_bookings(farmer, actor, harvest, harvest_crop_id=None, reason="", enforce_cutoff=True):
    """
    Cancel one crop (harvest_crop_id) or every open crop of the day. Nothing is deleted:
    the rows stay with booking_status "cancelled". Returns the list of cancelled crops.
    """
    cutoff = rules.cutoff_time_for(harvest.sunvalley or farmer_sunvalley(farmer))
    rows = HarvestCrop.all_objects.select_related("harvest").filter(harvest=harvest)

    if harvest_crop_id not in (None, ""):
        hc = rows.filter(id=_int_or_none(harvest_crop_id, "harvest_crop_id")).first()
        if hc is None:
            raise BookingError(_("Crop not found"), status=404)
        if hc.booking_status == HarvestCrop.CANCELLED:
            raise BookingError(_("Crop %(hc_id)s is already cancelled") % {"hc_id": hc.id})
        if hc.submitted_quantity is not None:
            raise BookingError(_("Crop %(hc_id)s already verified, it cannot be cancelled") % {"hc_id": hc.id})
        targets = [hc]
    else:
        targets = [hc for hc in rows if hc.booking_status != HarvestCrop.CANCELLED and hc.submitted_quantity is None]
        if not targets:
            if any(hc.submitted_quantity is not None for hc in rows):
                raise BookingError(_("Verified harvest cannot be cancelled"))
            raise BookingError(_("Nothing to cancel"))

    if enforce_cutoff:
        for hc in targets:
            state = rules.edit_state(hc, cutoff)
            if not state["can_edit"]:
                raise BookingError(_("Cancelling closed at %(describe_deadline)s") % {"describe_deadline": rules.describe_deadline(state['edit_until'])})

    now = timezone.now()
    with transaction.atomic():
        for hc in targets:
            hc.booking_status = HarvestCrop.CANCELLED
            hc.cancelled_at = now
            hc.cancelled_by = actor
            hc.cancel_reason = (reason or "")[:255]
            hc.save(update_fields=["booking_status", "cancelled_at", "cancelled_by", "cancel_reason"])
        if not HarvestCrop.objects.filter(harvest=harvest).exists():
            harvest.status = "cancelled"
            harvest.save(update_fields=["status"])
    return targets
