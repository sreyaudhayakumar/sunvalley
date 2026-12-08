"""Farmer settlements, farmer payments and the farmer ledger."""
from django.utils.translation import gettext as _
from rest_framework import serializers
from decimal import Decimal
from Traders.models import FarmerPayment
from Traders.models import FarmerSettlement


# ----------------------------------------
# 📋 Farmer Settlement List Serializer
# ----------------------------------------
class FarmerSettlementListSerializer(serializers.ModelSerializer):

    # Settlement reference
    settlement_id = serializers.IntegerField(
        source="settlement.id",
        read_only=True
    )

    # Farmer name from related model
    farmer_name = serializers.CharField(
        source="farmer.name",
        read_only=True
    )

    # Crop ID from master crop
    crop_id = serializers.IntegerField(
        source="crop.master_crop.id",
        read_only=True
    )

    # Crop name from master crop
    crop_name = serializers.CharField(
        source="crop.master_crop.translated_name",
        read_only=True
    )
    gross_amount = serializers.DecimalField(max_digits=14, decimal_places=2)
    commission_amount = serializers.DecimalField(max_digits=12, decimal_places=2)

    # Settlement date from related settlement
    settlement_date = serializers.DateField(
        source="settlement.settlement_date",
        read_only=True
    )

    class Meta:
        model = FarmerSettlement

        # Fields exposed in API
        fields = [
            "id",
            "settlement_id",
            "farmer",
            "farmer_name",
            "crop_id",
            "crop_name",
            "settlement_date",
            "quantity_contributed",
            "gross_amount",          
            "commission_amount", 
            "amount_payable",
            "paid_amount",
            "status",
            "is_paid",
            "paid_date",
            "payment_reference"
        ]


# ----------------------------------------
# 💰 Farmer Payment Serializer
# ----------------------------------------
class FarmerPaymentSerializer(serializers.ModelSerializer):

    class Meta:
        model = FarmerSettlement

        # Fields allowed for payment updates
        fields = [
            "paid_amount",
            "paid_date",
            "payment_method",
            "payment_reference",
            "bank_transaction_id",
        ]

    # ----------------------------------------
    # Validation: Prevent overpayment
    # ----------------------------------------
    def validate(self, attrs):

        instance = self.instance

        # Calculate new total paid amount
        new_paid = instance.paid_amount + attrs.get(
            "paid_amount",
            Decimal("0")
        )

        if new_paid > instance.amount_payable:
            raise serializers.ValidationError(
                _("Paid amount cannot exceed total payable amount.")
            )

        return attrs

    # ----------------------------------------
    # Update payment details
    # ----------------------------------------
    def update(self, instance, validated_data):

        # Add new payment to existing amount
        instance.paid_amount += validated_data.get(
            "paid_amount",
            Decimal("0")
        )

        # Update payment date
        instance.paid_date = validated_data.get("paid_date")

        # Update payment method
        instance.payment_method = validated_data.get(
            "payment_method",
            instance.payment_method
        )

        # Update payment reference
        instance.payment_reference = validated_data.get(
            "payment_reference",
            ""
        )

        # Update bank transaction ID
        instance.bank_transaction_id = validated_data.get(
            "bank_transaction_id",
            ""
        )

        # Mark as paid or unpaid
        if instance.paid_amount >= instance.amount_payable:
            instance.is_paid = True
        else:
            instance.is_paid = False

        instance.save()

        return instance


# ----------------------------------------
# 📊 Farmer Ledger Serializer
# ----------------------------------------
class FarmerLedgerSerializer(serializers.ModelSerializer):

    # Crop name
    crop_name = serializers.CharField(
        source="crop.master_crop.translated_name",
        read_only=True
    )

    # Settlement date
    settlement_date = serializers.DateField(
        source="settlement.settlement_date",
        read_only=True
    )

    # Quantity (renamed field)
    quantity = serializers.DecimalField(
        source="quantity_contributed",
        max_digits=12,
        decimal_places=2
    )

    # Balance (calculated)
    balance = serializers.SerializerMethodField()

    # Farmer name
    farmer_name = serializers.CharField(
        source="farmer.name",
        read_only=True
    )

    class Meta:
        model = FarmerSettlement

        # Fields exposed in API
        fields = [
            "id",
            "farmer_name",
            "crop_name",
            "settlement_date",
            "quantity",
            "amount_payable",
            "paid_amount",
            "balance",
            "payment_method",
            "bank_transaction_id",
            "payment_reference",
            "status",
            "is_paid"
        ]

    # ----------------------------------------
    # Calculate balance
    # ----------------------------------------
    def get_balance(self, obj):
        return obj.amount_payable - obj.paid_amount


# ----------------------------------------
# 💵 Farmer Payment Amount Serializer
# ----------------------------------------
class FarmerPaymentAmountSerializer(serializers.ModelSerializer):

    class Meta:
        model = FarmerPayment

        # Fields exposed in API
        fields = [
            "id",
            "amount",
            "payment_method",
            "payment_reference",
            "bank_transaction_id",
            "paid_date"
        ]
