"""Assigning secretaries and deputy managers."""
from django.utils.translation import gettext as _
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.services.exceptions import ServiceError
from sunvalley_secretary.models import DeputyManagerProfile
from sunvalley_secretary.serializers import DeputyManagerListSerializer, SunValleyAdminSerializer
from sunvalley_secretary.services import role_service

from .base import error_response, service_error_response


def _id_list(request, key):
    """A JSON list, or repeated form fields (sunvalley_ids=1&sunvalley_ids=2)."""
    if hasattr(request.data, "getlist"):
        return request.data.getlist(key)
    return request.data.get(key, [])


class AssignSunValleyAdminView(APIView):
    """POST assign-admin/ {user_id, sunvalley_id}  make the user secretary of the SunValley (or move them)."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        user_id = request.data.get("user_id")
        sunvalley_id = request.data.get("sunvalley_id")
        if not user_id or not sunvalley_id:
            return error_response(_("user_id and sunvalley_id required"))
        try:
            admin = role_service.assign_sunvalley_admin(user_id, sunvalley_id)
        except ServiceError as exc:
            return service_error_response(exc)
        return Response({
            "message": _("SunValley admin assigned successfully"),
            "admin": SunValleyAdminSerializer(admin).data,
        })


class AssignDeputyManagerView(APIView):
    """
    GET  assign-deputy-manager/   a deputy manager sees their own profile; staff see all
                                  (?user_id= one, ?sunvalley_id= those handling a SunValley)
    POST assign-deputy-manager/   {user_id, sunvalley_ids: [..]}
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        profiles = DeputyManagerProfile.objects.select_related("user").prefetch_related("sunvalleys").order_by("-id")

        own = profiles.filter(user=user).first()
        if own is not None:
            return Response(DeputyManagerListSerializer(own).data)

        if not (user.is_superuser or user.is_staff):
            return error_response(_("You are not allowed to view deputy managers"), status.HTTP_403_FORBIDDEN)

        user_id = request.query_params.get("user_id")
        if user_id:
            profile = profiles.filter(user_id=user_id).first() if user_id.isdigit() else None
            if profile is None:
                return error_response(_("Deputy Manager not found"), status.HTTP_404_NOT_FOUND)
            return Response(DeputyManagerListSerializer(profile).data)

        sunvalley_id = request.query_params.get("sunvalley_id")
        if sunvalley_id:
            profiles = profiles.filter(sunvalleys__id=sunvalley_id).distinct()

        return Response({
            "total_deputy_managers": profiles.count(),
            "deputy_managers": DeputyManagerListSerializer(profiles, many=True).data,
        })

    def post(self, request):
        user_id = request.data.get("user_id")
        if not user_id:
            return error_response(_("user_id is required"))
        try:
            role_service.assign_deputy_manager(user_id, _id_list(request, "sunvalley_ids"))
        except ServiceError as exc:
            return service_error_response(exc)
        return Response({"message": _("Deputy Manager Assigned")})

