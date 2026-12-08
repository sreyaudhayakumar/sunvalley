from django.utils import translation
from django.utils.translation import gettext as _
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.services.i18n import available_languages, has_explicit_language, normalize_language, user_language

from .base import error_response


class LanguageView(APIView):
    """
    The logged-in user's app language.

      GET   accounts/language/                    -> {"language": "ml", "available": [{"code", "name"}, ...]}
      PATCH accounts/language/  {"language": "ml"} -> saves it; 400 for an unknown code.

    The saved language is used for notifications. API answers follow the `language` header of
    each request (English without it), so the app sends that header on every request.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({"language": user_language(request.user), "available": available_languages()})

    def patch(self, request):
        code = normalize_language(request.data.get("language"))
        if code is None:
            return error_response(_("Choose one of these languages: %(codes)s.") % {
                "codes": ", ".join(lang["code"] for lang in available_languages())
            })
        user = request.user
        if user.preferred_language != code:
            user.preferred_language = code
            user.save(update_fields=["preferred_language"])
        # Answer in the language just chosen, unless the app asked for another one in the header.
        if not has_explicit_language(request):
            translation.activate(code)
        return Response(
            {"message": _("Language saved."), "language": code, "available": available_languages()},
            status=status.HTTP_200_OK,
        )

    put = patch
