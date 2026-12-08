# notifications/services/labels.py
"""
Display labels per notification_type, for the app (list title fallback, filter chips).
Crop clinic chat rows ("message" type) have an empty `title` in the API and push by contract,
so the API also returns `display_title`, which is never empty.
Labels follow the request language (gettext_lazy).
"""
from django.utils.translation import gettext_lazy as _

# notification_type -> (label, who receives it)
NOTIFICATION_TYPES = {
    "harvest_submitted": (_("New harvest booking"), "secretary"),
    "expert_query_new": (_("New crop query"), "secretary"),
    "expert_query_followup": (_("New message from farmer"), "secretary"),
    "harvest_verified": (_("Harvest verified"), "farmer"),
    "payment_settled": (_("Payment received"), "farmer"),
    "expert_query_reply": (_("Reply from crop expert"), "farmer"),
    "crop_plan": (_("Crop plan"), "farmer"),
    "todo": (_("Task reminder"), "farmer"),
    "general": (_("Alert"), "all"),
}


def type_label(notification_type):
    return NOTIFICATION_TYPES.get(notification_type or "general", (str(notification_type).replace("_", " ").capitalize(), ""))[0]


def display_title(notification):
    """Stored title if there is one, else the label of its type. Never empty."""
    return (notification.title or "").strip() or type_label(notification.notification_type)


def type_list():
    return [{"notification_type": key, "label": label, "for": who} for key, (label, who) in NOTIFICATION_TYPES.items()]
