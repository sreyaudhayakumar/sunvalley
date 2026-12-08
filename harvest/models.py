
# harvest/models.py

from django.db import models
from django.utils import timezone
from accounts.models import CustomUser
from crops.models import Crop
from organizations.models import Organization


# ---------------------------------------------------
# 🔹 HARVEST (Main record per farmer per day)
# ---------------------------------------------------
class Harvest(models.Model):

    # Status of harvest workflow
    STATUS = (
        ("submitted", "Submitted"),
        ("verified", "Verified"),
        # Phase 2: every crop of the day was cancelled by the farmer
        ("cancelled", "Cancelled"),
    )

    # Source of entry (who created the record)
    SOURCE = (
        ("farmer_app", "Farmer App"),
        ("sunvalley_offline", "SunValley Offline"),
    )

    # Farmer who owns this harvest
    farmer = models.ForeignKey(CustomUser, on_delete=models.CASCADE)

    # SunValley to which this harvest belongs
    sunvalley = models.ForeignKey("sunvalley.SunValley", null=True, blank=True, on_delete=models.CASCADE)

    organization = models.ForeignKey(
        Organization,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
    )

    # Date of harvest (one harvest per farmer per day)
    harvest_date = models.DateField()

    # Current status of harvest
    status = models.CharField(
        max_length=20,
        choices=STATUS,
        default="submitted"
    )

    # Source of data entry
    source = models.CharField(
        max_length=20,
        choices=SOURCE,
        default="farmer_app"
    )

    # User who created this record (can be admin/executive)
    created_by = models.ForeignKey(
        CustomUser,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_harvests"
    )

    # User who verified this harvest
    verified_by = models.ForeignKey(
        CustomUser,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="verified_harvests"
    )

    class Meta:
       pass


class ActiveHarvestCropManager(models.Manager):
    """Harvest crops that are not cancelled by the farmer."""

    def get_queryset(self):
        return super().get_queryset().exclude(booking_status="cancelled")


# ---------------------------------------------------
# 🔹 HARVEST CROPS (Crop-level details inside a harvest)
# ---------------------------------------------------
class HarvestCrop(models.Model):

    # Link to parent harvest
    harvest = models.ForeignKey(
        Harvest,
        related_name="crops",
        on_delete=models.CASCADE
    )

    # Crop type (e.g., Tomato, Onion)
    crop = models.ForeignKey(Crop, on_delete=models.CASCADE)

    # Variety of the crop
    crop_variety = models.ForeignKey(
    "crops.CropVariety",
    null=True,
    blank=True,
    on_delete=models.SET_NULL
    )
    # crop_variety_old = models.CharField(max_length=100, null=True, blank=True)  # old field

    # crop_variety_fk = models.ForeignKey(
    #     "crops.CropVariety",
    #     null=True,
    #     blank=True,
    #     on_delete=models.SET_NULL
    # )
    # Expected quantity planned by farmer
    expected_quantity = models.DecimalField(
        max_digits=10,
        decimal_places=2, null=True,
    blank=True
    )

    # Actual submitted quantity (can be empty initially)
    submitted_quantity = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True
    )

    # Grade/quality of the crop (e.g., 1, 2, 3)
    grade = models.CharField(max_length=5)
    bunch_count = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    actual_quantity = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    CUT_CHOICES = (
        ("1.3", "1.3 Cut"),
        ("1.5", "1.5 Cut"),
    )

    cut_type = models.CharField(max_length=5, choices=CUT_CHOICES, null=True, blank=True)

    calculated_kg = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    is_verified_entry = models.BooleanField(default=False)

    # ---------------------------------------------------
    # 🔹 Phase 2: booking life cycle (all new columns are nullable or defaulted)
    # ---------------------------------------------------
    BOOKED = "booked"
    CANCELLED = "cancelled"
    RECEIVED = "received"
    BOOKING_STATUS = (
        (BOOKED, "Booked"),
        (CANCELLED, "Cancelled"),
        (RECEIVED, "Received"),  # weighed by the secretary (submitted_quantity is set)
    )
    booking_status = models.CharField(max_length=10, choices=BOOKING_STATUS, default=BOOKED, db_index=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        CustomUser,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="cancelled_harvest_crops",
    )
    cancel_reason = models.CharField(max_length=255, blank=True, default="")
    # null for rows created before Phase 2
    created_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(null=True, blank=True)

    # `objects` (the default) hides cancelled bookings, so every existing secretary
    # screen, total and verify step ignores them without any change.
    # `all_objects` sees everything (farmer's own history, admin).
    # `objects` must be declared first so it stays the default manager.
    objects = ActiveHarvestCropManager()
    all_objects = models.Manager()

    class Meta:
        pass

    @property
    def is_cancelled(self):
        return self.booking_status == self.CANCELLED

    @property
    def is_received(self):
        return self.submitted_quantity is not None and not self.is_cancelled

    def save(self, *args, **kwargs):
        now = timezone.now()
        touched = ["updated_at"]
        if self._state.adding and self.created_at is None:
            self.created_at = now
        self.updated_at = now
        # Once the secretary weighs a crop it is "received" (verify, offline submit, admin edit all land here).
        if self.submitted_quantity is not None and self.booking_status == self.BOOKED:
            self.booking_status = self.RECEIVED
            touched.append("booking_status")
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            kwargs["update_fields"] = {*update_fields, *touched}
        super().save(*args, **kwargs)
        self._sync_harvest_status()

    def _sync_harvest_status(self):
        """
        Keep the day's Harvest.status in step when a crop is added back:
        * a cancelled day gets a live crop again -> "submitted"
        * a verified day gets a new crop still waiting to be weighed -> "submitted"
          (VerifyHarvestView marks it verified again once everything is weighed)
        """
        if self.is_cancelled:
            return
        harvest = self.harvest
        new_status = None
        if harvest.status == "cancelled":
            new_status = "submitted"
        elif harvest.status == "verified" and self.submitted_quantity is None:
            new_status = "submitted"
        if new_status:
            Harvest.objects.filter(pk=harvest.pk).update(status=new_status)
            harvest.status = new_status