"""Old import path. The admin views now live in crop_clinic/views/; import them from `crop_clinic.views`."""
from crop_clinic.views import (  # noqa: F401
    AdminAIQueryViewSet,
    AdminAreaAlertViewSet,
    AdminIssueNotificationViewSet,
    AdminIssuePatternViewSet,
)
