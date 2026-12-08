# inventory/admin.py

from django.contrib import admin
from .models import StockEntry, Lot, LotAllocation


# =====================================================
# Stock Entry Admin
# =====================================================

@admin.register(StockEntry)
class StockEntryAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "date",
        "sunvalley",          # 🔹 show which SunValley this entry belongs to
        "crop",
        "variety",
        "grade",
        "farmer",
        "quantity",
        "entry_type",
        "reference_id",
    )

    list_filter = (
        "sunvalley",          # 🔹 filter dropdown: Palakkad / Parannur / etc.
        "entry_type",
        "crop",
        "variety",
        "grade",
        "date",
    )

    search_fields = (
        "sunvalley__name",
        "farmer__name",
        "farmer__phone_number",
        "reference_id",
    )

    autocomplete_fields = (
        "crop",
        "variety",
        "farmer",
        "sunvalley",
    )

    list_select_related = ("sunvalley", "crop", "variety", "farmer")

    readonly_fields = ("created_at",)

    date_hierarchy = "date"

    ordering = ("-date", "-id")

    # 🔹 ROW-LEVEL SCOPING:
    # Superuser -> sees all SunValleys
    # SunValley admin -> sees only their own SunValley's entries
    def get_queryset(self, request):
        qs = super().get_queryset(request)

        if request.user.is_superuser:
            return qs

        admin_profile = getattr(request.user, "sunvalleyadmin", None)

        if admin_profile:
            return qs.filter(sunvalley=admin_profile.sunvalley)

        return qs.none()

    # 🔹 Lock the sunvalley field for non-superusers so they can't
    # reassign an entry to a different SunValley from the dropdown
    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "sunvalley" and not request.user.is_superuser:
            admin_profile = getattr(request.user, "sunvalleyadmin", None)
            if admin_profile:
                kwargs["queryset"] = db_field.related_model.objects.filter(
                    id=admin_profile.sunvalley_id
                )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


# =====================================================
# Lot Allocation Inline
# =====================================================

class LotAllocationInline(admin.TabularInline):
    model = LotAllocation
    extra = 0

    readonly_fields = (
        "trader",
        "settlement",
        "quantity",
        "price_per_kg",
        "created_at",
    )

    can_delete = False


# =====================================================
# Lot Admin
# =====================================================

@admin.register(Lot)
class LotAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "sunvalley",          # 🔹 show which SunValley this lot belongs to
        "arrival_date",
        "crop",
        "variety",
        "grade",
        "farmer",
        "total_quantity",
        "remaining_quantity",
        "is_closed",
        "is_trashed",
    )

    list_filter = (
        "sunvalley",          # 🔹 filter dropdown: Palakkad / Parannur / etc.
        "crop",
        "variety",
        "grade",
        "is_closed",
        "is_trashed",
        "arrival_date",
    )

    search_fields = (
        "sunvalley__name",
        "farmer__name",
        "farmer__phone_number",
        "crop__name",
    )

    autocomplete_fields = (
        "crop",
        "variety",
        "farmer",
        "sunvalley",
        "harvest_crop",
    )

    readonly_fields = (
        "created_at",
        "closed_at",
        "trashed_at",
    )

    list_select_related = ("sunvalley", "crop", "variety", "farmer")

    autocomplete_fields += ("trashed_by",)

    date_hierarchy = "arrival_date"

    ordering = (
        "arrival_date",
        "arrival_time",
        "id",
    )

    inlines = [LotAllocationInline]

    # 🔹 ROW-LEVEL SCOPING (same pattern as StockEntryAdmin)
    def get_queryset(self, request):
        qs = super().get_queryset(request)

        if request.user.is_superuser:
            return qs

        admin_profile = getattr(request.user, "sunvalleyadmin", None)

        if admin_profile:
            return qs.filter(sunvalley=admin_profile.sunvalley)

        return qs.none()

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "sunvalley" and not request.user.is_superuser:
            admin_profile = getattr(request.user, "sunvalleyadmin", None)
            if admin_profile:
                kwargs["queryset"] = db_field.related_model.objects.filter(
                    id=admin_profile.sunvalley_id
                )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


# =====================================================
# Lot Allocation Admin
# =====================================================

@admin.register(LotAllocation)
class LotAllocationAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "lot",
        "trader",
        "quantity",
        "price_per_kg",
        "total_amount",
        "created_at",
    )

    list_filter = (
        "trader",
        "lot__crop",
        "created_at",
    )

    search_fields = (
        "trader__name",
        "lot__crop__name",
        "lot__farmer__name",
        "lot__farmer__phone_number",
    )

    autocomplete_fields = (
        "lot",
        "trader",
        "settlement",
    )

    readonly_fields = (
        "created_at",
    )

    list_select_related = ("lot__crop", "lot__farmer", "trader")

    date_hierarchy = "created_at"

    ordering = ("-id",)

    def total_amount(self, obj):
        return obj.quantity * obj.price_per_kg

    total_amount.short_description = "Total Amount"

    # 🔹 SCOPE INDIRECTLY VIA lot__sunvalley since LotAllocation
    # has no direct sunvalley field
    def get_queryset(self, request):
        qs = super().get_queryset(request)

        if request.user.is_superuser:
            return qs

        admin_profile = getattr(request.user, "sunvalleyadmin", None)

        if admin_profile:
            return qs.filter(lot__sunvalley=admin_profile.sunvalley)

        return qs.none()