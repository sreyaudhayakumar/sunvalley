"""
accounts URLs. Mounted at /api/v1/accounts/ in sunvalley_project/urls.py.
"""
from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView, TokenVerifyView

from . import views

urlpatterns = [
    # Self sign-up (4-digit OTP)
    path("signup/manager/", views.ManagerSignUpView.as_view(), name="signup"),
    path("signup/manager/verify/", views.VerifyOTPForManagerSignUpView.as_view(), name="signup-verify"),

    # MPIN login / logout, JWT refresh
    path("login/", views.LoginAPIView.as_view(), name="login"),
    path("logout/", views.LogoutView.as_view(), name="logout"),
    path("token/refresh/", TokenRefreshView.as_view(), name="token-refresh"),
    path("token/verify/", TokenVerifyView.as_view(), name="token-verify"),
    path("update-fcm-token/", views.UpdateFCMTokenView.as_view(), name="update_fcm_token"),
    path("language/", views.LanguageView.as_view(), name="language"),

    # Forgot MPIN
    path("otp/request-password/", views.RequestOTPForPasswordResetView.as_view(), name="mpin-reset-otp-request"),
    path("otp/verify-password/", views.VerifyOTPForPasswordResetView.as_view(), name="mpin-reset-otp-verify"),
    path("reset-password/", views.ResetPasswordAfterOTPVerificationView.as_view(), name="mpin-reset"),
    path("resend-otp/", views.ResendOTPView.as_view(), name="resend-otp"),

    # Change phone number
    path("change-phone/request-otp/", views.RequestPhoneChangeOTPView.as_view(), name="request-phone-change-otp"),
    path("change-phone/verify/", views.VerifyPhoneChangeOTPView.as_view(), name="verify-phone-change-otp"),

    # Farmer profile (also used by secretary / organization admin with X-FARMER-ID)
    path("manager/profile/", views.FarmerProfileUpdateView.as_view(), name="manager-profile"),

    # Farmer login: trusted phone + optional MPIN / pattern
    path("farmer/otp/request/", views.FarmerOTPRequestView.as_view(), name="farmer-otp-request"),
    path("farmer/otp/verify/", views.FarmerOTPVerifyView.as_view(), name="farmer-otp-verify"),
    path("farmer/login-method/", views.FarmerLoginMethodView.as_view(), name="farmer-login-method"),
    path("farmer/login-status/", views.FarmerLoginStatusView.as_view(), name="farmer-login-status"),
    path("farmer/login/", views.FarmerLoginView.as_view(), name="farmer-login"),
    path("farmer/devices/<int:pk>/", views.FarmerDeviceRevokeView.as_view(), name="farmer-device-revoke"),
]
