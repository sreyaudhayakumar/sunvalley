"""
Backwards-compatible import for sunvalley/secretary.py until the sunvalley app is cleaned up.
New code: `from accounts.validators import normalize_indian_mobile`.
"""
from .validators import normalize_indian_mobile as normalize_phone

__all__ = ["normalize_phone"]
