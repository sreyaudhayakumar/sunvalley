from django.contrib import admin

from .models import (
    Organization,
    OrganizationAdminProfile
)


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "name",
        "code",
        "is_active",
        "created_at",
    )

    search_fields = (
        "name",
        "code",
    )

    list_filter = ("is_active",)
    readonly_fields = ("created_at",)
    ordering = ("name",)


@admin.register(OrganizationAdminProfile)
class OrganizationAdminProfileAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "user",
        "organization",
        "created_at",
    )

    list_select_related = ("user", "organization")
    search_fields = ("user__name", "user__phone_number", "organization__name", "organization__code")
    list_filter = ("organization",)

    autocomplete_fields = (
        "user",
        "organization"
    )

    readonly_fields = ("created_at",)
