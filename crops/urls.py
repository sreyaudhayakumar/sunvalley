"""
crops URLs. Mounted at /api/v1/crops/ in sunvalley_project/urls.py.
Paths are unchanged.
"""
from django.urls import path

from . import views

app_name = "crops"

urlpatterns = [
    # farmer crops
    path("get-crop/", views.CropAPIView.as_view(), name="category"),
    path("crop/<int:pk>/", views.CropAPIView.as_view(), name="crop-detail"),
    path("zone-crops/", views.ZoneCropAPIView.as_view(), name="zone-crops"),
    # master data
    path("master-crop/", views.CropMasterAPIView.as_view(), name="master-crop"),
    path("master-crop/<int:pk>/", views.CropMasterAPIView.as_view(), name="master-crop-detail"),
    path("crop-varieties/", views.CropVarietyAPIView.as_view(), name="crop-varieties"),
    path("default-crop-plans/", views.DefaultCropPlanAPIView.as_view(), name="default-crop-plans"),
    # crop plans
    path("user-crop-plan/", views.UserCropPlanAPIView.as_view(), name="crop-plan"),
    path("user-crop-plan/<int:pk>/", views.UserCropPlanDeleteAPIView.as_view(), name="cropplan-delete"),
    path("cropplan-row-create/", views.CropPlanRowListCreateView.as_view(), name="crop-plan-row-create"),
    path("cropplan-row-update/", views.CropPlanRowFlexibleUpdateView.as_view(), name="crop-plan-row-update"),
    # farmer registers crops from the SunValley list or "Other"
    path("farmer/sunvalley-crops/", views.FarmerSunValleyCropListView.as_view(), name="farmer-sunvalley-crops"),
    path("farmer/crops/register/", views.FarmerCropRegisterView.as_view(), name="farmer-crop-register"),
]
