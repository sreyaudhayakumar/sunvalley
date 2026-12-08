"""Admin view of AI queries."""
from rest_framework import viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from crop_clinic.models import AIQuery
from crop_clinic.serializers import AIQueryReadSerializer
from crop_clinic.permissions import IsCropClinicAdmin, IsSunValleyAdmin, IsOrganizationAdmin
from sunvalley_deputymanager.permissions import IsDeputyManager


class AdminAIQueryViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsAuthenticated, IsCropClinicAdmin | IsSunValleyAdmin | IsDeputyManager | IsOrganizationAdmin]
    serializer_class = AIQueryReadSerializer
    lookup_field = "id"

    def get_queryset(self):
        queryset = AIQuery.objects.select_related(
            "user", "farm", "zone", "crop"
        )
        user = self.request.user
        if user.user_type == "deputy_manager" and hasattr(user, "deputy_manager"):
            allowed_sunvalleys = user.deputy_manager.sunvalleys.all()
            queryset = queryset.filter(user__farmer_profile__sunvalley__in=allowed_sunvalleys)
        elif user.user_type == "sunvalley_admin" and hasattr(user, "sunvalleyadmin"):
            queryset = queryset.filter(user__farmer_profile__sunvalley=user.sunvalleyadmin.sunvalley)
        elif user.user_type == "organization_admin":
            queryset = queryset.filter(user__organization=user.organization)
        elif user.user_type != "crop_clinic_admin" and not user.is_staff and not user.is_superuser:
            return AIQuery.objects.none()

        return queryset.order_by("-created_at")

    def format_query(self, q):
        return {
            "query_id": q.id,
            "crop_id": q.crop.id,
            "crop_name": q.crop.crop_name,
            "crop_image": q.crop.image.url if q.crop.image else None,
            "question": q.question,
            "image": q.image.url if q.image else None,
            "language": q.language,
            "ai_response": q.ai_response,
            "created_at": q.created_at
        }

    def list(self, request, *args, **kwargs):

        queryset = self.get_queryset()

        farmers = {}

        for q in queryset:
            farmer = q.user
            farmer_id = str(farmer.id)

            # FARMER LEVEL
            if farmer_id not in farmers:
                farmers[farmer_id] = {
                    "farmer_id": farmer.id,
                    "farmer_name": farmer.name,
                    "phone_number": getattr(farmer, "phone_number", None),
                    "profile_picture": farmer.farmer_profile.profile_picture.url if hasattr(farmer, "farmer_profile") and farmer.farmer_profile.profile_picture else None,
                    "farms": {}
                }

            farmer_obj = farmers[farmer_id]

            # FARM LEVEL
            farm_id = str(q.farm.id)

            if farm_id not in farmer_obj["farms"]:
                farmer_obj["farms"][farm_id] = {
                    "farm_id": q.farm.id,
                    "farm_name": q.farm.name,
                    "queries": [],
                    "zones": {}
                }

            farm_obj = farmer_obj["farms"][farm_id]

            # ZONE LEVEL
            if not q.zone:
                farm_obj["queries"].append(self.format_query(q))
                continue

            zone_id = str(q.zone.id)

            if zone_id not in farm_obj["zones"]:
                farm_obj["zones"][zone_id] = {
                    "zone_id": q.zone.id,
                    "zone_name": q.zone.name,
                    "queries": [],
                    "subzones": {}
                }

            zone_obj = farm_obj["zones"][zone_id]

            # SUBZONE LEVEL
            if not q.subzone:
                zone_obj["queries"].append(self.format_query(q))
                continue

            subzone_id = str(q.subzone.id)

            if subzone_id not in zone_obj["subzones"]:
                zone_obj["subzones"][subzone_id] = {
                    "subzone_id": q.subzone.id,
                    "subzone_name": q.subzone.name,
                    "queries": []
                }

            zone_obj["subzones"][subzone_id]["queries"].append(
                self.format_query(q)
            )

        # Convert dict → list
        result = []

        for farmer in farmers.values():

            farms_list = []

            for farm in farmer["farms"].values():

                zones_list = []

                for zone in farm["zones"].values():
                    zone["subzones"] = list(zone["subzones"].values())
                    zones_list.append(zone)

                farm["zones"] = zones_list
                farms_list.append(farm)

            farmer["farms"] = farms_list
            result.append(farmer)

        return Response(result)
