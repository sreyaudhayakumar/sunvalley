"""Admin area-wide alerts."""
from django.utils.translation import gettext as _
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from django.db.models import Q
from crop_clinic.models import AreaAlert
from crop_clinic.serializers import AreaAlertSerializer, AreaAlertListSerializer
from crop_clinic.services.gemini_service import send_area_wide_alert
from crop_clinic.permissions import IsCropClinicAdmin, IsSunValleyAdmin, IsOrganizationAdmin
from sunvalley_deputymanager.permissions import IsDeputyManager


class AdminAreaAlertViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Admin viewset to view sent area alerts
    
    Endpoints:
    - GET /api/crop-clinic/admin/area-alerts/ - List all alerts
    - GET /api/crop-clinic/admin/area-alerts/{id}/ - Get alert details
    """
    permission_classes = [IsAuthenticated, IsCropClinicAdmin | IsSunValleyAdmin | IsDeputyManager | IsOrganizationAdmin]
    lookup_field = 'id'
    
    def get_queryset(self):
        """
        Admin can see all sent alerts scoped by permissions
        """
        queryset = AreaAlert.objects.select_related(
            'issue_pattern', 'sent_by'
        ).prefetch_related('areaalertrecipient_set')

        user = self.request.user
        if user.user_type == "deputy_manager" and hasattr(user, "deputy_manager"):
            allowed_sunvalleys = user.deputy_manager.sunvalleys.all()
            queryset = queryset.filter(
                Q(issue_pattern__related_queries__farmer__farmer_profile__sunvalley__in=allowed_sunvalleys) |
                Q(issue_pattern__related_ai_queries__user__farmer_profile__sunvalley__in=allowed_sunvalleys) |
                Q(sent_by=user) |
                Q(recipients__farmer_profile__sunvalley__in=allowed_sunvalleys)
            ).distinct()
        elif user.user_type == "sunvalley_admin" and hasattr(user, "sunvalleyadmin"):
            queryset = queryset.filter(
                Q(issue_pattern__related_queries__farmer__farmer_profile__sunvalley=user.sunvalleyadmin.sunvalley) |
                Q(issue_pattern__related_ai_queries__user__farmer_profile__sunvalley=user.sunvalleyadmin.sunvalley) |
                Q(sent_by=user) |
                Q(recipients__farmer_profile__sunvalley=user.sunvalleyadmin.sunvalley)
            ).distinct()
        elif user.user_type == "organization_admin":
            queryset = queryset.filter(
                Q(issue_pattern__related_queries__farmer__organization=user.organization) |
                Q(issue_pattern__related_ai_queries__user__organization=user.organization) |
                Q(sent_by=user) |
                Q(recipients__organization=user.organization)
            ).distinct()
        elif user.user_type != "crop_clinic_admin" and not user.is_staff and not user.is_superuser:
            return AreaAlert.objects.none()
        
        # Filter by date range
        date_from = self.request.query_params.get('date_from', None)
        date_to = self.request.query_params.get('date_to', None)
        
        if date_from:
            queryset = queryset.filter(created_at__gte=date_from)
        if date_to:
            queryset = queryset.filter(created_at__lte=date_to)
        
        # Filter by crop
        crop_id = self.request.query_params.get('crop_id', None)
        if crop_id:
            queryset = queryset.filter(issue_pattern__crop_id=crop_id)
        
        return queryset.order_by('-created_at')
    
    def get_serializer_class(self):
        if self.action == 'list':
            return AreaAlertListSerializer
        return AreaAlertSerializer
    
    @action(detail=True, methods=["post"])
    def approve_and_send(self, request, id=None):
        alert = self.get_object()

        if alert.status != "draft":
            raise ValidationError(_("Alert already processed"))

        alert.status = "sent"
        alert.approved_by = request.user
        alert.save(update_fields=["status", "approved_by"])

        send_area_wide_alert(
            issue_pattern=alert.issue_pattern,
            admin_user=request.user,
            custom_message=alert.message
        )

        return Response({"message": _("Alert approved and sent")})
