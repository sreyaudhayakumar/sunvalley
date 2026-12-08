"""Farmer ledger."""
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from Traders.models import FarmerSettlement
from rest_framework.decorators import action
from django.db.models import Sum
from Traders.serializers import FarmerLedgerSerializer
from rest_framework.viewsets import ViewSet


class LedgerViewSet(ViewSet):

    permission_classes = [IsAuthenticated]

    @action(detail=False, methods=["get"])
    def farmer(self, request):

        user = request.user
        farmer_id = request.query_params.get("farmer_id")

        if user.user_type == "farmer":

            settlements = FarmerSettlement.objects.filter(
                farmer=user
            )

        else:

            settlements = FarmerSettlement.objects.filter(
                farmer_id=farmer_id,
                settlement__sunvalley=user.sunvalleyadmin.sunvalley
            )

        serializer = FarmerLedgerSerializer(
            settlements,
            many=True
        )

        total_payable = settlements.aggregate(
            total=Sum("amount_payable")
        )["total"] or 0

        total_paid = settlements.aggregate(
            total=Sum("paid_amount")
        )["total"] or 0

        return Response({

            "summary": {

                "total_payable": total_payable,
                "total_paid": total_paid,
                "total_pending": total_payable - total_paid
            },

            "transactions": serializer.data
        })
