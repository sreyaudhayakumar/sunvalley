from django.contrib import admin

from .models import CropPlanTodo


@admin.register(CropPlanTodo)
class CropPlanTodoAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "short_title",
        "user",
        "crop",
        "zone",
        "subzone",
        "scheduled_date",
        "todo_date",
        "postponed_to",
        "status",
        "is_closed",
    )
    list_select_related = ("user", "crop", "zone", "subzone")
    list_filter = ("status", "is_closed", "todo_date")
    search_fields = ("title", "description", "user__name", "user__phone_number", "crop__crop_name", "zone__name")
    autocomplete_fields = ("user", "crop_plan_row", "crop", "zone", "subzone")
    readonly_fields = ("created_at",)
    date_hierarchy = "todo_date"
    ordering = ("-todo_date", "-id")

    @admin.display(description="Title", ordering="title")
    def short_title(self, obj):
        title = obj.title or ""
        return title if len(title) <= 60 else title[:57] + "..."
