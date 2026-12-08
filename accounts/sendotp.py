"""
Backwards-compatible import in case another app calls send_otp_to_phone().
New code: `from accounts.services.otp_service import send_legacy_otp`.
"""
from .services.otp_service import send_legacy_otp as send_otp_to_phone

__all__ = ["send_otp_to_phone"]
