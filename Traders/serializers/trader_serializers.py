"""Traders, what they bought from SunValley (with SunValley's commission), and what they paid SunValley."""
from django.utils.translation import gettext as _
from rest_framework import serializers
from crops.services.local_names import local_names_from
from Traders.models import Trader, TraderSettlement, TraderPayment, TraderPaymentAllocation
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
    """One line a trader bought, with SunValley's commission on it and how much the trader has paid."""

    settlement_id = serializers.IntegerField(source="settlement.id", read_only=True)
    settlement_date = serializers.DateField(source="settlement.settlement_date", read_only=True)
    crop_name = serializers.CharField(source="settlement.crop.name", read_only=True)
    variety_name = serializers.CharField(source="variety.translated_name", read_only=True, default=None)
    local_name = serializers.SerializerMethodField()  # SunValley local name, e.g. "Njali poovan"

    commission_percentage = serializers.SerializerMethodField()
    commission_amount = serializers.SerializerMethodField()

    balance_amount = serializers.SerializerMethodField()
    payment_status = serializers.SerializerMethodField()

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
            "paid_amount",
            "balance_amount",
            "is_paid",
            "payment_status",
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

    def get_balance_amount(self, obj):
        return serializers.DecimalField(max_digits=14, decimal_places=2).to_representation(
            obj.balance_amount
        )

    def get_payment_status(self, obj):
        return obj.payment_status


# ----------------------------------------
# 💳 Trader Payment Allocation (nested)
# ----------------------------------------
class TraderPaymentAllocationSerializer(serializers.ModelSerializer):
    """How much of one payment went to one sale line, with that line's details."""

    settlement_id = serializers.IntegerField(
        source="trader_settlement.settlement_id",
        read_only=True
    )
    settlement_date = serializers.DateField(
        source="trader_settlement.settlement.settlement_date",
        read_only=True
    )
    crop_name = serializers.CharField(
        source="trader_settlement.settlement.crop.name",
        read_only=True,
        default=None
    )
    grade = serializers.CharField(
        source="trader_settlement.grade",
        read_only=True,
        default=None
    )
    variety_name = serializers.CharField(
        source="trader_settlement.variety.translated_name",
        read_only=True,
        default=None
    )
    local_name = serializers.SerializerMethodField()  # SunValley local name, e.g. "Njali poovan"
    quantity_sold = serializers.DecimalField(
        source="trader_settlement.quantity_sold",
        max_digits=12, decimal_places=2,
        read_only=True
    )
    price_per_kg = serializers.DecimalField(
        source="trader_settlement.price_per_kg",
        max_digits=10, decimal_places=2,
        read_only=True
    )
    settlement_line_total = serializers.DecimalField(
        source="trader_settlement.total_amount",
        max_digits=14, decimal_places=2,
        read_only=True
    )
    settlement_line_paid = serializers.DecimalField(
        source="trader_settlement.paid_amount",
        max_digits=14, decimal_places=2,
        read_only=True
    )

    class Meta:
        model = TraderPaymentAllocation
        fields = [
            "trader_settlement",
            "settlement_id",
            "settlement_date",
            "crop_name",
            "grade",
            "variety_name",
            "local_name",
            "quantity_sold",
            "price_per_kg",
            "settlement_line_total",
            "settlement_line_paid",
            "amount",          # amount of THIS payment applied to this line
        ]

    def get_local_name(self, obj):
        line = obj.trader_settlement
        s = line.settlement
        return local_names_from(self.context).get(s.sunvalley_id, s.crop_id, line.variety_id)


# ----------------------------------------
# 💳 Trader Payment History Serializer
# ----------------------------------------
class TraderPaymentHistorySerializer(serializers.ModelSerializer):

    allocations = TraderPaymentAllocationSerializer(many=True, read_only=True)

    class Meta:
        model = TraderPayment
        fields = [
            "id",
            "amount",
            "payment_method",
            "payment_reference",
            "bank_transaction_id",
            "paid_date",
            "settlement",
            "created_at",
            "allocations",
        ]


# ----------------------------------------
# 💳 Trader Payment Input Serializer
# (validates POST traders/<id>/pay/ body)
# ----------------------------------------
class TraderPaymentInputSerializer(serializers.Serializer):

    amount = serializers.DecimalField(max_digits=14, decimal_places=2)

    payment_method = serializers.ChoiceField(
        choices=TraderPayment.PAYMENT_METHODS,
        required=False,
        allow_blank=True,
        default=""
    )

    payment_reference = serializers.CharField(
        required=False, allow_blank=True, default=""
    )

    bank_transaction_id = serializers.CharField(
        required=False, allow_blank=True, default=""
    )

    paid_date = serializers.DateField(required=False)

    # Target a whole Settlement (sale), FIFO within it: optional
    settlement_id = serializers.IntegerField(required=False, allow_null=True)

    # Target one exact TraderSettlement row: optional, most specific
    trader_settlement_id = serializers.IntegerField(required=False, allow_null=True)

    def validate_amount(self, value):
        if value <= 0:
            raise serializers.ValidationError(_("Amount must be greater than zero"))
        return value

    def validate(self, attrs):
        if attrs.get("settlement_id") and attrs.get("trader_settlement_id"):
            raise serializers.ValidationError(
                _("Provide either settlement_id or trader_settlement_id, not both.")
            )
        return attrs
