"""Farmer expert queries, their responses and AI queries."""
import uuid
from django.db import models
from django.utils import timezone
from accounts.models import CustomUser
from crops.models import Crop
from farmzone.models import Farm, Zone, SubZone


class ExpertQuery(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("in_progress", "In Progress"),
        ("resolved", "Resolved"),
        ("closed", "Closed"),
    ]

    PRIORITY_CHOICES = [
        ("low", "Low"),
        ("medium", "Medium"),
        ("high", "High"),
        ("urgent", "Urgent"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    farmer = models.ForeignKey(
        CustomUser,
        on_delete=models.CASCADE,
        related_name="expert_queries"
    )

    # Optional: a farmer can ask about a crop without picking a farm (crop-only query).
    farm = models.ForeignKey(
        Farm,
        on_delete=models.CASCADE,
        related_name="expert_queries",
        null=True,
        blank=True,
    )
    zone = models.ForeignKey(
        Zone,
        on_delete=models.SET_NULL, 
        null=True,
        blank=True
    )
    subzone = models.ForeignKey(SubZone, null=True, blank=True, on_delete=models.SET_NULL)
    crop = models.ForeignKey(Crop, on_delete=models.CASCADE)

    query_title = models.CharField(max_length=255,null=True, blank=True)
    query_description = models.TextField(null=True, blank=True)

    voice_note = models.FileField(upload_to="expert_queries/voice/", null=True, blank=True)
    image = models.ImageField(upload_to="expert_queries/images/", null=True, blank=True)
    video = models.FileField(upload_to="expert_queries/videos/", null=True, blank=True)

    crop_stage = models.CharField(max_length=255, null=True, blank=True)

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="pending",
        db_index=True
    )
    priority = models.CharField(
        max_length=20,
        choices=PRIORITY_CHOICES,
        default="medium",
        db_index=True
    )
    last_response_by = models.CharField(
        max_length=10,
        choices=[("farmer", "Farmer"), ("admin", "Admin")],
        null=True,
        blank=True
    )
    
    admin_responded = models.BooleanField(default=False, db_index=True)
    admin_read = models.BooleanField(default=False)
    admin_read_at = models.DateTimeField(null=True, blank=True)
    ai_metadata = models.JSONField(null=True, blank=True)
    media_files = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    def unread_count_for(self, viewer_type):
        """viewer_type: 'farmer' or 'admin' — counts unread messages."""
        if viewer_type == "farmer":
            return self.responses.filter(sender_type="admin", is_read=False).count()
        count = self.responses.filter(sender_type="farmer", is_read=False).count()
        if not self.admin_read:
            count += 1
        return count

    def __str__(self):
        return f"{self.query_title} | {self.crop} | {self.farmer}"


class QueryResponse(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    query = models.ForeignKey(
        ExpertQuery,
        on_delete=models.CASCADE,
        related_name="responses"
    )
    SENDER_CHOICES = [
        ("admin", "Admin"),
        ("farmer", "Farmer"),
    ]
    
    sender = models.ForeignKey(
        CustomUser,
        on_delete=models.CASCADE
    )

    sender_type = models.CharField(
        max_length=10,
        choices=SENDER_CHOICES
    )


    response_text = models.TextField(null=True, blank=True)
    voice_response = models.FileField(
        upload_to="expert_queries/responses/voice/",
        null=True,
        blank=True
    )
    image = models.ImageField(
        upload_to="expert_queries/responses/images/",
        null=True,
        blank=True
    )

    video = models.FileField(
        upload_to="expert_queries/responses/videos/",
        null=True,
        blank=True
    )
    contact_info = models.CharField(max_length=255, null=True, blank=True)

    is_final = models.BooleanField(default=False)
    is_read = models.BooleanField(default=False)
    read_at = models.DateTimeField(null=True, blank=True)

    media_files = models.JSONField(default=list, blank=True)

    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.sender_type} response ({self.query.id})"


class AIQuery(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    user = models.ForeignKey(
        CustomUser,
        on_delete=models.CASCADE,
        related_name="ai_queries"
    )

    farm = models.ForeignKey(Farm, on_delete=models.CASCADE)
    zone = models.ForeignKey(
        Zone,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )    
    subzone = models.ForeignKey(
        SubZone,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )
    crop = models.ForeignKey(Crop, on_delete=models.CASCADE)

    question = models.TextField(null=True, blank=True)
    voice = models.FileField(
        upload_to="ai_queries/voice/",
        null=True,
        blank=True
    )
    image = models.ImageField(
        upload_to="ai_queries/images/",
        null=True,
        blank=True
    )

    ai_response = models.TextField(null=True, blank=True)
    language = models.CharField(max_length=10, default="en")
    created_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"{self.crop.crop_name} | {self.user.name}"
