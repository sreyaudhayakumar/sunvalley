#crop_clinic/utils.py
from rest_framework import serializers
from django.core.files.storage import default_storage
import uuid

class MultipleFileField(serializers.ListField):
    child = serializers.FileField(allow_empty_file=False, use_url=False)

    def get_value(self, data):
        # data is QueryDict (request.data merged with request.FILES)
        # getlist pulls all files under this field's name
        if hasattr(data, 'getlist'):
            return data.getlist(self.field_name) or []
        return super().get_value(data)
    
def handle_media_uploads(validated_data, base_path):
    """
    Reads image/video/audio lists directly from serializer.validated_data
    No more request.FILES confusion.
    """
    media_list = []

    type_map = {
        "image": "image",
        "video": "video",
        "audio": "voice",
    }

    for field_name, media_type in type_map.items():
        files = validated_data.pop(field_name, []) or []
        for f in files:
            ext = f.name.rsplit(".", 1)[-1].lower()
            unique_name = f"{uuid.uuid4()}.{ext}"
            path = default_storage.save(
                f"{base_path}/{media_type}/{unique_name}", f
            )
            media_list.append({
                "type": media_type,
                "url": default_storage.url(path)
            })

    return media_list