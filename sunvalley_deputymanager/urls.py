from django.urls import path

from .views import (
    DeputyBusinessAnalyticsAPIView,
    DeputyCommissionReportAPIView,
    DeputyCommissionSettlementListAPIView,
    DeputyFarmerPaymentReportAPIView,
    DeputyStockReportAPIView,
    DeputyCropStockAPIView,
    DeputyFarmerHistoryAPIView,
    DeputyFarmerListAPIView,
    DeputyHarvestForecastAPIView,
    DeputyHarvestListAPIView,
    DeputyManagerFarmersView,
    DeputyCancelledBookingsAPIView,
    DeputySunValleyCropListAPIView,
    DeputySunValleyFarmersAPIView,
    DeputyRecentHarvestAPIView,
    DeputyTraderListAPIView,
    DeputyTraderPaymentHistoryAPIView,
    DeputyTraderPurchaseDetailAPIView,
    DeputyTraderPurchaseSummaryAPIView,
    DeputyTraderSalesAPIView,
    Deputy_ManagerDashboardSummaryAPIView,
    HarvestTraceabilityAPIView,
)


urlpatterns = [
    path("cancelled-bookings/", DeputyCancelledBookingsAPIView.as_view(), name="deputy-cancelled-bookings"),
    path("sunvalley-crops/", DeputySunValleyCropListAPIView.as_view(), name="deputy-sunvalley-crops"),
    path("sunvalley-farmers/", DeputySunValleyFarmersAPIView.as_view(), name="deputy-sunvalley-farmers"),

    path(
        "farmers/",
        DeputyManagerFarmersView.as_view(),
        name="deputy-farmers"
    ),
      path(
        "farmers_list/",
        DeputyFarmerListAPIView.as_view(),
        name="deputy-farmer-list",
    ),
     path(
        "dashboard/summary/",
        Deputy_ManagerDashboardSummaryAPIView.as_view(),
        name="deputy-dashboard-summary"
    ),

    path(
        "harvests/",
        DeputyHarvestListAPIView.as_view(),
        name="deputy-harvest-list"
    ),

    path(
        "harvest-traceability/<int:pk>/",
        HarvestTraceabilityAPIView.as_view(),
        name="deputy-harvest-traceability"
    ),
    
    path(
        "crop-stock/",
        DeputyCropStockAPIView.as_view(),
        name="deputy-crop-stock"
    ),
    
    path("traders/", DeputyTraderListAPIView.as_view(), name="deputy-traders-list"),
    path(
        "trader-sales/",
        DeputyTraderSalesAPIView.as_view(),
        name="deputy-trader-sales"
    ),
    # quantity / purchased / SunValley commission / paid / pending per trader
    path("traders/payments/", DeputyTraderPurchaseSummaryAPIView.as_view(), name="deputy-trader-payment-summary"),
    path("traders/<int:pk>/payments/", DeputyTraderPurchaseDetailAPIView.as_view(), name="deputy-trader-payment-detail"),
    path("traders/<int:pk>/payment-history/", DeputyTraderPaymentHistoryAPIView.as_view(), name="deputy-trader-payment-history"),
    path(
        "harvest/forecast/",
        DeputyHarvestForecastAPIView.as_view(),
        name="deputy-harvest-forecast"
    ),

    path(
        "harvest/recent/",
        DeputyRecentHarvestAPIView.as_view(),
        name="deputy-recent-harvest"
    ),
    path(
        "farmer-history/",
        DeputyFarmerHistoryAPIView.as_view(),
        name="deputy-farmer-history"
    ),
    path("deputy/commission/", DeputyCommissionReportAPIView.as_view()),
    path("deputy/commission/settlements/", DeputyCommissionSettlementListAPIView.as_view()),

    path("deputy/farmer-payments/", DeputyFarmerPaymentReportAPIView.as_view()),
    
    path("deputy/stock/", DeputyStockReportAPIView.as_view()),
    path(
    "deputy/analytics/",
    DeputyBusinessAnalyticsAPIView.as_view(),
    name="deputy-business-analytics",
),
  

]
