"""
sunvalley_secretary URLs (app label "sunvalley"). Mounted at /api/v1/sunvalley/ in sunvalley_project/urls.py.
Paths are unchanged; names were added so they can be reversed.
"""
from django.urls import path

from . import views

urlpatterns = [
    # SunValleys (platform)
    path("list/", views.SunValleyListCreateView.as_view(), name="sunvalley-list"),
    path("list/<int:pk>/", views.SunValleyDetailView.as_view(), name="sunvalley-detail"),
    # role assignment (platform)
    path("assign-admin/", views.AssignSunValleyAdminView.as_view(), name="sunvalley-assign-admin"),
    path("assign-deputy-manager/", views.AssignDeputyManagerView.as_view(), name="assign-deputy-manager"),
    # secretary: own SunValley, farmer list
    path("my-sunvalley/", views.MySunValleyView.as_view(), name="my-sunvalley"),
    path("my-farmers/", views.MySunValleyFarmersView.as_view(), name="my-sunvalley-farmers"),
    # deputy manager farmer list
    path("my-deputy-farmers/", views.MyDeputyManagerFarmersView.as_view(), name="my-deputy-farmers"),
    # secretary tools
    path("secretary/farmers/", views.SecretaryFarmerListCreateView.as_view(), name="secretary-farmers"),
    path("secretary/farmers/<int:pk>/", views.SecretaryFarmerDetailView.as_view(), name="secretary-farmer-detail"),
    path(
        "secretary/farmers/<int:pk>/reset-login/",
        views.SecretaryFarmerResetLoginView.as_view(),
        name="secretary-farmer-reset-login",
    ),
    path("secretary/crop-catalogue/", views.SecretaryCropCatalogueView.as_view(), name="secretary-crop-catalogue"),
    path(
        "secretary/booking-settings/",
        views.SecretaryBookingSettingsView.as_view(),
        name="secretary-booking-settings",
    ),
    path("secretary/crops/", views.SecretarySunValleyCropListCreateView.as_view(), name="secretary-crops"),
    path("secretary/crops/<int:pk>/", views.SecretarySunValleyCropDetailView.as_view(), name="secretary-crop-detail"),
    path("secretary/farmer-crops/", views.SecretaryFarmerCropListView.as_view(), name="secretary-farmer-crops"),
    path(
        "secretary/farmer-crops/<int:pk>/",
        views.SecretaryFarmerCropDetailView.as_view(),
        name="secretary-farmer-crop-detail",
    ),
]
