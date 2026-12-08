# harvest/admin.py

from django.contrib import admin
from django.db.models import Sum
from .models import Harvest, HarvestCrop


# =====================================================
# Helper: get the SunValley tied to the logged-in admin user
# =====================================================

def get_request_sunvalley(request):
    """
    Returns the SunValley linked to the logged-in user via SunValleyAdmin,
    or None if the user is a superuser / has no SunValley profile.
    """
    if request.user.is_superuser:
        return None

    admin_profile = getattr(request.user, "sunvalleyadmin", None)
    return admin_profile.sunvalley if admin_profile else None


# =====================================================
# Harvest Crop Inline
# =====================================================

class HarvestCropInline(admin.TabularInline):
    model = HarvestCrop
    extra = 0

    readonly_fields = (
        "crop",
        "crop_variety",
        "grade",
        "expected_quantity",
        "submitted_quantity",
        "bunch_count",
        "actual_quantity",
        "cut_type",
        "calculated_kg",
    )

    can_delete = False


# =====================================================
# Harvest Admin
# =====================================================

@admin.register(Harvest)
class HarvestAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "farmer",
        "sunvalley",
        "harvest_date",
        "status",
        "source",
    )

    list_filter = (
        "sunvalley",
        "status",
        "source",
        "harvest_date",
    )

    search_fields = (
        "farmer__name",
        "farmer__phone_number",
    )

    list_select_related = ("farmer", "sunvalley")
    autocomplete_fields = ("farmer", "sunvalley", "organization", "created_by", "verified_by")
    date_hierarchy = "harvest_date"
    ordering = ("-harvest_date", "-id")

    inlines = [HarvestCropInline]

    # -------------------------------------------------
    # 🔒 Scope queryset to the logged-in SunValley admin
    # -------------------------------------------------
    def get_queryset(self, request):
        qs = super().get_queryset(request)

        sunvalley = get_request_sunvalley(request)

        # Superuser (sunvalley is None) -> see everything
        if request.user.is_superuser:
            return qs

        # Non-superuser without a SunValley profile -> see nothing
        if not sunvalley:
            return qs.none()

        return qs.filter(sunvalley=sunvalley)

    # -------------------------------------------------
    # 🔒 Hide the "sunvalley" filter for scoped admins
    # (they only ever see their own SunValley anyway)
    # -------------------------------------------------
    def get_list_filter(self, request):
        if request.user.is_superuser:
            return self.list_filter
        return tuple(f for f in self.list_filter if f != "sunvalley")


# =====================================================
# Harvest Crop Admin
# =====================================================

@admin.register(HarvestCrop)
class HarvestCropAdmin(admin.ModelAdmin):

    list_display = (
        "farmer_name",
        "crop_name",
        "variety_name",
        "grade",
        "total_quantity",
        "total_bunch_count",
        "harvest_date",
        "status",
        "booking_status",
        "sunvalley_name",
    )

    list_filter = (
        "harvest__sunvalley",
        "booking_status",
        "grade",
        "harvest__status",
        "harvest__harvest_date",
        "crop__master_crop",
    )

    search_fields = (
        "harvest__farmer__name",
        "harvest__farmer__phone_number",
    )

    autocomplete_fields = ("harvest", "crop", "crop_variety", "cancelled_by")
    readonly_fields = ("created_at", "updated_at", "cancelled_at")
    date_hierarchy = "created_at"
    ordering = ("-id",)

    def get_queryset(self, request):
        # all_objects: staff also see bookings the farmer cancelled (Phase 2)
        qs = (
            HarvestCrop.all_objects.all()
            .select_related(
                "harvest",
                "harvest__farmer",
                "harvest__sunvalley",
                "crop__master_crop",
                "crop_variety",
            )
        )

        sunvalley = get_request_sunvalley(request)

        # Superuser -> see everything
        if request.user.is_superuser:
            return qs

        # Non-superuser without a SunValley profile -> see nothing
        if not sunvalley:
            return qs.none()

        return qs.filter(harvest__sunvalley=sunvalley)

    # -------------------------------------------------
    # 🔒 Hide the "harvest__sunvalley" filter for scoped admins
    # -------------------------------------------------
    def get_list_filter(self, request):
        if request.user.is_superuser:
            return self.list_filter
        return tuple(f for f in self.list_filter if f != "harvest__sunvalley")

    # ---------------------------------
    # Farmer
    # ---------------------------------
    def farmer_name(self, obj):
        return obj.harvest.farmer.name

    farmer_name.short_description = "Farmer"

    # ---------------------------------
    # SunValley
    # ---------------------------------
    def sunvalley_name(self, obj):
        return obj.harvest.sunvalley

    sunvalley_name.short_description = "SunValley"

    # ---------------------------------
    # Crop
    # ---------------------------------
    def crop_name(self, obj):
        return obj.crop.master_crop.name

    crop_name.short_description = "Crop"

    # ---------------------------------
    # Variety
    # ---------------------------------
    def variety_name(self, obj):
        return obj.crop_variety.name if obj.crop_variety else "-"

    variety_name.short_description = "Variety"

    # ---------------------------------
    # Harvest Date
    # ---------------------------------
    def harvest_date(self, obj):
        return obj.harvest.harvest_date

    harvest_date.short_description = "Harvest Date"

    # ---------------------------------
    # Status
    # ---------------------------------
    def status(self, obj):
        return obj.harvest.status

    status.short_description = "Status"

    # ---------------------------------
    # Grouped Quantity
    # ---------------------------------
    def total_quantity(self, obj):

        total = HarvestCrop.objects.filter(
            harvest__farmer=obj.harvest.farmer,
            crop__master_crop=obj.crop.master_crop,
            crop_variety=obj.crop_variety,
            grade=obj.grade,
        ).aggregate(
            qty=Sum("submitted_quantity")
        )["qty"]

        return total or 0

    total_quantity.short_description = "Total Qty"

    # ---------------------------------
    # Grouped Bunch Count
    # ---------------------------------
    def total_bunch_count(self, obj):

        total = HarvestCrop.objects.filter(
            harvest__farmer=obj.harvest.farmer,
            crop__master_crop=obj.crop.master_crop,
            crop_variety=obj.crop_variety,
            grade=obj.grade,
        ).aggregate(
            qty=Sum("bunch_count")
        )["qty"]

        return total or 0

    total_bunch_count.short_description = "Total Bunches"