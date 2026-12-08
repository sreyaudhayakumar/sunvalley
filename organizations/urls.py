from django.urls import path

from organizations.views import (OrganizationFarmerListView, OrganizationDashboardView, OrganizationFarmerDetailView, OrganizationDashboardMapView,
OrganizationFarmerPhaseView, OrganizationDashboardSummaryView, OrganizationCropDistributionView,OrganizationAdminProfileView
)
urlpatterns = [
     path(
        "admin-profile/",
        OrganizationAdminProfileView.as_view(),
        name="organization-admin-profile",
    ),
    path(
    "farmers-list/",OrganizationFarmerListView.as_view(),name="organization-farmers" ),


    path(
        "farmers/<int:farmer_id>/",
        OrganizationFarmerDetailView.as_view()
    ),

    path(
        "dashboard/",
        OrganizationDashboardView.as_view()
    ),
    path("dashboard-map/", OrganizationDashboardMapView.as_view()),
    path(
    "farmer-progress/",
    OrganizationFarmerPhaseView.as_view(),
    name="organization-farmer-phases"
    ),
    path(
        "dashboard-summary/",
        OrganizationDashboardSummaryView.as_view()
    ),
    path(
    "dashboard/crop-distribution/",
    OrganizationCropDistributionView.as_view(),
    name="organization-crop-distribution"
),
]