
from inventory.views import StockDashboardView

from django.urls import path
from .views import StockDashboardView, StockFilterView, LotListView, LotTraderView, LotSalesByDateView,InventoryAnalyticsView, TopCropsAnalyticsView, CarryForwardStockView, TrashLotView, RestoreLotView, TrashLotListView, DateWiseStockView, StockSummaryView

urlpatterns = [
    path("dashboard/", StockDashboardView.as_view(), name="stock-dashboard"),
    path("stock-by-date/",DateWiseStockView.as_view()),
    path("stock-summary/", StockSummaryView.as_view(), name="stock-summary"),
    path("filter/", StockFilterView.as_view(), name="stock-filter"),
    path("lots/", LotListView.as_view()),
    path("lots/<int:lot_id>/traders/", LotTraderView.as_view()),
    path("sales-by-date/", LotSalesByDateView.as_view()),
    path("analytics/", InventoryAnalyticsView.as_view(), name="inventory-analytics"),
    path("top-crops/", TopCropsAnalyticsView.as_view(), name="top-crops-analytics"),
    path("carry-forward/",CarryForwardStockView.as_view(),name="carry-forward-stock" ),
    path("lots/<int:lot_id>/trash/",TrashLotView.as_view()),
    path("lots/<int:lot_id>/restore/", RestoreLotView.as_view()),
    path("lots/trash/",TrashLotListView.as_view()),
]