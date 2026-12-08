"""
Language helpers.

The API answers in the language of the request's `language` header; without it, in English
(see accounts.middleware). The saved `preferred_language` is only for notifications.
Notifications are written in the *recipient's* saved language when they are created, because
a push has no request: wrap the text in `with for_user(recipient): ...`.
"""
from contextlib import contextmanager

from django.conf import settings
from django.utils import translation

DEFAULT_LANGUAGE = "en"

# How each language names itself, for the app's language picker.
NATIVE_NAMES = {"en": "English", "ml": "മലയാളം", "ta": "தமிழ்", "hi": "हिन्दी"}


def language_codes():
    return [code for code, _name in settings.LANGUAGES]


def available_languages():
    return [
        {"code": code, "name": name, "native_name": NATIVE_NAMES.get(code, name)}
        for code, name in settings.LANGUAGES
    ]


def normalize_language(value):
    """'ml', 'ML', 'ml-IN' -> 'ml'. None for an empty or unknown value."""
    if not value:
        return None
    code = str(value).strip().lower().replace("_", "-").split("-")[0]
    return code if code in language_codes() else None


def has_explicit_language(request):
    """True when the app chose a language for this request with the `language` header.
    (Accept-Language does not count: phones send it on their own with the phone's language.)"""
    return bool(normalize_language(request.META.get("HTTP_LANGUAGE")))


def user_language(user):
    return normalize_language(getattr(user, "preferred_language", None)) or DEFAULT_LANGUAGE


@contextmanager
def for_user(user):
    """Translate text inside the block into the user's saved language."""
    with translation.override(user_language(user)):
        yield
