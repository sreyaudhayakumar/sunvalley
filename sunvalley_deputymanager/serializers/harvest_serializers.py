"""Harvest crops, harvest list and traceability."""
from decimal import Decimal
from rest_framework import serializers
from harvest.models import Harvest, HarvestCrop
from inventory.models import Lot, LotAllocation
from Traders.models import FarmerSettlement
from sunvalley_deputymanager.services.deputy_common import ZERO, sum_decimal


class HarvestCropSerializer(serializers.ModelSerializer):

    crop_id = serializers.IntegerField(source="crop.master_crop.id", read_only=True)
    crop_name = serializers.SerializerMethodField()
    crop_variety = serializers.SerializerMethodField()
    crop_image = serializers.SerializerMethodField()

    # Payment fields (all derived from `get_payment_data`)
    amount_payable = serializers.SerializerMethodField()
    paid_amount = serializers.SerializerMethodField()
    balance = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    is_paid = serializers.SerializerMethodField()
    payment_reference = serializers.SerializerMethodField()

    # Quantities
    expected_quantity = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, allow_null=True
    )
    submitted_quantity = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, allow_null=True
    )
    remaining_quantity = serializers.SerializerMethodField()

    # Bunch/cut/banana calculation fields
    bunch_count = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, allow_null=True
    )
    cut_type = serializers.CharField(required=False, allow_null=True)
    cut_loss = serializers.SerializerMethodField()
    calculated_kg = serializers.SerializerMethodField()
    type = serializers.SerializerMethodField()

    class Meta:
        model = HarvestCrop
        fields = [
            "id",
            "crop_id",
            "crop_name",
            "grade",
            "expected_quantity",
            "submitted_quantity",
            "remaining_quantity",
            "crop_variety",
            "crop_image",
            "type",
            "bunch_count",
            "cut_type",
            "cut_loss",
            "calculated_kg",
            "amount_payable",
            "paid_amount",
            "balance",
            "status",
            "is_paid",
            "payment_reference",
        ]

    # -- crop display fields --

    def get_crop_name(self, obj):
        if not obj.crop:
            return None
        return obj.crop.master_crop.translated_name if obj.crop.master_crop else obj.crop.crop_name

    def get_crop_variety(self, obj):
        return obj.crop_variety.translated_name if obj.crop_variety else None

    def get_crop_image(self, obj):
        request = self.context.get("request")
        if obj.crop and obj.crop.image:
            return request.build_absolute_uri(obj.crop.image.url) if request else obj.crop.image.url
        return None

    def _is_banana(self, obj):
        return bool(
            obj.crop and obj.crop.master_crop
            and obj.crop.master_crop.name.lower() == "banana"
        )

    def get_type(self, obj):
        return "banana" if self._is_banana(obj) else "normal"

    def get_cut_loss(self, obj):
        if not self._is_banana(obj):
            return None
        if obj.bunch_count and obj.cut_type:
            return float(obj.bunch_count) * float(obj.cut_type)
        return None

    def get_calculated_kg(self, obj):
        if not self._is_banana(obj):
            return obj.submitted_quantity or obj.expected_quantity

        if obj.actual_quantity and obj.bunch_count and obj.cut_type:
            cut_loss = float(obj.bunch_count) * float(obj.cut_type)
            return float(obj.actual_quantity) - cut_loss

        return obj.submitted_quantity or obj.expected_quantity

    # -- remaining quantity --

    def get_remaining_quantity(self, obj):
        # Prefer a OneToOne relation if the model exposes one.
        if hasattr(obj, "lot") and obj.lot:
            return obj.lot.remaining_quantity or ZERO

        # Otherwise fall back to the (possibly prefetched) FK reverse set.
        lots = obj.lot_set.all() if hasattr(obj, "lot_set") else Lot.objects.filter(harvest_crop=obj)

        if not lots:
            # No lots yet (e.g. still "submitted") -> remaining == submitted.
            return obj.submitted_quantity or obj.calculated_kg or ZERO

        return sum_decimal(lots, attr="remaining_quantity")

    # -- payment breakdown (computed once, cached on the instance) --

    def get_payment_data(self, obj):
        if hasattr(obj, "_cached_payment_data"):
            return obj._cached_payment_data

        allocations = LotAllocation.objects.filter(
            lot__harvest_crop=obj
        ).select_related("settlement")

        data = {
            "amount_payable": ZERO,
            "paid_amount": ZERO,
            "balance": ZERO,
            "status": "incomplete",
            "is_paid": False,
            "payment_reference": "",
        }

        if allocations.exists():
            total_gross = ZERO
            total_net = ZERO

            settlement_ids = [a.settlement.id for a in allocations if a.settlement]
            farmer_settlements = FarmerSettlement.objects.filter(
                farmer=obj.harvest.farmer,
                settlement_id__in=settlement_ids,
            )

            total_settlement_gross = sum_decimal(farmer_settlements, attr="gross_amount")
            total_settlement_paid = sum_decimal(farmer_settlements, attr="paid_amount")

            for alloc in allocations:
                gross = alloc.quantity * alloc.price_per_kg
                commission_pct = (
                    alloc.settlement.commission_percentage if alloc.settlement else ZERO
                )
                net = gross - (gross * commission_pct / Decimal("100"))

                total_gross += gross
                total_net += net

            amount_payable = total_net

            # Apportion the settlement's total paid amount proportionally
            # to this harvest crop's contribution to the gross total.
            if total_settlement_gross > 0:
                paid_amount = (total_gross / total_settlement_gross) * total_settlement_paid
            else:
                paid_amount = ZERO

            amount_payable = amount_payable.quantize(Decimal("0.01"))
            paid_amount = paid_amount.quantize(Decimal("0.01"))
            balance = (amount_payable - paid_amount).quantize(Decimal("0.01"))

            if paid_amount <= 0:
                status_value = "incomplete"
                is_paid = False
            elif paid_amount < amount_payable:
                status_value = "partial"
                is_paid = False
            else:
                status_value = "paid"
                is_paid = True

            paid_settlement = farmer_settlements.filter(paid_amount__gt=0).first()
            payment_reference = paid_settlement.payment_reference if paid_settlement else ""

            data.update({
                "amount_payable": amount_payable,
                "paid_amount": paid_amount,
                "balance": balance,
                "status": status_value,
                "is_paid": is_paid,
                "payment_reference": payment_reference,
            })

        obj._cached_payment_data = data
        return data

    def get_amount_payable(self, obj):
        return self.get_payment_data(obj)["amount_payable"]

    def get_paid_amount(self, obj):
        return self.get_payment_data(obj)["paid_amount"]

    def get_balance(self, obj):
        return self.get_payment_data(obj)["balance"]

    def get_status(self, obj):
        return self.get_payment_data(obj)["status"]

    def get_is_paid(self, obj):
        return self.get_payment_data(obj)["is_paid"]

    def get_payment_reference(self, obj):
        return self.get_payment_data(obj)["payment_reference"]


class _HarvestFarmerNameMixin:
    """Shared `farmer_name` resolution used by both harvest serializers
    below (kept identical to the original per-class behaviour)."""

    def _farmer_name(self, farmer, *attrs):
        if not farmer:
            return None
        for attr in attrs:
            value = getattr(farmer, attr, None)
            if value:
                return value
        return None


class DeputyHarvestListSerializer(_HarvestFarmerNameMixin, serializers.ModelSerializer):

    farmer_name = serializers.SerializerMethodField()
    sunvalley_name = serializers.CharField(source="sunvalley.name", read_only=True)
    crops = HarvestCropSerializer(many=True, read_only=True)
    total_quantity = serializers.SerializerMethodField()

    class Meta:
        model = Harvest
        fields = [
            "id",
            "harvest_date",
            "status",
            "farmer_name",
            "sunvalley_name",
            "crops",
            "total_quantity",
        ]

    def get_farmer_name(self, obj):
        return self._farmer_name(obj.farmer, "name", "full_name", "username")

    def get_total_quantity(self, obj):
        # In-memory sum over prefetched crops (avoids an extra query).
        return sum_decimal(obj.crops.all(), attr="calculated_kg")


class HarvestTraceabilitySerializer(_HarvestFarmerNameMixin, serializers.ModelSerializer):

    farmer_name = serializers.SerializerMethodField()
    sunvalley_name = serializers.CharField(source="sunvalley.name", read_only=True)
    crops = HarvestCropSerializer(many=True, read_only=True)
    linked_lots = serializers.SerializerMethodField()

    class Meta:
        model = Harvest
        fields = [
            "id",
            "harvest_date",
            "status",
            "farmer_name",
            "sunvalley_name",
            "crops",
            "linked_lots",
        ]

    def get_farmer_name(self, obj):
        return self._farmer_name(obj.farmer, "full_name")

    def get_linked_lots(self, obj):
        lots = Lot.objects.filter(harvest_crop__harvest=obj)

        result = []
        for lot in lots:
            allocations = LotAllocation.objects.filter(lot=lot)
            result.append({
                "lot_id": lot.id,
                "grade": lot.grade,
                "crop": lot.crop.name if lot.crop else None,
                "remaining_quantity": lot.remaining_quantity,
                "allocations": [
                    {
                        "trader": allocation.trader.name if allocation.trader else None,
                        "quantity": allocation.quantity,
                        "price_per_kg": allocation.price_per_kg,
                    }
                    for allocation in allocations
                ],
            })

        return result
