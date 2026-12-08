"""Detected issue patterns and the admin notifications they raise."""
import uuid
from django.db import models
from django.utils import timezone
from accounts.models import CustomUser
from farmzone.models import Farm
from django.contrib.gis.geos import Point
from django.contrib.gis.measure import D
from .query import AIQuery, ExpertQuery


class IssuePattern(models.Model):
    """
    Tracks patterns of similar issues in an area
    ENHANCED with AI-powered detection
    """
    SEVERITY_CHOICES = [
        ("low", "Low"),
        ("medium", "Medium"),
        ("high", "High"),
        ("critical", "Critical"),
    ]

    DETECTION_SOURCE_CHOICES = [
        ("ai", "AI Detected"),
        ("manual", "Manually Created"),
        ("hybrid", "AI + Admin"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    
    crop = models.ForeignKey('crops.Crop', on_delete=models.CASCADE)
    
    # Issue description/pattern detected
    issue_summary = models.TextField()
    
    # Geographic center of the issue cluster
    center_latitude = models.FloatField()
    center_longitude = models.FloatField()
    radius_km = models.FloatField(default=10.0)  # Area radius in km
    
    # Related queries that match this pattern
    related_queries = models.ManyToManyField(
        ExpertQuery,
        related_name="issue_patterns",
        blank=True
    )

    # 🔗 NEW: AI queries
    related_ai_queries = models.ManyToManyField(
        AIQuery,
        related_name="issue_patterns",
        blank=True
    )
    
    # Pattern detection metadata
    affected_farms_count = models.IntegerField(default=0)
    first_reported_at = models.DateTimeField()
    last_reported_at = models.DateTimeField()
    
    # Severity assessment
    severity = models.CharField(
        max_length=20,
        choices=SEVERITY_CHOICES,
        default="medium"
    )
    
    # ✅ NEW: AI Analysis Metadata
    # 🤖 AI metadata
    ai_metadata = models.JSONField(null=True, blank=True)

    # 🧠 Detection control
    detection_source = models.CharField(
        max_length=20,
        choices=DETECTION_SOURCE_CHOICES,
        default="ai",
        db_index=True
    )

    manually_created_by = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="manually_created_issue_patterns"
    )

    admin_notes = models.TextField(null=True, blank=True)
    
    # Admin notification status
    admin_notified = models.BooleanField(default=False, db_index=True)
    admin_notified_at = models.DateTimeField(null=True, blank=True)
    
    # Alert status
    area_alert_sent = models.BooleanField(default=False, db_index=True)
    area_alert_sent_at = models.DateTimeField(null=True, blank=True)
    area_alert_sent_by = models.ForeignKey(
        'accounts.CustomUser',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='sent_area_alerts'
    )
    
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['crop', 'is_active']),
            models.Index(fields=['admin_notified', 'is_active']),
            models.Index(fields=['severity', 'is_active']),
            models.Index(fields=["detection_source"]),
        ]

    def __str__(self):
        return f"{self.crop.crop_name} - {self.severity} ({self.affected_farms_count} farms)"

    def get_nearby_farms(self, radius_km=None):
        radius = radius_km or self.radius_km
        center_point = Point(self.center_longitude, self.center_latitude)
        return Farm.objects.filter(
            boundary__distance_lte=(center_point, D(km=radius))
        ).exclude(boundary__isnull=True)
    
    def get_ai_issue_category(self):
        """Get the AI-detected issue category"""
        if self.ai_metadata:
            return self.ai_metadata.get('issue_category', 'Unknown')
        return 'Unknown'
    
    def get_ai_key_symptoms(self):
        """Get the AI-detected key symptoms"""
        if self.ai_metadata:
            return self.ai_metadata.get('key_symptoms', [])
        return []
    
    def get_ai_confidence(self):
        if self.ai_metadata:
            return self.ai_metadata.get('confidence', 0)
        return 0


class AdminIssueNotification(models.Model):
    """Tracks notifications sent to admins about detected patterns"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    
    issue_pattern = models.ForeignKey(
        IssuePattern,
        on_delete=models.CASCADE,
        related_name='admin_notifications'
    )
    
    admin = models.ForeignKey(
        'accounts.CustomUser',
        on_delete=models.CASCADE,
        related_name='issue_notifications_received'
    )
    
    is_read = models.BooleanField(default=False)
    read_at = models.DateTimeField(null=True, blank=True)
    
    action_taken = models.CharField(max_length=50, null=True, blank=True)
    
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['admin', 'is_read']),
        ]

    def __str__(self):
        return f"Admin notification: {self.issue_pattern} → {self.admin.name}"
