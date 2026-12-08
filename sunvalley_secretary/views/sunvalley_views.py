"""SunValleys."""
from rest_framework import status
from rest_framework.generics import ListCreateAPIView, RetrieveUpdateDestroyAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from sunvalley_secretary.models import SunValley
from sunvalley_secretary.serializers import SunValleySerializer
from sunvalley_secretary.services import group_service

from .base import NOT_SUNVALLEY_ADMIN, error_response


class SunValleyListCreateView(ListCreateAPIView):
    """GET list/  POST list/ {name}"""

    permission_classes = [IsAuthenticated]
    queryset = SunValley.objects.all()
    serializer_class = SunValleySerializer


class SunValleyDetailView(RetrieveUpdateDestroyAPIView):
    """GET / PUT / PATCH / DELETE list/<pk>/"""

    permission_classes = [IsAuthenticated]
    queryset = SunValley.objects.all()
    serializer_class = SunValleySerializer


class MySunValleyView(APIView):
    """GET my-sunvalley/  the secretary's own SunValley."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        sunvalley = group_service.secretary_sunvalley(request.user)
        if sunvalley is None:
            return error_response(NOT_SUNVALLEY_ADMIN, status.HTTP_403_FORBIDDEN)
        return Response({"sunvalley_id": sunvalley.id, "sunvalley_name": sunvalley.name})

