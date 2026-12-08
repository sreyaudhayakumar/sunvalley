"""Issue patterns and admin issue notifications."""
from rest_framework import serializers
from crop_clinic.models import AdminIssueNotification, IssuePattern
from crop_clinic.models import IssuePattern, AdminIssueNotification
from .query_serializers import RelatedQuerySerializer


class IssuePatternSerializer(serializers.ModelSerializer):
    """Read serializer for issue patterns with AI metadata"""
    master_crop_name = serializers.CharField(
        source='crop.master_crop.translated_name',
        read_only=True
    )

    crop_master_image = serializers.SerializerMethodField()
    related_queries_detail = RelatedQuerySerializer(
    source='related_queries', many=True, read_only=True
    )
    severity_display = serializers.CharField(source='get_severity_display', read_only=True)
    alert_sent_by_name = serializers.CharField(
        source='area_alert_sent_by.name', read_only=True
    )
    
    ai_issue_category = serializers.CharField(source='get_ai_issue_category', read_only=True)
    ai_key_symptoms = serializers.ListField(source='get_ai_key_symptoms', read_only=True)
    ai_confidence = serializers.FloatField(source='get_ai_confidence', read_only=True)
    master_crop_name = serializers.CharField(source="crop.master_crop.translated_name",read_only=True)
    
    class Meta:
        model = IssuePattern
        fields = [
            'id', 'master_crop_name',
            'crop_master_image','issue_summary',
            'center_latitude', 'center_longitude', 'radius_km',
            'affected_farms_count', 'first_reported_at', 'last_reported_at',
            'severity', 'severity_display', 
            'admin_notified', 'admin_notified_at',
            'area_alert_sent', 'area_alert_sent_at', 'alert_sent_by_name',
            'is_active', 'created_at', 'updated_at',
            # AI metadata fields
            'ai_metadata', 'ai_issue_category', 'ai_key_symptoms', 'ai_confidence',
            'related_queries_detail'
        ]

    def get_crop_master_image(self, obj):
        if obj.crop and obj.crop.master_crop and obj.crop.master_crop.image:
            return obj.crop.master_crop.image.url
        return None


class IssuePatternListSerializer(serializers.ModelSerializer):
    """Simplified list serializer with AI insights"""
    master_crop_name = serializers.CharField(
        source='crop.master_crop.translated_name',
        read_only=True
    )

    crop_master_image = serializers.SerializerMethodField()
    severity_display = serializers.CharField(source='get_severity_display', read_only=True)
    ai_issue_category = serializers.CharField(source='get_ai_issue_category', read_only=True)
    ai_confidence = serializers.FloatField(source='get_ai_confidence', read_only=True)
    
    class Meta:
        model = IssuePattern
        fields = [
            'id', 'master_crop_name', 
            'crop_master_image','issue_summary',
            'center_latitude', 'center_longitude',
            'affected_farms_count', 'severity', 'severity_display',
            'admin_notified', 'area_alert_sent',
            'last_reported_at', 'created_at',
            # AI fields
            'ai_issue_category', 'ai_confidence'
        ]
    def get_crop_master_image(self, obj):
        if obj.crop and obj.crop.master_crop and obj.crop.master_crop.image:
            return obj.crop.master_crop.image.url
        return None


class AdminIssueNotificationSerializer(serializers.ModelSerializer):
    """Serializer for admin notifications with AI insights"""
    issue_summary = serializers.CharField(source='issue_pattern.issue_summary', read_only=True)
    crop_name = serializers.CharField(source='issue_pattern.crop.crop_name', read_only=True)
    affected_count = serializers.IntegerField(
        source='issue_pattern.affected_farms_count', read_only=True
    )
    severity = serializers.CharField(source='issue_pattern.severity', read_only=True)
    issue_pattern_id = serializers.UUIDField(source='issue_pattern.id', read_only=True)
    
    ai_issue_category = serializers.CharField(
        source='issue_pattern.get_ai_issue_category', read_only=True
    )
    ai_key_symptoms = serializers.ListField(
        source='issue_pattern.get_ai_key_symptoms', read_only=True
    )
    ai_confidence = serializers.FloatField(
        source='issue_pattern.get_ai_confidence', read_only=True
    )
    
    class Meta:
        model = AdminIssueNotification
        fields = [
            'id', 'issue_pattern_id', 'issue_summary', 'crop_name',
            'affected_count', 'severity', 'is_read', 'read_at',
            'action_taken', 'created_at',
            # AI fields
            'ai_issue_category', 'ai_key_symptoms', 'ai_confidence'
        ]


class MarkNotificationActionSerializer(serializers.Serializer):
    """Serializer for marking notification with action"""
    action_taken = serializers.ChoiceField(
        choices=['alert_sent', 'dismissed', 'investigating', 'resolved'],
        required=True
    )


class ManualIssuePatternCreateSerializer(serializers.Serializer):
    crop = serializers.UUIDField()
    expert_query_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False
    )
    ai_query_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False
    )
    radius_km = serializers.FloatField(default=10)
    admin_notes = serializers.CharField(required=False)
