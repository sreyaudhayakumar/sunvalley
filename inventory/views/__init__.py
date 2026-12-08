"""All inventory views; urls.py imports them from `inventory.views`."""

from .stock_views import StockDashboardView, StockFilterView, DateWiseStockView, CarryForwardStockView, StockSummaryView
from .lot_views import LotListView, LotTraderView, LotSalesByDateView
from .analytics_views import InventoryAnalyticsView, TopCropsAnalyticsView
from .trash_views import TrashLotView, RestoreLotView, TrashLotListView

__all__ = [
    "StockDashboardView",
    "StockFilterView",
    "DateWiseStockView",
    "CarryForwardStockView",
    "StockSummaryView",
    "LotListView",
    "LotTraderView",
    "LotSalesByDateView",
    "InventoryAnalyticsView",
    "TopCropsAnalyticsView",
    "TrashLotView",
    "RestoreLotView",
    "TrashLotListView",
]
