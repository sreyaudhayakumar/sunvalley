"""Farmer AI queries."""
from django.utils.translation import gettext as _
from rest_framework import viewsets, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from accounts.services.farmer_context import farmer_or_self
from crop_clinic.models import AIQuery
from crop_clinic.serializers import AIQueryCreateSerializer, AIQueryReadSerializer
from crop_clinic.services.gemini_service import ask_gemini


class AIQueryViewSet(viewsets.ModelViewSet):
    """
    AI Query ViewSet
    Handle AI-powered crop queries (separate from expert queries)
    """
    permission_classes = [IsAuthenticated]
    lookup_field = "id"

    def get_queryset(self):

        queryset = AIQuery.objects.filter(user=farmer_or_self(self.request))

        farm_id = self.request.query_params.get("farm_id")
        crop_id = self.request.query_params.get("crop_id")
        zone_id = self.request.query_params.get("zone_id")
        subzone_id = self.request.query_params.get("subzone_id")

        if farm_id:
            queryset = queryset.filter(farm_id=farm_id)

        if crop_id:
            queryset = queryset.filter(crop_id=crop_id)

        if zone_id:
            queryset = queryset.filter(zone_id=zone_id)

        if subzone_id:
            queryset = queryset.filter(subzone_id=subzone_id)

        return queryset.select_related(
            "farm", "zone", "subzone", "crop"
        ).order_by("-created_at")

    def get_serializer_class(self):
        if self.action == "create":
            return AIQueryCreateSerializer
        return AIQueryReadSerializer

    def perform_create(self, serializer):
        """
        1. Save question
        2. Call Gemini
        3. Save AI response
        """
        ai_query = serializer.save(user=farmer_or_self(self.request))

        ai_result = ask_gemini(
            question=ai_query.question,
            farm=ai_query.farm,
            zone=ai_query.zone,
            subzone=ai_query.subzone,
            crop=ai_query.crop,
            image=ai_query.image,
            language=ai_query.language
        )

        ai_text = ai_result["candidates"][0]["content"]["parts"][0]["text"]

        ai_query.ai_response = ai_text
        ai_query.save(update_fields=["ai_response"])

    def create(self, request, *args, **kwargs):
        """
        Override create to return READ serializer
        """
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        self.perform_create(serializer)
        instance = serializer.instance

        return Response(
            {
                "message": _("AI response generated and saved"),
                "data": AIQueryReadSerializer(instance).data
            },
            status=status.HTTP_201_CREATED
        )
    def list(self, request, *args, **kwargs):

        queryset = self.get_queryset()

        if not queryset.exists():
            return Response({
                "message": _("No chat history found"),
                "queries": []
            })

        first = queryset.first()

        queries = []

        for q in queryset:
            queries.append({
                "id": q.id,
                "question": q.question,
                "ai_response": q.ai_response,
                "image": q.image.url if q.image else None,
                "created_at": q.created_at
            })

        response = {
            "farm": {
                "id": first.farm.id,
                "name": first.farm.name
            },
            "crop": {
                "id": first.crop.id,
                "name": first.crop.crop_name
            },
            "zone": None,
            "subzone": None,
            "queries": queries
        }

        if first.zone:
            response["zone"] = {
                "id": first.zone.id,
                "name": first.zone.name
            }

        if first.subzone:
            response["subzone"] = {
                "id": first.subzone.id,
                "name": first.subzone.name
            }

        return Response(response)
