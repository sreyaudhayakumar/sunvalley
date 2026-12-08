"""
SunValley local names in Malayalam, Tamil and Hindi script.

The secretary types a local name in Manglish (Malayalam in English letters, e.g. "kappa",
"vennda"). In the Malayalam app it must show as കപ്പ / വെണ്ട, so when a list crop is created or
its local name changes, Gemini writes it in each script and the result is saved in
local_name_ml / local_name_ta / local_name_hi. A value sent by hand (a correction) is kept.

Gemini problems never stop a save: the columns stay empty, the app then shows the master crop's
translated name, and `manage.py local_name_translations fill` tries again later.
"""
import json
import logging

import threading

import requests
from django.conf import settings
from django.db import connection, transaction

from crops.models.translated import TRANSLATED_LANGUAGES

logger = logging.getLogger(__name__)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
TIMEOUT_SECONDS = 30
SCRIPT_FIELDS = {lang: f"local_name_{lang}" for lang in TRANSLATED_LANGUAGES}

PROMPT = """You convert Kerala crop names typed in Manglish (Malayalam written in English letters)
into native scripts, for farmers in Kerala.
Name: "{name}"
1. "ml": the name in Malayalam script, as a Kerala farmer writes it (e.g. "kappa" -> "കപ്പ",
   "vennda" -> "വെണ്ട", "nendran" -> "നേന്ത്രൻ", "watermelon" -> "തണ്ണിമത്തൻ"). Fix obvious typing
   mistakes ("nandren" -> "നേന്ത്രൻ"). Keep numbers and grade words as they are ("banana 3" -> "വാഴ 3").
2. "ta" and "hi": the same name in Tamil and Hindi script (the common name in that language when
   there is one, otherwise the Malayalam name written in that script).
Answer only JSON: {{"ml": "...", "ta": "...", "hi": "..."}}"""


def _call_gemini(name):
    """The raw Gemini answer text. Raises on any HTTP / network error."""
    response = requests.post(
        GEMINI_URL.format(model=settings.LOCAL_NAME_SCRIPTS_MODEL),
        headers={"x-goog-api-key": settings.GEMINI_API_KEY or ""},
        json={
            "contents": [{"parts": [{"text": PROMPT.format(name=name)}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0,
                "thinkingConfig": {"thinkingLevel": "low"},  # a short answer: no long thinking
            },
        },
        timeout=TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.json()["candidates"][0]["content"]["parts"][0]["text"]


def manglish_to_scripts(name):
    """{"ml": "കപ്പ", "ta": "...", "hi": "..."} for a Manglish name; {} when off or on any error."""
    name = (name or "").strip()
    if not name or not settings.LOCAL_NAME_SCRIPTS_ENABLED or not settings.GEMINI_API_KEY:
        return {}
    try:
        answer = json.loads(_call_gemini(name))
    except Exception:  # network, quota, bad JSON: never stop the save
        logger.warning("Local name scripts: Gemini failed for %r", name, exc_info=True)
        return {}
    if not isinstance(answer, dict):
        return {}
    return {
        lang: str(answer[lang]).strip()[:255]
        for lang in TRANSLATED_LANGUAGES
        if isinstance(answer.get(lang), str) and answer[lang].strip()
    }


def fill_local_name_scripts(sunvalley_crop, keep=(), scripts=None):
    """
    Fill the empty script columns from the typed local name and save them. `keep`: languages not
    to touch. `scripts`: an answer already fetched for this name (else Gemini is asked).
    Returns the languages filled ([] when there is no local name or Gemini failed).
    """
    languages = [
        lang for lang in TRANSLATED_LANGUAGES
        if lang not in keep and not getattr(sunvalley_crop, SCRIPT_FIELDS[lang])
    ]
    if not languages or not sunvalley_crop.local_name.strip():
        return []
    if scripts is None:
        scripts = manglish_to_scripts(sunvalley_crop.local_name)
    filled = [lang for lang in languages if scripts.get(lang)]
    for lang in filled:
        setattr(sunvalley_crop, SCRIPT_FIELDS[lang], scripts[lang])
    if filled and sunvalley_crop.pk:
        sunvalley_crop.save(update_fields=[SCRIPT_FIELDS[lang] for lang in filled])
    return filled


def local_name_saved(sunvalley_crop, keep=()):
    """
    Call after a list crop is created or its local name changed. The old scripts belong to the
    old name, so they are cleared now (the app shows the master crop's translated name for a
    moment); Gemini fills them in the background after the save commits, so the secretary never
    waits for it. `keep`: languages the secretary / admin typed by hand in this save.
    """
    stale = [lang for lang in TRANSLATED_LANGUAGES if lang not in keep and getattr(sunvalley_crop, SCRIPT_FIELDS[lang])]
    for lang in stale:
        setattr(sunvalley_crop, SCRIPT_FIELDS[lang], "")
    if stale:
        sunvalley_crop.save(update_fields=[SCRIPT_FIELDS[lang] for lang in stale])
    if not settings.LOCAL_NAME_SCRIPTS_ENABLED or not sunvalley_crop.local_name.strip():
        return
    pk, name, keep = sunvalley_crop.pk, sunvalley_crop.local_name, tuple(keep)
    transaction.on_commit(lambda: threading.Thread(target=_fill_in_background, args=(pk, name, keep), daemon=True).start())


def _fill_in_background(pk, name, keep):
    from sunvalley_secretary.models import SunValleyCrop

    try:
        sunvalley_crop = SunValleyCrop.objects.filter(pk=pk).first()
        # renamed again meanwhile: that save started its own fill
        if sunvalley_crop is not None and sunvalley_crop.local_name == name:
            fill_local_name_scripts(sunvalley_crop, keep=keep)
    except Exception:
        logger.exception("Local name scripts: background fill failed for list crop %s", pk)
    finally:
        connection.close()


def local_name_form_saved(form):
    """Admin: after a list crop form (or inline row) is saved, convert a new / changed local name.
    Script boxes the admin filled by hand in the same save are kept."""
    if form.instance.pk is None or "local_name" not in form.changed_data:
        return
    keep = [lang for lang, field in SCRIPT_FIELDS.items() if field in form.changed_data and form.cleaned_data.get(field)]
    local_name_saved(form.instance, keep=keep)


def local_name_formset_saved(formset):
    for form in formset.forms:
        if form.has_changed() and not (formset.can_delete and formset._should_delete_form(form)):
            local_name_form_saved(form)
