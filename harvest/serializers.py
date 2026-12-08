# harvest/serializers.py
from django.utils.translation import gettext as _
from rest_framework import serializers
from .models import Harvest, HarvestCrop
from crops.services.local_names import local_names_from
from .services.payments import harvest_crop_breakdown
from .services import booking_rules
from .services.quantity_modes import list_crops_from
from crops.models import Crop, CropVariety
from django.contrib.auth import get_user_model
from django.core.exceptions import ObjectDoesNotExist
from accounts.models import CustomUser
from Traders.models import FarmerSettlement
from django.db.models import Sum


User = get_user_model()


# ---------------------------------------------------
# 🔹 BASIC HARVEST CROP INPUT SERIALIZER
# ---------------------------------------------------
class HarvestCropSerializer(serializers.Serializer):
    crop = serializers.PrimaryKeyRelatedField(
        queryset=Crop.objects.all()
    )
    crop_variety = serializers.PrimaryKeyRelatedField(
    queryset=CropVariety.objects.all(),
    required=False,
    allow_null=True
)
    expected_quantity = serializers.DecimalField(max_digits=10, decimal_places=2)
    grade = serializers.CharField()

    def validate(self, data):
        crop = data.get("crop")
        variety = data.get("crop_variety")

        if variety:
            if variety.crop_master != crop.master_crop:
                raise serializers.ValidationError(
                    _("Selected variety does not belong to crop")
                )

        return data

# ---------------------------------------------------
# 🔹 HARVEST CREATE SERIALIZER (Farmer App)
# ---------------------------------------------------
class HarvestCreateSerializer(serializers.Serializer):
    harvest_date = serializers.DateField()
    crops = HarvestCropSerializer(many=True)

    # Validate farmer mapping & prevent duplicate daily harvest
    def validate(self, attrs):
        user = self.context["request"].user

        profile = getattr(user, "farmer_profile", None)
        if not profile or not profile.sunvalley:
            raise serializers.ValidationError(_("Farmer not mapped to SunValley"))

        if Harvest.objects.filter(
            farmer=user,
            harvest_date=attrs["harvest_date"]
        ).exists():
            raise serializers.ValidationError(_("Harvest already submitted today"))

        return attrs


# harvest/serializers.py
# REPLACE the whole `class HarvestCropDetailSerializer` with this.
# Add at the top of the file:
#     from .payments import harvest_crop_breakdown

class HarvestCropDetailSerializer(serializers.ModelSerializer):

    crop_id = serializers.IntegerField(source="crop.master_crop.id", read_only=True)
    crop_variety = serializers.CharField(source="crop_variety.translated_name", read_only=True)
    crop_name = serializers.CharField(source="crop.master_crop.translated_name", read_only=True)
    crop_image = serializers.SerializerMethodField()
    # SunValley local name, e.g. "Njali poovan" (null when the crop isn't on the SunValley list)
    local_name = serializers.SerializerMethodField()

    bunch_count = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, allow_null=True)
    cut_type = serializers.CharField(required=False, allow_null=True)
    actual_quantity = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, allow_null=True)
    cut_loss = serializers.SerializerMethodField()
    calculated_kg = serializers.SerializerMethodField()
    type = serializers.SerializerMethodField()
    # Nendran idiv / Nendrapazham: how the SunValley list crop is counted (bunch / weight / either),
    # how this row is counted (bunch / weight), and the main crop when this row is a type
    quantity_mode = serializers.SerializerMethodField()
    counted_by = serializers.SerializerMethodField()
    type_of = serializers.SerializerMethodField()

    # 🔹 NEW — per harvest entry (this row only)
    sold_quantity = serializers.SerializerMethodField()
    remaining_quantity = serializers.SerializerMethodField()
    sale_status = serializers.SerializerMethodField()
    gross_amount = serializers.SerializerMethodField()
    commission_amount = serializers.SerializerMethodField()
    sales = serializers.SerializerMethodField()

    # 🔹 SAME field names as before, now per harvest entry
    amount_payable = serializers.SerializerMethodField()
    paid_amount = serializers.SerializerMethodField()
    balance = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    is_paid = serializers.SerializerMethodField()
    payment_reference = serializers.SerializerMethodField()
    # 🔹 Phase 2 — booking life cycle (extra fields only)
    crop_variety_id = serializers.IntegerField(read_only=True, allow_null=True)
    booking_status = serializers.CharField(read_only=True)  # booked / cancelled / received
    booked_at = serializers.DateTimeField(source="created_at", read_only=True)
    can_edit = serializers.SerializerMethodField()
    edit_until = serializers.SerializerMethodField()
    locked_reason = serializers.SerializerMethodField()  # null / cancelled / received / cutoff_passed
    cancelled_at = serializers.DateTimeField(read_only=True)
    cancel_reason = serializers.CharField(read_only=True)


    class Meta:
        model = HarvestCrop
        fields = [
            "id", "crop_id", "crop_name", "grade",
            "expected_quantity", "submitted_quantity",
            "crop_variety", "local_name", "crop_image", "type",
            "bunch_count", "cut_type", "actual_quantity", "cut_loss", "calculated_kg",

            "sold_quantity", "remaining_quantity", "sale_status",
            "gross_amount", "commission_amount",
            "amount_payable", "paid_amount", "balance",
            "status", "is_paid", "payment_reference",
            "sales",

            "crop_variety_id", "booking_status", "booked_at",
            "can_edit", "edit_until", "locked_reason",
            "cancelled_at", "cancel_reason",
            "quantity_mode", "counted_by", "type_of",
        ]

    # -----------------------------
    # 🔹 Breakdown (computed once per row, cached per request)
    # -----------------------------
    def _pay(self, obj):
        if not hasattr(obj, "_pay_cache"):
            cache = self.context.setdefault("_payment_cache", {})
            obj._pay_cache = harvest_crop_breakdown(obj, cache)
        return obj._pay_cache

    def get_sold_quantity(self, obj):      return self._pay(obj)["sold_quantity"]
    def get_remaining_quantity(self, obj): return self._pay(obj)["remaining_quantity"]
    def get_sale_status(self, obj):        return self._pay(obj)["sale_status"]
    def get_gross_amount(self, obj):       return self._pay(obj)["gross_amount"]
    def get_commission_amount(self, obj):  return self._pay(obj)["commission_amount"]
    def get_amount_payable(self, obj):     return self._pay(obj)["amount_payable"]
    def get_paid_amount(self, obj):        return self._pay(obj)["paid_amount"]
    def get_balance(self, obj):            return self._pay(obj)["balance"]
    def get_status(self, obj):             return self._pay(obj)["status"]
    def get_is_paid(self, obj):            return self._pay(obj)["is_paid"]
    def get_payment_reference(self, obj):  return self._pay(obj)["payment_reference"]
    def get_sales(self, obj):              return self._pay(obj)["sales"]

    # -----------------------------
    # 🔹 Phase 2 booking state (computed once per row)
    # -----------------------------
    def _edit(self, obj):
        if not hasattr(obj, "_edit_cache"):
            cutoffs = self.context.setdefault("_cutoff_cache", {})
            sunvalley_id = obj.harvest.sunvalley_id
            if sunvalley_id not in cutoffs:
                cutoffs[sunvalley_id] = booking_rules.cutoff_time_for(obj.harvest.sunvalley)
            obj._edit_cache = booking_rules.edit_state(obj, cutoffs[sunvalley_id])
        return obj._edit_cache

    def get_can_edit(self, obj):       return self._edit(obj)["can_edit"]
    def get_locked_reason(self, obj):  return self._edit(obj)["locked_reason"]

    def get_edit_until(self, obj):
        value = self._edit(obj)["edit_until"]
        return serializers.DateTimeField().to_representation(value) if value else None

    # -----------------------------
    # 🔹 Unchanged helpers
    # -----------------------------
    def get_local_name(self, obj):
        return local_names_from(self.context).get(
            obj.harvest.sunvalley_id, obj.crop.master_crop_id, obj.crop_variety_id
        )

    def get_crop_image(self, obj):
        request = self.context.get("request")
        if obj.crop.image:
            if request:
                return request.build_absolute_uri(obj.crop.image.url)
            return obj.crop.image.url
        return None

    def _lists(self):
        return list_crops_from(self.context)

    def get_quantity_mode(self, obj):
        return self._lists().mode(obj)

    def get_counted_by(self, obj):
        return self._lists().counted_by(obj)

    def get_type_of(self, obj):
        return self._lists().type_of(obj)

    def get_type(self, obj):
        # "banana" = counted by bunches (cut-off). Not set on the list: Banana -> "banana", as before.
        return "banana" if self.get_counted_by(obj) == "bunch" else "normal"

    def get_cut_loss(self, obj):
        if self.get_counted_by(obj) != "bunch":
            return None
        if obj.bunch_count and obj.cut_type:
            return float(obj.bunch_count) * float(obj.cut_type)
        return None

    def get_calculated_kg(self, obj):
        if self.get_counted_by(obj) != "bunch":
            return obj.submitted_quantity or obj.expected_quantity
        if obj.actual_quantity and obj.bunch_count and obj.cut_type:
            return float(obj.actual_quantity) - float(obj.bunch_count) * float(obj.cut_type)
        return None
# ---------------------------------------------------
# 🔹 HARVEST + FARMER RESPONSE SERIALIZER
# ---------------------------------------------------
class UpdatedFarmerSerializer(serializers.ModelSerializer):
    farmer_id = serializers.IntegerField(source="farmer.id")
    farmer_name = serializers.CharField(source="farmer.name")
    phone = serializers.CharField(source="farmer.phone_number")
    farmer_profile_picture = serializers.SerializerMethodField()

    # Nested crop details
    crops = HarvestCropDetailSerializer(many=True)

    class Meta:
        model = Harvest
        fields = [
            "id",
            "farmer_id",
            "farmer_name",
            "phone",
            "farmer_profile_picture",
            "status",
            "harvest_date",
            "crops",
        ]

    # Get farmer profile image
    def get_farmer_profile_picture(self, obj):
        request = self.context.get("request")
        profile = getattr(obj.farmer, "farmer_profile", None)

        if profile and profile.profile_picture:
            if request:
                return request.build_absolute_uri(profile.profile_picture.url)
            return profile.profile_picture.url

        return None


# ---------------------------------------------------
# 🔹 ADMIN OFFLINE HARVEST SUBMISSION
# ---------------------------------------------------
class AdminHarvestSubmitSerializer(serializers.Serializer):
    farmer_id = serializers.IntegerField()
    harvest_date = serializers.DateField()
    crops = serializers.ListField()

    # Validate admin, farmer & ownership
    def validate(self, attrs):
        request = self.context["request"]

        from sunvalley_secretary.models import SunValleyAdmin
        from django.contrib.auth import get_user_model

        User = get_user_model()

        # Check if user is SunValley admin
        admin = SunValleyAdmin.objects.filter(user=request.user).first()
        if not admin:
            raise serializers.ValidationError(
                _("Only SunValley admins can submit offline harvest")
            )

        # Validate farmer
        try:
            farmer = User.objects.get(id=attrs["farmer_id"])
        except User.DoesNotExist:
            raise serializers.ValidationError(_("Invalid farmer_id"))

        # Check farmer belongs to same SunValley
        if farmer.farmer_profile.sunvalley != admin.sunvalley:
            raise serializers.ValidationError(
                _("Farmer does not belong to your SunValley")
            )

        # Check if harvest already exists (for update scenario)
        existing_harvest = Harvest.objects.filter(
            farmer=farmer,
            harvest_date=attrs["harvest_date"]
        ).first()

        # Attach validated objects for use in view
        attrs["farmer"] = farmer
        attrs["admin"] = admin
        attrs["existing_harvest"] = existing_harvest

        return attrs