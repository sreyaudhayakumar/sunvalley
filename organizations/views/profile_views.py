"""Organization admin profile."""
from django.utils.translation import gettext as _
from organizations.models import OrganizationAdminProfile
from rest_framework.permissions import IsAuthenticated
from organizations.serializers import OrganizationAdminProfileSerializer
from rest_framework.generics import RetrieveAPIView
from rest_framework.exceptions import NotFound


class OrganizationAdminProfileView(RetrieveAPIView):
    serializer_class = OrganizationAdminProfileSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        try:
            return OrganizationAdminProfile.objects.select_related(
                "organization",
                "user"
            ).get(user=self.request.user)
        except OrganizationAdminProfile.DoesNotExist:
            raise NotFound(_("Organization admin profile not found."))
