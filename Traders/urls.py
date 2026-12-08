# Traders/urls.py
from rest_framework.routers import DefaultRouter
from .views import TraderViewSet, SettlementViewSet,FarmerSettlementViewSet, BankSettlementViewSet, LedgerViewSet
from rest_framework.permissions import IsAuthenticated

router = DefaultRouter()
router.register("traders", TraderViewSet, basename="traders")
router.register("settlements", SettlementViewSet, basename="settlements")
router.register("farmer-settlements", FarmerSettlementViewSet, basename="farmer-settlements")
router.register("bank-settlement", BankSettlementViewSet, basename="bank-settlement")
router.register("ledger", LedgerViewSet, basename="ledger")




urlpatterns = router.urls
