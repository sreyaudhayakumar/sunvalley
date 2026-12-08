"""Deputy managers, each responsible for several SunValleys."""
from django.db import models

from accounts.models import CustomUser


class DeputyManagerProfile(models.Model):
    user = models.OneToOneField(CustomUser, on_delete=models.CASCADE, related_name="deputy_manager")
    sunvalleys = models.ManyToManyField("SunValley", related_name="deputy_managers")
    designation = models.CharField(max_length=100, default="Deputy Manager")

    def __str__(self):
        return self.user.name

