"""Traders: register (list / create / view / edit), commission summary, crop history.

SunValley is the trader: farmer gives crop -> SunValley sells it and keeps a commission
-> SunValley pays the farmer. Trader -> SunValley payments are not tracked or shown.

    GET/POST       traders/              list / register
    GET/PUT/PATCH  traders/<id>/         view / edit   (no DELETE)
    GET            traders/summary/      every trader's total_quantity, total_purchased, total_commission
    GET            traders/<id>/details/ one trader's totals + each line   ?date_from=&date_to=
"""
from django.utils.translation import gettext as _
from rest_framework.viewsets import ModelViewSet
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
from Traders.models import Trader
from Traders.serializers import TraderSerializer
from sunvalley_secretary.models import SunValleyAdmin
from rest_framework.decorators import action
from rest_framework import status
from Traders.models import TraderSettlement
from Traders.services.trader_totals import trader_totals
from django.shortcuts import get_object_or_404
from Traders.serializers import TraderSettlementDetailSerializer


# ==============================
# 🔹 TRADER VIEWSET
# ==============================
class TraderViewSet(ModelViewSet):
    serializer_class = TraderSerializer
    permission_classes = [IsAuthenticated]
    # traders are registered and edited, never deleted
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    def get_sunvalley_admin(self):
        admin = SunValleyAdmin.objects.filter(user=self.request.user).first()
        if not admin:
            raise PermissionDenied(_("Only SunValley admin can access traders"))
        return admin

    def get_queryset(self):
        admin = self.get_sunvalley_admin()

        # Base: traders registered to the requesting admin's SunValley
        queryset = admin.sunvalley.traders.all()

        # 🔹 Optional explicit filter — must still be one of this
        # trader's registered SunValleys, defaults to admin's own sunvalley
        sunvalley_id = self.request.query_params.get("sunvalley_id")
        if sunvalley_id:
            queryset = queryset.filter(sunvalleys__id=sunvalley_id).distinct()

        return queryset

    def create(self, request, *args, **kwargs):
        admin = self.get_sunvalley_admin()

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated_data = dict(serializer.validated_data)
        validated_data.pop("sunvalleys", None)
        phone = serializer.validated_data["phone_number"]

        # 🔁 Avoid duplicate trader by phone
        trader, created = Trader.objects.get_or_create(
            phone_number=phone,
            defaults=serializer.validated_data
        )

        # 🔥 Attach trader to this SunValley
        trader.sunvalleys.add(admin.sunvalley)

        response_serializer = self.get_serializer(trader)
        return Response(response_serializer.data, status=status.HTTP_201_CREATED)

    # ---------------------------------------------------
    # 📋 ONE TRADER — what they bought and SunValley's commission
    # ---------------------------------------------------
    @action(detail=True, methods=["get"], url_path="details")
    def details(self, request, pk=None):

        admin = self.get_sunvalley_admin()

        trader = get_object_or_404(
            Trader, id=pk, sunvalleys=admin.sunvalley
        )

        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")

        ts_qs = TraderSettlement.objects.filter(
            trader=trader,
            settlement__sunvalley=admin.sunvalley
        ).select_related("settlement", "settlement__crop", "variety")

        if date_from:
            ts_qs = ts_qs.filter(settlement__settlement_date__gte=date_from)

        if date_to:
            ts_qs = ts_qs.filter(settlement__settlement_date__lte=date_to)

        return Response({
            "trader_id": trader.id,
            "trader_name": trader.name,
            "phone_number": trader.phone_number,
            "company_name": trader.company_name,

            "summary": trader_totals(ts_qs),

            "settlements": TraderSettlementDetailSerializer(ts_qs, many=True).data,
        })

    # ---------------------------------------------------
    # 📊 ALL TRADERS — SUMMARY LIST (for the traders dashboard/list screen)
    # ---------------------------------------------------
    @action(detail=False, methods=["get"], url_path="summary")
    def summary(self, request):

        admin = self.get_sunvalley_admin()

        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")
        trader_id = request.query_params.get("trader_id")
        sunvalley_id = request.query_params.get("sunvalley_id")
        traders = admin.sunvalley.traders.all()

        if sunvalley_id:
            traders = traders.filter(sunvalleys__id=sunvalley_id).distinct()

        if trader_id:
            traders = traders.filter(id=trader_id)

        results = []

        for trader in traders:

            ts_qs = TraderSettlement.objects.filter(
                trader=trader,
                settlement__sunvalley=admin.sunvalley
            ).select_related("settlement")

            if date_from:
                ts_qs = ts_qs.filter(settlement__settlement_date__gte=date_from)

            if date_to:
                ts_qs = ts_qs.filter(settlement__settlement_date__lte=date_to)

            if not ts_qs.exists():
                continue

            results.append({
                "trader_id": trader.id,
                "trader_name": trader.name,
                "phone_number": trader.phone_number,
                "company_name": trader.company_name,
                "sunvalleys": [
                {"id": v.id, "name": str(v)}
                for v in trader.sunvalleys.all()
                ],

                **trader_totals(ts_qs),
            })

        return Response({
            "sunvalley_id": admin.sunvalley.id,
            "sunvalley_name": str(admin.sunvalley),
            "count": len(results),
            "results": results
        })
