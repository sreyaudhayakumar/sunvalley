# notifications/urls.py
from django.urls import path
from .views import (
    NotificationListView,
    NotificationMarkReadView,
    NotificationMarkAllReadView,
    NotificationUnreadCountView,
    NotificationDetailView,
    NotificationTypesView,
    DeviceTokenView,
)

urlpatterns = [
    path('', NotificationListView.as_view(), name='notification-list-root'),
    path('notifications/', NotificationListView.as_view(), name='notification-list'),
    path('unread-count/', NotificationUnreadCountView.as_view(), name='notification-unread-count'),
    path('notifications/unread-count/', NotificationUnreadCountView.as_view(), name='notification-unread-count-prefixed'),
    path('mark-read/', NotificationMarkReadView.as_view(), name='notification-mark-read-root'),
    path('notifications/mark-read/', NotificationMarkReadView.as_view(), name='notification-mark-read'),
    path('mark-all-read/', NotificationMarkAllReadView.as_view(), name='notification-mark-all-read-root'),
    path('notifications/mark-all-read/', NotificationMarkAllReadView.as_view(), name='notification-mark-all-read'),

    # Added (old paths above unchanged)
    path('mark-read/<int:id>/', NotificationMarkReadView.as_view(), name='notification-mark-read-id'),
    path('notifications/mark-read/<int:id>/', NotificationMarkReadView.as_view(), name='notification-mark-read-id-prefixed'),
    path('types/', NotificationTypesView.as_view(), name='notification-types'),
    path('device-token/', DeviceTokenView.as_view(), name='notification-device-token'),
    path('<int:id>/', NotificationDetailView.as_view(), name='notification-detail'),
    path('notifications/<int:id>/', NotificationDetailView.as_view(), name='notification-detail-prefixed'),
]
