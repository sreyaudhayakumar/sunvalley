from django.utils import timezone
from django.utils.translation import gettext as _
from django.db.models import Q
from accounts.models import CustomUser
from notifications.models import Notification
from notifications.services import send_notification_push
from notifications.sender_labels import get_sender_label
from accounts.services.i18n import for_user
from crops.services.local_names import crop_label


def _create_and_push(
    user,
    crop,
    title,
    message,
    notif_type,
    reference_id,
    payload_type="message",
    route="/crop-clinic-chat",
    sender_name="",
    push_summary="",
    actions=None,
    priority="high",
):
    n = Notification.objects.create(
        user=user,
        crop=crop,
        zone=None,
        title=title,
        message=message,
        date=timezone.now().date(),
        is_read=False,
        notification_type=notif_type,
        reference_id=str(reference_id),
        payload_type=payload_type,
        route=route,
        sender_name=sender_name,
        push_summary=push_summary,
        actions=actions,
        priority=priority,
    )
    try:
        send_notification_push(n)
    except Exception:
        pass
    return n


def get_admins_for_farmer(farmer):
    """Mirrors AdminExpertQueryViewSet.get_queryset() scoping exactly,
    so notified admins == admins who can actually see the query."""
    admins = CustomUser.objects.filter(
        Q(is_staff=True) | Q(is_superuser=True) | Q(user_type="crop_clinic_admin")
    )

    profile = getattr(farmer, "farmer_profile", None)
    sunvalley = getattr(profile, "sunvalley", None)
    if sunvalley:
        # the farmer's SunValley secretary answers; deputy managers do not get farmer queries
        admins |= CustomUser.objects.filter(user_type="sunvalley_admin", sunvalleyadmin__sunvalley=sunvalley)

    if getattr(farmer, "organization", None):
        admins |= CustomUser.objects.filter(user_type="organization_admin", organization=farmer.organization)

    return admins.distinct()


def notify_admins_new_query(expert_query):
    route = "/crop-clinic-chat"
    for admin in get_admins_for_farmer(expert_query.farmer):
        # Text in each admin's own language.
        with for_user(admin):
            title = _("New Crop Query")
            description = expert_query.query_title or expert_query.query_description or _("New crop query")
            sender_name = getattr(expert_query.farmer, "name", "") or _("Farmer")
            _create_and_push(
                user=admin,
                crop=expert_query.crop,
                title=title,
                message=description,
                notif_type="expert_query_new",
                reference_id=expert_query.id,
                payload_type="message",
                route=route,
                sender_name=sender_name,
            )


def notify_admins_farmer_followup(expert_query, response):
    route = "/crop-clinic-chat"
    for admin in get_admins_for_farmer(expert_query.farmer):
        with for_user(admin):
            title = _("New Message from Farmer")
            description = response.response_text or _("Follow-up on %(subject)s") % {
                "subject": expert_query.query_title or crop_label(expert_query.crop)
            }
            sender_name = getattr(expert_query.farmer, "name", "") or _("Farmer")
            _create_and_push(
                user=admin,
                crop=expert_query.crop,
                title=title,
                message=description,
                notif_type="expert_query_followup",
                reference_id=expert_query.id,
                payload_type="message",
                route=route,
                sender_name=sender_name,
            )


def notify_farmer_admin_response(expert_query, response):
    route = "/crop-clinic-chat"
    with for_user(expert_query.farmer):
        title = _("Reply from Crop Expert")
        sender_name = get_sender_label(getattr(response, "sender", None)) or _("CropClinic Admin")
        description = response.response_text or _("You have a new reply on your crop query.")
        _create_and_push(
            user=expert_query.farmer,
            crop=expert_query.crop,
            title=title,
            message=description,
            notif_type="expert_query_reply",
            reference_id=expert_query.id,
            payload_type="message",
            route=route,
            sender_name=sender_name,
        )
