"""
Answer language: the `language` header (e.g. `language: ml`), else English.

Accept-Language is not used: phones and browsers send it on their own with the phone's language,
so it is not the user's choice. The user's saved language is only for notifications.
Must come right after LocaleMiddleware (it replaces the language picked there).
"""
from django.utils import translation

from accounts.services.i18n import DEFAULT_LANGUAGE, normalize_language


class LanguageHeaderMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        code = normalize_language(request.META.get("HTTP_LANGUAGE")) or DEFAULT_LANGUAGE
        translation.activate(code)
        request.LANGUAGE_CODE = code
        response = self.get_response(request)
        # The answer's language.
        # LocaleMiddleware only fills Content-Language when it is not set yet.
        response.headers.setdefault("Content-Language", translation.get_language())
        # Do not leave this request's language switched on for whatever the thread runs next.
        translation.deactivate()
        return response
