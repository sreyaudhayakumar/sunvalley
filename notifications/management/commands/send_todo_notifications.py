from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta
from pytz import timezone as pytz_timezone
from django.utils.translation import gettext as _

from accounts.services.i18n import for_user
from todo.models import Todo
from notifications.models import Notification
from notifications.services import send_notification_push
from crops.services.local_names import crop_label


class Command(BaseCommand):
    help = "Send notifications for Todo tasks (today & one day before)"

    def handle(self, *args, **kwargs):
        self.stdout.write(self.style.SUCCESS("✅ Todo Notification Command Started"))

        ist = pytz_timezone("Asia/Kolkata")
        today = timezone.now().astimezone(ist).date()
        tomorrow = today + timedelta(days=1)

        # 🔔 Fetch pending todos for today & tomorrow
        todos = Todo.objects.filter(
            status='pending',
            task_date__in=[today, tomorrow]
        ).select_related('user', 'farm', 'zone', 'crop')

        self.stdout.write(
            self.style.WARNING(f"🔍 Pending todos found: {todos.count()}")
        )

        for todo in todos:
            # The reminder is written in the farmer's own language.
            with for_user(todo.user):
                self._notify(todo, todo.user, today)

        self.stdout.write(self.style.SUCCESS("✅ Todo Notification Command Completed"))

    def _notify(self, todo, user, today):
        # Decide notification type
        if todo.task_date == today:
            title = _("Today's Task")
            prefix = _("Today")
        else:
            title = _("Tomorrow's Task Reminder")
            prefix = _("Tomorrow")

        # 📌 Context info (farm/zone/crop)
        context_parts = []
        if todo.farm:
            context_parts.append(_("Farm: %(name)s") % {"name": todo.farm.name})
        if todo.zone:
            context_parts.append(_("Zone: %(name)s") % {"name": todo.zone.name})
        if todo.crop:
            context_parts.append(_("Crop: %(name)s") % {"name": crop_label(todo.crop)})

        context_text = " | ".join(context_parts)

        message_lines = [
            f"{prefix}: {todo.title}",
            _("Date: %(date)s") % {"date": todo.task_date},
        ]

        if todo.task_time:
            message_lines.append(_("Time: %(time)s") % {"time": todo.task_time})

        if context_text:
            message_lines.append(context_text)

        if todo.description:
            message_lines.append(_("Note: %(note)s") % {"note": todo.description})

        final_message = "\n".join(message_lines)

        # 🚫 Avoid duplicate notifications
        # One notification per to-do per day. (Before: per user + day + title, so with two
        # tasks tomorrow only the first one was ever notified.)
        notification, created = Notification.objects.get_or_create(
            user=user,
            date=today,
            notification_type="todo",
            reference_id=str(todo.id),
            defaults={
                "title": title,
                "message": final_message,
                "push_summary": f"{prefix}: {todo.title}",
                "crop": todo.crop,
                "zone": todo.zone,
                "payload_type": "announce",
                "route": "/todo",
                "priority": "high",
                "actions": [{"id": "view_todo", "title": _("View Task")}],
            }
        )

        if created:
            send_notification_push(notification)

            self.stdout.write(
                self.style.SUCCESS(
                    f"📲 Todo notification sent → {user} | {todo.title}"
                )
            )
        else:
            self.stdout.write(
                self.style.WARNING(
                    f"⚠ Already notified → {user} | {todo.title}"
                )
            )
