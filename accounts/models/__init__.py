"""
All accounts models. Import them from here (`from accounts.models import CustomUser`),
never from the submodules, so the layout can change without touching other apps.
"""
from .farmer import FarmerBankDetails, FarmerProfile
from .security import PhoneOTP, TrustedDevice
from .user import CustomUser, UserManager

__all__ = [
    "CustomUser",
    "UserManager",
    "FarmerProfile",
    "FarmerBankDetails",
    "PhoneOTP",
    "TrustedDevice",
]
