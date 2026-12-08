"""
Multipart parser that turns iPhone photos (HEIC / HEIF) into JPEG as the upload arrives.

iPhones save photos as HEIC. Pillow cannot read HEIC on its own, so ImageField validation, the
land-tax OCR and Android / web apps would all fail on them. Converting here means every API
endpoint receives a normal .jpg, for Android and iOS alike, with no change in the views.

Needs the `pillow-heif` package. Without it (or for a file that cannot be read) the upload is
left exactly as sent and a warning is logged, so an upload never fails because of this step.
Used for all DRF views through REST_FRAMEWORK["DEFAULT_PARSER_CLASSES"].
"""
import io
import logging
import os

from django.core.files.uploadedfile import InMemoryUploadedFile
from rest_framework import parsers

logger = logging.getLogger(__name__)

HEIC_EXTENSIONS = (".heic", ".heif")
HEIC_CONTENT_TYPES = ("image/heic", "image/heif", "image/heic-sequence", "image/heif-sequence")
# ISO-BMFF "ftyp" brands used by HEIC / HEIF files (bytes 8-12 of the file)
HEIC_BRANDS = (b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1")
JPEG_QUALITY = 90

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
    HEIF_SUPPORT = True
except ImportError:  # pragma: no cover - depends on the environment
    HEIF_SUPPORT = False


def is_heic(uploaded):
    name = (getattr(uploaded, "name", "") or "").lower()
    content_type = (getattr(uploaded, "content_type", "") or "").lower()
    if name.endswith(HEIC_EXTENSIONS) or content_type in HEIC_CONTENT_TYPES:
        return True
    try:  # some apps send a HEIC photo named .jpg: look at the file header
        position = uploaded.tell()
        uploaded.seek(0)
        head = uploaded.read(12)
        uploaded.seek(position)
    except (AttributeError, OSError, ValueError):
        return False
    return len(head) >= 12 and head[4:8] == b"ftyp" and head[8:12] in HEIC_BRANDS


def heic_to_jpeg(uploaded):
    """The HEIC upload as an in-memory JPEG file (<same name>.jpg), upright, or None if unreadable."""
    from PIL import Image, ImageOps

    try:
        uploaded.seek(0)
        with Image.open(uploaded) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=JPEG_QUALITY)
    except Exception:
        logger.warning("Could not convert HEIC upload %r to JPEG; keeping it as sent", uploaded.name, exc_info=True)
        uploaded.seek(0)
        return None
    size = buffer.tell()
    buffer.seek(0)
    name = os.path.splitext(os.path.basename(uploaded.name or "photo"))[0] + ".jpg"
    return InMemoryUploadedFile(
        buffer, getattr(uploaded, "field_name", None), name, "image/jpeg", size, None,
    )


def convert_heic_files(files):
    """Replace every HEIC file in a MultiValueDict of uploads with its JPEG version (in place)."""
    if not HEIF_SUPPORT:
        if any(is_heic(f) for key in files for f in files.getlist(key)):
            logger.warning("HEIC upload received but pillow-heif is not installed; kept as sent")
        return files
    for key in list(files.keys()):
        converted = []
        for uploaded in files.getlist(key):
            jpeg = heic_to_jpeg(uploaded) if is_heic(uploaded) else None
            converted.append(jpeg or uploaded)
        files.setlist(key, converted)
    return files


class MultiPartParser(parsers.MultiPartParser):
    """DRF's multipart parser, plus HEIC -> JPEG for uploaded photos."""

    def parse(self, stream, media_type=None, parser_context=None):
        result = super().parse(stream, media_type=media_type, parser_context=parser_context)
        convert_heic_files(result.files)
        return result
