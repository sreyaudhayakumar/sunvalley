"""Inventory analytics and top crops. The numbers are built in inventory/services/analytics.py."""
from django.utils.translation import gettext as _
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from sunvalley_secretary.models import SunValleyAdmin
from django.utils import timezone
from Traders.models import TraderSettlement
from crops.services.local_names import LocalNames
from inventory.services import analytics


def _admin_or_403(request):
    """(SunValleyAdmin, None) for a secretary, (None, 403 response) for anyone else."""
    admin = SunValleyAdmin.objects.filter(
        user=request.user
    ).first()

    if not admin:
        return None, Response(
            {"error": _("Only SunValley admin allowed")},
            status=403
        )
    return admin, None


class InventoryAnalyticsView(APIView):
    """GET analytics/?date= | ?period=weekly|monthly|yearly, &crop_id= &variety_id= &grade="""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        admin, denied = _admin_or_403(request)
        if denied:
            return denied

        sunvalley = admin.sunvalley

        date = request.query_params.get("date")
        period = request.query_params.get("period")
        crop_id = request.query_params.get("crop_id")
        variety_id = request.query_params.get("variety_id")
        grade = request.query_params.get("grade")

        today = timezone.now().date()
        start_date, end_date = analytics.period_window(period, date, today, with_today=False)

        querysets = analytics.filtered_querysets(sunvalley, start_date, end_date, crop_id, variety_id, grade)

        return Response({
            "filters": {
                "date": date,
                "period": period,
                "crop_id": crop_id,
                "variety_id": variety_id,
                "grade": grade
            },
            "summary": analytics.analytics_summary(querysets)
        })


class TopCropsAnalyticsView(APIView):
    """GET top-crops/?date= | ?period=today|weekly|monthly|yearly"""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        admin, denied = _admin_or_403(request)
        if denied:
            return denied

        sunvalley = admin.sunvalley
        names = LocalNames()

        date = request.query_params.get("date")
        period = request.query_params.get("period")

        today = timezone.now().date()
        start_date, end_date = analytics.period_window(period, date, today, with_today=True)

        sales = analytics.apply_window(
            TraderSettlement.objects.filter(settlement__sunvalley=sunvalley),
            "settlement__settlement_date",
            start_date,
            end_date,
        )
        result = analytics.top_crop_rows(sunvalley, sales, names)

        return Response({
            "filters": {
                "date": date,
                "period": period
            },
            "top_crop": result[0] if result else None,
            "all_crops": result
        })
