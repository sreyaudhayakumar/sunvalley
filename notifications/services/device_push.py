# notifications/utils.py
import logging
from firebase_admin import messaging
from notifications.services.firebase import init_firebase

logger = logging.getLogger(__name__)


def send_push_notification(token, title, body, data=None):
    """Legacy helper maintained for backward compatibility. Uses init_firebase() safely."""
    try:
        init_firebase()

        message = messaging.Message(
            notification=messaging.Notification(
                title=title,
                body=body,
            ) if (title or body) else None,
            token=token,
            data=data or {},
        )

        return messaging.send(message)

    except Exception as e:
        logger.error("FCM Error: %s", e)
        return None
