#notifications/models.py
from django.db import models
from django.utils import timezone
from accounts.models import CustomUser
from crops.models import Crop
from farmzone.models import Zone

class Notification(models.Model):
    user = models.ForeignKey(CustomUser, on_delete=models.CASCADE)
    crop = models.ForeignKey(Crop, on_delete=models.CASCADE, null=True, blank=True)
    zone = models.ForeignKey(Zone, on_delete=models.CASCADE, null=True, blank=True)
    title = models.CharField(max_length=255)
    message = models.TextField()
    date = models.DateField()  # Action date (usually tomorrow)
    is_read = models.BooleanField(default=False)
    notification_type = models.CharField(max_length=30, null=True, blank=True)
    reference_id = models.CharField(max_length=64, null=True, blank=True)
    payload_type = models.CharField(
        max_length=20,
        choices=[("message", "Message"), ("announce", "Announce"), ("alert", "Alert")],
        default="announce",
    )
    route = models.CharField(max_length=255, blank=True, default="")
    priority = models.CharField(max_length=10, default="high")
    sender_name = models.CharField(max_length=255, blank=True, default="")
    actions = models.JSONField(blank=True, null=True)  # list of action dicts
    push_summary = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Notification: {self.title} → {self.user.name}"
