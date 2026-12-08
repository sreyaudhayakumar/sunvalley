"""Admin side of expert queries."""
from django.utils.translation import gettext as _
import logging
from django.utils import timezone
from rest_framework import viewsets, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from crop_clinic.models import ExpertQuery, QueryResponse
from rest_framework.exceptions import PermissionDenied, ValidationError
from crop_clinic.serializers import (
    AdminQueryResponseCreateSerializer,
    ExpertQueryAdminUpdateSerializer,
    ExpertQuerySerializer,
    QueryResponseSerializer,
)
from accounts.models import CustomUser
from crop_clinic.permissions import IsCropClinicAdmin, IsSunValleyAdmin, IsOrganizationAdmin
from rest_framework.decorators import action
from django.db.models import Q, query
from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync
from crop_clinic.utils import handle_media_uploads
from crop_clinic.services.notification_service import notify_farmer_admin_response

logger = logging.getLogger(__name__)


class AdminExpertQueryViewSet(viewsets.ModelViewSet):
    """
    Admin's Expert Query ViewSet
    View and manage farmer queries. A farmer's query is answered by the secretary of
    their SunValley (sunvalley_admin), or by a crop clinic / organization admin.
    Deputy managers do not see or answer farmer queries.
    """
    permission_classes = [IsAuthenticated, IsCropClinicAdmin | IsSunValleyAdmin | IsOrganizationAdmin]
    lookup_field = "id"

    def get_queryset(self):
        user = self.request.user

        # Crop Clinic Admin → see ALL queries
        if user.user_type == "crop_clinic_admin":
            queryset = ExpertQuery.objects.all()

        # SunValley secretary → only farmers under same SunValley
        elif user.user_type == "sunvalley_admin" and hasattr(user, "sunvalleyadmin"):
            queryset = ExpertQuery.objects.filter(
                farmer__farmer_profile__sunvalley=user.sunvalleyadmin.sunvalley
            )

        # Organization Admin → Same Organization
        elif user.user_type == CustomUser.ORGANIZATION_ADMIN:
            queryset = ExpertQuery.objects.filter(
                farmer__organization=user.organization
            )

        else:
            queryset = ExpertQuery.objects.none()

        # Filter: unread messages from farmer or unread new query
        unread = self.request.query_params.get("unread", None)
        if unread and unread.lower() in ["true", "1", "yes"]:
            queryset = queryset.filter(
                Q(admin_read=False) | Q(responses__sender_type="farmer", responses__is_read=False)
            ).distinct()

        # Filter: queries not answered by admin yet
        unanswered = self.request.query_params.get("unanswered", None)
        if unanswered and unanswered.lower() in ["true", "1", "yes"]:
            queryset = queryset.filter(admin_responded=False)

        # Filter: queries already answered by admin
        answered = self.request.query_params.get("answered", None)
        if answered and answered.lower() in ["true", "1", "yes"]:
            queryset = queryset.filter(admin_responded=True)

        return queryset.order_by("-created_at")

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        instance.responses.filter(sender_type="farmer", is_read=False).update(
            is_read=True, read_at=timezone.now()
        )
        if not instance.admin_read:
            instance.admin_read = True
            instance.admin_read_at = timezone.now()
            instance.save(update_fields=["admin_read", "admin_read_at"])
        serializer = self.get_serializer(instance)
        return Response(serializer.data)

    def get_serializer_class(self):
        # Admin can update status/priority
        if self.action in ["update", "partial_update"]:
            return ExpertQueryAdminUpdateSerializer
        return ExpertQuerySerializer
    
    @action(detail=True, methods=["post"])
    def mark_read(self, request, id=None):
        query = self.get_object()
        updated = query.responses.filter(sender_type="farmer", is_read=False).update(
            is_read=True, read_at=timezone.now()
        )
        if not query.admin_read:
            query.admin_read = True
            query.admin_read_at = timezone.now()
            query.save(update_fields=["admin_read", "admin_read_at"])
        return Response({
            "message": _("%(updated)s messages marked as read") % {"updated": updated},
            "marked_read_count": updated
        }, status=status.HTTP_200_OK)

    @action(detail=False, methods=["get"])
    def unread_summary(self, request):
        base_qs = self.get_queryset()
        unread_queries_count = base_qs.filter(admin_read=False).count()
        unread_responses_count = QueryResponse.objects.filter(
            query__in=base_qs, sender_type="farmer", is_read=False
        ).count()
        total = unread_queries_count + unread_responses_count
        return Response({"unread_count": total})

    @action(detail=True, methods=["post"])
    def respond(self, request, id=None):
        query = self.get_object()
        user = request.user

        if query.status == "closed":
            raise ValidationError(_("Query is closed"))

        if user.user_type == "sunvalley_admin" and hasattr(user, "sunvalleyadmin"):
            if not getattr(query.farmer, "farmer_profile", None) or query.farmer.farmer_profile.sunvalley != user.sunvalleyadmin.sunvalley:
                raise PermissionDenied(_("Not allowed to reply to this farmer"))

        if user.user_type == CustomUser.ORGANIZATION_ADMIN:
            if query.farmer.organization != user.organization:
                raise PermissionDenied(
                    _("Not allowed to reply to this farmer.")
                )

        serializer = AdminQueryResponseCreateSerializer(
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
            sender=user,
            sender_type="admin",
            is_final=False,
            media_files=media_list   
        )

        query.admin_responded = True
        query.status = "in_progress"
        query.last_response_by = "admin"
        query.save(update_fields=["admin_responded", "status", "last_response_by"])

        try:  # live update is best-effort: the change is already saved
            channel_layer = get_channel_layer()
            async_to_sync(channel_layer.group_send)(
                f"query_{query.id}",
                {"type": "chat_message", "data": QueryResponseSerializer(response).data}
            )
        except Exception:
            logger.warning("Websocket push failed (crop clinic reply)", exc_info=True)

        try:
            notify_farmer_admin_response(query, response)
        except Exception as e:
            logger.warning("Failed to notify farmer of admin response: %s", e)

        return Response({
            "message": _("Admin response added"),
            "query_status": query.status,
            "last_response_by": query.last_response_by,
            "admin_responded": query.admin_responded,
            "response": QueryResponseSerializer(response).data,
        }, status=status.HTTP_201_CREATED)
