"""
Business logic for the accounts app. Views stay thin: they validate input with a
serializer, call a service function, and turn the result into a response.

    sms_service             send OTP SMS (2factor.in)
    otp_service             legacy 4-digit OTP and hashed 4-digit farmer-login OTP
    authentication_service  tokens, MPIN reset rules, farmer login lock
    device_service          trusted phones
    login_guard             per-phone lockout after failed logins
    farmer_context          get_effective_farmer() (X-FARMER-ID handling)
    profile_service         farmer profile updates
    land_tax_ocr            land tax receipt OCR
"""
