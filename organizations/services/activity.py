"""
Farmer activity for the organization screens.

- Status (ACTIVE / INACTIVE) comes from harvest bookings: a farmer or crop is ACTIVE when its
  latest booked harvest date (cancelled bookings excluded) is at most 7 days ago or in the future.
- Phase / stage come from the farmer's crop plan: the latest plan row dated today or earlier.
"""
from datetime import timedelta

from django.db.models import Max
from django.utils import timezone

from crops.models import CropPlanRow
from harvest.models import HarvestCrop

ACTIVE = "ACTIVE"
INACTIVE = "INACTIVE"
NOT_STARTED = "NOT_STARTED"
ACTIVE_DAYS = 7


def today():
    return timezone.localdate()


def is_active(last_date):
    return bool(last_date) and last_date >= today() - timedelta(days=ACTIVE_DAYS)


def status_of(last_date):
    return ACTIVE if is_active(last_date) else INACTIVE


def last_booking_dates(farmers):
    """{farmer_id: latest booked harvest date} for many farmers in one query."""
    rows = (
        HarvestCrop.objects.filter(harvest__farmer__in=farmers)
        .values("harvest__farmer")
        .annotate(last=Max("harvest__harvest_date"))
    )
    return {row["harvest__farmer"]: row["last"] for row in rows}


def last_booking_date(farmer, crop=None):
    bookings = HarvestCrop.objects.filter(harvest__farmer=farmer)
    if crop is not None:
        bookings = bookings.filter(crop=crop)
    return bookings.aggregate(last=Max("harvest__harvest_date"))["last"]


def current_stage_row(farmer, crop=None):
    """The plan row the farmer is on today (latest row dated today or earlier), or None."""
    rows = CropPlanRow.objects.filter(user_crop_plan__user=farmer, date__lte=today())
    if crop is not None:
        rows = rows.filter(user_crop_plan__crop=crop)
    return rows.order_by("-date", "-id").first()


def next_harvest_row(farmer, crop=None):
    """The first harvest row of the farmer's plan (same rule as the old app)."""
    rows = CropPlanRow.objects.filter(user_crop_plan__user=farmer, stage__icontains="harvest")
    if crop is not None:
        rows = rows.filter(user_crop_plan__crop=crop)
    return rows.order_by("date").first()


def is_harvest_stage(stage):
    return bool(stage) and "harvest" in stage.lower()
