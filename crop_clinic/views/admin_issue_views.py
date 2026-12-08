"""Admin issue patterns and issue notifications."""
from django.utils.translation import gettext as _
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone
from crop_clinic.models import IssuePattern, AreaAlert, AdminIssueNotification, AIQuery, ExpertQuery
from crop_clinic.serializers import (
    IssuePatternSerializer,
    IssuePatternListSerializer,
    AreaAlertSerializer,
    SendAreaAlertSerializer,
    AdminIssueNotificationSerializer,
    MarkNotificationActionSerializer,
    ManualIssuePatternCreateSerializer,
)
from crop_clinic.services.gemini_service import (
    send_area_wide_alert,
    get_farm_centroid,
    generate_ai_alert_message,
)
from crop_clinic.permissions import IsCropClinicAdmin, IsSunValleyAdmin, IsOrganizationAdmin
from sunvalley_deputymanager.permissions import IsDeputyManager


class AdminIssuePatternViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Admin viewset to view and manage AI-detected issue patterns
    
    Endpoints:
    - GET /api/crop-clinic/admin/issue-patterns/ - List all patterns
    - GET /api/crop-clinic/admin/issue-patterns/{id}/ - Get pattern details with AI insights
    - POST /api/crop-clinic/admin/issue-patterns/{id}/send_alert/ - Send area-wide alert
    - POST /api/crop-clinic/admin/issue-patterns/{id}/dismiss/ - Dismiss pattern
    - GET /api/crop-clinic/admin/issue-patterns/statistics/ - Get statistics
    """
    permission_classes = [IsAuthenticated, IsCropClinicAdmin | IsSunValleyAdmin | IsDeputyManager | IsOrganizationAdmin]
    lookup_field = 'id'
    
    def get_queryset(self):
        """
        Admin can see patterns with filtering options and role scoping
        """
        queryset = IssuePattern.objects.select_related(
            "crop","crop__master_crop" 
        ).prefetch_related(
            "related_queries__crop",
            "related_queries__farmer",
            "related_queries__farm"
        )

        user = self.request.user
        if user.user_type == "deputy_manager" and hasattr(user, "deputy_manager"):
            allowed_sunvalleys = user.deputy_manager.sunvalleys.all()
            queryset = queryset.filter(
                Q(related_queries__farmer__farmer_profile__sunvalley__in=allowed_sunvalleys) |
                Q(related_ai_queries__user__farmer_profile__sunvalley__in=allowed_sunvalleys) |
                Q(manually_created_by=user)
            ).distinct()
        elif user.user_type == "sunvalley_admin" and hasattr(user, "sunvalleyadmin"):
            queryset = queryset.filter(
                Q(related_queries__farmer__farmer_profile__sunvalley=user.sunvalleyadmin.sunvalley) |
                Q(related_ai_queries__user__farmer_profile__sunvalley=user.sunvalleyadmin.sunvalley) |
                Q(manually_created_by=user)
            ).distinct()
        elif user.user_type == "organization_admin":
            queryset = queryset.filter(
                Q(related_queries__farmer__organization=user.organization) |
                Q(related_ai_queries__user__organization=user.organization) |
                Q(manually_created_by=user)
            ).distinct()
        elif user.user_type != "crop_clinic_admin" and not user.is_staff and not user.is_superuser:
            return IssuePattern.objects.none()

        # Filter: only active patterns
        active_only = self.request.query_params.get('active_only', 'true')
        if active_only.lower() in ['true', '1', 'yes']:
            queryset = queryset.filter(is_active=True)
        
        # Filter: not notified admins yet
        not_notified = self.request.query_params.get('not_notified', None)
        if not_notified and not_notified.lower() in ['true', '1', 'yes']:
            queryset = queryset.filter(admin_notified=False)
        
        # Filter: alert not sent yet
        alert_not_sent = self.request.query_params.get('alert_not_sent', None)
        if alert_not_sent and alert_not_sent.lower() in ['true', '1', 'yes']:
            queryset = queryset.filter(area_alert_sent=False)
        
        # Filter by severity
        severity = self.request.query_params.get('severity', None)
        if severity:
            queryset = queryset.filter(severity=severity)
        
        # Filter by crop
        crop_id = self.request.query_params.get('crop_id', None)
        if crop_id:
            queryset = queryset.filter(crop_id=crop_id)
        
        # ✅ NEW: Filter by AI issue category
        ai_category = self.request.query_params.get('ai_category', None)
        if ai_category:
            queryset = queryset.filter(ai_metadata__issue_category=ai_category)
        
        # ✅ NEW: Filter by minimum AI confidence
        min_confidence = self.request.query_params.get('min_confidence', None)
        if min_confidence:
            try:
                min_conf = float(min_confidence)
                queryset = queryset.filter(ai_metadata__avg_confidence__gte=min_conf)
            except ValueError:
                pass
        
        return queryset.order_by('-last_reported_at')
    
    def get_serializer_class(self):
        if self.action == 'list':
            return IssuePatternListSerializer
        return IssuePatternSerializer
    
    @action(detail=True, methods=['post'])
    def send_alert(self, request, id=None):
        """
        Send area-wide alert to all farmers in the affected area
        Uses AI-enhanced message with detected symptoms
        
        Body:
        {
            "custom_message": "Optional custom message"  // optional
        }
        """
        issue_pattern = self.get_object()
        
        # Check if alert already sent
        if issue_pattern.area_alert_sent:
            raise ValidationError({
                "detail": _("Area alert has already been sent for this issue pattern"),
                "sent_at": issue_pattern.area_alert_sent_at,
                "sent_by": issue_pattern.area_alert_sent_by.name if issue_pattern.area_alert_sent_by else None
            })
        
        # Validate input
        serializer = SendAreaAlertSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        
        custom_message = serializer.validated_data.get('custom_message')
        
        # Send AI-enhanced alert
        area_alert = send_area_wide_alert(
            issue_pattern=issue_pattern,
            admin_user=request.user,
            custom_message=custom_message if custom_message else None
        )
        
        return Response({
            "message": _("Area-wide alert sent successfully"),
            "alert": AreaAlertSerializer(area_alert).data
        }, status=status.HTTP_201_CREATED)
    
    @action(detail=True, methods=['post'])
    def dismiss(self, request, id=None):
        """
        Dismiss/deactivate an issue pattern
        """
        issue_pattern = self.get_object()
        
        issue_pattern.is_active = False
        issue_pattern.save(update_fields=['is_active'])
        
        # Update admin notifications
        AdminIssueNotification.objects.filter(
            issue_pattern=issue_pattern,
            admin=request.user
        ).update(action_taken='dismissed')
        
        return Response({
            "message": _("Issue pattern dismissed successfully")
        }, status=status.HTTP_200_OK)
    
    @action(detail=False, methods=['get'])
    def statistics(self, request):
        """
        Get statistics about issue patterns including AI insights
        """
        queryset = self.get_queryset()
        
        total_patterns = queryset.count()
        active_patterns = queryset.filter(is_active=True).count()
        critical_patterns = queryset.filter(severity='critical', is_active=True).count()
        high_patterns = queryset.filter(severity='high', is_active=True).count()
        alerts_sent = queryset.filter(area_alert_sent=True).count()
        alerts_pending = queryset.filter(area_alert_sent=False, is_active=True).count()
        
        # ✅ NEW: AI-specific statistics
        ai_patterns = queryset.filter(ai_metadata__isnull=False)
        
        # Get most common AI-detected issue categories
        from collections import Counter
        categories = [
            p.ai_metadata.get('issue_category')
            for p in ai_patterns
            if p.ai_metadata and p.ai_metadata.get('issue_category')
        ]
        common_categories = dict(Counter(categories).most_common(5))
        
        # Average AI confidence
        confidences = [
            p.ai_metadata.get('avg_confidence', 0)
            for p in ai_patterns
            if p.ai_metadata
        ]
        avg_confidence = sum(confidences) / len(confidences) if confidences else 0
        
        return Response({
            "total_patterns": total_patterns,
            "active_patterns": active_patterns,
            "critical_patterns": critical_patterns,
            "high_patterns": high_patterns,
            "alerts_sent": alerts_sent,
            "alerts_pending": alerts_pending,
            # AI statistics
            "ai_detected_patterns": ai_patterns.count(),
            "avg_ai_confidence": round(avg_confidence, 2),
            "common_issue_categories": common_categories
        })
    
    @action(detail=False, methods=['get'])
    def ai_insights(self, request):
        """
        ✅ NEW: Get AI-specific insights across all patterns
        """
        queryset = self.get_queryset().filter(ai_metadata__isnull=False, is_active=True)
        
        from collections import Counter
        
        # Most common symptoms
        all_symptoms = []
        for pattern in queryset:
            if pattern.ai_metadata and pattern.ai_metadata.get('key_symptoms'):
                all_symptoms.extend(pattern.ai_metadata['key_symptoms'])
        
        common_symptoms = dict(Counter(all_symptoms).most_common(10))
        
        # Issue categories breakdown
        categories = {}
        for pattern in queryset:
            if pattern.ai_metadata:
                category = pattern.ai_metadata.get('issue_category', 'unknown')
                if category not in categories:
                    categories[category] = {
                        'count': 0,
                        'affected_farms': 0,
                        'avg_confidence': []
                    }
                categories[category]['count'] += 1
                categories[category]['affected_farms'] += pattern.affected_farms_count
                categories[category]['avg_confidence'].append(
                    pattern.ai_metadata.get('avg_confidence', 0)
                )
        
        # Calculate average confidence per category
        for cat in categories:
            confs = categories[cat]['avg_confidence']
            categories[cat]['avg_confidence'] = sum(confs) / len(confs) if confs else 0
        
        return Response({
            "common_symptoms": common_symptoms,
            "issue_categories": categories,
            "total_patterns_analyzed": queryset.count()
        })
    @action(detail=False, methods=["post"])
    def manual_detect(self, request):
        serializer = ManualIssuePatternCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        expert_queries = ExpertQuery.objects.filter(
            id__in=serializer.validated_data.get("expert_query_ids", [])
        )

        ai_queries = AIQuery.objects.filter(
            id__in=serializer.validated_data.get("ai_query_ids", [])
        )

        # Crop-only expert queries have no farm; they cannot give a location.
        all_farms = [q.farm for q in expert_queries if q.farm_id] + [q.farm for q in ai_queries]

        latitudes, longitudes = [], []
        for farm in all_farms:
            lat, lng = get_farm_centroid(farm)
            if lat and lng:
                latitudes.append(lat)
                longitudes.append(lng)

        if not latitudes:
            raise ValidationError({
                "detail": _("None of the chosen queries has a farm with a location, so the area cannot be found.")
            })

        center_lat = sum(latitudes) / len(latitudes)
        center_lng = sum(longitudes) / len(longitudes)

        issue_pattern = IssuePattern.objects.create(
            crop_id=serializer.validated_data["crop"],
            issue_summary="Manually detected issue cluster",
            center_latitude=center_lat,
            center_longitude=center_lng,
            radius_km=serializer.validated_data["radius_km"],
            detection_source="manual",
            manually_created_by=request.user,
            admin_notes=serializer.validated_data.get("admin_notes"),
            affected_farms_count=len(set(all_farms)),
            first_reported_at=timezone.now(),
            last_reported_at=timezone.now()
        )

        issue_pattern.related_queries.add(*expert_queries)
        issue_pattern.related_ai_queries.add(*ai_queries)

        return Response(
            IssuePatternSerializer(issue_pattern).data,
            status=status.HTTP_201_CREATED
        )

    @action(detail=True, methods=["post"])
    def generate_alert_draft(self, request, id=None):
        issue_pattern = self.get_object()

        ai_message = generate_ai_alert_message(issue_pattern)

        # ✅ SAFETY CHECK (this fixes the crash)
        if not ai_message:
            raise ValidationError({
                "detail": _("Alert draft cannot be generated for this issue pattern"),
                "reason": _("AI insights are missing for this pattern")
            })

        alert = AreaAlert.objects.create(
            issue_pattern=issue_pattern,
            title=ai_message.get("title", "Crop Issue Alert"),
            message=ai_message.get("message", ""),
            sent_by=request.user,
            ai_generated=True,
            status="draft"
        )

        return Response(
            AreaAlertSerializer(alert).data,
            status=status.HTTP_201_CREATED
        )


class AdminIssueNotificationViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Admin's personal issue notifications with AI insights
    
    Endpoints:
    - GET /api/crop-clinic/admin/issue-notifications/ - List admin's notifications
    - GET /api/crop-clinic/admin/issue-notifications/{id}/ - Get notification details
    - POST /api/crop-clinic/admin/issue-notifications/{id}/mark_read/ - Mark as read
    - POST /api/crop-clinic/admin/issue-notifications/{id}/mark_action/ - Mark with action
    - POST /api/crop-clinic/admin/issue-notifications/mark_all_read/ - Mark all as read
    """
    permission_classes = [IsAuthenticated, IsCropClinicAdmin | IsSunValleyAdmin | IsDeputyManager | IsOrganizationAdmin]
    serializer_class = AdminIssueNotificationSerializer
    lookup_field = 'id'
    
    def get_queryset(self):
        """
        Admin sees only their own notifications
        """
        queryset = AdminIssueNotification.objects.filter(
            admin=self.request.user
        ).select_related('issue_pattern', 'issue_pattern__crop')
        
        # Filter: unread only
        unread_only = self.request.query_params.get('unread_only', None)
        if unread_only and unread_only.lower() in ['true', '1', 'yes']:
            queryset = queryset.filter(is_read=False)
        
        # ✅ NEW: Filter by AI confidence
        min_confidence = self.request.query_params.get('min_confidence', None)
        if min_confidence:
            try:
                min_conf = float(min_confidence)
                queryset = queryset.filter(
                    issue_pattern__ai_metadata__avg_confidence__gte=min_conf
                )
            except ValueError:
                pass
        
        return queryset.order_by('-created_at')
    
    @action(detail=True, methods=['post'])
    def mark_read(self, request, id=None):
        """
        Mark notification as read
        """
        notification = self.get_object()
        
        if not notification.is_read:
            notification.is_read = True
            notification.read_at = timezone.now()
            notification.save(update_fields=['is_read', 'read_at'])
        
        return Response({
            "message": _("Notification marked as read")
        }, status=status.HTTP_200_OK)
    
    @action(detail=True, methods=['post'])
    def mark_action(self, request, id=None):
        """
        Mark notification with action taken
        
        Body:
        {
            "action_taken": "alert_sent" | "dismissed" | "investigating" | "resolved"
        }
        """
        notification = self.get_object()
        
        serializer = MarkNotificationActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        
        notification.action_taken = serializer.validated_data['action_taken']
        if not notification.is_read:
            notification.is_read = True
            notification.read_at = timezone.now()
        notification.save(update_fields=['action_taken', 'is_read', 'read_at'])
        
        return Response({
            "message": _("Action recorded successfully"),
            "action_taken": notification.action_taken
        }, status=status.HTTP_200_OK)
    
    @action(detail=False, methods=['post'])
    def mark_all_read(self, request):
        """
        Mark all notifications as read
        """
        updated_count = AdminIssueNotification.objects.filter(
            admin=request.user,
            is_read=False
        ).update(
            is_read=True,
            read_at=timezone.now()
        )
        
        return Response({
            "message": _("%(updated_count)s notifications marked as read") % {"updated_count": updated_count}
        }, status=status.HTTP_200_OK)
