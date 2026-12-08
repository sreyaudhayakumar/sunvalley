from .farmer_login_views import (
    FarmerDeviceRevokeView,
    FarmerLoginMethodView,
    FarmerLoginStatusView,
    FarmerLoginView,
    FarmerOTPRequestView,
    FarmerOTPVerifyView,
)
from .language_views import LanguageView
from .login_views import LoginAPIView, LogoutView, UpdateFCMTokenView
from .password_views import (
    RequestOTPForPasswordResetView,
    ResendOTPView,
    ResetPasswordAfterOTPVerificationView,
    VerifyOTPForPasswordResetView,
)
from .phone_change_views import RequestPhoneChangeOTPView, VerifyPhoneChangeOTPView
from .profile_views import FarmerProfileUpdateView
from .registration_views import ManagerSignUpView, VerifyOTPForManagerSignUpView

__all__ = [
    "FarmerDeviceRevokeView",
    "FarmerLoginMethodView",
    "FarmerLoginStatusView",
    "FarmerLoginView",
    "FarmerOTPRequestView",
    "FarmerOTPVerifyView",
    "FarmerProfileUpdateView",
    "LanguageView",
    "LoginAPIView",
    "LogoutView",
    "ManagerSignUpView",
    "RequestOTPForPasswordResetView",
    "RequestPhoneChangeOTPView",
    "ResendOTPView",
    "ResetPasswordAfterOTPVerificationView",
    "UpdateFCMTokenView",
    "VerifyOTPForManagerSignUpView",
    "VerifyOTPForPasswordResetView",
    "VerifyPhoneChangeOTPView",
]
