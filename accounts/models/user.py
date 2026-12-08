"""The platform user (farmers, secretaries, managers, admins) and its manager."""
from datetime import timedelta

from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone

# Legacy 4-digit OTPs stored on the user row stay valid for this long.
LEGACY_OTP_TTL = timedelta(minutes=10)


class UserManager(BaseUserManager):
    def create_user(self, phone_number, password=None, **extra_fields):
        if not phone_number:
            raise ValueError("Phone number must be provided.")
        if not password:
            raise ValueError("MPIN must be provided.")

        user = self.model(phone_number=phone_number, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, phone_number, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)

        if not extra_fields.get("is_staff"):
            raise ValueError("Superuser must have is_staff=True.")
        if not extra_fields.get("is_superuser"):
            raise ValueError("Superuser must have is_superuser=True.")

        return self.create_user(phone_number, password=password, **extra_fields)


class CustomUser(AbstractBaseUser, PermissionsMixin):
    # ---- Roles -------------------------------------------------------------
    FARMER = "farmer"
    CROP_CLINIC_ADMIN = "crop_clinic_admin"
    SUNVALLEY_ADMIN = "sunvalley_admin"  # the SunValley "secretary"
    ORGANIZATION_ADMIN = "organization_admin"
    DEPUTY_MANAGER = "deputy_manager"

    USER_TYPE_CHOICES = (
        (FARMER, "Farmer"),
        (CROP_CLINIC_ADMIN, "Crop Clinic Admin"),
        (SUNVALLEY_ADMIN, "SunValley Admin"),
        (ORGANIZATION_ADMIN, "Organization Admin"),
        (DEPUTY_MANAGER, "Deputy Manager"),
    )

    # ---- Farmer login lock (what a trusted phone must still enter) ---------
    LOGIN_MPIN = "mpin"
    LOGIN_PATTERN = "pattern"
    LOGIN_NONE = "none"

    LOGIN_METHOD_CHOICES = (
        (LOGIN_MPIN, "MPIN"),
        (LOGIN_PATTERN, "Pattern"),
        (LOGIN_NONE, "No lock (trusted phone only)"),
    )

    # ---- Identity ----------------------------------------------------------
    user_type = models.CharField(max_length=30, choices=USER_TYPE_CHOICES)
    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="farmers",
    )
    name = models.CharField(max_length=255)
    email = models.EmailField(unique=True, blank=True, null=True)
    phone_number = models.CharField(max_length=15, unique=True, blank=True, null=True)
    unverified_phone_number = models.CharField(max_length=15, blank=True, null=True)
    fcm_token = models.CharField(
        max_length=255, null=True, blank=True, help_text="Firebase Cloud Messaging token"
    )
    # Language for notifications (pushes have no request). API answers follow the `language`
    # header instead, English without it. Codes match settings.LANGUAGES.
    LANGUAGE_CHOICES = (
        ("en", "English"),
        ("ml", "Malayalam"),
        ("ta", "Tamil"),
        ("hi", "Hindi"),
    )
    preferred_language = models.CharField(max_length=5, choices=LANGUAGE_CHOICES, default="en")

    # ---- Legacy OTP (signup / MPIN reset / phone change) -------------------
    otp = models.CharField(max_length=6, null=True, blank=True)
    otp_created_at = models.DateTimeField(null=True, blank=True)

    # ---- Status ------------------------------------------------------------
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_verified = models.BooleanField(default=False)
    is_staff = models.BooleanField(default=False)
    is_superuser = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    # ---- Farmer login (trusted phone + optional MPIN / pattern) ------------
    login_method = models.CharField(
        max_length=10,
        choices=LOGIN_METHOD_CHOICES,
        null=True,
        blank=True,
        help_text="NULL = not chosen yet. Legacy farmers with an existing MPIN count as MPIN.",
    )
    pattern_hash = models.CharField(max_length=128, null=True, blank=True)
    needs_onboarding = models.BooleanField(
        default=False,
        help_text="True for farmers registered by a secretary who have not done the first OTP login yet.",
    )
    login_setup_expires_at = models.DateTimeField(null=True, blank=True)
    registered_by = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="registered_farmers",
    )

    USERNAME_FIELD = "phone_number"
    REQUIRED_FIELDS = ["email", "name", "user_type"]

    objects = UserManager()

    def __str__(self):
        return str(self.phone_number) if self.phone_number else f"User {self.id}"

    # ---- Pattern lock ------------------------------------------------------
    @staticmethod
    def _pattern_to_string(pattern):
        return "-".join(str(node) for node in pattern)

    def set_pattern(self, pattern):
        """`pattern` is the list of dots (0-8) in the order they were drawn."""
        self.pattern_hash = make_password(self._pattern_to_string(pattern))

    def check_pattern(self, pattern):
        if not self.pattern_hash or not pattern:
            return False
        return check_password(self._pattern_to_string(pattern), self.pattern_hash)

    @property
    def effective_lock(self):
        """What a trusted phone must enter: mpin, pattern or none."""
        if self.login_method:
            return self.login_method
        return self.LOGIN_MPIN if self.has_usable_password() else self.LOGIN_NONE

    @property
    def needs_login_setup(self):
        """True until the farmer picks MPIN, pattern or "skip" once. Legacy farmers already have an MPIN."""
        return self.login_method is None and not self.has_usable_password()

    # ---- Legacy OTP --------------------------------------------------------
    def set_legacy_otp(self, code):
        self.otp = code
        self.otp_created_at = timezone.now()

    def clear_legacy_otp(self):
        self.otp = None
        self.otp_created_at = None

    def is_otp_valid(self):
        if not self.otp_created_at:
            return False
        return timezone.now() <= self.otp_created_at + LEGACY_OTP_TTL
