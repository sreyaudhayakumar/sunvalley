from rest_framework.routers import DefaultRouter
from .views import (
    AIQueryViewSet,
    AdminExpertQueryViewSet,
    FarmerExpertQueryViewSet,
)
from .views import (
    AdminAIQueryViewSet,
    AdminAreaAlertViewSet,
    AdminIssueNotificationViewSet,
    AdminIssuePatternViewSet,
)
router = DefaultRouter()
router.register("expert-queries", FarmerExpertQueryViewSet, basename="expert-queries")
router.register("admin/expert-queries", AdminExpertQueryViewSet, basename="admin-expert-queries")
router.register("ai-queries", AIQueryViewSet, basename="ai-queries")

router.register("admin/issue-patterns", AdminIssuePatternViewSet, basename='admin-issue-patterns')
router.register("admin/area-alerts", AdminAreaAlertViewSet, basename='admin-area-alerts')
router.register("admin/issue-notifications", AdminIssueNotificationViewSet, basename='admin-issue-notifications')
router.register("admin/ai-queries",AdminAIQueryViewSet,basename="admin-ai-queries")


urlpatterns = router.urls

