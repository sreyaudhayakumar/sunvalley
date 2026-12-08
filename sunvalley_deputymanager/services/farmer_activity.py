"""
Farmer activity status for the deputy manager's farmer list (GET deputy-manager/farmers/).

A farmer is ACTIVE when they did something in the last ACTIVE_DAYS days:
  * logged into the app (CustomUser.last_login, set on every login), or
  * had harvest activity: booked / edited / cancelled a crop, or the secretary weighed it
    (HarvestCrop.updated_at; for rows from before those timestamps existed, the harvest date,
    never a future one).

Returns {farmer_id: {"status", "last_active_date", "inactive_since"}}. Farmers with no activity
at all are not in the map; DeputyFarmerSerializer then shows INACTIVE with empty dates.
(Replaces the old status from the removed daily-questions feature, UserAnswers.)
"""
from datetime import timedelta

from django.db.models import Max, Q
from django.utils import timezone

from accounts.models import CustomUser
from harvest.models import HarvestCrop

ACTIVE_DAYS = 7


def _day(value):
    """datetime -> local date; date stays; None stays."""
    if value is None:
        return None
    if hasattr(value, "tzinfo"):
        return timezone.localtime(value).date() if timezone.is_aware(value) else value.date()
    return value


def build_status_map(farmers, today=None):
    today = today or timezone.localdate()
    farmer_ids = list(farmers.values_list("pk", flat=True).distinct())
    if not farmer_ids:
        return {}

    last_day = {}

    def note(farmer_id, day):
        if day is not None and (farmer_id not in last_day or day > last_day[farmer_id]):
            last_day[farmer_id] = day

    for farmer_id, last_login in CustomUser.objects.filter(pk__in=farmer_ids, last_login__isnull=False) \
            .values_list("pk", "last_login"):
        note(farmer_id, _day(last_login))

    harvest_activity = (
        HarvestCrop.all_objects.filter(harvest__farmer_id__in=farmer_ids)
        .values("harvest__farmer_id")
        .annotate(
            last_change=Max("updated_at"),
            last_harvest_day=Max("harvest__harvest_date", filter=Q(harvest__harvest_date__lte=today)),
        )
    )
    for row in harvest_activity:
        note(row["harvest__farmer_id"], _day(row["last_change"]))
        note(row["harvest__farmer_id"], row["last_harvest_day"])

    status_map = {}
    for farmer_id, day in last_day.items():
        if day >= today - timedelta(days=ACTIVE_DAYS):
            status_map[farmer_id] = {"status": "ACTIVE", "last_active_date": day, "inactive_since": None}
        else:
            status_map[farmer_id] = {
                "status": "INACTIVE",
                "last_active_date": day,
                "inactive_since": day + timedelta(days=ACTIVE_DAYS),
            }
    return status_map
