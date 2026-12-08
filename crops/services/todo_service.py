"""To-dos for crop plan rows (Todo_crop_plan app): a reminder 2 days before each step."""
import logging
from datetime import timedelta

from Todo_crop_plan.models import CropPlanTodo

logger = logging.getLogger(__name__)

REMIND_DAYS_BEFORE = 2


def create_todo_for_row(row):
    """Create the to-do for a new CropPlanRow, unless the same to-do already exists."""
    plan = row.user_crop_plan
    if not plan or not row.date:
        return None

    title = row.action or row.stage
    if not title:
        return None

    duplicate = CropPlanTodo.objects.filter(
        user=plan.user, crop=plan.crop, zone=plan.zone, scheduled_date=row.date, title=title
    ).exists()
    if duplicate:
        return None

    return CropPlanTodo.objects.create(
        user=plan.user,
        crop_plan_row=row,
        crop=plan.crop,
        zone=plan.zone,
        subzone=plan.subzone,
        title=title,
        description=row.stage or "",
        scheduled_date=row.date,
        todo_date=row.date - timedelta(days=REMIND_DAYS_BEFORE),
    )
