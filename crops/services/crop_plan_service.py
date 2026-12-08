"""Farmer crop plans: create a plan from a default plan or an uploaded Excel, and its dated rows."""
from django.utils.translation import gettext as _
import contextvars
from contextlib import contextmanager
from datetime import timedelta

from django.db import transaction
from rest_framework import serializers

from crops.models import CropPlanRow, UserCropPlan

from .plan_excel import read_plan_sheet

# Set while the API builds a plan's rows itself, so the post_save import in signals.py does not run too.
_api_import = contextvars.ContextVar("crops_api_plan_import", default=False)


@contextmanager
def api_row_import():
    token = _api_import.set(True)
    try:
        yield
    finally:
        _api_import.reset(token)


def api_import_in_progress():
    return _api_import.get()


def plan_date(start_date, day):
    """Day 1 is the start date."""
    return start_date + timedelta(days=day - 1)


def plans_for_farmer(farmer):
    return (
        UserCropPlan.objects.filter(user=farmer)
        .select_related("crop__master_crop", "default_plan__crop_master")
    )


def create_user_crop_plan(serializer, farmer):
    """
    Save a validated UserCropPlanSerializer for `farmer` and create one CropPlanRow per
    Excel row (from the chosen default plan, or the uploaded file). Plan and rows are
    saved together: if the file cannot be read, nothing is saved.
    """
    crop = serializer.validated_data["crop"]
    if crop.created_by_id != farmer.id:
        raise serializers.ValidationError({"crop": [_("Crop not found.")]})

    with transaction.atomic(), api_row_import():
        plan = serializer.save(user=farmer)
        source = plan.default_plan.plan_file if plan.default_plan else plan.crop_plan
        if source:
            for sheet_row in read_plan_sheet(source):
                CropPlanRow.objects.create(
                    user_crop_plan=plan,
                    date=plan_date(plan.start_date, sheet_row.day),
                    day=sheet_row.day,
                    stage=sheet_row.stage or "",
                    # an empty Action cell stays empty (None): the API then shows "No action is set for today"
                    action=None if sheet_row.action is None else (sheet_row.action or ""),
                    **sheet_row.translations,
                )
    return plan


def import_rows_from_uploaded_file(plan):
    """
    Rebuild a plan's rows from its uploaded Excel. Used when a plan is saved outside the
    API (e.g. in the Django admin). Rows without a day number or without text are skipped;
    an empty Action uses the Stage text.
    """
    if not plan.crop_plan or not plan.start_date:
        return

    sheet_rows = read_plan_sheet(plan.crop_plan)
    with transaction.atomic():
        plan.plan_rows.all().delete()
        for sheet_row in sheet_rows:
            if sheet_row.day <= 0:
                continue
            stage = "" if sheet_row.stage is None else str(sheet_row.stage).strip()
            action = "" if sheet_row.action is None else str(sheet_row.action).strip()
            action = action or stage
            if not action:
                continue
            CropPlanRow.objects.create(
                user_crop_plan=plan,
                date=plan_date(plan.start_date, sheet_row.day),
                day=sheet_row.day,
                stage=stage,
                action=action,
                **sheet_row.translations,
            )
