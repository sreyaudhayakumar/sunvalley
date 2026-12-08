from .farmer_views import MyDeputyManagerFarmersView, MySunValleyFarmersView
from .role_views import AssignDeputyManagerView, AssignSunValleyAdminView
from .secretary_views import (
    SecretaryBookingSettingsView,
    SecretaryCropCatalogueView,
    SecretaryFarmerCropDetailView,
    SecretaryFarmerCropListView,
    SecretaryFarmerDetailView,
    SecretaryFarmerListCreateView,
    SecretaryFarmerResetLoginView,
    SecretarySunValleyCropDetailView,
    SecretarySunValleyCropListCreateView,
)
from .sunvalley_views import MySunValleyView, SunValleyDetailView, SunValleyListCreateView

__all__ = [
    "AssignDeputyManagerView",
    "AssignSunValleyAdminView",
    "MyDeputyManagerFarmersView",
    "MySunValleyFarmersView",
    "MySunValleyView",
    "SecretaryBookingSettingsView",
    "SecretaryCropCatalogueView",
    "SecretaryFarmerCropDetailView",
    "SecretaryFarmerCropListView",
    "SecretaryFarmerDetailView",
    "SecretaryFarmerListCreateView",
    "SecretaryFarmerResetLoginView",
    "SecretarySunValleyCropDetailView",
    "SecretarySunValleyCropListCreateView",
    "SunValleyDetailView",
    "SunValleyListCreateView",
]
