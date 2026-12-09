"""Farmer settlements: pay, summary, report, history, date summary, settle a date."""
from django.utils.translation import gettext as _
from rest_framework.viewsets import ModelViewSet
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
from Traders.models import FarmerSettlement
from Traders.serializers import FarmerSettlementListSerializer, FarmerPaymentSerializer
from rest_framework.decorators import action
from django.db.models import Sum
from decimal import Decimal
from django.utils import timezone
from django.db import transaction
from collections import defaultdict
from Traders.models import FarmerPayment
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from accounts.utils import get_effective_farmer
from accounts.services.farmer_context import FARMER_ID_HEADER
from Traders.services.farmer_sale_details import FarmerSaleDetails, bank_details, farmer_statement
import logging

logger = logging.getLogger(__name__)


class FarmerSettlementViewSet(ModelViewSet):
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user

        # A secretary sees every settlement of the SunValley, or only one
        # farmer's when X-FARMER-ID is sent.
        if hasattr(user, "sunvalleyadmin") and not self.request.headers.get(FARMER_ID_HEADER):
            return FarmerSettlement.objects.filter(
                settlement__sunvalley=user.sunvalleyadmin.sunvalley
            )

        farmer = get_effective_farmer(self.request)

        return FarmerSettlement.objects.filter(
            farmer=farmer
        )

    # ✅ Serializer Switch (UNCHANGED)
    def get_serializer_class(self):
        if self.action == "pay":
            return FarmerPaymentSerializer
        return FarmerSettlementListSerializer

    # =====================================================
    # 🔥 PAY FARMER (UNCHANGED)
    # =====================================================
    @action(detail=True, methods=["post"])
    def pay(self, request, pk=None):

        user = request.user

        if not hasattr(user, "sunvalleyadmin"):
            raise PermissionDenied(_("Only SunValley admin allowed"))

        try:
            farmer_settlement = FarmerSettlement.objects.get(
                id=pk,
                settlement__sunvalley=user.sunvalleyadmin.sunvalley
            )
        except FarmerSettlement.DoesNotExist:
            return Response(
                {"error": _("Invalid farmer settlement id")},
                status=404
            )

        serializer = FarmerPaymentSerializer(
            farmer_settlement,
            data=request.data
        )
        serializer.is_valid(raise_exception=True)
        payment = FarmerPayment.objects.create(
        farmer_settlement=farmer_settlement,
        amount=serializer.validated_data["paid_amount"],
        payment_method=serializer.validated_data.get("payment_method"),
        payment_reference=serializer.validated_data.get("payment_reference", ""),
        bank_transaction_id=serializer.validated_data.get("bank_transaction_id", ""),
        paid_date=serializer.validated_data["paid_date"]
        )

        farmer_settlement.paid_amount += payment.amount

        farmer_settlement.payment_method = payment.payment_method
        farmer_settlement.payment_reference = payment.payment_reference
        farmer_settlement.bank_transaction_id = payment.bank_transaction_id
        farmer_settlement.paid_date = payment.paid_date

        if farmer_settlement.paid_amount >= farmer_settlement.amount_payable:
            farmer_settlement.is_paid = True

        farmer_settlement.save()

        from notifications.harvest_triggers import notify_farmer_payment
        notify_farmer_payment(farmer_settlement, payment.amount, acting_admin=request.user)

        #websocket part
        try:  # live update is best-effort: the change is already saved
            channel_layer = get_channel_layer()

            async_to_sync(channel_layer.group_send)(
                f"farmer_{farmer_settlement.farmer.id}",
                {
                    "type": "settlement_update",
                    "data": {
                        "action": "payment_update",
                        "farmer_id": farmer_settlement.farmer.id,
                        "settlement_id": str(farmer_settlement.id),
                        "paid_amount": str(farmer_settlement.paid_amount),
                        "is_paid": farmer_settlement.is_paid
                    }
                }
            )
        except Exception:
            logger.warning("Websocket push failed (farmer settlement)", exc_info=True)
        
        cash_total = farmer_settlement.payments.filter(
            payment_method="cash"
        ).aggregate(total=Sum("amount"))["total"] or 0

        upi_total = farmer_settlement.payments.filter(
            payment_method="upi"
        ).aggregate(total=Sum("amount"))["total"] or 0

        bank_total = farmer_settlement.payments.filter(
            payment_method="bank"
        ).aggregate(total=Sum("amount"))["total"] or 0

        return Response({
            "message": _("Payment updated successfully"),
            "farmer": farmer_settlement.farmer.name,
            "crop": farmer_settlement.crop.master_crop.translated_name,

            "total_payable": farmer_settlement.amount_payable,
            "total_paid": farmer_settlement.paid_amount,
            "balance": farmer_settlement.amount_payable - farmer_settlement.paid_amount,

            "payment_breakdown": {
                "cash": cash_total,
                "upi": upi_total,
                "bank": bank_total
            },

            "status": farmer_settlement.status
        })
    # =====================================================
    # 🔥 SETTLEMENT SUMMARY (UNCHANGED)
    # =====================================================
    @action(detail=False, methods=["get"])
    def summary(self, request):

        user = request.user

        if not hasattr(user, "sunvalleyadmin"):
            raise PermissionDenied(_("Only admin allowed"))

        settlement_id = request.query_params.get("settlement_id")

        if not settlement_id:
            return Response(
                {"error": _("settlement_id required")},
                status=400
            )

        settlements = FarmerSettlement.objects.filter(
            settlement_id=settlement_id,
            settlement__sunvalley=user.sunvalleyadmin.sunvalley
        )

        if not settlements.exists():
            return Response(
                {"error": _("Invalid settlement_id")},
                status=404
            )

        total_payable = settlements.aggregate(
            total=Sum("amount_payable")
        )["total"] or Decimal("0")

        total_paid = settlements.aggregate(
            total=Sum("paid_amount")
        )["total"] or Decimal("0")

        farmer_data = []

        for s in settlements:

            cash_total = s.payments.filter(
                payment_method="cash"
            ).aggregate(total=Sum("amount"))["total"] or 0

            upi_total = s.payments.filter(
                payment_method="upi"
            ).aggregate(total=Sum("amount"))["total"] or 0

            bank_total = s.payments.filter(
                payment_method="bank"
            ).aggregate(total=Sum("amount"))["total"] or 0

            farmer_data.append({
                "farmer_id": s.farmer.id,
                "farmer_name": s.farmer.name,
                "net_payable": s.amount_payable,
                "paid_amount": s.paid_amount,
                "balance": s.amount_payable - s.paid_amount,
                "is_paid": s.is_paid,

                "payment_breakdown": {
                    "cash": cash_total,
                    "upi": upi_total,
                    "bank": bank_total
                }
            })

        return Response({
            "settlement_id": settlement_id,
            "total_payable": total_payable,
            "total_paid": total_paid,
            "total_balance": total_payable - total_paid,
            "farmers": farmer_data
        })

    # =====================================================
    # 🚀 NEW FEATURE → FARMER DATE-WISE REPORT
    # =====================================================
    @action(detail=False, methods=["get"])
    def farmer_report(self, request):

        user = request.user
        farmer_id = request.query_params.get("farmer_id")
        date = request.query_params.get("date")

        # ---------------------------------
        # 🔐 ADMIN ACCESS
        # ---------------------------------
        if hasattr(user, "sunvalleyadmin"):

            header_farmer_id = request.headers.get("X-FARMER-ID")

            qs = FarmerSettlement.objects.filter(
                settlement__sunvalley=user.sunvalleyadmin.sunvalley
            )

            # ✅ Priority 1 → query param
            if farmer_id:
                qs = qs.filter(farmer_id=farmer_id)

            # ✅ Priority 2 → header
            elif header_farmer_id:
                farmer = get_effective_farmer(request)
                qs = qs.filter(farmer=farmer)

            # ❌ Optional: enforce at least one
            # else:
            #     return Response(
            #         {"error": "Provide farmer_id or x-farmer-id"},
            #         status=400
            #     )

            if date:
                qs = qs.filter(settlement__settlement_date=date)

        # ---------------------------------
        # 👨‍🌾 FARMER ACCESS
        # ---------------------------------
        else:
            farmer = get_effective_farmer(request)
            qs = FarmerSettlement.objects.filter(farmer=farmer)

            if date:
                qs = qs.filter(settlement__settlement_date=date)

        # ✅ REMOVE 404 BLOCK

        total_payable = qs.aggregate(
            total=Sum("amount_payable")
        )["total"] or Decimal("0")

        total_paid = qs.aggregate(
            total=Sum("paid_amount")
        )["total"] or Decimal("0")

        results = []
        details = FarmerSaleDetails()  # NEW: lot-wise sales, payments received, pending
        total_gross = Decimal("0")
        total_commission = Decimal("0")

        for s in qs.select_related("settlement", "farmer", "crop__master_crop"):
            cash_total = s.payments.filter(
                payment_method="cash"
            ).aggregate(total=Sum("amount"))["total"] or 0

            upi_total = s.payments.filter(
                payment_method="upi"
            ).aggregate(total=Sum("amount"))["total"] or 0

            bank_total = s.payments.filter(
                payment_method="bank"
            ).aggregate(total=Sum("amount"))["total"] or 0

            results.append({
                "farmer_id": s.farmer.id,
                "farmer_name": s.farmer.name,

                "date": s.settlement.settlement_date,

                "crop_id": s.crop.master_crop.id,
                "crop_name": s.crop.master_crop.translated_name,

                "quantity_contributed": s.quantity_contributed,
                "amount_payable": s.amount_payable,
                "paid_amount": s.paid_amount,
                "balance": s.amount_payable - s.paid_amount,
                "is_paid": s.is_paid,

                "payment_breakdown": {
                    "cash": cash_total,
                    "upi": upi_total,
                    "bank": bank_total
                },

                "status": s.status
            })

            # NEW (added at the end of each row)
            extra = details.for_settlement(s)
            results[-1].update(extra)
            total_gross += extra["received_payments"]["gross_amount"]
            total_commission += extra["received_payments"]["commission_retained"]

        return Response({
            "filters": {
                "farmer_id": farmer_id,
                "date": date
            },
            "total_payable": total_payable,
            "total_paid": total_paid,
            "total_balance": total_payable - total_paid,
            "count": qs.count(),
            "results": results,   # ✅ will be [] if no data
            # NEW
            "total_gross": total_gross,
            "total_commission_retained": total_commission,
        })
        
    @action(detail=False, methods=["get"], url_path="history")
    def history(self, request):

        user = request.user
        farmer_id = request.query_params.get("farmer_id")

        # ---------------------------------
        # 🔐 ACCESS CONTROL
        # ---------------------------------

        if hasattr(user, "sunvalleyadmin"):

            header_farmer_id = request.headers.get("X-FARMER-ID")

            # ✅ Priority 1 → query param
            if farmer_id:
                settlements = FarmerSettlement.objects.filter(
                    farmer_id=farmer_id,
                    settlement__sunvalley=user.sunvalleyadmin.sunvalley
                )

            # ✅ Priority 2 → header
            elif header_farmer_id:
                farmer = get_effective_farmer(request)

                settlements = FarmerSettlement.objects.filter(
                    farmer=farmer,
                    settlement__sunvalley=user.sunvalleyadmin.sunvalley
                )

            # ❌ Neither provided
            else:
                return Response(
                    {"error": _("Provide farmer_id (query) or x-farmer-id (header)")},
                    status=400
                )

            settlements = settlements.select_related("settlement", "crop", "farmer")

        else:
            # Farmer → own history
            farmer = get_effective_farmer(request)
            settlements = FarmerSettlement.objects.filter(
                farmer=farmer
            ).select_related("settlement", "crop", "farmer")

        # ✅ REMOVE 404 BLOCK → allow empty response
        settlements = settlements.order_by("-settlement__settlement_date")

        grouped = defaultdict(lambda: {
            "settlement_id": None,
            "commission_percentage": None,
            "total_payable": Decimal("0"),
            "total_paid": Decimal("0"),
            "total_balance": Decimal("0"),
            "crops": []
        })

        overall_payable = Decimal("0")
        overall_paid = Decimal("0")
        details = FarmerSaleDetails()  # NEW: lot-wise sales, payments received, pending
        overall_gross = Decimal("0")
        overall_commission = Decimal("0")

        for s in settlements:
            date_str = str(s.settlement.settlement_date)

            grouped[date_str]["settlement_id"] = s.settlement.id
            grouped[date_str]["commission_percentage"] = s.settlement.commission_percentage

            cash_total = s.payments.filter(
                payment_method="cash"
            ).aggregate(total=Sum("amount"))["total"] or 0

            upi_total = s.payments.filter(
                payment_method="upi"
            ).aggregate(total=Sum("amount"))["total"] or 0

            bank_total = s.payments.filter(
                payment_method="bank"
            ).aggregate(total=Sum("amount"))["total"] or 0

            methods = list(
                s.payments.values_list("payment_method", flat=True).distinct()
            )

            grouped[date_str]["crops"].append({
                "farmer_settlement_id": s.id,
                "crop_id": s.crop.master_crop.id,
                "crop_name": s.crop.master_crop.translated_name,

                "crop_image": (
                    request.build_absolute_uri(s.crop.image.url)
                    if s.crop.image else None
                ),

                "quantity_contributed": s.quantity_contributed,
                "amount_payable": s.amount_payable,
                "paid_amount": s.paid_amount,
                "balance": s.amount_payable - s.paid_amount,
                "is_paid": s.is_paid,

                "payment_method": methods,
                "bank_transaction_id": s.bank_transaction_id,

                "payment_breakdown": {
                    "cash": cash_total,
                    "upi": upi_total,
                    "bank": bank_total
                },

                "status": s.status
            })

            # NEW (added at the end of each crop row)
            extra = details.for_settlement(s)
            grouped[date_str]["crops"][-1].update(extra)
            overall_gross += extra["received_payments"]["gross_amount"]
            overall_commission += extra["received_payments"]["commission_retained"]

            grouped[date_str]["total_payable"] += s.amount_payable
            grouped[date_str]["total_paid"] += s.paid_amount
            grouped[date_str]["total_balance"] += (
                s.amount_payable - s.paid_amount
            )

            overall_payable += s.amount_payable
            overall_paid += s.paid_amount

        # ✅ HANDLE EMPTY CASE SAFELY
        if not settlements.exists():
            return Response({
                "farmer_id": None,
                "farmer_name": None,
                "overall_summary": {
                    "total_payable_all_time": 0,
                    "total_paid_all_time": 0,
                    "total_balance_all_time": 0
                },
                "date_wise_history": {},
                "bank_details": None,  # NEW
            })

        first_obj = settlements.first()

        return Response({
            "farmer_id": first_obj.farmer.id,
            "farmer_name": first_obj.farmer.name,

            "overall_summary": {
                "total_payable_all_time": overall_payable,
                "total_paid_all_time": overall_paid,
                "total_balance_all_time": overall_payable - overall_paid,
                # NEW
                "total_gross_all_time": overall_gross,
                "total_commission_all_time": overall_commission,
            },

            "date_wise_history": grouped,
            # NEW
            "bank_details": bank_details(first_obj.farmer),
        })
    

    # NEW: one farmer's statement in three sections: lots, received payments, pending
    @action(detail=False, methods=["get"], url_path="statement")
    def statement(self, request):
        """
        GET farmer-settlements/statement/?farmer_id=&date_from=&date_to=
        Secretary: farmer_id (or X-FARMER-ID header) is required, only this SunValley's sales.
        Farmer: own statement, farmer_id not needed.
        """
        from accounts.models import CustomUser

        user = request.user
        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")

        if hasattr(user, "sunvalleyadmin"):
            sunvalley = user.sunvalleyadmin.sunvalley
            farmer_id = request.query_params.get("farmer_id")
            if farmer_id:
                farmer = CustomUser.objects.filter(id=farmer_id).first() if str(farmer_id).isdigit() else None
                if farmer is None:
                    return Response({"error": _("Farmer not found")}, status=404)
            elif request.headers.get("X-FARMER-ID"):
                farmer = get_effective_farmer(request)
            else:
                return Response({"error": _("Provide farmer_id (query) or x-farmer-id (header)")}, status=400)
            settlements = FarmerSettlement.objects.filter(farmer=farmer, settlement__sunvalley=sunvalley)
        else:
            sunvalley = None
            farmer = get_effective_farmer(request)
            settlements = FarmerSettlement.objects.filter(farmer=farmer)

        return Response(farmer_statement(farmer, settlements, sunvalley, date_from, date_to))

    @action(detail=False, methods=["get"], url_path="date-summary")
    def date_summary(self, request):

        user = request.user

        if not hasattr(user, "sunvalleyadmin"):
            raise PermissionDenied(_("Only SunValley admin allowed"))

        farmer_id = request.query_params.get("farmer_id")
        date = request.query_params.get("date")

        if not farmer_id or not date:
            return Response(
                {"error": _("farmer_id and date required")},
                status=400
            )

        settlements = FarmerSettlement.objects.filter(
            farmer_id=farmer_id,
            settlement__settlement_date=date,
            settlement__sunvalley=user.sunvalleyadmin.sunvalley
        ).select_related("crop", "farmer")

        if not settlements.exists():
            return Response(
                {"error": _("No settlements found")},
                status=404
            )

        total_payable = Decimal("0")
        total_paid = Decimal("0")

        crop_data = []

        for s in settlements:
            balance = s.amount_payable - s.paid_amount

            total_payable += s.amount_payable
            total_paid += s.paid_amount

            cash_total = s.payments.filter(
                payment_method="cash"
            ).aggregate(total=Sum("amount"))["total"] or 0

            upi_total = s.payments.filter(
                payment_method="upi"
            ).aggregate(total=Sum("amount"))["total"] or 0

            bank_total = s.payments.filter(
                payment_method="bank"
            ).aggregate(total=Sum("amount"))["total"] or 0


            crop_data.append({
                "farmer_settlement_id": s.id,
                "crop_id": s.crop.master_crop.id,
                "crop_name": s.crop.master_crop.translated_name,

                "quantity_contributed": s.quantity_contributed,
                "amount_payable": s.amount_payable,
                "paid_amount": s.paid_amount,
                "balance": balance,

                "payment_breakdown": {
                    "cash": cash_total,
                    "upi": upi_total,
                    "bank": bank_total
                },

                "status": s.status
            })

        return Response({
            "farmer_id": settlements.first().farmer.id,
            "farmer_name": settlements.first().farmer.name,
            "date": date,
            "total_payable": total_payable,
            "total_paid": total_paid,
            "total_balance": total_payable - total_paid,
            "crops": crop_data
        })
        
    @action(detail=False, methods=["post"], url_path="settle-date")
    def settle_date(self, request):

        user = request.user

        if not hasattr(user, "sunvalleyadmin"):
            raise PermissionDenied(_("Only SunValley admin allowed"))

        farmer_id = request.data.get("farmer_id")
        date = request.data.get("date")
        payment_reference = request.data.get("payment_reference", "FULL_DATE_SETTLEMENT")

        if not farmer_id or not date:
            return Response(
                {"error": _("farmer_id and date required")},
                status=400
            )

        settlements = FarmerSettlement.objects.filter(
            farmer_id=farmer_id,
            settlement__settlement_date=date,
            settlement__sunvalley=user.sunvalleyadmin.sunvalley
        ).select_related("crop", "farmer")

        if not settlements.exists():
            return Response(
                {"error": _("No settlements found")},
                status=404
            )

        total_settled_now = Decimal("0")

        with transaction.atomic():
            for s in settlements:
                balance = s.amount_payable - s.paid_amount

                if balance > 0:
                    s.paid_amount += balance
                    s.is_paid = True
                    s.paid_date = timezone.now().date()
                    s.payment_reference = payment_reference
                    s.save()

                    total_settled_now += balance

        # Recalculate after update
        total_payable = settlements.aggregate(
            total=Sum("amount_payable")
        )["total"] or Decimal("0")

        total_paid = settlements.aggregate(
            total=Sum("paid_amount")
        )["total"] or Decimal("0")

        crop_data = []

        for s in settlements:
            crop_data.append({
                "farmer_settlement_id": s.id,
               "crop_id": s.crop.master_crop.id,
                "crop_name": s.crop.master_crop.translated_name,
                "quantity_contributed": s.quantity_contributed,
                "amount_payable": s.amount_payable,
                "paid_amount": s.paid_amount,
                "balance": s.amount_payable - s.paid_amount,
                "status": s.status,
                "payment_reference": s.payment_reference
            })
        ##web socket part
        try:  # live update is best-effort: the change is already saved
            channel_layer = get_channel_layer()

            async_to_sync(channel_layer.group_send)(
                f"farmer_{settlements.first().farmer.id}",
                {
                    "type": "settlement_update",
                    "data": {
                        "action": "full_settlement",
                        "date": str(date)
                    }
                }
            )
        except Exception:
            logger.warning("Websocket push failed (farmer settlement)", exc_info=True)

        return Response({
            "message": _("All crops fully settled for this date"),
            "farmer_id": settlements.first().farmer.id,
            "farmer_name": settlements.first().farmer.name,
            "date": date,
            "settled_now_amount": total_settled_now,
            "total_payable": total_payable,
            "total_paid": total_paid,
            "total_balance": total_payable - total_paid,
            "crops": crop_data
        })
