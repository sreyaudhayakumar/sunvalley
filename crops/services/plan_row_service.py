"""Finding and editing single rows of a farmer's crop plan."""
from django.utils.translation import gettext as _
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status

from accounts.services.exceptions import NotFound, ServiceError
from crops.models import CropPlanRow, UserCropPlan

ROW_NOT_FOUND = "CropPlanRow not found."


def latest_plan(farmer, zone_id, crop_id):
    return UserCropPlan.objects.filter(user=farmer, zone_id=zone_id, crop_id=crop_id).order_by("-id").first()


def rows_for_plan(plan):
    return (
        CropPlanRow.objects.filter(user_crop_plan=plan)
        .select_related("user_crop_plan__crop", "user_crop_plan__zone")
        .order_by("date")
    )


def find_row(farmer, user_crop_plan_id, *, row_id=None, row_number=None, date=None, day=None):
    """
    Find one row of one of the farmer's plans by (in this order) row_id, row_number
    (1-based position by id), date or day. Raises ServiceError with the API's messages.
    """
    if not user_crop_plan_id:
        raise ServiceError(_("user_crop_plan_id is required."))
    if not any((row_id, row_number, date, day)):
        raise ServiceError(_("Provide either row_id, row_number, date, or day."))

    rows = CropPlanRow.objects.filter(user_crop_plan_id=user_crop_plan_id, user_crop_plan__user=farmer)
    try:
        if row_id:
            row = rows.filter(id=row_id).first()
        elif row_number:
            index = int(row_number) - 1
            ordered = rows.order_by("id")
            if index < 0 or index >= ordered.count():
                raise NotFound(_("Invalid row_number."))
            row = ordered[index]
        elif date:
            row = rows.filter(date=date).order_by("id").first()
        else:
            row = rows.filter(day=day).order_by("id").first()
    except ValueError:
        raise ServiceError(_("Invalid row_number format.")) from None
    except DjangoValidationError:
        raise ServiceError(_("Invalid date format. Use YYYY-MM-DD.")) from None

    if row is None:
        raise ServiceError(ROW_NOT_FOUND, status_code=status.HTTP_404_NOT_FOUND)
    return row
