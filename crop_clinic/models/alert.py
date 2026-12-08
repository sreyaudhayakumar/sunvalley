"""Area-wide alerts and their recipients."""
import uuid
from django.db import models
from django.utils import timezone
from accounts.models import CustomUser
from .issue import IssuePattern


class AreaAlert(models.Model):
    """Records area-wide alerts sent to farmers"""
    STATUS_CHOICES = [
        ("draft", "Draft"),
        ("approved", "Approved"),
        ("sent", "Sent"),
    ]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    
    issue_pattern = models.ForeignKey(
        IssuePattern,
        on_delete=models.CASCADE,
        related_name='alerts'
    )
    
    title = models.CharField(max_length=255)
    message = models.TextField()
    
    sent_by = models.ForeignKey(
        'accounts.CustomUser',
        on_delete=models.CASCADE,
        related_name='area_alerts_sent'
    )
    
    recipients = models.ManyToManyField(
        'accounts.CustomUser',
        related_name='received_area_alerts',
        through='AreaAlertRecipient'
    )
    
    total_recipients = models.IntegerField(default=0)

     # 🧠 NEW: Approval workflow
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="draft",
        db_index=True
    )

    ai_generated = models.BooleanField(default=False)

    approved_by = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_area_alerts"
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Alert: {self.title} ({self.total_recipients} recipients)"


class AreaAlertRecipient(models.Model):
    """Through model to track individual alert deliveries"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    
    alert = models.ForeignKey(AreaAlert, on_delete=models.CASCADE)
    user = models.ForeignKey('accounts.CustomUser', on_delete=models.CASCADE)
    
    notification_sent = models.BooleanField(default=False)
    notification_sent_at = models.DateTimeField(null=True, blank=True)
    
    is_read = models.BooleanField(default=False)
    read_at = models.DateTimeField(null=True, blank=True)
    
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = ['alert', 'user']
        indexes = [
            models.Index(fields=['user', 'is_read']),
        ]

    def __str__(self):
        return f"{self.alert.title} → {self.user.name}"
