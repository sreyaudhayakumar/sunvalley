"""All crop clinic views; urls.py registers them from `crop_clinic.views`."""

from .farmer_query_views import FarmerExpertQueryViewSet
from .admin_query_views import AdminExpertQueryViewSet
from .ai_query_views import AIQueryViewSet
from .admin_issue_views import AdminIssuePatternViewSet, AdminIssueNotificationViewSet
from .admin_alert_views import AdminAreaAlertViewSet
from .admin_ai_query_views import AdminAIQueryViewSet

__all__ = [
    "FarmerExpertQueryViewSet",
    "AdminExpertQueryViewSet",
    "AIQueryViewSet",
    "AdminIssuePatternViewSet",
    "AdminIssueNotificationViewSet",
    "AdminAreaAlertViewSet",
    "AdminAIQueryViewSet",
]
