"""Organization admin profile."""
from rest_framework import serializers
from organizations.models import OrganizationAdminProfile


class OrganizationAdminProfileSerializer(serializers.ModelSerializer):
    organization = serializers.SerializerMethodField()
    admin = serializers.SerializerMethodField()

    class Meta:
        model = OrganizationAdminProfile
        fields = [
            "id",
            "organization",
            "admin",
        ]

    def get_organization(self, obj):
        return {
            "id": obj.organization.id,
            "name": obj.organization.name,
        }

    def get_admin(self, obj):
        return {
            "id": obj.user.id,
            "name": obj.user.name,
            "phone_number": obj.user.phone_number,
            "email": obj.user.email,
        }
