"""
Crop plans: a schedule of (day, stage, action) rows.

* DefaultCropPlan: an Excel plan uploaded by the admin for a master crop.
* UserCropPlan:    a farmer's plan for one crop in one zone, from a default plan or their own Excel.
* CropPlanRow:     one dated step of a UserCropPlan (a to-do is created for each, see signals.py).
"""
from django.db import models

from .master import CropMaster
from .translated import translated


class DefaultCropPlan(models.Model):
    ORGANIC = "organic"
    INORGANIC = "inorganic"
    PLAN_TYPE_CHOICES = (
        (ORGANIC, "Organic"),
        (INORGANIC, "Inorganic"),
    )

    name = models.CharField(max_length=255)
    name_ml = models.CharField("name (Malayalam)", max_length=255, blank=True, default="")
    name_ta = models.CharField("name (Tamil)", max_length=255, blank=True, default="")
    name_hi = models.CharField("name (Hindi)", max_length=255, blank=True, default="")
    crop_master = models.ForeignKey(CropMaster, on_delete=models.CASCADE)
    plan_type = models.CharField(max_length=20, choices=PLAN_TYPE_CHOICES)
    plan_file = models.FileField(upload_to="default_crop_plans/")  # Excel uploaded in the admin
    description = models.TextField(blank=True, null=True)
    created = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.plan_type})"

    @property
    def translated_name(self):
        """Name in the active language (English when not translated)."""
        return translated(self, "name")


class DefaultCropPlanRow(models.Model):
    default_plan = models.ForeignKey(DefaultCropPlan, related_name="rows", on_delete=models.CASCADE)
    day = models.IntegerField()
    stage = models.CharField(max_length=255, blank=True, null=True)
    action = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"Day {self.day} - {self.default_plan.name}"


class UserCropPlan(models.Model):
    user = models.ForeignKey("accounts.CustomUser", on_delete=models.CASCADE)
    zone = models.ForeignKey("farmzone.Zone", on_delete=models.CASCADE)
    subzone = models.ForeignKey("farmzone.SubZone", on_delete=models.CASCADE, null=True, blank=True)
    default_plan = models.ForeignKey(DefaultCropPlan, null=True, blank=True, on_delete=models.SET_NULL)
    crop = models.ForeignKey("crops.Crop", on_delete=models.CASCADE)
    crop_plan = models.FileField(upload_to="crop_plans/", null=True, blank=True)  # farmer's own Excel
    start_date = models.DateField()

    def __str__(self):
        return f"{self.crop} from {self.start_date}"


class CropPlanRow(models.Model):
    user_crop_plan = models.ForeignKey(UserCropPlan, related_name="plan_rows", on_delete=models.CASCADE)
    date = models.DateField()
    day = models.IntegerField()
    stage = models.CharField(max_length=255)
    action = models.TextField(null=True, blank=True)
    # Translations from the plan Excel's "Stage (ml)" / "Action (ml)" ... columns (see plan_excel.py).
    stage_ml = models.CharField("stage (Malayalam)", max_length=255, blank=True, default="")
    stage_ta = models.CharField("stage (Tamil)", max_length=255, blank=True, default="")
    stage_hi = models.CharField("stage (Hindi)", max_length=255, blank=True, default="")
    action_ml = models.TextField("action (Malayalam)", blank=True, null=True)
    action_ta = models.TextField("action (Tamil)", blank=True, null=True)
    action_hi = models.TextField("action (Hindi)", blank=True, null=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.date} - {self.stage}"

    @property
    def translated_stage(self):
        return translated(self, "stage")

    @property
    def translated_action(self):
        """Action in the active language; None when the row has no action at all."""
        return translated(self, "action") if self.action is not None else None

    def save(self, *args, **kwargs):
        # Empty Excel cells arrive as the text "nan".
        if self.action and str(self.action).lower() == "nan":
            self.action = None
        super().save(*args, **kwargs)

    @property
    def user(self):
        return self.user_crop_plan.user

    @property
    def zone(self):
        return self.user_crop_plan.zone

    @property
    def crop(self):
        return self.user_crop_plan.crop
