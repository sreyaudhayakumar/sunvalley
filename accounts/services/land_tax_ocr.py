"""
Read the thandaper and survey numbers from a Kerala land tax receipt (PDF or image).

Settings (or environment variables) used:
    TESSERACT_CMD  path to tesseract.exe on Windows; leave unset on Linux
    POPPLER_PATH   path to poppler's bin folder on Windows; leave unset on Linux
"""
import os
import re
import tempfile

from django.conf import settings
from django.utils.translation import gettext as _

OCR_LANGUAGES = "mal+eng"
PDF_EXTENSIONS = (".pdf",)
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png")

THANDAPER_MALAYALAM_RE = re.compile(r"തണ്ടപ്പേര്‍ നമ്പര്‍\s*[:\-]?\s*(\d{3,6})")
THANDAPER_ENGLISH_RE = re.compile(r"Thandaper\s*No[:\-]?\s*(\d{3,6})", re.IGNORECASE)
SURVEY_NUMBER_RE = re.compile(r"(\d{3}/\d{1,2})")


class UnsupportedReceiptType(ValueError):
    pass


def _setting(name):
    return getattr(settings, name, None) or os.getenv(name)


def parse_land_tax_fields(text):
    match = THANDAPER_MALAYALAM_RE.search(text) or THANDAPER_ENGLISH_RE.search(text)
    return {
        "thandaper_number": match.group(1) if match else "",
        "survey_number": ", ".join(sorted(set(SURVEY_NUMBER_RE.findall(text)))),
    }


def _ocr_pdf(uploaded_file, pytesseract):
    from pdf2image import convert_from_path

    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
        for chunk in uploaded_file.chunks():
            tmp.write(chunk)
        pdf_path = tmp.name
    try:
        pages = convert_from_path(pdf_path, poppler_path=_setting("POPPLER_PATH"))
        return "".join(pytesseract.image_to_string(page, lang=OCR_LANGUAGES) for page in pages)
    finally:
        os.remove(pdf_path)


def _ocr_image(uploaded_file, pytesseract):
    from PIL import Image

    return pytesseract.image_to_string(Image.open(uploaded_file), lang=OCR_LANGUAGES)


def extract_land_tax_data(uploaded_file):
    """Return {"thandaper_number", "survey_number"}. Raises UnsupportedReceiptType for other files."""
    import pytesseract  # imported lazily: heavy, and only needed when a receipt is uploaded

    tesseract_cmd = _setting("TESSERACT_CMD")
    if tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd

    file_name = uploaded_file.name.lower()
    if file_name.endswith(PDF_EXTENSIONS):
        text = _ocr_pdf(uploaded_file, pytesseract)
    elif file_name.endswith(IMAGE_EXTENSIONS):
        text = _ocr_image(uploaded_file, pytesseract)
    else:
        raise UnsupportedReceiptType(_("Unsupported file type. Upload a PDF or Image."))

    if hasattr(uploaded_file, "seek"):
        uploaded_file.seek(0)  # the file is saved to storage after OCR
    return parse_land_tax_fields(text)
