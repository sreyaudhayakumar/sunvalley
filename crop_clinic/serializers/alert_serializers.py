"""Area-wide alerts."""
from django.utils.translation import gettext as _
from rest_framework import serializers
from crop_clinic.models import AreaAlert, AreaAlertRecipient, IssuePattern
from crop_clinic.models import IssuePattern, AreaAlert, AreaAlertRecipient


class SendAreaAlertSerializer(serializers.Serializer):
    """Serializer for sending area-wide alerts"""
    issue_pattern_id = serializers.UUIDField()
    custom_message = serializers.CharField(
        required=False, 
        allow_blank=True,
        help_text="Optional custom message. If not provided, AI-enhanced message will be used."
    )
    
    def validate_issue_pattern_id(self, value):
        """Check if issue pattern exists"""
        try:
            IssuePattern.objects.get(id=value, is_active=True)
        except IssuePattern.DoesNotExist:
            raise serializers.ValidationError(_("Issue pattern not found or inactive"))
        return value


class AreaAlertRecipientSerializer(serializers.ModelSerializer):
    """Serializer for alert recipients"""
    farmer_name = serializers.CharField(source='user.name', read_only=True)
    farmer_phone = serializers.CharField(source='user.phone_number', read_only=True)
    
    class Meta:
        model = AreaAlertRecipient
        fields = [
            'id', 'farmer_name', 'farmer_phone',
            'notification_sent', 'notification_sent_at',
            'is_read', 'read_at'
        ]


class AreaAlertSerializer(serializers.ModelSerializer):
    """Serializer for area alerts"""
    sent_by_name = serializers.CharField(source='sent_by.name', read_only=True)
    crop_name = serializers.CharField(source='issue_pattern.crop.crop_name', read_only=True)
    severity = serializers.CharField(source='issue_pattern.severity', read_only=True)
    recipients_detail = AreaAlertRecipientSerializer(
        source='areaalertrecipient_set', many=True, read_only=True
    )
    
    # NEW: AI metadata from issue pattern
    ai_issue_category = serializers.CharField(
        source='issue_pattern.get_ai_issue_category', read_only=True
    )
    ai_key_symptoms = serializers.ListField(
        source='issue_pattern.get_ai_key_symptoms', read_only=True
    )
    
    class Meta:
        model = AreaAlert
        fields = [
            'id', 'title', 'message', 'crop_name', 'severity',
            'sent_by_name', 'total_recipients', 'created_at',
            'ai_issue_category', 'ai_key_symptoms',  # AI fields
            'recipients_detail'
        ]


class AreaAlertListSerializer(serializers.ModelSerializer):
    """Simplified list serializer for alerts"""
    sent_by_name = serializers.CharField(source='sent_by.name', read_only=True)
    crop_name = serializers.CharField(source='issue_pattern.crop.crop_name', read_only=True)
    ai_issue_category = serializers.CharField(
        source='issue_pattern.get_ai_issue_category', read_only=True
    )
    
    class Meta:
        model = AreaAlert
        fields = [
            'id', 'title', 'crop_name', 'sent_by_name',
            'total_recipients', 'created_at', 'ai_issue_category'
        ]
