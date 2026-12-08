# notifications/services.py
import json
import logging
import re
from firebase_admin import messaging
from notifications.services.firebase import init_firebase

logger = logging.getLogger(__name__)

PROJECT_NAME = "simplifyagri-farm"

EMOJI_PATTERN = re.compile(
    "["
    "\U0001F600-\U0001F64F"  # emoticons
    "\U0001F300-\U0001F5FF"  # symbols & pictographs
    "\U0001F680-\U0001F6FF"  # transport & map symbols
    "\U0001F1E0-\U0001F1FF"  # flags
    "\U00002702-\U000027B0"  # dingbats
    "\U000024C2-\U0001F251"
    "\U0001F900-\U0001F9FF"  # supplemental symbols & pictographs
    "\U0001FA00-\U0001FA6F"  # chess symbols
    "\U0001FA70-\U0001FAFF"  # symbols and pictographs extended-a
    "\U00002600-\U000026FF"  # miscellaneous symbols
    "\U0000200D"              # zero width joiner
    "\U0000FE0E"              # variation selector-15
    "\U0000FE0F"              # variation selector-16
    "]+",
    flags=re.UNICODE,
)


def clean_push_text(text):
    """Strip emojis, newlines, and tabs for announce/alert push payloads."""
    if not text:
        return ""
    # Replace newlines and tabs with spaces
    text = re.sub(r"[\r\n\t]+", " ", str(text))
    # Strip emojis
    text = EMOJI_PATTERN.sub("", text)
    # Collapse consecutive spaces
    return re.sub(r"\s+", " ", text).strip()


def _payload_core(notification):
    """Raw field extraction shared by push and API. No type coercion, no forced blanking."""
    payload_type = getattr(notification, "payload_type", "announce") or "announce"
    is_message = payload_type == "message"

    if is_message:
        title = ""
        description = notification.push_summary or notification.message or ""
    else:
        title = clean_push_text(notification.title or "")
        description = clean_push_text(notification.push_summary or notification.message or "")

    return {
        "id": notification.id,
        "notification_id": str(notification.id) if notification.id is not None else "",
        "type": str(payload_type),
        "title": title,
        "description": description,
        "route": str(notification.route or ""),
        "priority": str(notification.priority or "high"),
        "query_id": str(notification.reference_id or "") if is_message else "",
        "request_id": str(notification.id) if notification.id is not None else "",
        "project": PROJECT_NAME,
        "sender_name": notification.sender_name or "",
        "actions": notification.actions if notification.actions else [],
    }


def build_payload(notification):
    """FCM data-only push payload. Must remain all-string — DO NOT change field set or types."""
    fields = dict(_payload_core(notification))
    fields.pop("id", None)  # id is omitted from data-only FCM push payload
    payload_type = fields["type"]
    if payload_type == "message":
        fields["actions"] = ""
    else:
        fields["sender_name"] = ""   # preserved from original behavior
        fields["actions"] = json.dumps(fields["actions"]) if fields["actions"] else ""
    return fields


def build_api_response(notification):
    """List/detail API shape. Native types. sender_name reflects whatever creation-time code stored."""
    fields = _payload_core(notification)
    fields["is_read"] = getattr(notification, "is_read", False)
    date_val = getattr(notification, "date", None)
    fields["date"] = str(date_val) if date_val else ""
    return fields


def build_apns_config(notification):
    """
    iPhone part of the push. iOS shows nothing for a data-only push (and usually drops it when
    the app is closed), so iPhones get a visible alert with the same texts as the Android app
    builds from `data`. Android ignores this block and stays data-only.
    """
    core = _payload_core(notification)
    if core["type"] == "message":
        # chat-style: who sent it, and the message
        title = core["sender_name"] or clean_push_text(notification.title or "")
    else:
        title = core["title"]
    return messaging.APNSConfig(
        headers={"apns-push-type": "alert", "apns-priority": "10"},
        payload=messaging.APNSPayload(
            aps=messaging.Aps(
                alert=messaging.ApsAlert(title=title, body=core["description"]),
                sound="default",
                mutable_content=True,
            )
        ),
    )


def send_notification_push(notification):
    """Send the FCM push: data-only for Android, plus a visible alert for iPhones (APNs)."""
    user = notification.user
    if not user or not user.fcm_token:
        logger.info("No FCM token for user: %s", getattr(user, "id", None))
        return None

    try:
        init_firebase()
        payload = build_payload(notification)
        message = messaging.Message(
            token=user.fcm_token,
            data=payload,  # Android: data-only — no `notification=` block
            apns=build_apns_config(notification),  # iPhone: visible alert
        )
        response = messaging.send(message)
        logger.info("FCM push sent successfully for notification %s: %s", notification.id, response)
        return response
    except Exception as e:
        logger.error("FCM Error for notification %s: %s", notification.id, e)
        if is_dead_token_error(e):
            forget_fcm_token(user, user.fcm_token)
        return None


# Firebase errors that mean "this device token will never work again" (app uninstalled,
# token rotated, token from another Firebase project). Other errors (network, quota) keep the token.
DEAD_TOKEN_ERRORS = ("UnregisteredError", "SenderIdMismatchError")


def is_dead_token_error(exc):
    if type(exc).__name__ in DEAD_TOKEN_ERRORS:
        return True
    text = str(exc).lower()
    return type(exc).__name__ == "InvalidArgumentError" and "registration token" in text


def forget_fcm_token(user, token):
    """Clear the user's saved token, only if it is still the same token (a newer login may have replaced it)."""
    if not user or not token:
        return False
    from accounts.models import CustomUser
    cleared = CustomUser.objects.filter(pk=user.pk, fcm_token=token).update(fcm_token=None)
    if cleared:
        user.fcm_token = None
        logger.info("Cleared dead FCM token of user %s", user.pk)
    return bool(cleared)
