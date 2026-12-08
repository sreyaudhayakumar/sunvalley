"""Farmer detail, list and history."""


from decimal import Decimal
from sunvalley_secretary.services.farmer_status import registration_status
from rest_framework import serializers
from accounts.models import CustomUser
from farmzone.models import Farm
from harvest.models import Harvest
from inventory.models import Lot, LotAllocation
from Traders.models import FarmerSettlement
from sunvalley_deputymanager.services.deputy_common import ZERO, ref, sum_decimal


class DeputyFarmerSerializer(serializers.ModelSerializer):
    """Full farmer detail: profile, activity status, and farm/zone/crop
    tree, used by DeputyManagerFarmersView."""

    farmer_id = serializers.IntegerField(source="id")
    farmer_name = serializers.CharField(source="name")
    phone = serializers.CharField(source="phone_number")

    status = serializers.SerializerMethodField()
    last_active_date = serializers.SerializerMethodField()
    inactive_since = serializers.SerializerMethodField()

    aadhar_number = serializers.CharField(
        source="farmer_profile.aadhar_number",
        read_only=True,
        allow_null=True,
    )

    registration_status = serializers.SerializerMethodField()
    profile_image = serializers.SerializerMethodField()
    sunvalley = serializers.SerializerMethodField()
    farms = serializers.SerializerMethodField()

    class Meta:
        model = CustomUser
        fields = [
            "farmer_id",
            "farmer_name",
            "status",
            "last_active_date",
            "inactive_since",
            "registration_status",
            "phone",
            "profile_image",
            "aadhar_number",
            "sunvalley",
            "farms",
        ]

    # -- activity status (comes from the `status_map` built by the view) --

    def _status_entry(self, obj):
        return self.context.get("status_map", {}).get(obj.id, {})

    def get_status(self, obj):
        return self._status_entry(obj).get("status", "INACTIVE")

    def get_last_active_date(self, obj):
        return self._status_entry(obj).get("last_active_date")

    def get_inactive_since(self, obj):
        return self._status_entry(obj).get("inactive_since")

    def get_registration_status(self, obj):
        """pending (registered by the SunValley, first login not done) / active / inactive (deactivated)."""
        return registration_status(obj)

    # -- profile --

    def get_profile_image(self, obj):
        request = self.context.get("request")
        profile = getattr(obj, "farmer_profile", None)

        if profile and profile.profile_picture:
            return request.build_absolute_uri(profile.profile_picture.url)

        return None

    def get_sunvalley(self, obj):
        return ref(obj.farmer_profile.sunvalley)

    # -- farms / zones / subzones / crops --

    def get_farms(self, obj):
        farms = Farm.objects.filter(owner=obj).prefetch_related(
            "zones", "zones__subzones", "zones__crops"
        )

        return [self._serialize_farm(farm) for farm in farms]

    def _serialize_farm(self, farm):
        return {
            "farm_id": str(farm.id),
            "farm_name": farm.name,
            "location": farm.address,
            "area": farm.area_value,
            "zones": [self._serialize_zone(zone) for zone in farm.zones.all()],
        }

    def _serialize_zone(self, zone):
        return {
            "zone_id": str(zone.id),
            "zone_name": zone.name,
            "area": zone.area_value,
            "crops": [self._serialize_crop(crop) for crop in zone.crops.all()],
            "subzones": [
                {
                    "subzone_id": str(sub.id),
                    "subzone_name": sub.name,
                    "area": sub.area_value,
                }
                for sub in zone.subzones.all()
            ],
        }

    def _serialize_crop(self, crop):
        return {
            "crop_id": crop.id,
            "crop_code": crop.crop_id,
            "crop_name": crop.crop_name,
            "master_crop": ref(crop.master_crop),
            "variety": ref(crop.variety),
        }


class DeputyFarmerListSerializer(serializers.ModelSerializer):

    farmer_id = serializers.IntegerField(source="id", read_only=True)
    farmer_name = serializers.CharField(source="name", read_only=True)
    sunvalley = serializers.SerializerMethodField()

    class Meta:
        model = CustomUser
        fields = ["farmer_id", "farmer_name", "sunvalley"]

    def get_sunvalley(self, obj):
        profile = getattr(obj, "farmer_profile", None)
        if profile and profile.sunvalley:
            return ref(profile.sunvalley)
        return None


class DeputyFarmerHistorySerializer(serializers.ModelSerializer):
    """
    Builds each farmer's filtered harvest/sale/payment history plus the
    matching running totals in a single pass (`_get_farmer_data`), so the
    per-field totals can never drift from the `history` list itself.
    """

    farmer_id = serializers.IntegerField(source="id", read_only=True)
    farmer_name = serializers.CharField(source="name", read_only=True)
    phone = serializers.CharField(source="phone_number", read_only=True)

    history = serializers.SerializerMethodField()

    total_harvest_quantity = serializers.SerializerMethodField()
    total_sold_quantity = serializers.SerializerMethodField()
    total_remaining_quantity = serializers.SerializerMethodField()
    total_amount_payable = serializers.SerializerMethodField()
    total_paid_amount = serializers.SerializerMethodField()
    total_balance_amount = serializers.SerializerMethodField()

    class Meta:
        model = CustomUser
        fields = [
            "farmer_id",
            "farmer_name",
            "phone",
            "total_harvest_quantity",
            "total_sold_quantity",
            "total_remaining_quantity",
            "total_amount_payable",
            "total_paid_amount",
            "total_balance_amount",
            "history",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Cache so the expensive filtered build runs ONCE per farmer,
        # not once for `history` plus once per `total_*` field.
        self._farmer_data_cache = {}

    # ------------------------------------------------------------------
    # Query param filters (read once per request)
    # ------------------------------------------------------------------

    def _filters(self):
        request = self.context["request"]
        qp = request.query_params
        return {
            "sunvalley_id": qp.get("sunvalley_id"),
            "crop_id": qp.get("crop_id"),
            "trader_id": qp.get("trader_id"),
            "start_date": qp.get("start_date"),
            "end_date": qp.get("end_date"),
            "payment_status": qp.get("payment_status"),
            "harvest_status": qp.get("status"),
        }

    # ------------------------------------------------------------------
    # Shared entry point: builds `history` AND the running totals
    # together, from the exact same filtered rows.
    # ------------------------------------------------------------------

    def _get_farmer_data(self, farmer):
        if farmer.pk in self._farmer_data_cache:
            return self._farmer_data_cache[farmer.pk]

        f = self._filters()

        harvests = Harvest.objects.filter(farmer=farmer).select_related(
            "farmer", "sunvalley"
        ).prefetch_related(
            "crops__crop__master_crop", "crops__crop_variety"
        ).order_by("-harvest_date", "-id")

        if f["sunvalley_id"]:
            harvests = harvests.filter(sunvalley_id=f["sunvalley_id"])
        if f["harvest_status"]:
            harvests = harvests.filter(status=f["harvest_status"])

        history = []
        totals = {
            "total_harvest_quantity": ZERO,
            "total_sold_quantity": ZERO,
            "total_remaining_quantity": ZERO,
            "total_amount_payable": ZERO,
            "total_paid_amount": ZERO,
        }

        for harvest in harvests:
            if f["start_date"] and str(harvest.harvest_date) < f["start_date"]:
                continue
            if f["end_date"] and str(harvest.harvest_date) > f["end_date"]:
                continue

            crops_history = self._build_crops_history(harvest, f, totals)

            if not crops_history:
                continue

            history.append({
                "harvest_id": harvest.id,
                "harvest_date": harvest.harvest_date,
                "harvest_status": harvest.status,
                "sunvalley": ref(harvest.sunvalley),
                "crops": crops_history,
            })

        data = {
            "history": history,
            "totals": {
                **totals,
                "total_balance_amount": (
                    totals["total_amount_payable"] - totals["total_paid_amount"]
                ),
            },
        }

        self._farmer_data_cache[farmer.pk] = data
        return data

    # ------------------------------------------------------------------
    # Per-harvest: build the crop list, applying crop/trader/payment
    # filters and accumulating the running totals in place.
    # ------------------------------------------------------------------

    def _build_crops_history(self, harvest, f, totals):
        crops_history = []

        for harvest_crop in harvest.crops.all():
            crop = harvest_crop.crop
            if not crop:
                continue

            master_crop = crop.master_crop
            master_crop_id = master_crop.id if master_crop else None
            crop_name = master_crop.translated_name if master_crop else crop.crop_name

            if f["crop_id"] and str(master_crop_id) != str(f["crop_id"]):
                continue

            lots = list(
                Lot.objects.filter(harvest_crop=harvest_crop).select_related(
                    "farmer", "crop", "variety", "sunvalley"
                )
            )
            lot_history, lot_totals = self._build_lot_history(lots, f)

            if f["trader_id"] and not lot_history:
                continue

            payment = self._build_payment_info(harvest.farmer, lots, f["trader_id"])

            if f["payment_status"] and payment["status"] != f["payment_status"]:
                continue

            harvest_quantity = (
                harvest_crop.calculated_kg
                or harvest_crop.submitted_quantity
                or ZERO
            )

            totals["total_harvest_quantity"] += harvest_quantity
            totals["total_sold_quantity"] += lot_totals["sold"]
            totals["total_remaining_quantity"] += lot_totals["remaining"]
            totals["total_amount_payable"] += payment["amount_payable"]
            totals["total_paid_amount"] += payment["paid_amount"]

            crops_history.append({
                "harvest_crop_id": harvest_crop.id,
                "crop": {"id": master_crop_id, "name": crop_name},
                "variety": ref(harvest_crop.crop_variety),
                "grade": harvest_crop.grade,
                "expected_quantity": harvest_crop.expected_quantity,
                "submitted_quantity": harvest_crop.submitted_quantity,
                "actual_quantity": harvest_crop.actual_quantity,
                "calculated_kg": harvest_crop.calculated_kg,
                "bunch_count": harvest_crop.bunch_count,
                "cut_type": harvest_crop.cut_type,
                "cut_loss": (
                    harvest_crop.bunch_count * Decimal(harvest_crop.cut_type)
                    if harvest_crop.bunch_count and harvest_crop.cut_type
                    else None
                ),
                "lot_quantity": lot_totals["quantity"],
                "sold_quantity": lot_totals["sold"],
                "remaining_quantity": lot_totals["remaining"],
                "total_revenue": lot_totals["revenue"],
                "lots": lot_history,
                "payment": payment,
            })

        return crops_history

    # ------------------------------------------------------------------
    # Per-crop: build the lot -> trader-allocation breakdown.
    # ------------------------------------------------------------------

    def _build_lot_history(self, lots, f):
        lot_history = []
        totals = {"quantity": ZERO, "remaining": ZERO, "sold": ZERO, "revenue": ZERO}

        for lot in lots:
            allocations = LotAllocation.objects.filter(lot=lot).select_related(
                "trader", "settlement"
            )

            trader_history, lot_sold, lot_revenue = self._build_trader_history(
                allocations, f
            )

            if f["trader_id"] and not trader_history:
                continue

            totals["quantity"] += lot.total_quantity or ZERO
            totals["remaining"] += lot.remaining_quantity or ZERO
            totals["sold"] += lot_sold
            totals["revenue"] += lot_revenue

            lot_history.append({
                "lot_id": lot.id,
                "arrival_date": lot.arrival_date,
                "arrival_time": lot.arrival_time,
                "total_quantity": lot.total_quantity,
                "remaining_quantity": lot.remaining_quantity,
                "is_closed": lot.is_closed,
                "grade": lot.grade,
                "variety": ref(lot.variety),
                "sold_quantity": lot_sold,
                "revenue": lot_revenue,
                "traders": trader_history,
            })

        return lot_history, totals

    def _build_trader_history(self, allocations, f):
        trader_history = []
        sold_quantity = ZERO
        revenue = ZERO

        for allocation in allocations:
            if f["trader_id"] and str(allocation.trader_id) != str(f["trader_id"]):
                continue

            quantity = allocation.quantity or ZERO
            price = allocation.price_per_kg or ZERO
            amount = quantity * price

            sale_date = (
                allocation.settlement.settlement_date if allocation.settlement else None
            )

            if f["start_date"] and sale_date and str(sale_date) < f["start_date"]:
                continue
            if f["end_date"] and sale_date and str(sale_date) > f["end_date"]:
                continue

            sold_quantity += quantity
            revenue += amount

            trader_history.append({
                "trader_id": allocation.trader.id if allocation.trader else None,
                "trader_name": allocation.trader.name if allocation.trader else None,
                "quantity": quantity,
                "price_per_kg": price,
                "sale_amount": amount,
                "sale_date": sale_date,
                "settlement_id": allocation.settlement.id if allocation.settlement else None,
            })

        return trader_history, sold_quantity, revenue

    # ------------------------------------------------------------------
    # Per-crop: aggregate FarmerSettlement payment info.
    # ------------------------------------------------------------------

    def _build_payment_info(self, farmer, lots, trader_id):
        settlement_ids = set()
        for lot in lots:
            allocations = LotAllocation.objects.filter(lot=lot)
            if trader_id:
                allocations = allocations.filter(trader_id=trader_id)
            settlement_ids.update(
                a.settlement_id for a in allocations if a.settlement_id
            )

        amount_payable = ZERO
        paid_amount = ZERO
        payment_reference = ""

        if settlement_ids:
            farmer_settlements = FarmerSettlement.objects.filter(
                farmer=farmer, settlement_id__in=settlement_ids
            )

            amount_payable = sum_decimal(farmer_settlements, attr="amount_payable")
            paid_amount = sum_decimal(farmer_settlements, attr="paid_amount")

            paid_settlement = (
                farmer_settlements.filter(paid_amount__gt=0).order_by("-id").first()
            )
            if paid_settlement:
                payment_reference = paid_settlement.payment_reference or ""

        balance_amount = amount_payable - paid_amount

        if amount_payable <= 0 or paid_amount <= 0:
            payment_status = "pending"
        elif paid_amount < amount_payable:
            payment_status = "partial"
        else:
            payment_status = "paid"

        return {
            "amount_payable": amount_payable,
            "paid_amount": paid_amount,
            "balance": balance_amount,
            "status": payment_status,
            "is_paid": paid_amount >= amount_payable and amount_payable > 0,
            "payment_reference": payment_reference,
        }

    # ------------------------------------------------------------------
    # Field accessors — all read from the single cached, filtered build
    # above, so they always match `history`.
    # ------------------------------------------------------------------

    def get_history(self, farmer):
        return self._get_farmer_data(farmer)["history"]

    def get_total_harvest_quantity(self, farmer):
        return self._get_farmer_data(farmer)["totals"]["total_harvest_quantity"]

    def get_total_sold_quantity(self, farmer):
        return self._get_farmer_data(farmer)["totals"]["total_sold_quantity"]

    def get_total_remaining_quantity(self, farmer):
        return self._get_farmer_data(farmer)["totals"]["total_remaining_quantity"]

    def get_total_amount_payable(self, farmer):
        return self._get_farmer_data(farmer)["totals"]["total_amount_payable"]

    def get_total_paid_amount(self, farmer):
        return self._get_farmer_data(farmer)["totals"]["total_paid_amount"]

    def get_total_balance_amount(self, farmer):
        return self._get_farmer_data(farmer)["totals"]["total_balance_amount"]
