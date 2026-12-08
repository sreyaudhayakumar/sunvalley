"""Settlements: create, crop-wise and date-wise pending stock."""
from django.utils.translation import gettext as _
from rest_framework.viewsets import ModelViewSet
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
from Traders.models import Settlement
from Traders.serializers import SettlementSerializer
from sunvalley_secretary.models import SunValleyAdmin
from Traders.models import FarmerSettlement
from rest_framework.decorators import action
from rest_framework import status
from django.db.models import Sum
from decimal import Decimal
from harvest.models import HarvestCrop
from collections import defaultdict
from crops.models import CropMaster
from Traders.models import TraderSettlement
from inventory.models import StockEntry, LotAllocation


class SettlementViewSet(ModelViewSet):
    serializer_class = SettlementSerializer
    permission_classes = [IsAuthenticated]

    def get_admin(self):
        admin = SunValleyAdmin.objects.filter(
            user=self.request.user
        ).first()
        if not admin:
            raise PermissionDenied(_("Only SunValley admin allowed"))
        return admin

    def get_queryset(self):
        admin = self.get_admin()

        queryset = Settlement.objects.filter(
            sunvalley=admin.sunvalley
        )

        # Optional date filter
        date = self.request.query_params.get("settlement_date")
        if date:
            queryset = queryset.filter(settlement_date=date)

        return queryset

    def create(self, request, *args, **kwargs):

        admin = self.get_admin()

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        settlement = serializer.save()

        from inventory.models import LotAllocation

        lot_data = LotAllocation.objects.filter(
            settlement=settlement
        ).select_related("lot", "lot__farmer", "trader")

        lots_by_trader = {}

        for alloc in lot_data:

            tid = alloc.trader.id

            if tid not in lots_by_trader:
                lots_by_trader[tid] = []

            lots_by_trader[tid].append({
                "lot_id": alloc.lot.id,
                "farmer_id": alloc.lot.farmer.id,
                "farmer_name": alloc.lot.farmer.name,
                "quantity": alloc.quantity,
                "price_per_kg": alloc.price_per_kg,
                "amount": alloc.quantity * alloc.price_per_kg,
            })

        response_data = self.get_serializer(settlement).data

        for trader_entry in response_data.get("trader_breakdown", []):
            tid = trader_entry["trader"]
            trader_entry["lots"] = lots_by_trader.get(tid, [])

        # NEW: a trader with more than one line (e.g. two local names) gets each lot only on
        # the line it was sold for (same grade + variety). One line per trader: unchanged.
        split_lots_per_line(response_data.get("trader_breakdown", []), lot_data)

        return Response(response_data, status=status.HTTP_201_CREATED)

        # NORMAL CREATE
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        settlement = serializer.save()

        # LOT RESPONSE BUILD
        from inventory.models import LotAllocation

        lot_data = LotAllocation.objects.filter(
            settlement=settlement
        ).select_related("lot", "lot__farmer", "trader")

        lots_by_trader = {}

        for alloc in lot_data:

            tid = alloc.trader.id

            if tid not in lots_by_trader:
                lots_by_trader[tid] = []

            lots_by_trader[tid].append({
                "lot_id": alloc.lot.id,
                "farmer_id": alloc.lot.farmer.id,
                "farmer_name": alloc.lot.farmer.name,
                "quantity": alloc.quantity,
                "price_per_kg": alloc.price_per_kg,
                "amount": alloc.quantity * alloc.price_per_kg,
            })

        response_data = self.get_serializer(settlement).data

        for trader_entry in response_data.get("trader_breakdown", []):
            tid = trader_entry["trader"]
            trader_entry["lots"] = lots_by_trader.get(tid, [])

        return Response(response_data, status=status.HTTP_201_CREATED)
    
    @action(detail=False, methods=["get"], url_path="crop-pending")
    def crop_pending(self, request):

        user = request.user

        if not hasattr(user, "sunvalleyadmin"):
            raise PermissionDenied(_("Only SunValley admin allowed"))

        date = request.query_params.get("date")
        crop_id = request.query_params.get("crop_id")

        if not date or not crop_id:
            return Response(
                {"error": _("date and crop_id required")},
                status=400
            )

        sunvalley = user.sunvalleyadmin.sunvalley

        # ====================================
        # 🔹 GET CROPMaster
        # ====================================
        try:
            crop_obj = CropMaster.objects.get(id=crop_id)
        except CropMaster.DoesNotExist:
            return Response({"error": _("Invalid crop_id")}, status=404)

        # ====================================
        # 🔹 TOTAL COLLECTED (HarvestCrop)
        # ====================================
        total_in = StockEntry.objects.filter(
            sunvalley=sunvalley,
            crop_id=crop_id,
            entry_type="IN"
        ).aggregate(total=Sum("quantity"))["total"] or 0

        total_out = StockEntry.objects.filter(
            sunvalley=sunvalley,
            crop_id=crop_id,
            entry_type="OUT"
        ).aggregate(total=Sum("quantity"))["total"] or 0

        balance_stock = total_in - total_out

        # ====================================
        # 🔹 FARMER SETTLEMENT DATA
        # ====================================
        settlements = FarmerSettlement.objects.filter(
            settlement__settlement_date=date,
            settlement__crop_id=crop_id,
            settlement__sunvalley=sunvalley
        )

        total_amount = settlements.aggregate(
            total=Sum("amount_payable")
        )["total"] or Decimal("0")

        settled = settlements.aggregate(
            total=Sum("paid_amount")
        )["total"] or Decimal("0")

        pending = total_amount - settled

        # ====================================
        # ✅ FINAL RESPONSE
        # ====================================
        return Response({
            "crop_id": crop_obj.id,
            "crop_name": crop_obj.name,

            "total_collected": total_in,
            "total_sold": total_out,
            "balance_stock": balance_stock,

            "total_amount": total_amount,
            "settled": settled,
            "pending": pending
        })
    @action(detail=False, methods=["get"], url_path="date-pending")
    def date_pending(self, request):

        user = request.user

        if not hasattr(user, "sunvalleyadmin"):
            raise PermissionDenied(_("Only SunValley admin allowed"))

        date = request.query_params.get("date")

        if not date:
            return Response({"error": _("date required")}, status=400)

        sunvalley = user.sunvalleyadmin.sunvalley

        settlements = FarmerSettlement.objects.filter(
            settlement__settlement_date=date,
            settlement__sunvalley=sunvalley
        ).select_related("crop__master_crop")

        if not settlements.exists():
            return Response({"message": _("No settlements found")}, status=404)

        grouped = defaultdict(lambda: {
            "crop_id": None,
            "crop_name": None,
            "total_collected": Decimal("0"),
            "total_sold": Decimal("0"),
            "balance_stock": Decimal("0"),
            "total_amount": Decimal("0"),
            "settled": Decimal("0"),
            "pending": Decimal("0")
        })

        for s in settlements:

            crop_id = s.crop.master_crop.id
            crop_name = s.crop.master_crop.translated_name

            # total collected
            total_collected = HarvestCrop.objects.filter(
                crop__master_crop_id=crop_id,
                harvest__harvest_date=date,
                harvest__sunvalley=sunvalley,
                harvest__status="verified"
            ).aggregate(
                total=Sum("submitted_quantity")
            )["total"] or Decimal("0")

            # total sold
            total_sold = TraderSettlement.objects.filter(
                settlement__crop_id=crop_id,
                settlement__settlement_date=date,
                settlement__sunvalley=sunvalley
            ).aggregate(
                total=Sum("quantity_sold")
            )["total"] or Decimal("0")

            grouped[crop_id]["crop_id"] = crop_id
            grouped[crop_id]["crop_name"] = crop_name
            grouped[crop_id]["total_collected"] = total_collected
            grouped[crop_id]["total_sold"] = total_sold
            grouped[crop_id]["balance_stock"] = total_collected - total_sold

            grouped[crop_id]["total_amount"] += s.amount_payable
            grouped[crop_id]["settled"] += s.paid_amount
            grouped[crop_id]["pending"] += (
                s.amount_payable - s.paid_amount
            )

        return Response(list(grouped.values()))


def split_lots_per_line(trader_breakdown, allocations):
    """Only for traders with 2+ lines in one sale; lots of other traders' lines are not touched."""
    lines_by_trader = {}
    for line in trader_breakdown:
        lines_by_trader.setdefault(line["trader"], []).append(line)

    for tid, lines in lines_by_trader.items():
        if len(lines) < 2:
            continue
        for line in lines:
            line["lots"] = []
        for alloc in allocations:
            if alloc.trader_id != tid:
                continue
            lot = alloc.lot
            variety_id = lot.variety_id
            match = next(
                (l for l in lines if l.get("grade") == lot.grade
                 and (l.get("variety") or {}).get("id") == variety_id),
                None,
            ) or next((l for l in lines if l.get("grade") == lot.grade), lines[0])
            match["lots"].append({
                "lot_id": lot.id,
                "farmer_id": lot.farmer.id,
                "farmer_name": lot.farmer.name,
                "quantity": alloc.quantity,
                "price_per_kg": alloc.price_per_kg,
                "amount": alloc.quantity * alloc.price_per_kg,
            })

