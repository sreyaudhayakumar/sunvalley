"""Queryset helpers shared by the Todo crop-plan views."""
# ---------------------------------------------------------------------------
# Helper: Apply optional query-param filters to a queryset.
# Used by multiple views to avoid repeating filter logic.
# ---------------------------------------------------------------------------
def _apply_optional_filters(queryset, params):
    """
    Applies optional URL query parameters to filter the queryset.

    Supported params:
        zone_id    – filter by Zone FK
        subzone_id – filter by SubZone FK
        crop_id    – filter by Crop FK
        farm_id    – filter by the farm that owns the zone (traverses zone__farm)
        status     – filter by todo status ("pending" | "completed" | "skipped")
    """
    if zone_id := params.get("zone_id"):
        queryset = queryset.filter(zone_id=zone_id)

    if subzone_id := params.get("subzone_id"):
        queryset = queryset.filter(subzone_id=subzone_id)

    if crop_id := params.get("crop_id"):
        queryset = queryset.filter(crop_id=crop_id)

    if farm_id := params.get("farm_id"):
        queryset = queryset.filter(zone__farm_id=farm_id)

    if status := params.get("status"):
        queryset = queryset.filter(status=status)

    return queryset


# ---------------------------------------------------------------------------
# Helper: Eagerly load all related objects needed by the serializer.
# Avoids N+1 queries when serializing large lists.
# ---------------------------------------------------------------------------
def _select_related_fields(queryset):
    return queryset.select_related(
        "crop",
        "zone",
        "zone__farm",
        "subzone",
        "user",
        "crop_plan_row",
    )
