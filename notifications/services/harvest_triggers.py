# notifications/harvest_triggers.py
import logging
from django.utils import timezone
from django.utils.translation import gettext as _

from accounts.services.i18n import for_user
from crops.services.local_names import LocalNames, crop_label
from notifications.models import Notification
from notifications.services.push import send_notification_push
from notifications.services.sender_labels import get_sender_label

logger = logging.getLogger(__name__)


def _get_admin_users_for_harvest(harvest):
    """Resolve the admin(s) who own this harvest (SunValley or Organization)."""
    from accounts.models import CustomUser

    if not harvest:
        return CustomUser.objects.none()

    if getattr(harvest, "sunvalley_id", None):
        return CustomUser.objects.filter(
            sunvalleyadmin__sunvalley_id=harvest.sunvalley_id,
            user_type=CustomUser.SUNVALLEY_ADMIN,
            is_active=True,
        )
    if getattr(harvest, "organization_id", None):
        return CustomUser.objects.filter(
            organization_profile__organization_id=harvest.organization_id,
            user_type=CustomUser.ORGANIZATION_ADMIN,
            is_active=True,
        )
    return CustomUser.objects.none()


def notify_admins_harvest_submitted(harvest):
    try:
        if not harvest:
            return
        admins = _get_admin_users_for_harvest(harvest)
        farmer = getattr(harvest, "farmer", None)
        harvest_date = getattr(harvest, "harvest_date", timezone.now().date())
        for admin in admins:
            with for_user(admin):
                farmer_name = getattr(farmer, "name", _("Farmer")) if farmer else _("Farmer")
                notif, created = Notification.objects.get_or_create(
                    user=admin,
                    date=harvest_date,
                    notification_type="harvest_submitted",
                    reference_id=str(harvest.id),
                    defaults={
                        "title": _("New Harvest Submitted"),
                        "message": _("%(farmer)s submitted harvest for %(date)s.") % {"farmer": farmer_name, "date": harvest_date},
                        "push_summary": _("%(farmer)s submitted a harvest.") % {"farmer": farmer_name},
                        "payload_type": "announce",
                        "route": "/admin/harvest",
                        "priority": "high",
                        "sender_name": farmer_name,
                        "actions": [{"id": "view_harvest", "title": _("Review")}],
                    },
                )
            if created:
                send_notification_push(notif)
    except Exception:
        logger.exception("notify_admins_harvest_submitted failed for harvest %s", getattr(harvest, "id", None))


def notify_farmer_harvest_verified(harvest):
    try:
        if not harvest or not getattr(harvest, "farmer", None):
            return
        harvest_date = getattr(harvest, "harvest_date", timezone.now().date())
        with for_user(harvest.farmer):
            admin_label = get_sender_label(getattr(harvest, "verified_by", None))
            notif, created = Notification.objects.get_or_create(
                user=harvest.farmer,
                date=harvest_date,
                notification_type="harvest_verified",
                reference_id=str(harvest.id),
                defaults={
                    "title": _("Harvest Verified"),
                    "message": _("Your harvest for %(date)s has been verified.") % {"date": harvest_date},
                    "push_summary": _("Your harvest has been verified."),
                    "payload_type": "announce",
                    "route": "/harvest",
                    "priority": "high",
                    "sender_name": admin_label,
                    "actions": [{"id": "view_harvest", "title": _("View")}],
                },
            )
        if created:
            send_notification_push(notif)
    except Exception:
        logger.exception("notify_farmer_harvest_verified failed for harvest %s", getattr(harvest, "id", None))


def notify_farmer_payment(farmer_settlement, amount_paid, acting_admin=None):
    try:
        if not farmer_settlement or not getattr(farmer_settlement, "farmer", None):
            return
        crop = getattr(farmer_settlement, "crop", None)

        settlement_rel = getattr(farmer_settlement, "settlement", None)
        settlement_date = getattr(settlement_rel, "settlement_date", None)
        action_date = getattr(farmer_settlement, "paid_date", None) or settlement_date or timezone.now().date()

        with for_user(farmer_settlement.farmer):
            # In the farmer's language: the SunValley local name, else the translated master crop name.
            crop_name = crop_label(crop, LocalNames(), getattr(settlement_rel, "sunvalley_id", None)) or _("crop")
            admin_label = get_sender_label(acting_admin)
            notif = Notification.objects.create(
                user=farmer_settlement.farmer,
                date=action_date,
                notification_type="payment_settled",
                reference_id=str(farmer_settlement.id),
                title=_("Payment Received"),
                message=_("₹%(amount)s credited for %(crop)s.") % {"amount": amount_paid, "crop": crop_name},
                push_summary=_("₹%(amount)s credited to your account.") % {"amount": amount_paid},
                payload_type="announce",
                route="/payments",
                priority="high",
                sender_name=admin_label,
                actions=[{"id": "view_payment", "title": _("View")}],
            )
        send_notification_push(notif)
    except Exception:
        logger.exception("notify_farmer_payment failed for settlement %s", getattr(farmer_settlement, "id", None))
