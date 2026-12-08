"""Harvest graph for analytics."""
from django.utils.translation import gettext as _
from datetime import date
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from accounts.models import CustomUser
from harvest.models import HarvestCrop
from django.db.models import Sum
from harvest.services.access import get_admin_harvest_queryset


# ============================================
# 🔹 HARVEST GRAPH VIEW (Analytics API)
# ============================================
class HarvestGraphView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # admin = request.user.sunvalleyadmin
        harvests = get_admin_harvest_queryset(request.user)

        date = request.query_params.get("date")
        farmer_id = request.query_params.get("farmer_id")
        crop_id = request.query_params.get("crop_id")

        if not date:
            return Response(
                {"error": _("date query param required (YYYY-MM-DD)")},
                status=400
            )

        # ---------------------------------
        # ✅ BASE QUERY (FIXED)
        # ---------------------------------
        

        qs = HarvestCrop.objects.filter(
            harvest__in=harvests,
            harvest__harvest_date=date,
            harvest__status__in=["submitted", "verified"],
            submitted_quantity__isnull=False,
        ).select_related(
            "harvest__farmer",
            "crop__master_crop",
        )

        # ---------------------------------
        # 🔥 CASE 1 → FARMER WISE
        # ---------------------------------
        if farmer_id:
            qs = qs.filter(harvest__farmer_id=farmer_id)

            data = qs.values(
                "crop__master_crop__id",
                "crop__master_crop__name"
            ).annotate(
                total_quantity=Sum("submitted_quantity")
            )

            farmer_obj = CustomUser.objects.filter(id=farmer_id).first()

            return Response({
                "mode": "farmer_wise",
                "date": date,
                "farmer_id": int(farmer_id),
                "farmer_name": farmer_obj.name if farmer_obj else None,
                "results": [
                    {
                        "crop_id": item["crop__master_crop__id"],
                        "crop_name": item["crop__master_crop__name"],
                        "total_quantity": item["total_quantity"]
                    }
                    for item in data
                ]
            })

        # ---------------------------------
        # 🔥 CASE 2 → CROP WISE
        # ---------------------------------
        if crop_id:
            qs = qs.filter(crop__master_crop_id=crop_id)

            data = qs.values(
                "harvest__farmer__id",
                "harvest__farmer__name"
            ).annotate(
                total_quantity=Sum("submitted_quantity")
            )

            return Response({
                "mode": "crop_wise",
                "date": date,
                "results": [
                    {
                        "farmer_id": item["harvest__farmer__id"],
                        "farmer_name": item["harvest__farmer__name"],
                        "total_quantity": item["total_quantity"]
                    }
                    for item in data
                ]
            })

        # ---------------------------------
        # 🔥 CASE 3 → ALL DATA
        # ---------------------------------
        data = qs.values(
            "harvest__farmer__id",
            "harvest__farmer__name",
            "crop__master_crop__id",
            "crop__master_crop__name"
        ).annotate(
            total_quantity=Sum("submitted_quantity")
        )

        return Response({
            "mode": "all_farmers",
            "date": date,
            "results": [
                {
                    "farmer_id": item["harvest__farmer__id"],
                    "farmer_name": item["harvest__farmer__name"],
                    "crop_id": item["crop__master_crop__id"],
                    "crop_name": item["crop__master_crop__name"],
                    "total_quantity": item["total_quantity"]
                }
                for item in data
            ]
        })
