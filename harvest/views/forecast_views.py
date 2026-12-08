"""Harvest forecast from the farmers' crop plans."""
from django.utils.translation import gettext as _
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from datetime import datetime
from accounts.models import CustomUser
from crops.models import CropPlanRow, UserCropPlan, Crop
from harvest.services.plan_rows import is_harvest_row


# ---------------------------------------------------
# 🔹 HARVEST FORECAST VIEW (SunValley ADMIN)
# ---------------------------------------------------
class HarvestForecastView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        # ---------------------------------
        # 1️⃣ VALIDATE ADMIN ACCESS
        # ---------------------------------
        try:
            admin = request.user.sunvalleyadmin
        except AttributeError:
            return Response(
                {"error": _("User is not a SunValley admin")},
                status=403
            )

        # ---------------------------------
        # 2️⃣ VALIDATE INPUT DATE
        # ---------------------------------
        date_param = request.query_params.get("date")

        if not date_param:
            return Response(
                {"error": _("date query param required (YYYY-MM-DD)")},
                status=400
            )

        try:
            selected_date = datetime.strptime(
                date_param, "%Y-%m-%d"
            ).date()
        except ValueError:
            return Response(
                {
                    "error": _("Invalid date"),
                    "message": _("Please provide a valid calendar date in YYYY-MM-DD format")
                },
                status=400
            )

        # ---------------------------------
        # 3️⃣ INITIAL RESPONSE STRUCTURE
        # ---------------------------------
        response = {
            "date": date_param,
            "high_priority": [],
            "medium_priority": [],
            "low_priority": [],
            "no_crop_plan": []
        }

        # ---------------------------------
        # 4️⃣ FETCH CROP PLAN ROWS
        # (Only future or same-day rows)
        # ---------------------------------
        plan_rows = CropPlanRow.objects.filter(
            user_crop_plan__user__farmer_profile__sunvalley=admin.sunvalley,
            date__gte=selected_date
        ).select_related(
            "user_crop_plan__user",
            "user_crop_plan__crop"
        )

        # ---------------------------------
        # 5️⃣ FIND NEAREST HARVEST PER FARMER + CROP
        # ---------------------------------
        nearest_harvest = {}

        for row in plan_rows:

            # Skip non-harvest activities
            if not is_harvest_row(row):
                continue

            farmer = row.user_crop_plan.user
            crop = row.user_crop_plan.crop
            key = (farmer.id, crop.id)

            # Keep only nearest upcoming harvest
            if key not in nearest_harvest or row.date < nearest_harvest[key].date:
                nearest_harvest[key] = row

        processed_farmers = set()

        # ---------------------------------
        # 6️⃣ ASSIGN PRIORITY BASED ON DAYS
        # ---------------------------------
        for (farmer_id, crop_id), row in nearest_harvest.items():

            farmer = row.user_crop_plan.user
            crop = row.user_crop_plan.crop

            days_diff = (row.date - selected_date).days
            processed_farmers.add(farmer.id)

            payload = {
                "farmer_id": farmer.id,
                "farmer_name": farmer.name,
                "phone": farmer.phone_number,

                "crop_id": (
                    crop.master_crop.id
                    if crop.master_crop else crop.id
                ),
                "crop_name": (
                    crop.master_crop.translated_name
                    if crop.master_crop else crop.crop_name
                ),

                "harvest_date": row.date,
                "days_to_harvest": days_diff,
                "stage": row.stage,
                "source": "crop_plan"
            }

            # Priority classification
            if days_diff <= 2:
                payload["priority"] = "HIGH"
                response["high_priority"].append(payload)

            elif 3 <= days_diff <= 7:
                payload["priority"] = "MEDIUM"
                response["medium_priority"].append(payload)

            else:
                payload["priority"] = "LOW"
                response["low_priority"].append(payload)

        # ---------------------------------
        # 7️⃣ FARMERS WITHOUT CROP PLAN
        # ---------------------------------
        farmers_with_plans = UserCropPlan.objects.filter(
            user__farmer_profile__sunvalley=admin.sunvalley
        ).values_list("user_id", flat=True)

        farmers_without_plan = CustomUser.objects.filter(
            farmer_profile__sunvalley=admin.sunvalley,
            user_type="farmer",
            is_active=True
        ).exclude(id__in=farmers_with_plans)

        for farmer in farmers_without_plan:

            crops = Crop.objects.filter(created_by=farmer)

            response["no_crop_plan"].append({
                "farmer_id": farmer.id,
                "farmer_name": farmer.name,
                "phone": farmer.phone_number,

                "crops": [
                    {
                        "crop_id": c.id,
                        "crop_name": c.crop_name
                    }
                    for c in crops
                ],

                "priority": "UNKNOWN",
                "note": "No crop plan uploaded"
            })

        # ---------------------------------
        # 8️⃣ FINAL RESPONSE
        # ---------------------------------
        return Response(response)
