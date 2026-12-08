"""Scope mixin and small filter helpers shared by the deputy manager views."""
from sunvalley_deputymanager.services.deputy_common import get_deputy_manager


class DeputyScopeMixin:
    """The SunValleys assigned to the requesting deputy manager. Raises
    DeputyManagerProfile.DoesNotExist when there is no profile."""

    def get_sunvalleys(self, request):
        return get_deputy_manager(request.user).sunvalleys.all()


def _filter_by_params(queryset, qp, lookups):
    """
    Apply `{param: lookup}` filters for every non-empty query param, one
    `.filter()` call each. Returns (queryset, {param: raw value}) so the
    raw values can be echoed back in a `filters` block.
    """
    values = {param: qp.get(param) for param in lookups}
    for param, lookup in lookups.items():
        if values[param]:
            queryset = queryset.filter(**{lookup: values[param]})
    return queryset, values


def _apply_matching_filter(querysets, field_map, value, lookup=""):
    """
    Apply the same filter value to several querysets that reach the same
    logical field via different relation paths.

    `querysets` is a dict of name -> queryset; `field_map` is a dict of
    name -> field path, and only names present in both are touched.
    No-op when `value` is falsy.
    """
    if not value:
        return querysets

    for name, field in field_map.items():
        if name in querysets:
            key = f"{field}__{lookup}" if lookup else field
            querysets[name] = querysets[name].filter(**{key: value})

    return querysets
