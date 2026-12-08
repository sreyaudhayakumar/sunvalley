from django.contrib import admin
from django.db.models import Count

from .forms import SunValleyCropAdminForm
from .services.local_name_scripts import local_name_form_saved, local_name_formset_saved
from .models import SunValley, DeputyManagerProfile, SunValleyAdmin, SunValleyCrop


@admin.register(SunValley)
class SunValleyAdminPanel(admin.ModelAdmin):
    list_display = ("id", "name", "booking_cutoff_time")
    list_editable = ("booking_cutoff_time",)  # Phase 2: harvest booking cutoff on the harvest day (default 6 AM)
    search_fields = ("name",)  # needed by autocomplete_fields below
    ordering = ("name",)


@admin.register(SunValleyAdmin)
class SunValleyAdminAdmin(admin.ModelAdmin):
    """Secretary <-> SunValley link."""

    list_display = ("id", "user", "sunvalley")
    list_select_related = ("user", "sunvalley")
    search_fields = ("user__name", "user__phone_number", "sunvalley__name")
    autocomplete_fields = ("user", "sunvalley")
    list_filter = ("sunvalley",)
    ordering = ("-id",)


class IsTypeFilter(admin.SimpleListFilter):
    title = "main crop / type"
    parameter_name = "is_type"

    def lookups(self, request, model_admin):
        return (("main", "Main crops"), ("type", "Types (e.g. Nendran idiv)"))

    def queryset(self, request, queryset):
        if self.value() == "main":
            return queryset.filter(parent__isnull=True)
        if self.value() == "type":
            return queryset.filter(parent__isnull=False)
        return queryset


class SunValleyCropTypeInline(admin.TabularInline):
    """The types of a main crop (e.g. Nendran -> Nendran idiv, Nendrapazham), edited on the main crop's page."""

    model = SunValleyCrop
    form = SunValleyCropAdminForm
    fk_name = "parent"
    extra = 0
    fields = ("variety", "local_name", "local_name_ml", "quantity_mode", "counted_by_display", "is_active")
    readonly_fields = ("counted_by_display",)
    autocomplete_fields = ("variety",)
    verbose_name = "type"
    verbose_name_plural = "Types of this crop (farmers pick one when booking)"

    @admin.display(description="Counted (effective)")
    def counted_by_display(self, obj):
        return obj.counted_by if obj and obj.pk else "-"


@admin.register(SunValleyCrop)
class SunValleyCropAdmin(admin.ModelAdmin):
    """
    SunValley list crops. "Type of" (parent) makes a crop a condition of a main crop, e.g. Nendran idiv
    of Nendran: farmers register only the main crop and pick the type when they book.
    "Counted by": bunch / weight / either; empty = old rule (Banana by bunches, others by kg).
    """

    form = SunValleyCropAdminForm
    list_display = (
        "id", "sunvalley", "crop_master", "variety", "local_name", "type_of_display",
        "quantity_mode", "counted_by_display", "is_active", "added_by", "created_at",
    )
    list_select_related = ("sunvalley", "crop_master", "variety", "parent", "added_by")
    list_filter = ("sunvalley", "is_active", "crop_master", IsTypeFilter, "quantity_mode")
    search_fields = ("local_name", "crop_master__name", "variety__name", "sunvalley__name")
    autocomplete_fields = ("sunvalley", "crop_master", "variety", "added_by")
    readonly_fields = ("created_at", "counted_by_display")
    fieldsets = (
        (None, {"fields": ("sunvalley", "crop_master", "variety", "local_name", "is_active")}),
        ("Local name in Malayalam / Tamil / Hindi", {
            "fields": ("local_name_ml", "local_name_ta", "local_name_hi"),
            "description": "Filled automatically from the local name (typed in Manglish) a few seconds "
                           "after saving. Correct a box here if it is wrong; a box you fill is kept.",
        }),
        ("Nendran idiv / Nendrapazham", {
            "fields": ("parent", "quantity_mode", "counted_by_display"),
            "description": "Type of: leave empty for a main crop. Counted by: empty = Banana by bunches, "
                           "other crops by kg (a type with no value follows its main crop).",
        }),
        ("Record", {"fields": ("added_by", "created_at")}),
    )
    inlines = [SunValleyCropTypeInline]
    ordering = ("sunvalley__name", "local_name")

    @admin.display(description="Type of", ordering="parent__local_name")
    def type_of_display(self, obj):
        return obj.parent.display_name if obj.parent_id else "-"

    @admin.display(description="Counted (effective)")
    def counted_by_display(self, obj):
        return obj.counted_by if obj and obj.pk else "-"

    def get_inlines(self, request, obj):
        # types are listed on a main crop's page only
        return [] if obj is None or obj.parent_id else self.inlines

    def save_formset(self, request, form, formset, change):
        # a type added on the main crop's page is on the same SunValley and crop master
        instances = formset.save(commit=False)
        for item in instances:
            if item.pk is None:
                item.sunvalley_id = form.instance.sunvalley_id
                item.crop_master_id = form.instance.crop_master_id
                if item.added_by_id is None:
                    item.added_by = request.user
            item.save()
        for item in formset.deleted_objects:
            item.delete()
        formset.save_m2m()
        local_name_formset_saved(formset)

    def save_model(self, request, obj, form, change):
        if not change and obj.added_by_id is None:
            obj.added_by = request.user
        super().save_model(request, obj, form, change)
        local_name_form_saved(form)


class _ManagerAdmin(admin.ModelAdmin):
    autocomplete_fields = ("user", "sunvalleys")
    list_select_related = ("user",)

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("sunvalleys")

    @admin.display(description="Assigned SunValleys")
    def assigned_sunvalleys(self, obj):
        return ", ".join(sunvalley.name for sunvalley in obj.sunvalleys.all())


@admin.register(DeputyManagerProfile)
class DeputyManagerProfileAdmin(_ManagerAdmin):
    list_display = ("id", "user", "designation", "assigned_sunvalleys")
    search_fields = ("user__name", "user__phone_number", "designation")
