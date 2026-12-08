# notifications/serializers.py
from rest_framework import serializers
from .models import Notification
from .services import build_api_response, display_title, type_label


class NotificationSerializer(serializers.ModelSerializer):
    message = serializers.SerializerMethodField()

    class Meta:
        model = Notification
        fields = [
            'id', 'title', 'message', 'date', 'is_read', 'created_at',
            'notification_type', 'reference_id',
            'payload_type', 'route', 'priority', 'sender_name', 'actions', 'push_summary'
        ]

    def get_message(self, obj):
        lines = (obj.message or "").split('\n')
        # remove empty lines
        return [line for line in lines if line.strip()]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data.update(build_api_response(instance))
        # Added (new keys only): never-empty title for the list row, and the type's label.
        data["display_title"] = display_title(instance)
        data["type_label"] = type_label(instance.notification_type)
        return data
