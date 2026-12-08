"""
When may a farmer book, edit or cancel a harvest crop?

Cutoff (per SunValley, default 6 AM, see SunValley.booking_cutoff_time):

* A booking for harvest date D can be made, edited or cancelled until the cutoff
  on the morning of D itself (e.g. 9 Nov booking: until 6 AM on 9 Nov).
* The earliest date that can be booked is the next harvest day:
    before 6 AM -> today's date (until 6 AM today)
    after 6 AM  -> tomorrow's date (until 6 AM tomorrow)
  Any later date can be booked too. Past dates, and today after the cutoff, are refused.
* Once the secretary has weighed a crop (received) or the farmer cancelled it, it is locked.

These rules apply when the farmer acts. A secretary acting for a farmer
(X-FARMER-ID) is not held to the cutoff.
"""
import datetime

from django.utils import timezone

DEFAULT_CUTOFF = datetime.time(6, 0)
DEFAULT_GRADES = ["A", "B", "C"]
GRADE_MAX_LENGTH = 5  # HarvestCrop.grade max_length
BANANA = "banana"


# ---- crop type ---------------------------------------------------------------

def is_banana(master_crop):
    return bool(master_crop) and (master_crop.name or "").strip().lower() == BANANA


def crop_type(master_crop):
    """'banana' (book by bunches) or 'normal' (book by kg); same values as HarvestCropDetailSerializer.type."""
    return "banana" if is_banana(master_crop) else "normal"


# ---- time --------------------------------------------------------------------

def local_now():
    return timezone.localtime(timezone.now())


def cutoff_time_for(sunvalley):
    """The SunValley's cutoff, or 6 AM for organization farmers / no SunValley."""
    return getattr(sunvalley, "booking_cutoff_time", None) or DEFAULT_CUTOFF


def _at(day, time):
    return timezone.make_aware(datetime.datetime.combine(day, time), timezone.get_current_timezone())


def booking_deadline(harvest_date, cutoff, booked_at=None):
    """
    Last moment a booking for `harvest_date` can be added, edited or cancelled:
    the cutoff on the harvest day itself. (`booked_at` is accepted for older callers, not used.)
    """
    return _at(harvest_date, cutoff)


def open_booking_date(cutoff, now=None):
    """The earliest harvest date farmers can book now: today before the cutoff, otherwise tomorrow."""
    now = now or local_now()
    today = now.date()
    return today if now <= _at(today, cutoff) else today + datetime.timedelta(days=1)


def new_booking_deadline(harvest_date, cutoff, now=None):
    """Deadline for a booking on harvest_date (the cutoff on that day)."""
    return _at(harvest_date, cutoff)


def can_book(harvest_date, cutoff, now=None):
    """(ok, error message) for a new booking on harvest_date."""
    now = now or local_now()
    if harvest_date < now.date():
        return False, "Harvest date cannot be in the past"
    open_date = open_booking_date(cutoff, now)
    if harvest_date < open_date:
        return False, f"Booking for {harvest_date.isoformat()} closed at {_fmt(_at(harvest_date, cutoff))}"
    return True, None


def edit_state(harvest_crop, cutoff, now=None):
    """
    {"can_edit": bool, "edit_until": datetime|None, "locked_reason": str|None}
    for one HarvestCrop, from the farmer's point of view.
    """
    now = now or local_now()
    deadline = booking_deadline(harvest_crop.harvest.harvest_date, cutoff, harvest_crop.created_at)
    if harvest_crop.booking_status == "cancelled":
        return {"can_edit": False, "edit_until": None, "locked_reason": "cancelled"}
    if harvest_crop.submitted_quantity is not None:
        return {"can_edit": False, "edit_until": None, "locked_reason": "received"}
    if now > deadline:
        return {"can_edit": False, "edit_until": deadline, "locked_reason": "cutoff_passed"}
    return {"can_edit": True, "edit_until": deadline, "locked_reason": None}


def _fmt(dt):
    return timezone.localtime(dt).strftime("%d %b %Y %I:%M %p")


def describe_deadline(dt):
    return _fmt(dt)


# ---- grades ------------------------------------------------------------------

def grade_choices(sunvalley):
    """
    Grades offered on the booking screen: the grades this SunValley already uses in its
    stock and bookings (so new bookings match old stock), or A, B, C for a new SunValley.
    """
    if sunvalley is None:
        return list(DEFAULT_GRADES)
    from harvest.models import HarvestCrop
    from inventory.models import Lot

    used = set(
        g.strip() for g in Lot.objects.filter(sunvalley=sunvalley).values_list("grade", flat=True).distinct() if g and g.strip()
    )
    used |= set(
        g.strip()
        for g in HarvestCrop.objects.filter(harvest__sunvalley=sunvalley).values_list("grade", flat=True).distinct()
        if g and g.strip()
    )
    used = {g for g in used if len(g) <= GRADE_MAX_LENGTH}
    return sorted(used) if used else list(DEFAULT_GRADES)
