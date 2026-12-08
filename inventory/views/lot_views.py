"""Lot list, traders of a lot and lot sales by date."""
from rest_framework.views import APIView
from rest_framework.response import Response
from sympy.ntheory import qs
from inventory.models import Lot
from rest_framework.permissions import IsAuthenticated
from inventory.models import LotAllocation
from crops.services.local_names import LocalNames
from inventory.services.sunvalley_crops import SunValleyCrops, sunvalley_crop_filter


class LotListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        admin = request.user.sunvalleyadmin
        names = LocalNames()
        list_crops = SunValleyCrops()

        show_closed = request.query_params.get("closed")  # true / false

        # newest arrival first (latest date, then latest time on that date)
        qs = (
            Lot.objects.filter(sunvalley=admin.sunvalley, is_trashed=False)
            .select_related("farmer", "crop", "variety")
            .order_by("-arrival_date", "-arrival_time", "-id")
        )

        # ✅ FILTER ACTIVE / CLOSED
        if show_closed == "true":
            qs = qs.filter(is_closed=True)
        elif show_closed == "false":
            qs = qs.filter(is_closed=False)

        # 🔹 SunValley CROP (local name) FILTER: ?sunvalley_crop=<id>
        qs = qs.filter(**sunvalley_crop_filter(admin.sunvalley, request.query_params))

        return Response([
        {
            # 🔹 LOT INFO
            "lot": {
                "id": l.id,
                "total": l.total_quantity,
                "remaining": l.remaining_quantity,
                "is_closed": l.is_closed,
                "closed_at": l.closed_at
            },

            # 🔹 FARMER
            "farmer": {
                "id": l.farmer.id,
                "name": l.farmer.name
            },

            # 🔹 CROP
            "crop": {
                "id": l.crop.id,
                "name": l.crop.name
            },

            # 🔹 GRADE
            "grade": l.grade,
            "local_name": names.get(admin.sunvalley_id, l.crop_id, l.variety_id),
            "sunvalley_crop": list_crops.id(admin.sunvalley_id, l.crop_id, l.variety_id),

            # 🔹 VARIETY
            "variety": {
                "id": l.variety.id if l.variety else None,
                "name": l.variety.translated_name if l.variety else None
            },

            # 🔹 TIME INFO
            "arrival_date": l.arrival_date,
            "arrival_time": l.arrival_time
        }
        for l in qs
    ])


class LotTraderView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, lot_id):

        admin = request.user.sunvalleyadmin

        allocations = LotAllocation.objects.filter(
            lot_id=lot_id,
            lot__sunvalley=admin.sunvalley
        ).select_related("trader", "settlement")

        return Response([
            {
                "trader_id": a.trader.id,
                "trader_name": a.trader.name,
                "quantity": a.quantity,
                "price": a.price_per_kg,
                "date": a.settlement.settlement_date
            }
            for a in allocations
        ])


class LotSalesByDateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        admin = request.user.sunvalleyadmin
        names = LocalNames()
        list_crops = SunValleyCrops()

        date = request.query_params.get("date")
        trader_id = request.query_params.get("trader_id")
        crop_id = request.query_params.get("crop_id")
        grade = request.query_params.get("grade")
        variety = request.query_params.get("variety")   

        qs = LotAllocation.objects.filter(
            settlement__sunvalley=admin.sunvalley
        ).select_related(
            "lot",
            "lot__farmer",
            "lot__crop",
            "trader",
            "settlement"
        )

        # 🔹 DATE FILTER
        if date:
            qs = qs.filter(settlement__settlement_date=date)

        # 🔹 TRADER FILTER
        if trader_id:
            qs = qs.filter(trader_id=trader_id)

        # 🔹 CROP FILTER
        if crop_id:
            qs = qs.filter(lot__crop_id=crop_id)

        # 🔹 GRADE FILTER
        if grade:
            qs = qs.filter(lot__grade=grade)
            
            # 🔹 variety FILTER  
        if variety:
            qs = qs.filter(lot__variety_id=variety)

        # 🔹 SunValley CROP (local name) FILTER: ?sunvalley_crop=<id>
        qs = qs.filter(**sunvalley_crop_filter(admin.sunvalley, request.query_params, prefix="lot__"))

        # 🔹 RESPONSE BUILD
        data = []

        for a in qs:
            data.append({
                "date": a.settlement.settlement_date,

                # 🔹 LOT
                "lot": {
                    "id": a.lot.id,
                    "total": a.lot.total_quantity,
                    "remaining": a.lot.remaining_quantity,
                    "is_closed": a.lot.is_closed
                },

                # 🔹 FARMER
                "farmer": {
                    "id": a.lot.farmer.id,
                    "name": a.lot.farmer.name
                },

                # 🔹 CROP
                "crop": {
                    "id": a.lot.crop.id,
                    "name": a.lot.crop.name
                },

                # 🔹 GRADE
                "grade": a.lot.grade,
                "local_name": names.get(admin.sunvalley_id, a.lot.crop_id, a.lot.variety_id),
                "sunvalley_crop": list_crops.id(admin.sunvalley_id, a.lot.crop_id, a.lot.variety_id),

                # 🔹 VARIETY (HANDLE NULL SAFELY)
                "variety": {
                    "id": a.lot.variety.id if a.lot.variety else None,
                    "name": a.lot.variety.translated_name if a.lot.variety else None
                },

                # 🔹 TRADER
                "trader": {
                    "id": a.trader.id,
                    "name": a.trader.name
                },

                # 🔹 SALE INFO
                "quantity": a.quantity,
                "price_per_kg": a.price_per_kg,
                "total_amount": a.quantity * a.price_per_kg
            })

        return Response(data)
