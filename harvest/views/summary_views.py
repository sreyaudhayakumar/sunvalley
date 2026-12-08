"""Aggregated harvest summary."""
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from crops.models import Crop
from accounts.models import CustomUser
from harvest.models import HarvestCrop
from decimal import Decimal
from harvest.services.quantity_modes import ListCrops


class HarvestSummaryView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        admin = request.user.sunvalleyadmin

        date = request.query_params.get("date")
        master_crop_id = request.query_params.get("crop_id")
        farmer_id = request.query_params.get("farmer_id")

        # 1️⃣ Base farmers under SunValley
        farmers = CustomUser.objects.filter(
            farmer_profile__sunvalley=admin.sunvalley,
            user_type="farmer",
            is_active=True
        )

        if farmer_id:
            farmers = farmers.filter(id=farmer_id)

        # 2️⃣ Crop register filter
        crops = Crop.objects.filter(
            created_by__in=farmers
        ).select_related("master_crop", "created_by")

        if master_crop_id:
            crops = crops.filter(master_crop_id=master_crop_id)

        response = []
        list_crops = ListCrops()

        for crop in crops:
            data_map = {}

            harvest_qs = HarvestCrop.objects.filter(
                harvest__sunvalley=admin.sunvalley
            ).select_related("harvest", "crop__master_crop", "harvest__farmer")

            if date:
                harvest_qs = harvest_qs.filter(harvest__harvest_date=date)

            # 🔥 GROUP DATA
            for obj in harvest_qs:

                farmer = obj.harvest.farmer
                crop = obj.crop.master_crop

                key = (farmer.id, crop.id)

                if key not in data_map:
                    data_map[key] = {
                        "farmer_id": farmer.id,
                        "farmer_name": farmer.name,
                        "phone": farmer.phone_number,
                        "crop_id": crop.id,
                        "crop_name": crop.name,
                        "harvest_date": obj.harvest.harvest_date,
                        "status": obj.harvest.status,
                        "expected_quantity": Decimal("0"),
                        "submitted_quantity": Decimal("0"),
                        "bunch_count": Decimal("0"),
                        "cut_loss": Decimal("0"),
                        "calculated_kg": Decimal("0"),
                    }

                # SUM VALUES
                data_map[key]["expected_quantity"] += obj.expected_quantity or 0
                data_map[key]["submitted_quantity"] += obj.submitted_quantity or 0

                # 🍌 BANANA LOGIC (rows counted by weight, e.g. Nendran idiv, add their kg as weighed)
                if crop.name.lower() == "banana" and list_crops.counted_by(obj) == "weight":
                    data_map[key]["calculated_kg"] += obj.submitted_quantity or Decimal("0")
                elif crop.name.lower() == "banana":

                    bunch = obj.bunch_count or Decimal("0")
                    cut = Decimal(obj.cut_type) if obj.cut_type else Decimal("0")
                    actual = obj.actual_quantity or Decimal("0")

                    cut_loss = bunch * cut
                    final = actual - cut_loss

                    data_map[key]["bunch_count"] += bunch
                    data_map[key]["cut_loss"] += cut_loss
                    data_map[key]["calculated_kg"] += final
        for farmer in farmers:
            farmer_crops = Crop.objects.filter(created_by=farmer)

            for crop in farmer_crops:
                key = (farmer.id, crop.master_crop.id)

                if key not in data_map:
                    data_map[key] = {
                        "farmer_id": farmer.id,
                        "farmer_name": farmer.name,
                        "phone": farmer.phone_number,
                        "crop_id": crop.master_crop.id,
                        "crop_name": crop.master_crop.translated_name,
                        "harvest_date": None,
                        "status": "not_submitted",
                        "expected_quantity": None,
                        "submitted_quantity": None,
                    }
        response = list(data_map.values())

        return Response({
            "filters": {
                "date": date,
                "crop_id": master_crop_id,
                "farmer_id": farmer_id,
            },
            "count": len(response),
            "results": response
        })
