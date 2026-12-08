"""Traders and what they bought from SunValley (with SunValley's commission)."""
from rest_framework import serializers
from crops.services.local_names import local_names_from
from Traders.models import Trader, TraderSettlement
from Traders.services.trader_totals import line_commission_amount, line_commission_percentage


# ----------------------------------------
# 🧑‍💼 Trader Serializer
# ----------------------------------------
class TraderSerializer(serializers.ModelSerializer):
    class Meta:
        model = Trader

        # Fields to be exposed in API
        fields = [
            "id",
            "name",
            "phone_number",
            "email",
            "company_name",
            "sunvalleys",
            "address",
            "created_at"
        ]

        # Read-only fields (auto-generated)
        read_only_fields = ["created_at"]
        extra_kwargs = {
        "sunvalleys": {"required": False}
         }

    def get_sunvalleys(self, obj):
        return [
            {"id": v.id, "name": str(v)}
            for v in obj.sunvalleys.all()
        ]


class TraderSettlementDetailSerializer(serializers.ModelSerializer):
    """One line a trader bought, with SunValley's commission on it."""

    settlement_id = serializers.IntegerField(source="settlement.id", read_only=True)
    settlement_date = serializers.DateField(source="settlement.settlement_date", read_only=True)
    crop_name = serializers.CharField(source="settlement.crop.name", read_only=True)
    variety_name = serializers.CharField(source="variety.translated_name", read_only=True, default=None)
    local_name = serializers.SerializerMethodField()  # SunValley local name, e.g. "Njali poovan"

    commission_percentage = serializers.SerializerMethodField()
    commission_amount = serializers.SerializerMethodField()

    class Meta:
        model = TraderSettlement
        fields = [
            "id",
            "settlement_id",
            "settlement_date",
            "crop_name",
            "grade",
            "variety_name",
            "local_name",
            "quantity_sold",
            "price_per_kg",
            "total_amount",
            "commission_percentage",
            "commission_amount",
        ]

    def get_local_name(self, obj):
        s = obj.settlement
        return local_names_from(self.context).get(s.sunvalley_id, s.crop_id, obj.variety_id)

    def get_commission_percentage(self, obj):
        return serializers.DecimalField(max_digits=5, decimal_places=2).to_representation(
            line_commission_percentage(obj)
        )

    def get_commission_amount(self, obj):
        return serializers.DecimalField(max_digits=14, decimal_places=2).to_representation(
            line_commission_amount(obj)
        )
