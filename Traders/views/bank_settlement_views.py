"""Bank settlement batches: create, details, pending farmers, sheet upload, mark paid."""
from django.utils.translation import gettext as _
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from Traders.models import FarmerSettlement
from rest_framework.decorators import action
from django.db.models import Sum
from decimal import Decimal
from django.utils import timezone
from django.db import transaction
from collections import defaultdict
import pandas as pd
from Traders.models import BankSettlementBatch, BankSettlementItem, FarmerPayment
from rest_framework.viewsets import ViewSet
from django.db.models import F


class BankSettlementViewSet(ViewSet):

    permission_classes = [IsAuthenticated]

    # ---------------------------------
    # CREATE BANK BATCH
    # ---------------------------------
    @action(detail=False, methods=["post"])
    def create_batch(self, request):

        admin = request.user.sunvalleyadmin
        mode = request.data.get("mode", "all")

        if mode == "selected":
            ids = request.data.get("farmer_settlement_ids", [])

            settlements = FarmerSettlement.objects.filter(
                id__in=ids,
                settlement__sunvalley=admin.sunvalley,
                is_paid=False,
                banksettlementitem__isnull=True
            )

        else:
            settlements = FarmerSettlement.objects.filter(
                settlement__sunvalley=admin.sunvalley,
                is_paid=False,
                banksettlementitem__isnull=True
            )

        if not settlements.exists():
            return Response(
                {"error": _("No pending settlements found")},
                status=400
            )

        batch = BankSettlementBatch.objects.create(
            sunvalley=admin.sunvalley,
            batch_name=f"BATCH-{timezone.now().strftime('%Y%m%d%H%M')}",
            created_by=request.user
        )

        total = 0

        for s in settlements:

            balance = s.amount_payable - s.paid_amount

            if balance <= 0:
                continue

            BankSettlementItem.objects.create(
                batch=batch,
                farmer_settlement=s,
                amount=balance
            )

            total += balance

        batch.total_amount = total
        batch.status = "sent"
        batch.save()

        return Response({
            "message": _("Bank batch created"),
            "batch_id": batch.id,
            "batch_name": batch.batch_name,
            "total_amount": total,
            "farmers_count": batch.items.count()
        })

    # ---------------------------------
    # BANK BATCH DETAILS
    # ---------------------------------
    @action(detail=True, methods=["get"], url_path="batch-details")
    def batch_details(self, request, pk=None):

        batch = BankSettlementBatch.objects.get(id=pk)

        data = []

        for item in batch.items.select_related(
            "farmer_settlement__farmer"
        ):

            farmer = item.farmer_settlement.farmer
            bank = getattr(farmer.farmer_profile, "bank_details", None)

            data.append({

                "item_id": item.id,
                "farmer_name": farmer.name,
                "phone": farmer.phone_number,
                "bank_name": bank.bank_name if bank else None,
                "account_number": bank.account_number if bank else None,
                "ifsc": bank.ifsc_code if bank else None,
                "amount": item.amount
            })

        return Response({
            "batch": batch.batch_name,
            "total_amount": batch.total_amount,
            "farmers": data
        })
        
    # ---------------------------------
    # LIST ALL BANK BATCHES
    # ---------------------------------
    @action(detail=False, methods=["get"], url_path="batches")
    def batches(self, request):

        user = request.user

        if not hasattr(user, "sunvalleyadmin"):
            return Response(
                {"error": _("Only SunValley admin allowed")},
                status=403
            )

        admin = user.sunvalleyadmin

        batches = BankSettlementBatch.objects.filter(
            sunvalley=admin.sunvalley
        ).order_by("-created_at")

        results = []

        for batch in batches:

            farmers = []
            total_amount = 0

            items = batch.items.select_related(
                "farmer_settlement__farmer",
                "farmer_settlement__crop__master_crop"
            )

            for item in items:

                settlement = item.farmer_settlement
                farmer = settlement.farmer

                profile = getattr(farmer, "farmer_profile", None)
                bank = getattr(profile, "bank_details", None)

                farmers.append({

                    "item_id": item.id,
                    "farmer_settlement_id": settlement.id,

                    "farmer_id": farmer.id,
                    "farmer_name": farmer.name,
                    "phone": farmer.phone_number,

                    "crop_name": settlement.crop.master_crop.translated_name,

                    "bank_name": bank.bank_name if bank else None,
                    "account_number": bank.account_number if bank else None,
                    "ifsc": bank.ifsc_code if bank else None,

                    "amount": item.amount
                })

                total_amount += item.amount

            results.append({

                "batch_id": batch.id,
                "batch_name": batch.batch_name,
                "status": batch.status,
                "created_at": batch.created_at,

                "total_amount": total_amount,
                "farmers_count": len(farmers),

                "farmers": farmers
            })

        return Response({
            "count": len(results),
            "results": results
        })
    # ---------------------------------
    # PENDING FARMERS WITH FILTERS
    # ---------------------------------
    @action(detail=False, methods=["get"], url_path="pending-farmers")
    def pending_farmers(self, request):

        user = request.user

        if not hasattr(user, "sunvalleyadmin"):
            return Response(
                {"error": _("Only SunValley admin allowed")},
                status=403
            )

        admin = user.sunvalleyadmin

        # ----------------------------
        # QUERY PARAMS
        # ----------------------------
        farmer_id = request.query_params.get("farmer_id")
        crop_id = request.query_params.get("crop_id")
        date = request.query_params.get("date")
        min_balance = request.query_params.get("min_balance")

        # ----------------------------
        # BASE QUERYSET
        # ----------------------------
        settlements = FarmerSettlement.objects.filter(
        settlement__sunvalley=admin.sunvalley
        ).filter(
            amount_payable__gt=F("paid_amount")
        ).select_related(
            "farmer",
            "crop__master_crop",
            "settlement"
        )

        # ----------------------------
        # FILTERS
        # ----------------------------
        if farmer_id:
            settlements = settlements.filter(farmer_id=farmer_id)

        if crop_id:
            settlements = settlements.filter(
                crop__master_crop_id=crop_id
            )

        if date:
            settlements = settlements.filter(
                settlement__settlement_date=date
            )

        # ----------------------------
        # GROUP BY FARMER
        # ----------------------------
        grouped = defaultdict(lambda: {
            "farmer_id": None,
            "farmer_name": None,
            "phone": None,
            "bank_name": None,
            "account_number": None,
            "ifsc": None,

            "total_payable": Decimal("0"),
            "total_paid": Decimal("0"),
            "total_balance": Decimal("0"),

            "crops": []
        })

        for s in settlements:

            balance = s.amount_payable - s.paid_amount

            if min_balance and balance < Decimal(min_balance):
                continue

            if balance <= 0:
                continue

            farmer = s.farmer
            profile = getattr(farmer, "farmer_profile", None)
            bank = getattr(profile, "bank_details", None)

            g = grouped[farmer.id]

            g["farmer_id"] = farmer.id
            g["farmer_name"] = farmer.name
            g["phone"] = farmer.phone_number

            if bank:
                g["bank_name"] = bank.bank_name
                g["account_number"] = bank.account_number
                g["ifsc"] = bank.ifsc_code

            g["total_payable"] += s.amount_payable
            g["total_paid"] += s.paid_amount
            g["total_balance"] += balance

            # 🔥 PAYMENT BREAKDOWN
            cash_total = s.payments.filter(
                payment_method="cash"
            ).aggregate(total=Sum("amount"))["total"] or 0

            upi_total = s.payments.filter(
                payment_method="upi"
            ).aggregate(total=Sum("amount"))["total"] or 0

            bank_total = s.payments.filter(
                payment_method="bank"
            ).aggregate(total=Sum("amount"))["total"] or 0

            # 🔥 ALL TRANSACTION IDS (bank)
            transactions = list(
                s.payments.filter(payment_method="bank")
                .values_list("bank_transaction_id", flat=True)
            )

            g["crops"].append({
                "farmer_settlement_id": s.id,
                "crop_id": s.crop.master_crop.id,
                "crop_name": s.crop.master_crop.translated_name,

                "settlement_date": s.settlement.settlement_date,

                "amount_payable": s.amount_payable,
                "paid_amount": s.paid_amount,
                "balance": balance,

                # ✅ NEW FIELDS
                "is_paid": s.is_paid,
                "status": s.status,

                "payment_breakdown": {
                    "cash": cash_total,
                    "upi": upi_total,
                    "bank": bank_total
                },

                "transaction_ids": transactions  # multiple possible
            })

        return Response({
            "count": len(grouped),
            "filters": {
                "farmer_id": farmer_id,
                "crop_id": crop_id,
                "date": date,
                "min_balance": min_balance
            },
            "results": list(grouped.values())
        })

    # ---------------------------------
    # UPLOAD BANK EXCEL
    # ---------------------------------
    @action(detail=False, methods=["post"], url_path="upload-sheet")
    def upload_sheet(self, request):

        file = request.FILES.get("file")
        batch_id = request.data.get("batch_id")

        if not file or not batch_id:
            return Response(
                {"error": _("batch_id and file required")},
                status=400
            )

        try:
            batch = BankSettlementBatch.objects.get(id=batch_id)
        except BankSettlementBatch.DoesNotExist:
            return Response({"error": _("Invalid batch_id")}, status=404)

        df = pd.read_excel(file)

        updated = []

        with transaction.atomic():

            for _index, row in df.iterrows():

                item_id = row["item_id"]
                txn = row["transaction_id"]

                item = BankSettlementItem.objects.select_related(
                    "farmer_settlement__farmer"
                ).get(id=item_id, batch=batch)

                settlement = item.farmer_settlement
                farmer = settlement.farmer

                # update batch item
                item.bank_transaction_id = txn
                item.cleared = True
                item.save()

                # update settlement
                settlement.paid_amount += item.amount
                settlement.payment_method = "bank"
                settlement.bank_transaction_id = txn

                if settlement.paid_amount >= settlement.amount_payable:
                    settlement.is_paid = True

                settlement.save()

                updated.append({
                    "farmer": farmer.name,
                    "amount": item.amount,
                    "transaction_id": txn
                })

        batch.status = "cleared"
        batch.save()

        return Response({
            "message": _("Bank reconciliation completed"),
            "batch_id": batch.id,
            "updated_payments": updated
        })
        
    @action(detail=False, methods=["post"], url_path="upload-bank-excel")
    def upload_bank_excel(self, request):

        file = request.FILES.get("file")

        if not file:
            return Response({"error": _("Excel file required")}, status=400)

        df = pd.read_excel(file)

        updated = []

        with transaction.atomic():

            for _index, row in df.iterrows():

                account_number = str(row["account_number"])
                amount = row["amount"]
                txn = row["transaction_id"]

                item = BankSettlementItem.objects.select_related(
                    "farmer_settlement__farmer"
                ).filter(
                    farmer_settlement__farmer__farmer_profile__bank_details__account_number=account_number,
                    amount=amount,
                    cleared=False
                ).first()

                if not item:
                    continue

                settlement = item.farmer_settlement
                farmer = settlement.farmer

                item.bank_transaction_id = txn
                item.cleared = True
                item.save()

                FarmerPayment.objects.create(
                    farmer_settlement=settlement,
                    amount=item.amount,
                    payment_method="bank",
                    bank_transaction_id=txn,
                    paid_date=timezone.now().date()
                )

                settlement.paid_amount += item.amount
                settlement.payment_method = "bank"
                settlement.bank_transaction_id = txn

                if settlement.paid_amount >= settlement.amount_payable:
                    settlement.is_paid = True

                settlement.save()

                updated.append({
                "farmer_settlement_id": settlement.id,
                "farmer": farmer.name,
                "account_number": account_number,
                "amount": amount,
                "transaction_id": txn
            })

        return Response({
            "message": _("Bank reconciliation completed"),
            "payments_updated": updated
        })
    @action(detail=False, methods=["get", "post", "put"], url_path="mark-paid")
    def mark_paid(self, request):

        user = request.user

        # ======================================
        # 🔐 ADMIN CHECK
        # ======================================
        if not hasattr(user, "sunvalleyadmin"):
            return Response(
                {"error": _("Only SunValley admin allowed")},
                status=403
            )

        if request.method == "GET":
            return self._mark_paid_get(request, user)
        if request.method == "POST":
            return self._mark_paid_post(request, user)
        if request.method == "PUT":
            return self._mark_paid_put(request, user)

    def _mark_paid_get(self, request, user):
        """GET mark-paid/?farmer_settlement_id= : payments made so far for one farmer settlement."""

        farmer_settlement_id = request.query_params.get("farmer_settlement_id")

        if not farmer_settlement_id:
            return Response(
                {"error": _("farmer_settlement_id required")},
                status=400
            )

        try:
            settlement = FarmerSettlement.objects.select_related(
                "farmer", "settlement"
            ).get(
                id=farmer_settlement_id,
                settlement__sunvalley=user.sunvalleyadmin.sunvalley
            )
        except FarmerSettlement.DoesNotExist:
            return Response(
                {"error": _("Invalid settlement")},
                status=404
            )

        payments = settlement.payments.values(
            "id",
            "amount",
            "payment_method",
            "payment_reference",
            "bank_transaction_id",
            "paid_date"
        )

        return Response({
            "farmer_id": settlement.farmer.id,
            "farmer_name": settlement.farmer.name,

            "total_payable": settlement.amount_payable,
            "total_paid": settlement.paid_amount,
            "balance": settlement.amount_payable - settlement.paid_amount,

            "payment_methods": list(
                settlement.payments.values_list("payment_method", flat=True).distinct()
            ),

            "payments": list(payments)
        })

    def _mark_paid_post(self, request, user):
        """POST mark-paid/ {farmer_settlement_id, amount?, transaction_id?}: record a bank payment."""

        farmer_settlement_id = request.data.get("farmer_settlement_id")
        txn = request.data.get("transaction_id")
        amount = request.data.get("amount")

        if not farmer_settlement_id:
            return Response(
                {"error": _("farmer_settlement_id required")},
                status=400
            )

        try:
            settlement = FarmerSettlement.objects.select_related(
                "farmer", "settlement"
            ).get(
                id=farmer_settlement_id,
                settlement__sunvalley=user.sunvalleyadmin.sunvalley
            )
        except FarmerSettlement.DoesNotExist:
            return Response(
                {"error": _("Invalid settlement")},
                status=404
            )

        # ======================================
        # 🔥 BALANCE CHECK
        # ======================================
        balance = settlement.amount_payable - settlement.paid_amount

        if balance <= 0:
            return Response(
                {"error": _("Already fully paid")},
                status=400
            )

        amount = Decimal(str(amount)) if amount else balance

        if amount <= 0:
            return Response(
                {"error": _("Invalid amount")},
                status=400
            )

        # ✅ prevent overpayment
        amount = min(amount, balance)

        # ======================================
        # 🔥 DUPLICATE TRANSACTION CHECK
        # ======================================
        txn = txn or ""
        if txn == "nan":
            txn = ""

        if txn:
            exists = FarmerPayment.objects.filter(
                farmer_settlement=settlement,
                bank_transaction_id=txn
            ).exists()

            if exists:
                return Response(
                    {"error": _("Duplicate transaction_id")},
                    status=400
                )

        # ======================================
        # ✅ CREATE PAYMENT
        # ======================================
        FarmerPayment.objects.create(
            farmer_settlement=settlement,
            amount=amount,
            payment_method="bank",
            bank_transaction_id=txn,
            paid_date=timezone.now().date()
        )

        # ======================================
        # ✅ UPDATE SETTLEMENT
        # ======================================
        settlement.paid_amount += amount
        settlement.payment_method = "bank"
        settlement.bank_transaction_id = txn

        if settlement.paid_amount >= settlement.amount_payable:
            settlement.is_paid = True

        settlement.save()

        from notifications.harvest_triggers import notify_farmer_payment
        notify_farmer_payment(settlement, amount, acting_admin=request.user)

        return Response({
            "message": _("Payment added successfully"),
            "farmer": settlement.farmer.name,
            "paid_now": amount,
            "total_paid": settlement.paid_amount,
            "balance": settlement.amount_payable - settlement.paid_amount
        })

    def _mark_paid_put(self, request, user):
        """PUT mark-paid/ {payment_id, transaction_id}: correct the bank transaction id of a payment."""

        payment_id = request.data.get("payment_id")
        txn = request.data.get("transaction_id")

        if not payment_id:
            return Response(
                {"error": _("payment_id required")},
                status=400
            )

        try:
            payment = FarmerPayment.objects.select_related(
                "farmer_settlement__settlement"
            ).get(
                id=payment_id,
                farmer_settlement__settlement__sunvalley=user.sunvalleyadmin.sunvalley
            )
        except FarmerPayment.DoesNotExist:
            return Response(
                {"error": _("Invalid payment_id")},
                status=404
            )

        txn = txn or ""
        if txn == "nan":
            txn = ""

        payment.bank_transaction_id = txn
        payment.save()

        return Response({
            "message": _("Transaction updated"),
            "payment_id": payment.id,
            "transaction_id": txn
        })
