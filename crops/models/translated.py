"""
Translated copies of crop and plan text (Malayalam, Tamil, Hindi).

A translated field `x` has extra columns `x_ml`, `x_ta`, `x_hi`. The original field always
keeps the English text, so code that checks or copies names (e.g. booking_rules.is_banana)
works the same in every language. Only API answers use `translated(obj, "x")`: the column
for the active language, or the English text when that column is empty.
"""
from django.utils import translation

TRANSLATED_LANGUAGES = ("ml", "ta", "hi")


def translated(obj, field):
    language = (translation.get_language() or "en").split("-")[0]
    if language in TRANSLATED_LANGUAGES:
        value = getattr(obj, f"{field}_{language}", None)
        if value:
            return value
    return getattr(obj, field)
