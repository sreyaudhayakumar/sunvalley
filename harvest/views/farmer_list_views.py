"""Secretary lists: farmers who updated / did not update, and farmers by crop."""
from django.utils.translation import gettext as _
from datetime import date
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from harvest.models import HarvestCrop
from harvest.serializers import HarvestCropDetailSerializer
from crops.models import Crop
from harvest.services.access import get_admin_harvest_queryset, get_admin_farmer_queryset
from crops.services.local_names import LocalNames


# ============================================
# 🔹 UPDATED FARMERS VIEW
# ============================================
class UpdatedFarmersView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # Get admin user (SunValley admin)
        # admin = request.user.sunvalleyadmin

        # Get date from query params
        date = request.query_params.get("date")

        # Validate date input
        if not date:
            return Response(
                {"error": _("date query param required (YYYY-MM-DD)")},
                status=400
            )

        harvests = get_admin_harvest_queryset(
            request.user).filter(harvest_date=date)

        response = []

        # Loop through harvest records
        for harvest in harvests:
            # Safely get farmer profile
            profile = getattr(harvest.farmer, "farmer_profile", None)

            # Build profile picture URL if exists
            if profile and profile.profile_picture:
                profile_pic = request.build_absolute_uri(profile.profile_picture.url)
            else:
                profile_pic = None

            # Append formatted response
            response.append({
                "harvest_id": harvest.id,
                "farmer_id": harvest.farmer.id,
                "farmer_name": harvest.farmer.name,
                "phone": harvest.farmer.phone_number,
                "farmer_profile_picture": profile_pic,
                "status": harvest.status,
                "harvest_date": harvest.harvest_date,

                # Serialize crops under this harvest
                "crops": HarvestCropDetailSerializer(
                    harvest.crops.all(),
                    many=True,
                    context={"request": request}
                ).data
            })

        return Response(response)


# ============================================
# 🔹 NOT UPDATED FARMERS VIEW
# ============================================
class NotUpdatedFarmersView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # Get admin user
        # admin = request.user.sunvalleyadmin

        # Get date from query params
        date_param = request.query_params.get("date")

        # Validate date input
        if not date_param:
            return Response(
                {"error": _("date query param required (YYYY-MM-DD)")},
                status=400
            )

        # -----------------------------------------
        # 🔍 Farmers who already submitted harvest
        # -----------------------------------------
        submitted_ids = (
            get_admin_harvest_queryset(request.user)
            .filter(harvest_date=date_param)
            .values_list("farmer_id", flat=True)
        )

        # -----------------------------------------
        # 🚫 Farmers who did NOT submit harvest
        # -----------------------------------------
        farmers = (get_admin_farmer_queryset(request.user).exclude(id__in=submitted_ids)
            )

        response = []
        local_names = LocalNames()

        # Loop through non-submitted farmers
        for farmer in farmers:

            # -----------------------------------------
            # 🌱 Fetch crops from farmer crop register
            # -----------------------------------------
            crops_qs = Crop.objects.filter(created_by=farmer).select_related("master_crop")
            farmer_sunvalley_id = getattr(getattr(farmer, "farmer_profile", None), "sunvalley_id", None)

            # Format crop data
            crops = [
                {
                    "crop_id": crop.master_crop_id,  # was crop.master_crop.id: crashed for old crops with no master
                    "crop_name": crop.master_crop.translated_name if crop.master_crop else crop.crop_name,
                    "local_name": local_names.get(farmer_sunvalley_id, crop.master_crop_id, crop.variety_id),
                    "crop_image": request.build_absolute_uri(crop.image.url) if crop.image else None
                }
                for crop in crops_qs
            ]

            # Get farmer profile safely
            profile = getattr(farmer, "farmer_profile", None)

            # Build profile image URL if exists
            if profile and profile.profile_picture:
                profile_pic = request.build_absolute_uri(profile.profile_picture.url)
            else:
                profile_pic = None

            # Append response
            response.append({
                "harvest_id": None,  # No harvest submitted
                "farmer_id": farmer.id,
                "farmer_name": farmer.name,
                "phone": farmer.phone_number,
                "farmer_profile_picture": profile_pic,
                "status": "not_submitted",
                "harvest_date": date_param,
                "crops": crops
            })

        return Response(response)


# ============================================
# 🔹 CROP FARMER FILTER VIEW
# ============================================
class CropFarmerFilterView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # admin = request.user.sunvalleyadmin

        date = request.query_params.get("date")
        farmer_id = request.query_params.get("farmer_id")
        crop_id = request.query_params.get("crop_id")

        if not date:
            return Response(
                {"error": _("date query param required (YYYY-MM-DD)")},
                status=400
            )

        # ---------------------------------
        # ✅ 1️⃣ FETCH REAL HARVEST DATA
        # ---------------------------------
        qs = HarvestCrop.objects.filter(
        harvest__in=get_admin_harvest_queryset(
            request.user
        )
    ).select_related(
            "harvest__farmer",
            "crop__master_crop"
        )

        # Optional filters
        if farmer_id:
            qs = qs.filter(harvest__farmer_id=farmer_id)

        if crop_id:
            qs = qs.filter(crop__master_crop_id=crop_id)

        # ---------------------------------
        # ✅ 2️⃣ GROUP BY FARMER (REMOVE DUPLICATES)
        # ---------------------------------
        data = {}

        for obj in qs:
            farmer = obj.harvest.farmer

            if farmer.id not in data:
                data[farmer.id] = {
                    "farmer_id": farmer.id,
                    "farmer_name": farmer.name,
                    "phone": farmer.phone_number,
                    "harvest_date": obj.harvest.harvest_date,
                    "status": obj.harvest.status,
                    "crops": []
                }

            # 🚫 Avoid duplicate crops
            existing_crop_ids = [
                c["crop_id"] for c in data[farmer.id]["crops"]
            ]

            if obj.crop.master_crop.id not in existing_crop_ids:
                data[farmer.id]["crops"].append({
                    "crop_id": obj.crop.master_crop.id,
                    "crop_name": obj.crop.master_crop.translated_name,
                    "submitted_quantity": obj.submitted_quantity
                })

        # ---------------------------------
        # ✅ 3️⃣ RESPONSE
        # ---------------------------------
        return Response({
            "count": len(data),
            "results": list(data.values())
        })
