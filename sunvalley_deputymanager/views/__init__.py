"""All deputy manager views; urls.py imports them from `sunvalley_deputymanager.views`."""

from .base import DeputyScopeMixin, _filter_by_params, _apply_matching_filter
from .trader_views import (
    _scoped_trader,
    _trader_not_found_response,
    _trader_sunvalley_refs,
    DeputyTraderListAPIView,
    DeputyTraderSalesAPIView,
    DeputyTraderPurchaseSummaryAPIView,
    DeputyTraderPurchaseDetailAPIView,
    DeputyTraderPaymentHistoryAPIView,
)
from .farmer_views import DeputyManagerFarmersView, DeputyFarmerListAPIView, DeputyFarmerHistoryAPIView, DeputySunValleyFarmersAPIView
from .dashboard_views import Deputy_ManagerDashboardSummaryAPIView
from .harvest_views import (
    DeputyHarvestListAPIView,
    HarvestTraceabilityAPIView,
    DeputyHarvestForecastAPIView,
    DeputyRecentHarvestAPIView,
    DeputyCancelledBookingsAPIView,
)
from .crop_views import DeputySunValleyCropListAPIView
from .crop_stock_views import DeputyCropStockAPIView

from .analytics_views import DeputyBusinessAnalyticsAPIView
from .commission_views import DeputyCommissionReportAPIView, DeputyCommissionSettlementListAPIView
from .farmer_payment_views import DeputyFarmerPaymentReportAPIView
from .stock_views import DeputyStockReportAPIView

__all__ = [
    "DeputyScopeMixin",
    "DeputyTraderListAPIView",
    "DeputyTraderSalesAPIView",
    "DeputyTraderPurchaseSummaryAPIView",
    "DeputyTraderPurchaseDetailAPIView",
    "DeputyTraderPaymentHistoryAPIView",
    "DeputyManagerFarmersView",
    "DeputyCancelledBookingsAPIView",
    "DeputySunValleyCropListAPIView",
    "DeputySunValleyFarmersAPIView",
    "DeputyFarmerListAPIView",
    "DeputyFarmerHistoryAPIView",
    "Deputy_ManagerDashboardSummaryAPIView",
    "DeputyHarvestListAPIView",
    "HarvestTraceabilityAPIView",
    "DeputyHarvestForecastAPIView",
    "DeputyRecentHarvestAPIView",
    "DeputyCropStockAPIView",
    "DeputyBusinessAnalyticsAPIView",
    "DeputyCommissionReportAPIView",
    "DeputyCommissionSettlementListAPIView",
    "DeputyFarmerPaymentReportAPIView",
    "DeputyStockReportAPIView",
]

