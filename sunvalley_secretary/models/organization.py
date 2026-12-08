"""A SunValley and its secretary (SunValleyAdmin)."""
import datetime

from django.db import models

from accounts.models import CustomUser

DEFAULT_BOOKING_CUTOFF = datetime.time(6, 0)


class SunValley(models.Model):
    name = models.CharField(max_length=255)
    # Phase 2: farmers can book / edit / cancel a harvest until this time on the
    # morning of the harvest date. Only the next harvest day is open for booking.
    booking_cutoff_time = models.TimeField(default=DEFAULT_BOOKING_CUTOFF)

    def __str__(self):
        return self.name


class SunValleyAdmin(models.Model):
    """Links a user (the SunValley secretary) to their SunValley. One user -> one SunValley."""

    user = models.OneToOneField(CustomUser, on_delete=models.CASCADE)
    sunvalley = models.ForeignKey(SunValley, on_delete=models.CASCADE)

    def __str__(self):
        return f"{self.user} - {self.sunvalley}"
