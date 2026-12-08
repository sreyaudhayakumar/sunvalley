"""
Model signals of the crops app (connected in apps.CropsConfig.ready):

1. A UserCropPlan saved outside the API (e.g. in the Django admin) with an uploaded
   Excel gets its rows built from the file, when the plan is new or its file or
   start date changed. The API builds rows itself (services.crop_plan_service).
2. Every new CropPlanRow gets a to-do in the Todo_crop_plan app.
"""
import logging

from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from .models import CropPlanRow, UserCropPlan
from .services import crop_plan_service, todo_service
from .services.plan_excel import PlanFileError

logger = logging.getLogger(__name__)


@receiver(pre_save, sender=UserCropPlan)
def remember_plan_changes(sender, instance, **kwargs):
    if instance.pk is None:
        instance._plan_source_changed = True
        return
    old = UserCropPlan.objects.filter(pk=instance.pk).values("crop_plan", "start_date").first()
    instance._plan_source_changed = old is None or (
        old["crop_plan"] != (instance.crop_plan.name or "") or old["start_date"] != instance.start_date
    )


@receiver(post_save, sender=UserCropPlan)
def build_rows_from_uploaded_plan(sender, instance, created, raw=False, **kwargs):
    if raw or crop_plan_service.api_import_in_progress():
        return
    if not getattr(instance, "_plan_source_changed", created):
        return
    try:
        crop_plan_service.import_rows_from_uploaded_file(instance)
    except PlanFileError:
        logger.warning("Crop plan %s: uploaded file could not be read; no rows created.", instance.pk)


@receiver(post_save, sender=CropPlanRow)
def create_todo_for_new_row(sender, instance, created, raw=False, **kwargs):
    if not created or raw:
        return
    try:
        todo_service.create_todo_for_row(instance)
    except Exception:  # a to-do problem must never block saving the plan row
        logger.exception("Could not create the to-do for crop plan row %s", instance.pk)
