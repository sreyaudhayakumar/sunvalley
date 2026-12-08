from django.contrib import admin
from django.utils.html import format_html

from sunvalley_secretary.forms import SunValleyCropAdminForm
from sunvalley_secretary.services.local_name_scripts import local_name_formset_saved
from sunvalley_secretary.models import SunValleyCrop

from .models import (
    Crop,
    CropMaster,
    CropPlanRow,
    CropVariety,
    DefaultCropPlan,
    DefaultCropPlanRow,
    UserCropPlan,
)

THUMBNAIL_HTML = '<img src="{}" width="60" height="60" style="object-fit:cover;" />'


@admin.register(Crop)
class CropAdmin(admin.ModelAdmin):
    list_display = ["id", "crop_id", "crop_name", "master_crop", "variety", "sunvalley_crop", "is_other_crop", "created_by", "created"]
    list_select_related = ["master_crop", "variety", "sunvalley_crop", "created_by"]
    search_fields = ["crop_id", "crop_name", "created_by__name", "created_by__phone_number"]
    list_filter = ["master_crop", "is_other_crop"]
    autocomplete_fields = ["master_crop", "variety", "created_by", "sunvalley_crop"]
    readonly_fields = ["created", "updated"]
    date_hierarchy = "created"
    ordering = ["-id"]


class CropPlanRowInline(admin.TabularInline):
    model = CropPlanRow
    extra = 1
    fields = ("date", "day", "stage", "action", "created", "updated")
    readonly_fields = ("created", "updated")


@admin.register(UserCropPlan)
class UserCropPlanAdmin(admin.ModelAdmin):
    list_display = ["id", "user", "crop", "default_plan", "zone", "subzone", "start_date", "crop_plan"]
    list_select_related = ["user", "crop", "default_plan", "zone", "subzone"]
    search_fields = ["user__name", "user__phone_number", "crop__crop_name"]
    list_filter = ["default_plan"]
    autocomplete_fields = ["user", "crop", "default_plan", "zone", "subzone"]
    date_hierarchy = "start_date"
    inlines = [CropPlanRowInline]
    ordering = ["-id"]


@admin.register(CropPlanRow)
class CropPlanRowAdmin(admin.ModelAdmin):
    list_display = ["id", "plan_user", "plan_crop", "date", "day", "stage", "action"]
    list_select_related = ["user_crop_plan__user", "user_crop_plan__crop"]
    search_fields = [
        "stage",
        "action",
        "user_crop_plan__user__name",
        "user_crop_plan__user__phone_number",
        "user_crop_plan__crop__crop_name",
    ]
    autocomplete_fields = ["user_crop_plan"]
    readonly_fields = ["created", "updated"]
    date_hierarchy = "date"
    ordering = ["user_crop_plan", "day", "id"]

    @admin.display(description="Farmer", ordering="user_crop_plan__user__name")
    def plan_user(self, obj):
        return obj.user_crop_plan.user if obj.user_crop_plan else "-"

    @admin.display(description="Crop", ordering="user_crop_plan__crop__crop_name")
    def plan_crop(self, obj):
        return obj.user_crop_plan.crop if obj.user_crop_plan else "-"


class SunValleyCropInline(admin.TabularInline):
    """SunValley local names of this crop (the SunValley crop list), editable from the crop master page."""

    model = SunValleyCrop
    extra = 1
    form = SunValleyCropAdminForm
    fk_name = "crop_master"
    # parent = "Type of" (e.g. Nendran idiv of Nendran), quantity_mode = "Counted by"
    fields = (
        "sunvalley", "variety", "local_name", "local_name_ml", "parent", "quantity_mode", "is_active", "added_by", "created_at",
    )
    readonly_fields = ("added_by", "created_at")
    autocomplete_fields = ("sunvalley",)
    verbose_name = "SunValley local name"
    verbose_name_plural = "SunValley local names"

    def get_formset(self, request, obj=None, **kwargs):
        self._crop_master = obj
        return super().get_formset(request, obj, **kwargs)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        # Only the varieties of this crop master can be picked.
        if db_field.name == "variety":
            crop_master = getattr(self, "_crop_master", None)
            kwargs["queryset"] = (
                CropVariety.objects.filter(crop_master=crop_master)
                if crop_master
                else CropVariety.objects.none()
            )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(CropMaster)
class CropMasterAdmin(admin.ModelAdmin):
    list_display = ["id", "name", "image_preview"]
    search_fields = ["name"]
    inlines = [SunValleyCropInline]

    @admin.display(description="Image")
    def image_preview(self, obj):
        return format_html(THUMBNAIL_HTML, obj.image.url) if obj.image else "-"

    def save_formset(self, request, form, formset, change):
        # New SunValley local names added here are recorded as added by this admin user.
        instances = formset.save(commit=False)
        for instance in instances:
            if isinstance(instance, SunValleyCrop) and instance.pk is None and instance.added_by_id is None:
                instance.added_by = request.user
            instance.save()
        for obj in formset.deleted_objects:
            obj.delete()
        formset.save_m2m()
        if formset.model is SunValleyCrop:
            local_name_formset_saved(formset)


@admin.register(CropVariety)
class CropVarietyAdmin(admin.ModelAdmin):
    list_display = ["id", "name", "crop_master", "image_preview"]
    list_filter = ["crop_master"]
    list_select_related = ["crop_master"]
    search_fields = ["name", "crop_master__name"]
    autocomplete_fields = ["crop_master"]

    @admin.display(description="Image")
    def image_preview(self, obj):
        return format_html(THUMBNAIL_HTML, obj.image.url) if obj.image else "-"


class DefaultCropPlanRowInline(admin.TabularInline):
    model = DefaultCropPlanRow
    extra = 1
    fields = ("day", "stage", "action")
    ordering = ("day", "id")


@admin.register(DefaultCropPlan)
class DefaultCropPlanAdmin(admin.ModelAdmin):
    list_display = ["id", "name", "crop_master", "plan_type", "created"]
    list_select_related = ["crop_master"]
    list_filter = ["plan_type", "crop_master"]
    search_fields = ["name", "crop_master__name"]
    autocomplete_fields = ["crop_master"]
    readonly_fields = ["created"]
    inlines = [DefaultCropPlanRowInline]


@admin.register(DefaultCropPlanRow)
class DefaultCropPlanRowAdmin(admin.ModelAdmin):
    list_display = ["id", "default_plan", "day", "stage", "action"]
    list_select_related = ["default_plan"]
    search_fields = ["stage", "action", "default_plan__name"]
    list_filter = ["default_plan", "stage"]
    autocomplete_fields = ["default_plan"]
    ordering = ["default_plan", "day", "id"]
