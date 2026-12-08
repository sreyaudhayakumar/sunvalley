# notifications/management/commands/send_cropplan_notifications.py
from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta
from pytz import timezone as pytz_timezone
from crops.models import UserCropPlan, CropPlanRow
from notifications.models import Notification
from notifications.services import send_notification_push
from django.utils.translation import gettext as _

from accounts.services.i18n import for_user
from crops.services.local_names import crop_label


class Command(BaseCommand):
    help = 'Create notifications per crop plan for today, tomorrow, and day after tomorrow actions'

    def handle(self, *args, **kwargs):
        self.stdout.write(self.style.SUCCESS("✅ Command started"))
        ist = pytz_timezone('Asia/Kolkata')
        today = timezone.now().astimezone(ist).date()
        tomorrow = today + timedelta(days=1)
        day_after_tomorrow = today + timedelta(days=2)

        dates = [today, tomorrow, day_after_tomorrow]

        crop_plans = UserCropPlan.objects.filter(
            plan_rows__date__in=dates
        ).distinct()
        self.stdout.write(
            self.style.WARNING(f"🔍 Crop plans found: {crop_plans.count()}")
        )

        for crop_plan in crop_plans:
            # Everything below is written in the farmer's own language.
            with for_user(crop_plan.user):
                user = crop_plan.user

                plan_rows = CropPlanRow.objects.filter(
                    user_crop_plan=crop_plan,
                    date__in=dates
                ).order_by('date', 'created')

                grouped_tasks = {}

                for row in plan_rows:
                    grouped_tasks.setdefault(row.date, []).append({
                        "crop": crop_label(row.crop),
                        "zone": str(row.zone),
                        "action": row.translated_action
                    })

                message_parts = []

                # 👋 Greeting
                message_parts.append(_("Hi %(name)s") % {"name": user.name} + " 👋")
                message_parts.append("")
                message_parts.append(_("Here’s your crop plan update for today") + " 🌱")
                message_parts.append("")

                def format_section(title, date, tasks):
                    section = []
                    section.append("━━━━━━━━━━━━━━━")
                    section.append(f"{title} ({date.strftime('%b %d')})")
                    section.append("━━━━━━━━━━━━━━━")

                    for task in tasks:
                        section.append(f"• {task['crop']} ({task['zone']})")
                        section.append(f"  ➤ {task['action']}")
                        section.append("")

                    return section


                # TODAY
                if today in grouped_tasks:
                    message_parts += format_section("🌾 " + _("Today"), today, grouped_tasks[today])

                # TOMORROW
                if tomorrow in grouped_tasks:
                    message_parts += format_section("🔔 " + _("Tomorrow"), tomorrow, grouped_tasks[tomorrow])

                # DAY AFTER
                if day_after_tomorrow in grouped_tasks:
                    message_parts += format_section("📌 " + _("Day After"), day_after_tomorrow, grouped_tasks[day_after_tomorrow])

                final_message = "\n".join(message_parts).strip()

                if not final_message:
                    continue

                self.stdout.write(f"BEFORE: user={user.id}, crop={crop_plan.crop.id}, zone={crop_plan.zone.id}, date={today}")

                notification, created = Notification.objects.get_or_create(
                    user=user,
                    date=today,
                    crop=crop_plan.crop,
                    zone=crop_plan.zone,
                    defaults={
                        "title": _("%(crop)s Needs Attention Today") % {"crop": crop_label(crop_plan.crop)},
                        "message": final_message,
                        "push_summary": _("You have %(count)s crop plan update(s). Tap to view.") % {"count": len(grouped_tasks)},
                        "payload_type": "announce",
                        "notification_type": "crop_plan",
                        "reference_id": str(crop_plan.id),
                        "route": "/profile",
                        "priority": "high",
                        "actions": [{"id": "view_crop_plan", "title": _("View Crop Plan")}],
                    }
                )

                self.stdout.write(f"AFTER: created={created}, notif_id={notification.id}")


                if created:
                    send_notification_push(notification)   # 🚀 STEP 8 CALL

                    self.stdout.write(
                        self.style.SUCCESS(
                            f"📲 Notification + Push sent for {user} - {crop_plan.crop.crop_name}"
                        )
                    )
                else:
                    self.stdout.write(
                        self.style.WARNING(
                            f"⚠ Notification already exists for {user} - {crop_plan.crop.crop_name}"
                        )
                    )
