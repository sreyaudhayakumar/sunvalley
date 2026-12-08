from django.contrib import admin

from .models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "title",
        "user",
        "notification_type",
        "payload_type",
        "priority",
        "is_read",
        "date",
        "created_at",
    )
    list_select_related = ("user",)
    list_filter = ("is_read", "notification_type", "payload_type", "priority", "date")
    search_fields = ("title", "message", "user__name", "user__phone_number", "reference_id")
    autocomplete_fields = ("user", "crop", "zone")
    readonly_fields = ("created_at",)
    date_hierarchy = "created_at"
    ordering = ("-created_at",)
