"""Creating a settlement (allocations, trader and farmer shares, available stock)."""


from django.utils.translation import gettext as _
from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail
from decimal import Decimal
from django.db.models import Sum
from django.db import transaction
from crops.models import CropMaster
from inventory.models import StockEntry
from sunvalley_secretary.models import SunValleyAdmin
from crops.models import Crop
from Traders.models import FarmerSettlement
from Traders.models import Settlement, TraderSettlement, FarmerSettlement
from harvest.models import HarvestCrop
from crops.models import Crop, CropVariety
from Traders.models import TraderSettlement, FarmerSettlement
from inventory.models import StockEntry, Lot
from django.utils import timezone
from inventory.models import LotAllocation
from Traders.services import settlement_service
from Traders.services.settlement_service import get_available_stock  # noqa: F401  (old import path)
from Traders.services import local_crop


class FarmerAllocationSerializer(serializers.Serializer):
    lot_id = serializers.IntegerField()
    quantity = serializers.DecimalField(max_digits=12, decimal_places=2)


# ----------------------------------------
# 🧾 Trader Settlement Input Serializer
# (Used for manual input / request payload)
# ----------------------------------------
class TraderSettlementInputSerializer(serializers.Serializer):

    # Trader ID reference
    trader = serializers.IntegerField()

    # Price per kg
    price_per_kg = serializers.DecimalField(max_digits=10, decimal_places=2)
    grade = serializers.CharField()
    variety = serializers.PrimaryKeyRelatedField(
    queryset=CropVariety.objects.all(),
    required=False,
    allow_null=True
)
    # NEW (optional): sell by the SunValley local name. Id from the SunValley crop list;
    # it sets the variety, so the line sells only that crop + variety (+ grade).
    sunvalley_crop = serializers.IntegerField(required=False, allow_null=True)
    farmer_allocations = FarmerAllocationSerializer(
        many=True,
        required=False
    )
    # Quantity sold by trader
    quantity_sold = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        required=False
    )


# ----------------------------------------
# 📊 Trader Settlement Serializer
# ----------------------------------------
class TraderSettlementSerializer(serializers.ModelSerializer):

    # Read-only trader name from related model
    trader_name = serializers.CharField(source="trader.name", read_only=True)
    trader_phone_number = serializers.CharField(source="trader.phone_number",read_only=True)

    # NEW (read only, added at the end): which sale line, and its crop + variety + local name
    trader_settlement_id = serializers.IntegerField(source="id", read_only=True)
    master_crop = serializers.SerializerMethodField()
    variety = serializers.SerializerMethodField()
    sunvalley_crop = serializers.SerializerMethodField()
    local_name = serializers.SerializerMethodField()

    class Meta:
        model = TraderSettlement

        # Fields to be returned in API (old fields first, unchanged)
        fields = [
            "trader",
            "trader_name",
            "trader_phone_number",
            "quantity_sold",
            "price_per_kg",
            "total_amount",
            "trader_settlement_id",
            "grade",
            "master_crop",
            "variety",
            "sunvalley_crop",
            "local_name",
        ]

    def _crop_details(self, obj):
        cache = self.context.setdefault("_line_crop_details", {})
        if obj.pk not in cache:
            cache[obj.pk] = local_crop.line_crop_details(obj, self.context)
        return cache[obj.pk]

    def get_master_crop(self, obj):
        return self._crop_details(obj)["master_crop"]

    def get_variety(self, obj):
        return self._crop_details(obj)["variety"]

    def get_sunvalley_crop(self, obj):
        return self._crop_details(obj)["sunvalley_crop"]

    def get_local_name(self, obj):
        return self._crop_details(obj)["local_name"]


# ----------------------------------------
# 👨‍🌾 Farmer Settlement Serializer
# ----------------------------------------
class FarmerSettlementSerializer(serializers.ModelSerializer):

    # Dynamic farmer name field
    farmer_name = serializers.SerializerMethodField()

    # Calculated balance field
    balance = serializers.SerializerMethodField()
    gross_amount = serializers.DecimalField(max_digits=14, decimal_places=2)
    commission_amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    # Crop name from related models
    crop_name = serializers.CharField(
        source="crop.master_crop.translated_name",
        read_only=True
    )

    # NEW (read only, added at the end): SunValley local name of what this farmer sold in this sale
    sunvalley_crop = serializers.SerializerMethodField()
    local_name = serializers.SerializerMethodField()
    crop_parts = serializers.SerializerMethodField()

    class Meta:
        model = FarmerSettlement

        # Fields to be exposed in API
        fields = [
            "id",
            "farmer",
            "farmer_name",
            "crop_name",

            "quantity_contributed",
            "gross_amount",        
            "commission_amount",
            "amount_payable",

            "paid_amount",
            "balance",
            "status",
            "is_paid",
            "paid_date",
            "payment_reference",
            "sunvalley_crop",
            "local_name",
            "crop_parts",
        ]

    def _sunvalley_details(self, obj):
        cache = self.context.setdefault("_farmer_crop_details", {})
        if obj.pk not in cache:
            cache[obj.pk] = local_crop.farmer_crop_details(obj, self.context)
        return cache[obj.pk]

    def get_sunvalley_crop(self, obj):
        return self._sunvalley_details(obj)["sunvalley_crop"]

    def get_local_name(self, obj):
        return self._sunvalley_details(obj)["local_name"]

    def get_crop_parts(self, obj):
        return self._sunvalley_details(obj)["crop_parts"]

    # ----------------------------------------
    # Get farmer name safely
    # ----------------------------------------
    def get_farmer_name(self, obj):

        # If farmer has 'name' attribute
        if hasattr(obj.farmer, "name"):
            return obj.farmer.name

        # If farmer has 'first_name'
        if hasattr(obj.farmer, "first_name"):
            return obj.farmer.first_name

        # Fallback: string representation
        return str(obj.farmer)

    # ----------------------------------------
    # Calculate remaining balance
    # ----------------------------------------
    def get_balance(self, obj):
        return obj.amount_payable - obj.paid_amount


class SettlementSerializer(serializers.ModelSerializer):

    # ----------------------------------------
    # Basic Fields
    # ----------------------------------------

    # Alias for ID (readable name)
    settlement_id = serializers.IntegerField(
        source="id",
        read_only=True
    )

    # Crop reference (from CropMaster)
    crop = serializers.PrimaryKeyRelatedField(
        queryset=CropMaster.objects.all(),
        required=False,  # NEW: may be left out when sunvalley_crop is sent
    )

    # NEW: sell by SunValley crop id instead of crop id (write only; the answer shows
    # sunvalley_crop / local_name / variety next to crop_name, see to_representation)
    sunvalley_crop = serializers.IntegerField(
        required=False,
        allow_null=True,
        write_only=True,
    )

    # Derived crop name
    crop_name = serializers.SerializerMethodField()

    # Derived crop image (absolute URL)
    crop_image = serializers.SerializerMethodField()

    # ----------------------------------------
    # Input / Output Fields
    # ----------------------------------------

    # Trader input (write only)
    traders = TraderSettlementInputSerializer(
        many=True,
        write_only=True
    )

    # Trader breakdown (read only)
    trader_breakdown = TraderSettlementSerializer(
        source="trader_settlements",
        many=True,
        read_only=True
    )

    # Farmer breakdown (read only)
    farmer_breakdown = FarmerSettlementSerializer(
        source="farmer_settlements",
        many=True,
        read_only=True
    )

    # SunValley ID (read only)
    sunvalley = serializers.IntegerField(
        source="sunvalley.id",
        read_only=True
    )

    # ----------------------------------------
    # Meta Configuration
    # ----------------------------------------
    class Meta:
        model = Settlement

        # Fields exposed in API
        fields = [
            "id",
            "settlement_id",
            "sunvalley",
            "crop",
            "crop_name",
            "crop_image",
            "sunvalley_crop",
            "settlement_date",
            "commission_percentage",

            "total_yield",
            "total_sold",
            "avg_price_per_kg",
            "total_revenue",
            "commission_amount",
            "net_payable",

            "traders",
            "trader_breakdown",
            "farmer_breakdown",

            "created_at"
        ]

        # Auto-calculated / read-only fields
        read_only_fields = [
            "total_yield",
            "total_sold",
            "avg_price_per_kg",
            "total_revenue",
            "commission_amount",
            "net_payable",
            "created_at"
        ]

    # ----------------------------------------
    # Get Crop Image (absolute URL)
    # ----------------------------------------
    def get_crop_image(self, obj):

        request = self.context.get("request")

        if not obj.crop:
            return None

        # Get actual crop instance linked to master crop
        crop = Crop.objects.filter(
            master_crop=obj.crop
        ).first()

        # Return full image URL if exists
        if crop and crop.image:
            return request.build_absolute_uri(crop.image.url)

        return None

    # ----------------------------------------
    # Get Crop Name
    # ----------------------------------------
    def get_crop_name(self, obj):
        return obj.crop.name if obj.crop else None

    # NEW: crop may be left out when sunvalley_crop is sent. With neither, the error is the
    # same as before ({"crop": ["This field is required."]}).
    def to_internal_value(self, data):
        missing = (
            self.instance is None
            and not self.partial
            and hasattr(data, "get")
            and data.get("crop") in (None, "")
            and data.get("sunvalley_crop") in (None, "")
        )
        required = [ErrorDetail(_("This field is required."), code="required")]
        try:
            value = super().to_internal_value(data)
        except serializers.ValidationError as exc:
            if missing and isinstance(exc.detail, dict) and "crop" not in exc.detail:
                exc.detail = {"crop": required, **exc.detail}
            raise
        if missing:
            raise serializers.ValidationError({"crop": required})
        return value

    # NEW: sunvalley_crop, local_name and variety of the sale, right after crop_name
    def to_representation(self, obj):
        data = super().to_representation(obj)
        details = local_crop.sale_crop_details(obj, self.context)
        out = {}
        for key, value in data.items():
            out[key] = value
            if key == "crop_name":
                out.update(details)
        return out

    # ----------------------------------------
    # Validation (Prevent duplicate settlement)
    # ----------------------------------------
    def validate(self, attrs):

        admin = SunValleyAdmin.objects.get(
            user=self.context["request"].user
        )

        # NEW: top-level sunvalley_crop -> crop (and the default sunvalley_crop of every trader line)
        local_crop.resolve_sale_sunvalley_crop(admin.sunvalley, attrs, self.instance)

        crop = attrs.get("crop")
        date = attrs.get("settlement_date")

        # Check existing settlements
        qs = Settlement.objects.filter(
            sunvalley=admin.sunvalley,
            crop=crop,
            settlement_date=date
        )

        # Exclude current instance during update
        if self.instance:
            qs = qs.exclude(id=self.instance.id)

        # NEW: trader lines sent with sunvalley_crop (local name) -> check it and set the variety
        if attrs.get("traders"):
            master_crop = crop if crop is not None else getattr(self.instance, "crop", None)
            local_crop.resolve_sunvalley_crop_lines(admin.sunvalley, master_crop, attrs["traders"])

        # Raise error if duplicate exists
        # if qs.exists():
        #     raise serializers.ValidationError(
        #         "Settlement already created for this crop on this date."
        #     )

        return attrs

    
    # ----------------------------------------
    # Create Settlement
    # ----------------------------------------
    @transaction.atomic
    def create(self, validated_data):

        admin = SunValleyAdmin.objects.get(
            user=self.context["request"].user
        )

        # Extract trader data
        traders_data = validated_data.pop("traders")

        master_crop = validated_data["crop"]

        # Convert CropMaster → Crop
        crop = Crop.objects.filter(
            master_crop=master_crop
        ).first()

        if not crop:
            raise serializers.ValidationError(
                _("Crop not found for this master crop.")
            )

        date = validated_data["settlement_date"]
        commission_percentage = validated_data["commission_percentage"]

        # Farmer yield verified at harvest on this date
        farmer_crops = HarvestCrop.objects.filter(
            harvest__sunvalley=admin.sunvalley,
            harvest__harvest_date=date,
            harvest__status="verified",
            crop__master_crop=master_crop
        )

        total_yield = farmer_crops.aggregate(
            total=Sum("submitted_quantity")
        )["total"] or Decimal("0")

        # Stock check and totals from the trader lines
        mode = self.initial_data.get("mode", "auto")
        total_sold, total_revenue = settlement_service.check_stock_and_totals(
            admin.sunvalley, master_crop, traders_data, mode
        )

        # Average price
        avg_price = (
            total_revenue / total_sold
            if total_sold > 0 else Decimal("0")
        )

        # Commission
        commission_amount = (
            total_revenue * commission_percentage
        ) / Decimal("100")

        # Net payable
        net_payable = total_revenue - commission_amount

        settlement = Settlement.objects.create(
            sunvalley=admin.sunvalley,
            mode=mode,
            crop=master_crop,
            settlement_date=date,
            total_yield=total_yield,
            total_sold=total_sold,
            avg_price_per_kg=avg_price,
            total_revenue=total_revenue,
            commission_percentage=commission_percentage,
            commission_amount=commission_amount,
            net_payable=net_payable
        )

        # Sell from lots and record each trader's share
        for t in traders_data:
            if mode == "manual":
                settlement_service.allocate_manual(admin.sunvalley, settlement, master_crop, date, t)
            else:
                settlement_service.allocate_auto(admin.sunvalley, settlement, master_crop, date, t)

        # Farmer shares, after commission
        settlement_service.create_farmer_settlements(settlement, crop, commission_percentage)
        return settlement

    # ----------------------------------------
    # Update Settlement
    # ----------------------------------------
    @transaction.atomic
    def update(self, instance, validated_data):

        traders_data = validated_data.pop(
            "traders",
            None
        )

        # Update basic fields
        instance.settlement_date = validated_data.get(
            "settlement_date",
            instance.settlement_date
        )

        instance.commission_percentage = validated_data.get(
            "commission_percentage",
            instance.commission_percentage
        )

        instance.save()

        # ----------------------------------------
        # Recalculate trader settlements
        # ----------------------------------------
        if traders_data:

            # Delete old trader records
            instance.trader_settlements.all().delete()

            total_sold = Decimal("0")
            total_revenue = Decimal("0")

            for t in traders_data:

                qty = t["quantity_sold"]
                price = t["price_per_kg"]

                total_sold += qty
                total_revenue += qty * price

                TraderSettlement.objects.create(
                    settlement=instance,
                    trader_id=t["trader"],
                    quantity_sold=qty,
                    price_per_kg=price,
                    total_amount=qty * price
                )

            # Recalculate values
            avg_price = (
                total_revenue / total_sold
                if total_sold > 0 else Decimal("0")
            )

            commission_amount = (
                total_revenue * instance.commission_percentage
            ) / Decimal("100")

            net_payable = total_revenue - commission_amount

            # Update instance
            instance.total_sold = total_sold
            instance.total_revenue = total_revenue
            instance.avg_price_per_kg = avg_price
            instance.commission_amount = commission_amount
            instance.net_payable = net_payable

            instance.save()

        return instance
