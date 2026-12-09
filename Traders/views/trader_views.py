"""Traders: register (list / create / view / edit), what they bought, and what they paid SunValley.

Farmer gives crop -> SunValley sells it to a trader and keeps a commission
-> the trader pays SunValley -> SunValley pays the farmer.

    GET/POST       traders/                      list / register
    GET/PUT/PATCH  traders/<id>/                 view / edit   (no DELETE)
    POST           traders/<id>/pay/             record a payment from the trader to SunValley
    GET            traders/<id>/payment-history/ that trader's payments   ?date_from=&date_to=&payment_method=&page=&page_size=
    GET            traders/summary/              every trader's quantity, purchased, commission, paid, pending, status
                                                 ?date_from=&date_to=&trader_id=&status=paid|partial|not_paid|pending
    GET            traders/<id>/details/         one trader's totals, each line (paid / partial / not paid) and payments
                                                 ?date_from=&date_to=&status=paid|partial|not_paid&page=&page_size=
"""
from decimal import Decimal

from django.db import transaction
from django.db.models import F, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext as _
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet

from sunvalley_secretary.models import SunValleyAdmin
from Traders.models import Trader, TraderPayment, TraderPaymentAllocation, TraderSettlement
from Traders.serializers import (
    TraderPaymentHistorySerializer,
    TraderPaymentInputSerializer,
    TraderSerializer,
    TraderSettlementDetailSerializer,
)
from Traders.services.trader_totals import trader_totals
from .base import _paginate


def _sum(qs, field):
    return qs.aggregate(total=Sum(field))["total"] or Decimal("0")


# ==============================
# 🔹 TRADER VIEWSET
# ==============================
class TraderViewSet(ModelViewSet):
    serializer_class = TraderSerializer
    permission_classes = [IsAuthenticated]
    # traders are registered and edited, never deleted
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    def get_sunvalley_admin(self):
        admin = SunValleyAdmin.objects.filter(user=self.request.user).first()
        if not admin:
            raise PermissionDenied(_("Only SunValley admin can access traders"))
        return admin

    def get_queryset(self):
        admin = self.get_sunvalley_admin()

        # Base: traders registered to the requesting admin's SunValley
        queryset = admin.sunvalley.traders.all()

        # 🔹 Optional explicit filter — must still be one of this
        # trader's registered SunValleys, defaults to admin's own sunvalley
        sunvalley_id = self.request.query_params.get("sunvalley_id")
        if sunvalley_id:
            queryset = queryset.filter(sunvalleys__id=sunvalley_id).distinct()

        return queryset

    def create(self, request, *args, **kwargs):
        admin = self.get_sunvalley_admin()

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated_data = dict(serializer.validated_data)
        validated_data.pop("sunvalleys", None)
        phone = serializer.validated_data["phone_number"]

        # 🔁 Avoid duplicate trader by phone
        trader, created = Trader.objects.get_or_create(
            phone_number=phone,
            defaults=serializer.validated_data
        )

        # 🔥 Attach trader to this SunValley
        trader.sunvalleys.add(admin.sunvalley)

        response_serializer = self.get_serializer(trader)
        return Response(response_serializer.data, status=status.HTTP_201_CREATED)

    def _lines(self, admin, trader):
        """This trader's sale lines at the admin's SunValley."""
        return TraderSettlement.objects.filter(
            trader=trader,
            settlement__sunvalley=admin.sunvalley
        )

    def _payments(self, admin, trader):
        """This trader's payments to the admin's SunValley, newest first."""
        return TraderPayment.objects.filter(
            trader=trader,
            sunvalley=admin.sunvalley
        ).order_by("-paid_date", "-id")

    # ---------------------------------------------------
    # 💰 RECORD A TRADER PAYMENT (FIFO / one sale / one exact line)
    # ---------------------------------------------------
    @action(detail=True, methods=["post"], url_path="pay")
    def pay(self, request, pk=None):
        """
        The trader pays SunValley. The amount goes to the trader's unpaid lines:
          - trader_settlement_id: that one line only
          - settlement_id:        that sale's lines, oldest first
          - neither:              all the trader's lines, oldest sale first
        Anything left over is kept on the payment as unallocated_amount (advance).
        """
        admin = self.get_sunvalley_admin()

        trader = get_object_or_404(
            Trader, id=pk, sunvalleys=admin.sunvalley
        )

        input_serializer = TraderPaymentInputSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        data = input_serializer.validated_data

        amount = data["amount"]
        settlement_id = data.get("settlement_id")
        trader_settlement_id = data.get("trader_settlement_id")

        lines = self._lines(admin, trader)

        # The targeted sale / line must be this trader's, at this SunValley
        if settlement_id and not lines.filter(settlement_id=settlement_id).exists():
            return Response(
                {"settlement_id": [_("This trader has no sale with this id in your SunValley.")]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if trader_settlement_id and not lines.filter(id=trader_settlement_id).exists():
            return Response(
                {"trader_settlement_id": [_("This trader has no sale line with this id in your SunValley.")]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():

            if trader_settlement_id:
                qs = lines.filter(id=trader_settlement_id)
                payment_settlement_id = lines.get(id=trader_settlement_id).settlement_id
            elif settlement_id:
                qs = lines.filter(settlement_id=settlement_id)
                payment_settlement_id = settlement_id
            else:
                qs = lines
                payment_settlement_id = None

            qs = qs.select_for_update().order_by("settlement__settlement_date", "id")

            payment = TraderPayment.objects.create(
                sunvalley=admin.sunvalley,
                trader=trader,
                amount=amount,
                payment_method=data.get("payment_method", ""),
                payment_reference=data.get("payment_reference", ""),
                bank_transaction_id=data.get("bank_transaction_id", ""),
                paid_date=data.get("paid_date") or timezone.localdate(),
                settlement_id=payment_settlement_id,
                created_by=request.user
            )

            remaining = amount
            allocations = []

            for ts in qs:

                if remaining <= 0:
                    break

                balance = ts.total_amount - ts.paid_amount

                if balance <= 0:
                    continue

                apply_amount = min(balance, remaining)

                ts.paid_amount += apply_amount
                ts.is_paid = ts.paid_amount >= ts.total_amount
                ts.save(update_fields=["paid_amount", "is_paid"])

                TraderPaymentAllocation.objects.create(
                    payment=payment,
                    trader_settlement=ts,
                    amount=apply_amount
                )

                allocations.append({
                    "trader_settlement_id": ts.id,
                    "settlement_id": ts.settlement_id,
                    "applied_amount": apply_amount,
                    "settlement_balance_after": ts.total_amount - ts.paid_amount
                })

                remaining -= apply_amount

            allocation_mode = (
                "exact_settlement" if trader_settlement_id
                else "settlement_fifo" if settlement_id
                else "trader_fifo"
            )

            # ------------------------------------------------
            # 📊 CUMULATIVE TOTALS (after this payment applied)
            # ------------------------------------------------
            trader_total_amount = _sum(lines, "total_amount")
            trader_total_paid = _sum(lines, "paid_amount")

            summary = {
                "trader_total_amount": trader_total_amount,
                "trader_total_paid": trader_total_paid,
                "trader_total_pending": trader_total_amount - trader_total_paid,
            }

            if settlement_id:
                sale_lines = lines.filter(settlement_id=settlement_id)
                settlement_total_amount = _sum(sale_lines, "total_amount")
                settlement_total_paid = _sum(sale_lines, "paid_amount")

                summary["settlement_id"] = settlement_id
                summary["settlement_total_amount"] = settlement_total_amount
                summary["settlement_total_paid"] = settlement_total_paid
                summary["settlement_balance"] = settlement_total_amount - settlement_total_paid

            elif trader_settlement_id:
                ts = lines.get(id=trader_settlement_id)
                summary["trader_settlement_id"] = ts.id
                summary["trader_settlement_total_amount"] = ts.total_amount
                summary["trader_settlement_total_paid"] = ts.paid_amount
                summary["trader_settlement_balance"] = ts.total_amount - ts.paid_amount

        return Response({
            "message": _("Payment recorded successfully"),
            "trader_id": trader.id,
            "trader_name": trader.name,
            "payment_id": payment.id,
            "amount_paid": amount,
            "payment_method": payment.payment_method,
            "paid_date": payment.paid_date,
            "allocation_mode": allocation_mode,
            "unallocated_amount": remaining,
            "allocations": allocations,
            "summary": summary,
        }, status=status.HTTP_201_CREATED)

    # ---------------------------------------------------
    # 📋 ONE TRADER — purchases, commission, paid / partial / unpaid lines, payments
    # ---------------------------------------------------
    @action(detail=True, methods=["get"], url_path="details")
    def details(self, request, pk=None):

        admin = self.get_sunvalley_admin()

        trader = get_object_or_404(
            Trader, id=pk, sunvalleys=admin.sunvalley
        )

        status_filter = request.query_params.get("status")
        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")

        ts_qs = self._lines(admin, trader).select_related(
            "settlement", "settlement__crop", "variety"
        ).order_by("settlement__settlement_date", "id")

        if date_from:
            ts_qs = ts_qs.filter(settlement__settlement_date__gte=date_from)

        if date_to:
            ts_qs = ts_qs.filter(settlement__settlement_date__lte=date_to)

        paid_qs = ts_qs.filter(paid_amount__gte=F("total_amount"))
        unpaid_qs = ts_qs.filter(paid_amount=0)
        partial_qs = ts_qs.filter(paid_amount__gt=0).exclude(paid_amount__gte=F("total_amount"))

        status_map = {
            "paid": paid_qs,
            "partial": partial_qs,
            "not_paid": unpaid_qs,
        }

        settlements_qs = status_map.get(status_filter, ts_qs)

        payments = self._payments(admin, trader).select_related(
            "settlement", "settlement__crop"
        ).prefetch_related(
            "allocations__trader_settlement__settlement__crop",
            "allocations__trader_settlement__variety",
        )

        if date_from:
            payments = payments.filter(paid_date__gte=date_from)

        if date_to:
            payments = payments.filter(paid_date__lte=date_to)

        payment_page, payment_pagination = _paginate(payments, request)

        return Response({
            "trader_id": trader.id,
            "trader_name": trader.name,
            "phone_number": trader.phone_number,
            "company_name": trader.company_name,

            "summary": trader_totals(ts_qs),

            "settlements": TraderSettlementDetailSerializer(settlements_qs, many=True).data,

            "paid_settlements": TraderSettlementDetailSerializer(paid_qs, many=True).data,
            "partially_paid_settlements": TraderSettlementDetailSerializer(partial_qs, many=True).data,
            "unpaid_settlements": TraderSettlementDetailSerializer(unpaid_qs, many=True).data,

            "payment_history": TraderPaymentHistorySerializer(payment_page, many=True).data,
            "payment_history_pagination": payment_pagination,
        })

    # ---------------------------------------------------
    # 📊 ALL TRADERS — SUMMARY LIST (for the traders dashboard/list screen)
    # ---------------------------------------------------
    @action(detail=False, methods=["get"], url_path="summary")
    def summary(self, request):

        admin = self.get_sunvalley_admin()

        status_filter = request.query_params.get("status")
        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")
        trader_id = request.query_params.get("trader_id")
        sunvalley_id = request.query_params.get("sunvalley_id")
        traders = admin.sunvalley.traders.all()

        if sunvalley_id:
            traders = traders.filter(sunvalleys__id=sunvalley_id).distinct()

        if trader_id:
            traders = traders.filter(id=trader_id)

        results = []

        for trader in traders:

            ts_qs = self._lines(admin, trader).select_related("settlement")

            if date_from:
                ts_qs = ts_qs.filter(settlement__settlement_date__gte=date_from)

            if date_to:
                ts_qs = ts_qs.filter(settlement__settlement_date__lte=date_to)

            if not ts_qs.exists():
                continue

            totals = trader_totals(ts_qs)

            # status=pending -> anything still owed (not_paid or partial)
            if status_filter == "pending":
                if totals["total_pending"] <= 0:
                    continue
            elif status_filter and status_filter != totals["status"]:
                continue

            results.append({
                "trader_id": trader.id,
                "trader_name": trader.name,
                "phone_number": trader.phone_number,
                "company_name": trader.company_name,
                "sunvalleys": [
                {"id": v.id, "name": str(v)}
                for v in trader.sunvalleys.all()
                ],

                **totals,
            })

        return Response({
            "sunvalley_id": admin.sunvalley.id,
            "sunvalley_name": str(admin.sunvalley),
            "count": len(results),
            "results": results
        })

    # ---------------------------------------------------
    # 🧾 PAYMENT-ONLY HISTORY (paginated, lighter than details/)
    # ---------------------------------------------------
    @action(detail=True, methods=["get"], url_path="payment-history")
    def payment_history(self, request, pk=None):

        admin = self.get_sunvalley_admin()

        trader = get_object_or_404(
            Trader, id=pk, sunvalleys=admin.sunvalley
        )

        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")
        payment_method = request.query_params.get("payment_method")

        payments = self._payments(admin, trader).select_related(
            "settlement"
        ).prefetch_related(
            "allocations__trader_settlement__settlement__crop",
            "allocations__trader_settlement__variety",
        )

        if date_from:
            payments = payments.filter(paid_date__gte=date_from)

        if date_to:
            payments = payments.filter(paid_date__lte=date_to)

        if payment_method:
            payments = payments.filter(payment_method=payment_method)

        total_amount = _sum(payments, "amount")

        page, pagination = _paginate(payments, request)

        return Response({
            "trader_id": trader.id,
            "trader_name": trader.name,
            "total_amount_in_range": total_amount,
            "results": TraderPaymentHistorySerializer(page, many=True).data,
            "pagination": pagination,
        })
