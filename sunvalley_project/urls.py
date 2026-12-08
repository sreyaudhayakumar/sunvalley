"""
URL configuration for sunvalley_project project.

Every app API is versioned under /api/v1/<app>/. When a breaking change is
needed, add an `api_v2_patterns` list and mount it at "api/v2/" next to v1,
so existing app builds keep working on v1.
"""
from django.contrib import admin
from django.urls import include, path

api_v1_patterns = [
    path("accounts/", include("accounts.urls")),
    path("crops/", include("crops.urls")),
    path("crop-clinic/", include("crop_clinic.urls")),
    path("farmzone/", include("farmzone.urls")),
    path("sunvalley/", include("sunvalley_secretary.urls")),
    path("deputy-manager/", include("sunvalley_deputymanager.urls")),
    path("harvest/", include("harvest.urls")),
    path("traders/", include("Traders.urls")),
    path("inventory/", include("inventory.urls")),
    path("organizations/", include("organizations.urls")),
    path("todo-crop-plan/", include("Todo_crop_plan.urls")),
    path("notifications/", include("notifications.urls")),
]

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include(api_v1_patterns)),
]
