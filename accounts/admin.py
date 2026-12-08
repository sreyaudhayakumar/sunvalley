from django import forms
from django.contrib import admin

from .models import CustomUser, FarmerBankDetails, FarmerProfile, PhoneOTP, TrustedDevice


class CustomUserForm(forms.ModelForm):
    """The stored password hash is never edited; type a new password to set it (hashed on save)."""

    new_password = forms.CharField(
        required=False,
        widget=forms.PasswordInput(render_value=False),
        help_text="Leave empty to keep the current password.",
    )

    class Meta:
        model = CustomUser
        exclude = ("password",)


@admin.register(CustomUser)
class CustomUserAdmin(admin.ModelAdmin):
    form = CustomUserForm
    list_display = (
        "id",
        "phone_number",
        "name",
        "user_type",
        "organization",
        "login_method",
        "needs_onboarding",
        "is_verified",
        "is_staff",
        "is_active",
        "otp",
        "otp_created_at",
        "created_at",
    )
    list_select_related = ("organization",)
    search_fields = ("phone_number", "name", "email")
    list_filter = ("user_type", "organization", "needs_onboarding", "login_method", "is_verified", "is_staff", "is_active")
    # Secrets are never editable here. The legacy OTP (signup / MPIN reset / phone change)
    # is shown so admins can see the last code sent; farmer-login OTPs are hashed (PhoneOTP).
    readonly_fields = ("otp", "otp_created_at", "pattern_hash", "last_login", "created_at", "updated_at")
    autocomplete_fields = ("organization", "registered_by")
    filter_horizontal = ("groups", "user_permissions")
    date_hierarchy = "created_at"
    ordering = ("-created_at",)

    def save_model(self, request, obj, form, change):
        password = form.cleaned_data.get("new_password")
        if password:
            obj.set_password(password)
        elif not change and not obj.password:
            obj.set_unusable_password()
        super().save_model(request, obj, form, change)


@admin.register(PhoneOTP)
class PhoneOTPAdmin(admin.ModelAdmin):
    """Farmer-login OTPs sent. The code itself is stored hashed, so only its status is shown."""

    list_display = ("id", "phone_number", "purpose", "created_at", "expires_at", "attempts", "consumed")
    list_filter = ("purpose", "consumed")
    search_fields = ("phone_number",)
    exclude = ("code_hash",)
    readonly_fields = ("phone_number", "purpose", "created_at", "expires_at", "attempts", "consumed")
    date_hierarchy = "created_at"
    ordering = ("-created_at",)

    def has_add_permission(self, request):
        return False


class FarmerBankDetailsInline(admin.StackedInline):
    model = FarmerBankDetails
    extra = 0
    max_num = 1
    readonly_fields = ("created_at", "updated_at")


@admin.register(FarmerProfile)
class FarmerProfileAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "farmer_name",
        "user",
        "sunvalley",
        "state",
        "district",
        "city",
        "age",
        "gender",
        "agristack_id",
        "pincode",
        "thandaper_number",
        "survey_number",
    )
    search_fields = ("user__name", "user__phone_number", "aadhar_number", "agristack_id", "pincode")
    list_filter = ("sunvalley", "state", "district", "gender")
    readonly_fields = ("age", "thandaper_number", "survey_number")
    autocomplete_fields = ("user", "sunvalley")
    list_select_related = ("user", "sunvalley")
    inlines = [FarmerBankDetailsInline]
    ordering = ("-id",)

    @admin.display(description="Farmer Name", ordering="user__name")
    def farmer_name(self, obj):
        return obj.user.name if obj.user else "-"


@admin.register(FarmerBankDetails)
class FarmerBankDetailsAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "farmer_name",
        "farmer_phone",
        "account_holder_name",
        "bank_name",
        "branch_name",
        "account_number",
        "ifsc_code",
        "updated_at",
    )
    list_select_related = ("farmer_profile__user", "farmer_profile__sunvalley")
    search_fields = (
        "farmer_profile__user__name",
        "farmer_profile__user__phone_number",
        "account_holder_name",
        "account_number",
        "ifsc_code",
        "bank_name",
    )
    list_filter = ("farmer_profile__sunvalley", "bank_name")
    autocomplete_fields = ("farmer_profile",)
    readonly_fields = ("created_at", "updated_at")
    ordering = ("-id",)

    @admin.display(description="Farmer", ordering="farmer_profile__user__name")
    def farmer_name(self, obj):
        return obj.farmer_profile.user.name if obj.farmer_profile and obj.farmer_profile.user else "-"

    @admin.display(description="Phone", ordering="farmer_profile__user__phone_number")
    def farmer_phone(self, obj):
        return obj.farmer_profile.user.phone_number if obj.farmer_profile and obj.farmer_profile.user else "-"


@admin.register(TrustedDevice)
class TrustedDeviceAdmin(admin.ModelAdmin):
    list_display = ("user", "name", "device_id", "created_at", "last_used_at", "revoked")
    list_filter = ("revoked",)
    search_fields = ("user__phone_number", "user__name", "device_id")
    exclude = ("token_hash",)
    readonly_fields = ("user", "device_id", "created_at", "last_used_at")
    list_select_related = ("user",)
    ordering = ("-created_at",)
