"""All organizations views; urls.py imports them from `organizations.views`."""

from .profile_views import OrganizationAdminProfileView
from .farmer_views import (
    OrganizationFarmerListView,
    OrganizationFarmerDetailView,
    OrganizationFarmerPhaseView,
)
from .dashboard_views import (
    OrganizationDashboardView,
    OrganizationDashboardMapView,
    OrganizationDashboardSummaryView,
    OrganizationCropDistributionView,
)

__all__ = [
    "OrganizationAdminProfileView",
    "OrganizationFarmerListView",
    "OrganizationFarmerDetailView",
    "OrganizationFarmerPhaseView",
    "OrganizationDashboardView",
    "OrganizationDashboardMapView",
    "OrganizationDashboardSummaryView",
    "OrganizationCropDistributionView",
]
