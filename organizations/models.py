#organizations/models.py
from django.db import models


class Organization(models.Model):

    name = models.CharField(
        max_length=255,
        unique=True
    )

    code = models.CharField(
        max_length=50,
        unique=True
    )

    address = models.TextField(
        blank=True,
        null=True
    )

    is_active = models.BooleanField(
        default=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return self.name

from accounts.models import CustomUser


class OrganizationAdminProfile(models.Model):

    user = models.OneToOneField(
        CustomUser,
        on_delete=models.CASCADE,
        related_name="organization_profile"
    )

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="admins"
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return f"{self.user.name} - {self.organization.name}"