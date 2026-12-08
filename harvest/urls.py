# # harvest/urls.py



# ============================================
# 🔹 HARVEST URL CONFIGURATION
# ============================================

# harvest/urls.py

from django.urls import path

# All harvest views (harvest/views/ package)
from harvest.views import (
    AdminHarvestDetailView,
    FarmerBookingCancelView,
    FarmerBookingOptionsView,
    FarmerPaymentHistoryView,
    FarmerPaymentSummaryView,
    FarmerSalesView,
    HarvestForecastView,
    HarvestSummaryView,
    SecretaryCancelledBookingsView,
    AdminHarvestSubmitView,
    CropFarmerFilterView,
    FarmerHarvestCropEditView,
    FarmerHarvestDetailView,
    FarmerHarvestSubmitView,
    HarvestGraphView,
    NotUpdatedFarmersView,
    UpdatedFarmersView,
    VerifyHarvestView,
)



# ============================================
# 🔹 URL PATTERNS
# ============================================
urlpatterns = [

    # -----------------------------------------
    # 👨‍🌾 FARMER APIs
    # -----------------------------------------

    # Submit harvest (create or add crops)
    path("farmer/submit/", FarmerHarvestSubmitView.as_view()),

    # Get / update / delete specific harvest (DELETE now cancels, nothing is erased)
    path("farmer/submit/<int:harvest_id>/", FarmerHarvestDetailView.as_view()),

    # Phase 2 (farmer app)
    path("farmer/booking-options/", FarmerBookingOptionsView.as_view(), name="farmer-booking-options"),
    path("farmer/submit/<int:harvest_id>/cancel/", FarmerBookingCancelView.as_view(), name="farmer-booking-cancel"),
    path("farmer/submit/crop/<int:harvest_crop_id>/", FarmerHarvestCropEditView.as_view(), name="farmer-booking-crop-edit"),
    path("farmer/sales/", FarmerSalesView.as_view(), name="farmer-sales"),
    path("farmer/payments/summary/", FarmerPaymentSummaryView.as_view(), name="farmer-payment-summary"),
    path("farmer/payments/", FarmerPaymentHistoryView.as_view(), name="farmer-payment-history"),

    # Phase 2 (secretary): bookings the farmers cancelled (read only)
    path("admin/cancelled/", SecretaryCancelledBookingsView.as_view(), name="admin-cancelled-bookings"),


    # -----------------------------------------
    # 🧑‍💼 ADMIN APIs
    # -----------------------------------------

    # View / update / delete specific harvest (admin side)
    path("admin/<int:harvest_id>/", AdminHarvestDetailView.as_view()),

    # List farmers who submitted harvest (for a date)
    path("admin/updated/", UpdatedFarmersView.as_view()),

    # List farmers who did NOT submit harvest
    path("admin/not-updated/", NotUpdatedFarmersView.as_view()),

    # Verify a harvest (mark as verified)
    path("admin/verify/<int:harvest_id>/", VerifyHarvestView.as_view()),

    # Forecast harvest (future prediction API)
    path(
        "admin/harvest-forecast/",
        HarvestForecastView.as_view(),
        name="harvest-forecast"
    ),

    # Admin offline harvest entry
    path(
        "admin/offline-submit/",
        AdminHarvestSubmitView.as_view(),
        name="admin-offline-harvest-submit"
    ),

    # Harvest summary API (aggregated data)
    path(
        "admin/summary/",
        HarvestSummaryView.as_view(),
        name="harvest-summary"
    ),

    # Filter farmers by crop
    path("admin/crop-farmers/", CropFarmerFilterView.as_view()),


    # -----------------------------------------
    # 📊 ANALYTICS
    # -----------------------------------------

    # Harvest graph / analytics endpoint
    path(
        "graph/",
        HarvestGraphView.as_view(),
        name="harvest-graph"
    )

]