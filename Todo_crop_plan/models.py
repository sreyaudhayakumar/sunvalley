# Todo_crop_plan/models.py

from django.db import models
from accounts.models import CustomUser
from crops.models import Crop, CropPlanRow
from farmzone.models import Zone, SubZone


class CropPlanTodo(models.Model):

    STATUS_CHOICES = (
        ("pending", "Pending"),
        ("completed", "Completed"),
        ("skipped", "Skipped"),
        ("postponed", "Postponed"), 
    )

    user = models.ForeignKey(CustomUser, on_delete=models.CASCADE)

    crop_plan_row = models.ForeignKey(
        CropPlanRow,
        on_delete=models.CASCADE,
        related_name="todos"
    )

    crop = models.ForeignKey(Crop, on_delete=models.CASCADE)
    zone = models.ForeignKey(Zone, on_delete=models.CASCADE)
    subzone = models.ForeignKey(SubZone, on_delete=models.CASCADE, null=True, blank=True)

    # title = models.CharField(max_length=255)
    title = models.TextField() 
    description = models.TextField(blank=True, null=True)

    scheduled_date = models.DateField()
    todo_date = models.DateField()
    postpone_reason = models.CharField(max_length=255, null=True, blank=True)
    postponed_to = models.DateField(null=True, blank=True)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    is_closed = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["todo_date"]

    def __str__(self):
        return f"{self.title} - {self.user.name}"