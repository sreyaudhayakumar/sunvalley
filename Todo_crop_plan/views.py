# Todo_crop_plan/views.py

from django.utils.translation import gettext as _
import logging
from rest_framework import generics, permissions, request
from django.utils import timezone
from datetime import timedelta
from rest_framework.response import Response
from rest_framework.views import APIView
from django.utils import timezone
from django.db.models import Q
from datetime import timedelta, date

from accounts.services.farmer_context import farmer_or_self

from .models import CropPlanTodo
from .serializers import CropPlanTodoSerializer

from .services.todo_queries import _apply_optional_filters, _select_related_fields

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# GET /todo/
# Returns todos that are either:
#   - Overdue  : scheduled_date < today  (regardless of is_closed)
#   - Upcoming : scheduled_date within today → today + 2 days
# Supports optional filters: zone_id, subzone_id, crop_id, farm_id, status
# ---------------------------------------------------------------------------
class CropPlanTodoListView(generics.ListAPIView):
    serializer_class = CropPlanTodoSerializer
    permission_classes = [permissions.IsAuthenticated]

    # Override get_queryset to return empty; actual logic lives in list()
    def get_queryset(self):
        return CropPlanTodo.objects.none()

    def list(self, request, *args, **kwargs):
        user = farmer_or_self(request)

        logger.debug("Params: %s", request.query_params)

        zone_id = request.query_params.get("zone_id")
        subzone_id = request.query_params.get("subzone_id")
        crop_id = request.query_params.get("crop_id")
        farm_id = request.query_params.get("farm_id")
        status_filter = request.query_params.get("status")

        date = request.query_params.get("date")
        start_date = request.query_params.get("start_date")
        end_date = request.query_params.get("end_date")
        future = request.query_params.get("future", "").lower()
        day_filter = request.query_params.get("day", "").lower()
        overdue = request.query_params.get("overdue", "").lower()

        today = timezone.localdate()

        # ✅ DEFINE FIRST
        queryset = CropPlanTodo.objects.filter(user=user)

        # ✅ NOW SAFE TO PRINT
        logger.debug("Initial Query Count: %s", queryset.count())

        # 🔹 Filters
        if zone_id:
            queryset = queryset.filter(zone_id=zone_id)
        if subzone_id:
            queryset = queryset.filter(subzone_id=subzone_id)
        if crop_id:
            queryset = queryset.filter(crop_id=crop_id)
        if farm_id:
            queryset = queryset.filter(zone__farm_id=farm_id)
        if status_filter:
            queryset = queryset.filter(status=status_filter)

        # 🔹 Date Filters
        if date:
            queryset = queryset.filter(scheduled_date=date)

        elif start_date and end_date:
            queryset = queryset.filter(scheduled_date__range=[start_date, end_date])

        elif day_filter == "today":
            queryset = queryset.filter(scheduled_date=today)

        elif day_filter == "tomorrow":
            queryset = queryset.filter(scheduled_date=today + timedelta(days=1))

        elif future == "true":
            queryset = queryset.filter(scheduled_date__gt=today)

        elif overdue == "true":
            queryset = queryset.filter(scheduled_date__lt=today, status="pending")

        queryset = queryset.select_related(
            "crop", "zone", "zone__farm", "subzone", "user"
        ).order_by("todo_date")

        logger.debug("Final Query Count: %s", queryset.count())

        serializer = CropPlanTodoSerializer(
            queryset, many=True, context={"request": request}
        )

        return Response({
            "today": str(today),
            "count": queryset.count(),
            "todos": serializer.data,
        })


# ---------------------------------------------------------------------------
# PATCH /todo/<id>/complete/
# Updates the status of a single todo task.
# Valid statuses: "pending" | "completed" | "skipped"
# Automatically sets is_closed=True when status is "completed" or "skipped"
# ---------------------------------------------------------------------------
class CropPlanTodoCompleteView(generics.UpdateAPIView):
    serializer_class = CropPlanTodoSerializer
    permission_classes = [permissions.IsAuthenticated]
    lookup_field = "id"

    # Scope lookups to the farmer's todos only (the caller, or X-FARMER-ID for a secretary)
    def get_queryset(self):
        return CropPlanTodo.objects.filter(user=farmer_or_self(self.request))

    def patch(self, request, *args, **kwargs):
        todo = self.get_object()
        new_status = request.data.get("status")
        postpone_reason = request.data.get("postpone_reason")
        postponed_to = request.data.get("postponed_to")

        valid_statuses = ["pending", "completed", "skipped", "postponed"]
        if new_status not in valid_statuses:
            return Response(
                {"error": _("status must be one of: %(valid_statuses)s") % {"valid_statuses": valid_statuses}},
                status=400,
            )
        if new_status == "postponed":
            if not postponed_to:
                return Response({"error": _("postponed_to required")}, status=400)

            todo.postpone_reason = postpone_reason
            todo.postponed_to = postponed_to 
            todo.scheduled_date = postponed_to

        if new_status != "postponed":
            todo.postpone_reason = None
            todo.postponed_to = None

        if new_status != "skipped":
            # only if you plan skip_reason later
            pass

        # todo.status = new_status
        # todo.is_closed = new_status in ["completed", "skipped"]
        # todo.save()

        todo.status = new_status
        todo.is_closed = new_status in ["completed", "skipped"]
        todo.save(update_fields=[
            "status",
            "is_closed",
            "postpone_reason",
            "postponed_to",
            "todo_date",
            "scheduled_date", 
        ])

        return Response({
            "id": todo.id,
            "status": todo.status,
            "is_closed": todo.is_closed,
            "message": _("Task marked as %(new_status)s") % {"new_status": new_status},
        })


# ---------------------------------------------------------------------------
# GET /todo/by-date/
# Returns todos for a specific date (or all todos if no date is given).
#
# Query params:
#   date       – (optional) target date in YYYY-MM-DD format
#   zone_id    – (optional) filter by zone
#   subzone_id – (optional) filter by subzone
#   crop_id    – (optional) filter by crop
#   farm_id    – (optional) filter by farm
#   status     – (optional) filter by status
# ---------------------------------------------------------------------------
class CropPlanTodoByDateView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        today = timezone.localdate()
        date_param = request.query_params.get("date")  # expected: YYYY-MM-DD

        # Base queryset scoped to the requesting user
        queryset = CropPlanTodo.objects.filter(user=farmer_or_self(request))

        # Apply date filter if provided; otherwise return all tasks
        if date_param:
            try:
                filter_date = date.fromisoformat(date_param)
            except ValueError:
                return Response(
                    {"error": _("Invalid date format. Use YYYY-MM-DD.")},
                    status=400,
                )
            queryset = queryset.filter(scheduled_date=filter_date)

        # Apply optional filters from query params
        queryset = _apply_optional_filters(queryset, request.query_params)

        # Eager-load related models & order by date then ID for stable pagination
        queryset = _select_related_fields(queryset).order_by("scheduled_date", "id")

        serializer = CropPlanTodoSerializer(
            queryset, many=True, context={"request": request}
        )

        return Response({
            "today": str(today),
            "filter_date": date_param if date_param else "all",
            "count": queryset.count(),
            "todos": serializer.data,
        })