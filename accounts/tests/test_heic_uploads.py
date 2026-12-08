"""iPhone HEIC photos are turned into JPEG when uploaded (sunvalley_project/parsers.py); other files
pass through unchanged. Conversion tests need the pillow-heif package and are skipped without it."""
import io
from unittest import skipUnless

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils.datastructures import MultiValueDict
from PIL import Image
from rest_framework.test import APIClient

from accounts.models import CustomUser
from common_testing.fixtures import make_user, memory_storage
from sunvalley_project import parsers


def image_bytes(fmt, size=(40, 20), color=(200, 30, 30)):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format=fmt)
    return buffer.getvalue()


def heic_bytes():
    return image_bytes("HEIF")


class PassThroughTests(TestCase):
    """Android / web uploads are not touched."""

    def test_png_and_jpeg_unchanged(self):
        png = SimpleUploadedFile("leaf.png", image_bytes("PNG"), content_type="image/png")
        jpg = SimpleUploadedFile("leaf.jpg", image_bytes("JPEG"), content_type="image/jpeg")
        original = (png.read(), jpg.read())
        png.seek(0), jpg.seek(0)
        files = MultiValueDict({"image": [png, jpg]})
        parsers.convert_heic_files(files)
        out = files.getlist("image")
        self.assertEqual([f.name for f in out], ["leaf.png", "leaf.jpg"])
        self.assertEqual((out[0].read(), out[1].read()), original)

    def test_heic_detected_by_name_type_or_header(self):
        fake_header = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 20
        self.assertTrue(parsers.is_heic(SimpleUploadedFile("IMG_0001.HEIC", b"x")))
        self.assertTrue(parsers.is_heic(SimpleUploadedFile("photo", b"x", content_type="image/heic")))
        self.assertTrue(parsers.is_heic(SimpleUploadedFile("photo.jpg", fake_header, content_type="image/jpeg")))
        self.assertFalse(parsers.is_heic(SimpleUploadedFile("leaf.png", image_bytes("PNG"), content_type="image/png")))

    def test_project_uses_the_heic_parser(self):
        from rest_framework.settings import api_settings
        self.assertIn(parsers.MultiPartParser, api_settings.DEFAULT_PARSER_CLASSES)


@skipUnless(parsers.HEIF_SUPPORT, "pillow-heif is not installed (pip install pillow-heif)")
class HeicConversionTests(TestCase):
    def test_converted_to_upright_jpeg(self):
        heic = SimpleUploadedFile("IMG_0001.HEIC", heic_bytes(), content_type="image/heic")
        files = MultiValueDict({"image": [heic]})
        parsers.convert_heic_files(files)
        out = files.getlist("image")[0]
        self.assertEqual((out.name, out.content_type), ("IMG_0001.jpg", "image/jpeg"))
        with Image.open(out) as image:
            self.assertEqual((image.format, image.size), ("JPEG", (40, 20)))

    def test_heic_named_jpg_still_converted(self):
        wrong_name = SimpleUploadedFile("photo.jpg", heic_bytes(), content_type="image/jpeg")
        files = MultiValueDict({"image": [wrong_name]})
        parsers.convert_heic_files(files)
        with Image.open(files.getlist("image")[0]) as image:
            self.assertEqual(image.format, "JPEG")

    def test_profile_picture_upload_from_iphone(self):
        memory_storage(self)
        farmer = make_user("+919811100040", "Ravi", CustomUser.FARMER)
        client = APIClient()
        client.force_authenticate(farmer)
        heic = SimpleUploadedFile("IMG_0002.heic", heic_bytes(), content_type="image/heic")
        r = client.patch("/api/v1/accounts/manager/profile/", {"profile_picture": heic}, format="multipart")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(farmer.farmer_profile.profile_picture.name.endswith(".jpg"))
