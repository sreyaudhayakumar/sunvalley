"""
A farmer's registration / login state, shared by the secretary and deputy manager farmer lists.

  pending_first_login  registered by the SunValley secretary, first OTP login in the app not done yet
  active               can use the app
  inactive             deactivated by the secretary (data kept)

Filters take ?status= / ?registration_status= : pending (or pending_first_login) | active | inactive | all.
"""
from django.db.models import Count, Q

PENDING, ACTIVE, INACTIVE = "pending_first_login", "active", "inactive"

_PENDING_Q = Q(is_active=True, needs_onboarding=True)
FARMER_STATUS_FILTERS = {
    "pending": _PENDING_Q,
    PENDING: _PENDING_Q,
    ACTIVE: Q(is_active=True, needs_onboarding=False),
    INACTIVE: Q(is_active=False),
    "all": Q(),
}
DEFAULT_FARMER_STATUS = Q(is_active=True)  # secretary list default: active + pending


def registration_status(user):
    if not user.is_active:
        return INACTIVE
    return PENDING if user.needs_onboarding else ACTIVE


def registration_counts(farmers):
    """{"pending_first_login": n, "active": n, "inactive": n} for a queryset of farmer users."""
    return farmers.order_by().aggregate(**{
        status: Count("pk", filter=FARMER_STATUS_FILTERS[status], distinct=True)
        for status in (PENDING, ACTIVE, INACTIVE)
    })
