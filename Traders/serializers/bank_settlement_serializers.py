"""Bank settlement batches and items."""
from rest_framework import serializers
from Traders.models import BankSettlementBatch, BankSettlementItem


# ----------------------------------------
# 🏦 Bank Settlement Item Serializer
# ----------------------------------------
class BankSettlementItemSerializer(serializers.ModelSerializer):

    # Farmer name via nested relation
    farmer_name = serializers.CharField(
        source="farmer_settlement.farmer.name",
        read_only=True
    )

    class Meta:
        model = BankSettlementItem

        # Fields exposed in API
        fields = [
            "id",
            "farmer_name",
            "amount",
            "bank_transaction_id",
            "cleared"
        ]


# ----------------------------------------
# 🏦 Bank Settlement Batch Serializer
# ----------------------------------------
class BankSettlementBatchSerializer(serializers.ModelSerializer):

    # Nested items
    items = BankSettlementItemSerializer(
        many=True,
        read_only=True
    )

    class Meta:
        model = BankSettlementBatch

        # Fields exposed in API
        fields = [
            "id",
            "batch_name",
            "total_amount",
            "status",
            "created_at",
            "items"
        ]
