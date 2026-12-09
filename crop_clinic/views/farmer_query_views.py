"""Farmer side of expert queries (ask, reply, list)."""
from django.utils.translation import gettext as _
import logging
from django.utils import timezone
from rest_framework import viewsets, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from accounts.services.farmer_context import farmer_or_self
from crop_clinic.models import ExpertQuery, QueryResponse
from rest_framework.exceptions import PermissionDenied, ValidationError
from crop_clinic.serializers import (
    ExpertQueryCreateSerializer,
    ExpertQuerySerializer,
    FarmerQueryResponseCreateSerializer,
    QueryResponseSerializer,
)
from crop_clinic.permissions import IsFarmerOwner
from rest_framework.decorators import action
from django.db.models import query
from crop_clinic.services.gemini_service import process_query_async
from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync
from crop_clinic.utils import handle_media_uploads
from crop_clinic.services.notification_service import notify_admins_new_query, notify_admins_farmer_followup

logger = logging.getLogger(__name__)


class FarmerExpertQueryViewSet(viewsets.ModelViewSet):
    """
    Farmer's Expert Query ViewSet
    NOW WITH AI-POWERED PATTERN DETECTION
    """
    permission_classes = [IsAuthenticated, IsFarmerOwner]
    lookup_field = "id"

    def get_queryset(self):
        """
        Used for LIST view.
        Farmer sees only their own queries, ordered newest first. A secretary
        sees the queries of the farmer in X-FARMER-ID.
        Supports ?unread=true to filter queries with unread admin responses.
        """
        qs = ExpertQuery.objects.filter(farmer=farmer_or_self(self.request)).order_by("-created_at")
        unread = self.request.query_params.get("unread")
        if unread and unread.lower() in ["true", "1", "yes"]:
            qs = qs.filter(responses__sender_type="admin", responses__is_read=False).distinct()
        return qs

    def get_object(self):
        """
        Used for DETAIL views.
        """
        obj = ExpertQuery.objects.get(id=self.kwargs["id"])

        # Admin can access any query
        if self.request.user.is_staff or self.request.user.is_superuser:
            return obj

        # Farmer must own the query
        if obj.farmer != farmer_or_self(self.request):
            raise PermissionDenied(_("You do not own this query"))

        return obj

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        instance.responses.filter(sender_type="admin", is_read=False).update(
            is_read=True, read_at=timezone.now()
        )
        serializer = self.get_serializer(instance)
        return Response(serializer.data)

    def get_serializer_context(self):
        # Unread counts are the farmer's, also when a secretary acts for them.
        return {**super().get_serializer_context(), "viewer_type": "farmer"}

    def get_serializer_class(self):
        if self.action == "create":
            return ExpertQueryCreateSerializer
        return ExpertQuerySerializer
    
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        self.perform_create(serializer)
        instance = serializer.instance   # <-- saved ExpertQuery object

        # 🔁 Use READ serializer for response
        response_serializer = ExpertQuerySerializer(
            instance,
            context=self.get_serializer_context()
        )

        return Response(
            {
                "message": _("Expert query created successfully"),
                "query_id": instance.id,
                "farmer": {
                    "id": instance.farmer.id,
                    "name": instance.farmer.name,
                    "phone_number": instance.farmer.phone_number,
                },
                "data": response_serializer.data
            },
            status=status.HTTP_201_CREATED
        )

    def perform_create(self, serializer):
        zone = serializer.validated_data.get("zone", None)
        crop_stage = None
        # if zone:
        #     crop_stage = get_latest_crop_stage(
        #         user=self.request.user,
        #         zone=zone,
        #         crop=serializer.validated_data["crop"],
        #     )

        # Extract media BEFORE save (pop removes them from validated_data)
        media_list = handle_media_uploads(
            serializer.validated_data,
            base_path="expert_queries/media"
        )

        expert_query = serializer.save(
            farmer=farmer_or_self(self.request),
            crop_stage=crop_stage,
            last_response_by="farmer",
            admin_responded=False,
            media_files=media_list  
        )

        try:
            from crop_clinic.gemini_service import process_query_async
            process_query_async(expert_query.id)
        except Exception as e:
            logger.warning("Failed to trigger async analysis: %s", e)

        try:
            notify_admins_new_query(expert_query)
        except Exception as e:
            logger.warning("Failed to notify admins of new query: %s", e)

    @action(detail=True, methods=["post"])
    def follow_up(self, request, id=None):
        query = self.get_object()
        if query.status == "closed":
            raise ValidationError(_("Query is closed"))

        serializer = FarmerQueryResponseCreateSerializer(
            data=request.data,
            context={"request": request}
        )
        serializer.is_valid(raise_exception=True)

        # Extract media BEFORE save
        media_list = handle_media_uploads(
            serializer.validated_data,
            base_path="expert_queries/responses/media"
        )

        response = serializer.save(
            query=query,
            sender=request.user,
            sender_type="farmer",
            media_files=media_list   
        )

        if response.is_final:
            query.status = "closed"
        else:
            query.status = "in_progress"
        query.last_response_by = "farmer"
        query.save(update_fields=["status", "last_response_by"])

        try:  # live update is best-effort: the change is already saved
            channel_layer = get_channel_layer()
            async_to_sync(channel_layer.group_send)(
                f"query_{query.id}",
                {"type": "chat_message", "data": QueryResponseSerializer(response).data}
            )
        except Exception:
            logger.warning("Websocket push failed (crop clinic follow-up)", exc_info=True)

        try:
            notify_admins_farmer_followup(query, response)
        except Exception as e:
            logger.warning("Failed to notify admins of farmer follow-up: %s", e)

        return Response({
            "message": _("Farmer follow-up added"),
            "query_status": query.status,
            "last_response_by": query.last_response_by,
            "is_final": response.is_final,
            "response": QueryResponseSerializer(response).data,
        }, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def mark_read(self, request, id=None):
        query = self.get_object()
        updated = query.responses.filter(sender_type="admin", is_read=False).update(
            is_read=True, read_at=timezone.now()
        )
        return Response({
            "message": _("%(updated)s messages marked as read") % {"updated": updated},
            "marked_read_count": updated
        }, status=status.HTTP_200_OK)

    @action(detail=False, methods=["get"])
    def unread_summary(self, request):
        total = QueryResponse.objects.filter(
            query__farmer=farmer_or_self(request), sender_type="admin", is_read=False
        ).count()
        return Response({"unread_count": total})
