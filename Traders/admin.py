from django.contrib import admin
from django.utils import timezone
from django.utils.html import format_html

from .models import (
    Trader,
    Settlement,
    TraderSettlement,
    FarmerSettlement,
    BankSettlementBatch,
    BankSettlementItem,
    FarmerPayment,
    TraderPayment,
    TraderPaymentAllocation,
)

from crops.models import CropMaster


# =====================================================
# 🔹 MASTER CROP FILTER (models whose crop is a farmer Crop)
# =====================================================

class MasterCropFilter(admin.SimpleListFilter):
    title = "Master Crop"
    parameter_name = "master_crop"

    def lookups(self, request, model_admin):
        return [(c.id, c.name) for c in CropMaster.objects.order_by("name")]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(crop__master_crop_id=self.value())
        return queryset


# =====================================================
# 🔹 ADMIN ACTION → MARK AS PAID
# =====================================================

@admin.action(description="Mark selected farmers as FULLY PAID")
def mark_as_paid(modeladmin, request, queryset):

    updated = 0

    for settlement in queryset:

        balance = settlement.amount_payable - settlement.paid_amount

        if balance > 0:
            settlement.paid_amount += balance
            settlement.is_paid = True
            settlement.paid_date = timezone.now().date()
            settlement.payment_method = "bank"
            settlement.save()

            updated += 1

    modeladmin.message_user(request, f"{updated} farmers marked as paid")


# =====================================================
# 🔹 TRADER ADMIN
# =====================================================

@admin.register(Trader)
class TraderAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "name",
        "phone_number",
        "email",
        "company_name",
        "assigned_sunvalleys",
        "created_at"
    )
    search_fields = ("name", "phone_number", "company_name")
    list_filter = ("sunvalleys", "created_at")
    filter_horizontal = ("sunvalleys",)
    readonly_fields = ("created_at",)
    ordering = ("name",)

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("sunvalleys")

    @admin.display(description="SunValleys")
    def assigned_sunvalleys(self, obj):
        return ", ".join(v.name for v in obj.sunvalleys.all())


# =====================================================
# 🔹 INLINE: TRADER SETTLEMENT
# =====================================================

class TraderSettlementInline(admin.TabularInline):
    model = TraderSettlement
    extra = 0
    readonly_fields = ("total_amount",)
    autocomplete_fields = ("trader", "variety")


# =====================================================
# 🔹 INLINE: FARMER SETTLEMENT
# =====================================================

class FarmerSettlementInline(admin.TabularInline):
    model = FarmerSettlement
    extra = 0
    readonly_fields = (
        "amount_payable",
        "paid_amount",
        "is_paid",
        "paid_date"
    )
    autocomplete_fields = ("farmer", "crop")


# =====================================================
# 🔹 SETTLEMENT ADMIN
# =====================================================

@admin.register(Settlement)
class SettlementAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "sunvalley",
        "crop",
        "mode",
        "settlement_date",
        "total_yield",
        "total_sold",
        "total_revenue",
        "commission_percentage",
        "net_payable"
    )
    list_select_related = ("sunvalley", "crop")

    # Settlement.crop is already the crop master
    list_filter = (
        "sunvalley",
        "mode",
        "settlement_date",
        "crop",
    )

    search_fields = ("crop__name", "sunvalley__name")
    autocomplete_fields = ("sunvalley", "crop")
    readonly_fields = ("created_at",)
    date_hierarchy = "settlement_date"
    ordering = ("-settlement_date", "-id")

    inlines = [
        TraderSettlementInline,
        FarmerSettlementInline
    ]


# =====================================================
# 🔹 FARMER PAYMENT INLINE
# =====================================================

class FarmerPaymentInline(admin.TabularInline):
    model = FarmerPayment
    extra = 0
    readonly_fields = (
        "amount",
        "payment_method",
        "payment_reference",
        "bank_transaction_id",
        "paid_date",
        "created_at"
    )


# =====================================================
# 🔹 FARMER SETTLEMENT ADMIN
# =====================================================

@admin.register(FarmerSettlement)
class FarmerSettlementAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "farmer",
        "crop",
        "settlement_date",
        "quantity_contributed",
        "amount_payable",
        "paid_amount",
        "balance_display",
        "payment_method",
        "status_display",
        "paid_date"
    )
    list_select_related = ("farmer", "crop", "settlement")

    list_filter = (
        "is_paid",
        "payment_method",
        "settlement__sunvalley",
        "settlement__settlement_date",
        MasterCropFilter
    )

    search_fields = (
        "farmer__name",
        "farmer__phone_number",
        "crop__master_crop__name",
        "bank_transaction_id",
        "payment_reference",
    )

    autocomplete_fields = ("settlement", "farmer", "crop")
    readonly_fields = ("created_at",)
    date_hierarchy = "created_at"
    ordering = ("-id",)

    actions = [mark_as_paid]

    inlines = [FarmerPaymentInline]

    @admin.display(description="Settlement date", ordering="settlement__settlement_date")
    def settlement_date(self, obj):
        return obj.settlement.settlement_date if obj.settlement else "-"

    # ✅ Balance column
    @admin.display(description="Balance")
    def balance_display(self, obj):
        return obj.amount_payable - obj.paid_amount

    # ✅ Colored status
    @admin.display(description="Status", ordering="is_paid")
    def status_display(self, obj):
        if obj.is_paid:
            return format_html('<span style="color:green;">PAID</span>')
        return format_html('<span style="color:red;">PENDING</span>')


# =====================================================
# 🔹 TRADER SETTLEMENT ADMIN
# =====================================================

class TraderPaymentAllocationInline(admin.TabularInline):
    """Payments from the trader that were put against this sale line (or, on a payment, the lines it paid)."""
    model = TraderPaymentAllocation
    extra = 0
    readonly_fields = ("created_at",)
    autocomplete_fields = ("payment", "trader_settlement")


@admin.register(TraderSettlement)
class TraderSettlementAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "settlement",
        "trader",
        "variety",
        "grade",
        "quantity_sold",
        "price_per_kg",
        "total_amount",
        "paid_amount",
        "is_paid",
    )
    list_select_related = ("settlement__crop", "settlement__sunvalley", "trader", "variety")
    search_fields = ("trader__name", "trader__phone_number", "settlement__crop__name")
    list_filter = ("is_paid", "settlement__sunvalley", "settlement__settlement_date")
    autocomplete_fields = ("settlement", "trader", "variety")
    ordering = ("-id",)
    inlines = [TraderPaymentAllocationInline]


# =====================================================
# 🔹 BANK SETTLEMENT ITEM INLINE
# =====================================================

class BankSettlementItemInline(admin.TabularInline):
    model = BankSettlementItem
    extra = 0
    readonly_fields = (
        "farmer_settlement",
        "amount",
        "bank_transaction_id",
        "cleared"
    )


# =====================================================
# 🔹 BANK BATCH ADMIN
# =====================================================

@admin.register(BankSettlementBatch)
class BankSettlementBatchAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "batch_name",
        "sunvalley",
        "total_amount",
        "status",
        "created_by",
        "created_at"
    )
    list_select_related = ("sunvalley", "created_by")

    list_filter = ("status", "sunvalley", "created_at")

    search_fields = ("batch_name",)
    autocomplete_fields = ("sunvalley", "created_by")
    readonly_fields = ("created_at",)
    date_hierarchy = "created_at"
    ordering = ("-created_at",)

    inlines = [BankSettlementItemInline]


@admin.register(BankSettlementItem)
class BankSettlementItemAdmin(admin.ModelAdmin):
    list_display = ("id", "batch", "farmer_name", "farmer_settlement", "amount", "bank_transaction_id", "cleared")
    list_select_related = ("batch", "farmer_settlement__farmer")
    list_filter = ("cleared", "batch__status", "batch__sunvalley")
    search_fields = ("batch__batch_name", "farmer_settlement__farmer__name", "farmer_settlement__farmer__phone_number", "bank_transaction_id")
    autocomplete_fields = ("batch", "farmer_settlement")
    ordering = ("-id",)

    @admin.display(description="Farmer", ordering="farmer_settlement__farmer__name")
    def farmer_name(self, obj):
        return obj.farmer_settlement.farmer.name if obj.farmer_settlement and obj.farmer_settlement.farmer else "-"


# =====================================================
# 🔹 FARMER PAYMENT ADMIN
# =====================================================

@admin.register(FarmerPayment)
class FarmerPaymentAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "farmer_name",
        "farmer_settlement",
        "amount",
        "payment_method",
        "payment_reference",
        "bank_transaction_id",
        "paid_date",
        "created_at"
    )
    list_select_related = ("farmer_settlement__farmer",)

    list_filter = ("payment_method", "paid_date")

    search_fields = (
        "farmer_settlement__farmer__name",
        "farmer_settlement__farmer__phone_number",
        "bank_transaction_id",
        "payment_reference",
    )

    autocomplete_fields = ("farmer_settlement",)
    readonly_fields = ("created_at",)
    date_hierarchy = "paid_date"
    ordering = ("-paid_date", "-id")

    @admin.display(description="Farmer", ordering="farmer_settlement__farmer__name")
    def farmer_name(self, obj):
        return obj.farmer_settlement.farmer.name if obj.farmer_settlement and obj.farmer_settlement.farmer else "-"


# =====================================================
# 🔹 TRADER PAYMENT ADMIN (trader → SunValley)
# =====================================================

@admin.register(TraderPayment)
class TraderPaymentAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "sunvalley",
        "trader",
        "amount",
        "payment_method",
        "payment_reference",
        "bank_transaction_id",
        "paid_date",
        "settlement",
        "created_by",
        "created_at",
    )
    list_select_related = ("sunvalley", "trader", "settlement", "created_by")
    list_filter = ("sunvalley", "payment_method", "paid_date")
    search_fields = ("trader__name", "trader__phone_number", "payment_reference", "bank_transaction_id")
    autocomplete_fields = ("sunvalley", "trader", "settlement", "created_by")
    readonly_fields = ("created_at",)
    date_hierarchy = "paid_date"
    ordering = ("-paid_date", "-id")
    inlines = [TraderPaymentAllocationInline]

    def save_model(self, request, obj, form, change):
        if not change and obj.created_by_id is None:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(TraderPaymentAllocation)
class TraderPaymentAllocationAdmin(admin.ModelAdmin):
    list_display = ("id", "payment", "trader_settlement", "amount", "created_at")
    list_select_related = ("payment__trader", "trader_settlement")
    search_fields = ("payment__trader__name", "payment__trader__phone_number", "payment__payment_reference")
    list_filter = ("created_at",)
    autocomplete_fields = ("payment", "trader_settlement")
    readonly_fields = ("created_at",)
    date_hierarchy = "created_at"
    ordering = ("-id",)
