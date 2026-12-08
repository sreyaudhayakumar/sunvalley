"""
Serializers grouped by concern. Other apps can keep importing from
`accounts.serializers` (for example `from accounts.serializers import UserSerializer`).
"""
from .bank_serializers import FarmerBankDetailsSerializer
from .farmer_serializers import FarmerProfileSerializer
from .login_serializers import (
    FarmerLoginSerializer,
    FarmerLoginStatusSerializer,
    FarmerPhoneSerializer,
    LoginSerializer,
    PatternField,
    SetLoginLockSerializer,
)
from .otp_serializers import (
    FarmerOTPVerifySerializer,
    RequestOTPForResetPasswordSerializer,
    RequestPhoneChangeOTPSerializer,
    VerifyPhoneChangeOTPSerializer,
)
from .registration_serializers import ManagerSignUpSerializer
from .user_serializers import CustomUserSerializer, UserSerializer

__all__ = [
    "CustomUserSerializer",
    "FarmerBankDetailsSerializer",
    "FarmerLoginSerializer",
    "FarmerLoginStatusSerializer",
    "FarmerOTPVerifySerializer",
    "FarmerPhoneSerializer",
    "FarmerProfileSerializer",
    "LoginSerializer",
    "ManagerSignUpSerializer",
    "PatternField",
    "RequestOTPForResetPasswordSerializer",
    "RequestPhoneChangeOTPSerializer",
    "SetLoginLockSerializer",
    "UserSerializer",
    "VerifyPhoneChangeOTPSerializer",
]
