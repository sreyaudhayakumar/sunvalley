"""
deputy_common.py

Small shared helpers used across the Deputy Manager serializers and
views: deputy / sunvalley scoping, common error responses, query param
parsing, pagination, reference dicts and Decimal arithmetic.
"""

from django.utils.translation import gettext as _
from decimal import Decimal, InvalidOperation

from django.utils import timezone

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from sunvalley_secretary.models import DeputyManagerProfile

from sunvalley_deputymanager.services.periods import resolve_range
from sunvalley_deputymanager.permissions import IsDeputyManager

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
HUNDRED = Decimal("100")
ONE = Decimal("1")


# ---------------------------------------------------------------------
# Deputy manager / sunvalley lookup
# ---------------------------------------------------------------------

def get_deputy_manager(user, related=("sunvalleys",)):
    """
    DeputyManagerProfile for `user` with `related` prefetched. Raises
    DoesNotExist if there is no profile — use `get_deputy_manager_safe`
    for a graceful 404 instead.
    """
    return (
        DeputyManagerProfile.objects
        .prefetch_related(*related)
        .get(user=user)
    )


def get_deputy_manager_safe(user, related=("sunvalleys",)):
    """Same as `get_deputy_manager`, but returns None when the profile
    doesn't exist."""
    return (
        DeputyManagerProfile.objects
        .prefetch_related(*related)
        .filter(user=user)
        .first()
    )


def scoped_sunvalleys(deputy, qp):
    """
    Deputy's SunValleys, optionally narrowed by sunvalley_ids ("1,2") or
    sunvalley_id. Never widened. Returns None if nothing is left.
    """
    sunvalleys = deputy.sunvalleys.all()
    raw = qp.get("sunvalley_ids") or qp.get("sunvalley_id")

    if raw:
        ids = [v.strip() for v in raw.split(",") if v.strip()]
        if not all(v.isdigit() for v in ids):
            raise ValueError("sunvalley_ids must be comma-separated integers")
        sunvalleys = sunvalleys.filter(id__in=ids)
        if not sunvalleys.exists():
            return None

    return sunvalleys


# ---------------------------------------------------------------------
# Common error responses
# ---------------------------------------------------------------------

def deputy_not_found_response(message=None):
    return Response({"error": message or _("Deputy Manager profile not found.")}, status=status.HTTP_404_NOT_FOUND)


def sunvalley_forbidden_response():
    return Response(
        {"error": _("None of the requested sunvalley_ids are assigned to this deputy manager")},
        status=status.HTTP_403_FORBIDDEN,
    )


def bad_request_response(exc):
    return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


# ---------------------------------------------------------------------
# Query param parsing (raise ValueError with a user-facing message)
# ---------------------------------------------------------------------

def int_param(qp, name):
    value = qp.get(name)
    if not value:
        return None
    if not str(value).strip().isdigit():
        raise ValueError(f"{name} must be an integer")
    return int(value)


def bool_param(qp, name, default):
    raw = qp.get(name)
    if raw is None or raw == "":
        return default
    return str(raw).strip().lower() not in ("0", "false", "no")


def decimal_param(qp, name):
    raw = qp.get(name)
    if raw is None or str(raw).strip() == "":
        return None
    try:
        value = Decimal(str(raw).strip())
    except InvalidOperation:
        raise ValueError(f"{name} must be a number")
    if not value.is_finite():
        raise ValueError(f"{name} must be a number")
    return value


def choice_param(qp, name, choices, default=None):
    """Lower-cased `name` param (or `default`), validated against
    `choices`. Optional params (no default) return None when empty."""
    value = (qp.get(name) or default or "").strip().lower()
    if default is None and not value:
        return None
    if value not in choices:
        raise ValueError(f"Invalid {name}. Allowed: {', '.join(choices)}")
    return value


def ordering_param(qp, keys, default):
    """`ordering` param: one of `keys`, optionally prefixed with "-"."""
    ordering = (qp.get("ordering") or default).strip()
    if ordering.lstrip("-") not in keys:
        allowed = ", ".join(f"{k}, -{k}" for k in keys)
        raise ValueError(f"Invalid ordering. Allowed: {allowed}")
    return ordering


# ---------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------

def paginate_queryset(items, request, default_page_size=20, max_page_size=100):
    """
    Manual page/page_size paginator for a queryset or an in-memory list.
    Returns (page items, pagination dict).
    """
    try:
        page = int(request.query_params.get("page", 1))
    except (TypeError, ValueError):
        page = 1

    try:
        page_size = int(request.query_params.get("page_size", default_page_size))
    except (TypeError, ValueError):
        page_size = default_page_size

    page = max(page, 1)
    page_size = min(max(page_size, 1), max_page_size)

    total = len(items) if isinstance(items, list) else items.count()
    start = (page - 1) * page_size
    total_pages = (total + page_size - 1) // page_size

    return items[start:start + page_size], {
        "count": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "has_next": page < total_pages,
        "has_previous": page > 1,
    }


# ---------------------------------------------------------------------
# Common serialization helpers
# ---------------------------------------------------------------------

def ref(obj, id_attr="id", name_attr="name"):
    """`{"id": ..., "name": ...}` for a related object, or None."""
    if not obj:
        return None
    return {
        "id": getattr(obj, id_attr),
        "name": getattr(obj, name_attr),
    }


# ---------------------------------------------------------------------
# Decimal helpers
# ---------------------------------------------------------------------

def decimal_or_zero(value):
    """`value` if truthy, else Decimal('0.00')."""
    return value or ZERO


def sum_decimal(iterable, attr=None):
    """Sum Decimals (or objects' `attr`), treating None as zero."""
    total = ZERO
    for item in iterable:
        value = getattr(item, attr) if attr else item
        total += value or ZERO
    return total


def q(value):
    """Decimal rounded to 2 places; None -> 0.00."""
    return Decimal(value or 0).quantize(CENT)


def pct(part, whole):
    """part / whole as a 2-place percentage; 0 when whole is 0."""
    return (part / whole * HUNDRED).quantize(CENT) if whole else ZERO


# ---------------------------------------------------------------------
# Report aggregation helpers
# ---------------------------------------------------------------------

def aging_label(days, buckets):
    """Label of the (min days, max days, label) bucket `days` falls in."""
    for low, high, label in buckets:
        if days >= low and (high is None or days <= high):
            return label
    return buckets[-1][2]


def add_to(store, key, label, factory, *row):
    """Add `row` to the totals object for `key` in a
    {key: (label dict, totals)} store, creating it on first use."""
    if key not in store:
        store[key] = (label, factory())
    store[key][1].add(*row)


# ---------------------------------------------------------------------
# Base view for the range-based reports
# ---------------------------------------------------------------------

class DeputyReportAPIView(APIView):
    """
    Shared GET flow for the commission / farmer payment / stock reports:

    1. deputy profile        -> 404 if missing
    2. sunvalley_ids / sunvalley_id  -> 403 if none are the deputy's
    3. date range + `parse_params` -> 400 on any bad param
    4. `build_response(request, sunvalleys, start, end, today, params)`
    """

    permission_classes = [IsAuthenticated, IsDeputyManager]

    def get(self, request):
        deputy = get_deputy_manager_safe(request.user)
        if not deputy:
            return deputy_not_found_response()

        qp = request.query_params
        today = timezone.localdate()

        try:
            sunvalleys = scoped_sunvalleys(deputy, qp)
            if sunvalleys is None:
                return sunvalley_forbidden_response()
            start, end = resolve_range(qp, today)
            params = self.parse_params(qp, sunvalleys, start, end, today)
        except ValueError as exc:
            return bad_request_response(exc)

        return self.build_response(request, sunvalleys, start, end, today, params)

    def parse_params(self, qp, sunvalleys, start, end, today):
        return {}

    def build_response(self, request, sunvalleys, start, end, today, params):
        raise NotImplementedError
