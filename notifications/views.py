# notifications/views.py
from django.utils.translation import gettext as _
from django.db import models
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from .models import Notification
from .serializers import NotificationSerializer
from .services import forget_fcm_token, type_list
from rest_framework.exceptions import ParseError


def _body(request):
    """request.data as a dict; {} when there is no body or it is not JSON (e.g. an empty body sent as
    Content-Type: application/json, which would otherwise raise a 400 parse error)."""
    try:
        data = request.data
    except ParseError:
        return {}
    return data if hasattr(data, "get") else {}
from accounts.models import CustomUser
from accounts.services.farmer_context import farmer_or_self


class NotificationListView(generics.ListAPIView):
    """
    Returns all notifications (history) for the logged-in user
    or via phone_number query param.
    Supports ?unread_only=true and ?notification_type=<type>.
    Sets X-Total-Count and X-Unread-Count response headers.
    """
    serializer_class = NotificationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def _resolve_user(self, request):
        user = getattr(request, 'user', None)
        query_params = getattr(request, 'query_params', getattr(request, 'GET', {}))
        phone_number = query_params.get('phone_number')
        if (not user or not user.is_authenticated) and phone_number:
            try:
                return CustomUser.objects.get(phone_number=phone_number)
            except CustomUser.DoesNotExist:
                return None
        # The farmer in X-FARMER-ID when a secretary sends it, else the caller.
        return farmer_or_self(request) if (user and user.is_authenticated) else None

    def get_queryset(self):
        user = self._resolve_user(self.request)
        if not user:
            return Notification.objects.none()

        qs = Notification.objects.filter(user=user)
        query_params = getattr(self.request, 'query_params', getattr(self.request, 'GET', {}))

        unread_only = query_params.get('unread_only')
        if unread_only and unread_only.lower() in ['true', '1', 'yes']:
            qs = qs.filter(is_read=False)

        notification_type = query_params.get('notification_type')
        if notification_type:
            qs = qs.filter(notification_type=notification_type)

        return qs.order_by('-created_at', '-id')  # -id: stable order when two share a timestamp

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        user = self._resolve_user(request)
        unread = Notification.objects.filter(user=user, is_read=False).count() if user else 0

        # Optional paging: only when ?page= or ?page_size= is sent. Without them the answer
        # is the same plain list as before, so older app builds keep working.
        if "page" in request.query_params or "page_size" in request.query_params:
            response = self._paged(request, queryset, unread)
        else:
            serializer = self.get_serializer(queryset, many=True)
            response = Response(serializer.data)
        response['X-Total-Count'] = queryset.count()
        response['X-Unread-Count'] = unread
        return response

    DEFAULT_PAGE_SIZE = 20
    MAX_PAGE_SIZE = 100

    def _paged(self, request, queryset, unread):
        try:
            page = max(int(request.query_params.get("page", 1)), 1)
            page_size = int(request.query_params.get("page_size", self.DEFAULT_PAGE_SIZE))
        except (TypeError, ValueError):
            return Response({"error": _("page and page_size must be numbers.")}, status=status.HTTP_400_BAD_REQUEST)
        page_size = min(max(page_size, 1), self.MAX_PAGE_SIZE)
        count = queryset.count()
        total_pages = max((count + page_size - 1) // page_size, 1)
        start = (page - 1) * page_size
        rows = self.get_serializer(queryset[start:start + page_size], many=True).data

        def link(number):
            if number < 1 or number > total_pages:
                return None
            params = request.query_params.copy()
            params["page"] = number
            params["page_size"] = page_size
            return request.build_absolute_uri(request.path) + "?" + params.urlencode()

        return Response({
            "count": count,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
            "next": link(page + 1),
            "previous": link(page - 1),
            "unread_count": unread,
            "results": rows,
        })


class NotificationUnreadCountView(generics.GenericAPIView):
    """
    GET /notifications/unread-count/
    Returns total unread count, and optionally broken down by notification_type.
    """
    permission_classes = [permissions.IsAuthenticated]

    def _resolve_user(self, request):
        user = getattr(request, 'user', None)
        query_params = getattr(request, 'query_params', getattr(request, 'GET', {}))
        phone_number = query_params.get('phone_number')
        if (not user or not user.is_authenticated) and phone_number:
            try:
                return CustomUser.objects.get(phone_number=phone_number)
            except CustomUser.DoesNotExist:
                return None
        # The farmer in X-FARMER-ID when a secretary sends it, else the caller.
        return farmer_or_self(request) if (user and user.is_authenticated) else None

    def get(self, request, *args, **kwargs):
        user = self._resolve_user(request)
        if not user:
            query_params = getattr(request, 'query_params', getattr(request, 'GET', {}))
            if query_params.get('phone_number'):
                return Response(
                    {"error": _("User with given phone_number not found.")},
                    status=status.HTTP_404_NOT_FOUND
                )
            return Response(
                {"error": _("Authentication credentials were not provided.")},
                status=status.HTTP_401_UNAUTHORIZED
            )

        qs = Notification.objects.filter(user=user, is_read=False)
        total = qs.count()

        by_type = {}
        # order_by: a stable key order (GROUP BY alone returns groups in any order)
        for row in qs.values('notification_type').annotate(count=models.Count('id')).order_by('notification_type'):
            key = row['notification_type'] or 'general'
            by_type[key] = row['count']

        return Response({
            "unread_count": total,
            "by_type": by_type
        })


class NotificationMarkReadView(generics.GenericAPIView):
    """
    Mark ONE notification of the logged-in user as read.

      PATCH or POST notifications/mark-read/<id>/        (new, preferred)
      PATCH or POST notifications/mark-read/  {"id": 12} (old URL: works now, was a 500 before)
      PATCH or POST notifications/mark-read/?id=12

    200 {"status", "message", "id", "is_read", "unread_count"}; 400 no / bad id;
    404 not found or not this user's notification. Marking an already-read one is fine (200).
    """
    permission_classes = [permissions.IsAuthenticated]

    def _notification_id(self, request, kwargs):
        raw = kwargs.get("id")
        if raw is None:
            raw = _body(request).get("id", request.query_params.get("id"))
        try:
            return int(raw)
        except (TypeError, ValueError):
            return None

    def patch(self, request, *args, **kwargs):
        notification_id = self._notification_id(request, kwargs)
        if notification_id is None:
            return Response({"error": _("Send the notification id: mark-read/<id>/ or {\"id\": <id>}.")},
                            status=status.HTTP_400_BAD_REQUEST)
        owner = farmer_or_self(request)
        notification = Notification.objects.filter(id=notification_id, user=owner).first()
        if not notification:
            return Response({"error": _("Notification not found.")}, status=status.HTTP_404_NOT_FOUND)
        if not notification.is_read:
            notification.is_read = True
            notification.save(update_fields=["is_read"])
        return Response(
            {
                "status": "success",
                "message": _("Notification marked as read."),
                "id": notification.id,
                "is_read": True,
                "unread_count": Notification.objects.filter(user=owner, is_read=False).count(),
            },
            status=status.HTTP_200_OK
        )

    post = patch


class NotificationMarkAllReadView(generics.GenericAPIView):
    """
    Mark all notifications for the user as read.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        user = farmer_or_self(request) if request.user.is_authenticated else request.user

        # ✅ Optional fallback for debugging with phone_number
        phone_number = self.request.query_params.get('phone_number')
        if not user.is_authenticated and phone_number:
            try:
                user = CustomUser.objects.get(phone_number=phone_number)
            except CustomUser.DoesNotExist:
                return Response({"error": _("User with given phone_number not found.")},
                                status=status.HTTP_404_NOT_FOUND)

        notifications = Notification.objects.filter(user=user, is_read=False)
        # Optional: only one type (e.g. a "Harvest" tab): ?notification_type= or {"notification_type": ...}
        notification_type = _body(request).get("notification_type") or self.request.query_params.get("notification_type")
        if notification_type:
            notifications = notifications.filter(notification_type=notification_type)
        updated = notifications.update(is_read=True)
        return Response(
            {
                "status": "success",
                "message": _("%(updated)s notifications marked as read.") % {"updated": updated},
                "updated": updated,
                "unread_count": Notification.objects.filter(user=user, is_read=False).count(),
            },
            status=status.HTTP_200_OK
        )



class NotificationDetailView(generics.RetrieveAPIView):
    """GET notifications/<id>/  -> one notification of the logged-in user (same row shape as the list). 404 otherwise."""
    serializer_class = NotificationSerializer
    permission_classes = [permissions.IsAuthenticated]
    lookup_field = "id"

    def get_queryset(self):
        return Notification.objects.filter(user=farmer_or_self(self.request))


class NotificationTypesView(generics.GenericAPIView):
    """GET notifications/types/  -> every notification_type with its label and who gets it (for filter chips)."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, *args, **kwargs):
        return Response(type_list())


class DeviceTokenView(generics.GenericAPIView):
    """
    The phone's / browser's Firebase push token of the logged-in user.

      POST   notifications/device-token/  {"fcm_token": "..."}  -> save it (same as accounts/update-fcm-token/)
      DELETE notifications/device-token/  {"fcm_token": "..."}  -> forget it; call this BEFORE logout so the
             phone stops getting this user's pushes. With fcm_token it is cleared only if it is still the
             saved one (another phone may have logged in since); without it the saved token is cleared.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        token = (_body(request).get("fcm_token") or "").strip()
        if not token:
            return Response({"error": _("fcm_token is required")}, status=status.HTTP_400_BAD_REQUEST)
        if len(token) > 255:
            return Response({"error": _("fcm_token is too long.")}, status=status.HTTP_400_BAD_REQUEST)
        user = request.user
        user.fcm_token = token
        user.save(update_fields=["fcm_token"])
        return Response({"message": _("Push token saved."), "push_enabled": True}, status=status.HTTP_200_OK)

    def delete(self, request, *args, **kwargs):
        token = (_body(request).get("fcm_token") or request.query_params.get("fcm_token") or "").strip()
        user = request.user
        if token:
            cleared = forget_fcm_token(user, token)
        else:
            cleared = CustomUser.objects.filter(pk=user.pk).exclude(fcm_token__isnull=True).update(fcm_token=None) > 0
        return Response(
            {"message": _("Push token removed.") if cleared else _("Nothing to remove."), "removed": cleared},
            status=status.HTTP_200_OK,
        )
