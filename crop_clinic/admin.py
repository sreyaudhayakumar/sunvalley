from django.contrib import admin
from .models import (
    ExpertQuery,
    QueryResponse,
    AIQuery,
    IssuePattern,
    AreaAlert,
    AreaAlertRecipient,
    AdminIssueNotification,
)


# =========================
# QueryResponse Inline
# =========================
class QueryResponseInline(admin.TabularInline):
    model = QueryResponse
    extra = 0
    can_delete = False
    readonly_fields = (
        'id',
        'sender',
        'sender_type',
        'created_at',
        'updated_at',
    )
    fields = (
        'sender',
        'sender_type',
        'response_text',
        'voice_response',
        'image',
        'video',
        'contact_info',
        'is_final',
        'created_at',
    )

    def has_add_permission(self, request, obj=None):
        return False


# =========================
# ExpertQuery Admin
# =========================
@admin.register(ExpertQuery)
class ExpertQueryAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'query_title',
        'farmer',
        'crop',
        'status',
        'priority',
        'admin_responded',
        'last_response_by',
        'created_at',
    )

    list_filter = (
        'status',
        'priority',
        'admin_responded',
        'last_response_by',
        'crop',
        'created_at',
    )

    search_fields = (
        'query_title',
        'query_description',
        'farmer__name',
        'farmer__phone_number',
        'crop__crop_name',
    )

    list_select_related = ('farmer', 'crop')
    date_hierarchy = 'created_at'
    ordering = ('-created_at',)

    readonly_fields = (
        'id',
        'farmer',
        'farm',
        'zone',
        'subzone',
        'crop',
        'crop_stage',
        'admin_responded',
        'last_response_by',
        'created_at',
        'updated_at',
    )

    fieldsets = (
        ("Query Details", {
            'fields': (
                'id',
                'query_title',
                'query_description',
                'farmer',
                'farm',
            )
        }),
        ("Location & Crop", {
            'fields': (
                'zone',
                'subzone',
                'crop',
                'crop_stage',
            )
        }),
        ("Media", {
            'fields': (
                'voice_note',
                'image',
                'video',
            )
        }),
        ("Status", {
            'fields': (
                'status',
                'priority',
                'admin_responded',
                'last_response_by',
            )
        }),
        ("Timestamps", {
            'fields': (
                'created_at',
                'updated_at',
            )
        }),
    )

    inlines = [QueryResponseInline]

    def get_queryset(self, request):
        qs = super().get_queryset(request)

        # Crop Clinic Admin → see ALL
        if request.user.is_superuser or request.user.is_staff:
            return qs

        # SunValley Admin → only farmers under same SunValley
        if hasattr(request.user, "sunvalleyadmin"):
            return qs.filter(
                farmer__farmer_profile__sunvalley=request.user.sunvalleyadmin.sunvalley
            )

        return qs.none()

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


# =========================
# QueryResponse Admin
# =========================
@admin.register(QueryResponse)
class QueryResponseAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'query',
        'sender',
        'sender_type',
        'is_final',
        'created_at',
    )

    list_filter = (
        'sender_type',
        'is_final',
        'created_at',
    )

    search_fields = (
        'response_text',
        'sender__name',
        'sender__phone_number',
        'query__query_title',
    )

    list_select_related = ('query', 'sender')
    date_hierarchy = 'created_at'
    ordering = ('-created_at',)

    readonly_fields = (
        'id',
        'query',
        'sender',
        'sender_type',
        'created_at',
        'updated_at',
    )

    fieldsets = (
        ("Response Meta", {
            'fields': (
                'id',
                'query',
                'sender',
                'sender_type',
            )
        }),
        ("Response Content", {
            'fields': (
                'response_text',
                'voice_response',
                'image',
                'video',
                'contact_info',
            )
        }),
        ("Status", {
            'fields': ('is_final',)
        }),
        ("Timestamps", {
            'fields': (
                'created_at',
                'updated_at',
            )
        }),
    )

    def get_queryset(self, request):
        qs = super().get_queryset(request)

        # Crop Clinic Admin → see ALL
        if request.user.is_superuser or request.user.is_staff:
            return qs

        # SunValley Admin → responses for their farmers only
        if hasattr(request.user, "sunvalleyadmin"):
            return qs.filter(
                query__farmer__farmer_profile__sunvalley=request.user.sunvalleyadmin.sunvalley
            )

        return qs.none()

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


# =========================
# AIQuery Admin
# =========================
@admin.register(AIQuery)
class AIQueryAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'user',
        'crop',
        'language',
        'created_at',
    )

    list_filter = (
        'crop',
        'language',
        'created_at',
    )

    search_fields = (
        'question',
        'ai_response',
        'user__name',
        'user__phone_number',
        'crop__crop_name',
    )

    list_select_related = ('user', 'crop')
    date_hierarchy = 'created_at'
    ordering = ('-created_at',)

    readonly_fields = (
        'id',
        'user',
        'farm',
        'zone',
        'subzone',
        'crop',
        'question',
        'voice',
        'image',
        'ai_response',
        'language',
        'created_at',
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


# =========================
# IssuePattern Admin
# =========================
@admin.register(IssuePattern)
class IssuePatternAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'crop',
        'severity',
        'affected_farms_count',
        'detection_source',
        'admin_notified',
        'area_alert_sent',
        'is_active',
        'created_at',
    )

    list_filter = (
        'severity',
        'detection_source',
        'admin_notified',
        'area_alert_sent',
        'is_active',
    )

    search_fields = (
        'issue_summary',
        'crop__crop_name',
    )

    readonly_fields = (
        'id',
        'affected_farms_count',
        'first_reported_at',
        'last_reported_at',
        'ai_metadata',
        'created_at',
        'updated_at',
    )

    filter_horizontal = (
        'related_queries',
        'related_ai_queries',
    )

    list_select_related = ('crop',)
    autocomplete_fields = ('crop', 'manually_created_by', 'area_alert_sent_by')
    ordering = ('-created_at',)


# =========================
# AreaAlert Admin
# =========================
class AreaAlertRecipientInline(admin.TabularInline):
    model = AreaAlertRecipient
    extra = 0
    readonly_fields = (
        'user',
        'notification_sent',
        'notification_sent_at',
        'is_read',
        'read_at',
    )
    can_delete = False


@admin.register(AreaAlert)
class AreaAlertAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'title',
        'issue_pattern',
        'status',
        'total_recipients',
        'ai_generated',
        'created_at',
    )

    list_filter = (
        'status',
        'ai_generated',
        'created_at',
    )

    search_fields = (
        'title',
        'message',
    )

    readonly_fields = (
        'id',
        'issue_pattern',
        'total_recipients',
        'created_at',
    )

    list_select_related = ('issue_pattern',)
    autocomplete_fields = ('sent_by', 'approved_by')
    date_hierarchy = 'created_at'
    ordering = ('-created_at',)

    inlines = [AreaAlertRecipientInline]


# =========================
# AreaAlertRecipient Admin
# =========================
@admin.register(AreaAlertRecipient)
class AreaAlertRecipientAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'alert',
        'user',
        'notification_sent',
        'notification_sent_at',
        'is_read',
        'read_at',
        'created_at',
    )

    list_filter = (
        'notification_sent',
        'is_read',
        'created_at',
    )

    search_fields = (
        'alert__title',
        'user__name',
        'user__phone_number',
    )

    list_select_related = ('alert', 'user')
    autocomplete_fields = ('alert', 'user')
    readonly_fields = (
        'id',
        'notification_sent_at',
        'read_at',
        'created_at',
    )
    date_hierarchy = 'created_at'
    ordering = ('-created_at',)


# =========================
# AdminIssueNotification Admin
# =========================
@admin.register(AdminIssueNotification)
class AdminIssueNotificationAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'admin',
        'issue_pattern',
        'is_read',
        'created_at',
    )

    list_filter = (
        'is_read',
        'created_at',
    )

    search_fields = (
        'admin__name',
        'admin__phone_number',
        'issue_pattern__issue_summary',
    )

    list_select_related = ('admin', 'issue_pattern')
    ordering = ('-created_at',)

    readonly_fields = (
        'id',
        'admin',
        'issue_pattern',
        'created_at',
    )

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser
