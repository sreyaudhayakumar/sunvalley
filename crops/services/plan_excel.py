"""
Reading crop plan Excel files.

A plan sheet has the columns Day, Stage, Action (any case). The header can be the
first row, or come after a title row; the header row is found automatically.
Day cells may be numbers (5) or text ("Day 5").

Optional translation columns: "Stage (ml)", "Action (ml)", "Stage (ta)", "Action (ta)",
"Stage (hi)", "Action (hi)" (also written as stage_ml, "Stage ml", any case). Farmers whose
app is in that language see them; empty cells fall back to the English Stage / Action.
"""
import logging
import re
from dataclasses import dataclass, field

import pandas as pd
from django.utils.translation import gettext_lazy

from accounts.services.exceptions import ServiceError

logger = logging.getLogger(__name__)

DAY_COLUMN = "day"
TRANSLATED_LANGUAGES = ("ml", "ta", "hi")
TRANSLATION_COLUMNS = tuple(f"{text}_{language}" for text in ("stage", "action") for language in TRANSLATED_LANGUAGES)
HEADER_SEARCH_ROWS = 10
_DIGITS_RE = re.compile(r"\d+")


class PlanFileError(ServiceError):
    default_message = gettext_lazy("Could not read the crop plan file. Upload an Excel file with Day, Stage and Action columns.")


@dataclass(frozen=True)
class PlanSheetRow:
    day: int        # 0 when the cell is empty or has no number
    stage: object   # None for an empty cell, otherwise the cell value
    action: object
    # {"stage_ml": "...", "action_ta": "..."}: only the translation cells that have text
    translations: dict = field(default_factory=dict)

    @property
    def is_blank(self):
        return self.day == 0 and self.stage is None and self.action is None


def _cell(value):
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def parse_day(value):
    """5 -> 5, 5.0 -> 5, "Day 5" -> 5, empty or unreadable -> 0."""
    value = _cell(value)
    if value is None:
        return 0
    if isinstance(value, str):
        match = _DIGITS_RE.search(value)
        return int(match.group()) if match else 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _column_key(header):
    """'Stage (ML)' / 'stage_ml' / 'Stage ml' -> 'stage_ml'; 'Day' -> 'day'."""
    return re.sub(r"[\s()_\-]+", "_", str(header).strip().lower()).strip("_")


def _translations(record):
    found = {}
    for column in TRANSLATION_COLUMNS:
        value = _cell(record.get(column))
        if value is not None and str(value).strip() and str(value).strip().lower() != "nan":
            found[column] = str(value).strip()
    return found


def _find_header_row(raw):
    for index in range(min(HEADER_SEARCH_ROWS, len(raw))):
        cells = {str(cell).strip().lower() for cell in raw.iloc[index] if _cell(cell) is not None}
        if DAY_COLUMN in cells:
            return index
    return 0


def read_plan_sheet(file):
    """Return the sheet as a list of PlanSheetRow, raising PlanFileError if it is not a readable Excel file."""
    try:
        if hasattr(file, "seek"):
            file.seek(0)
        raw = pd.read_excel(file, header=None)
    except Exception as exc:  # pandas/openpyxl raise many different errors for bad files
        logger.warning("Crop plan file could not be read: %s", exc)
        raise PlanFileError() from exc

    if raw.empty:
        return []

    header_index = _find_header_row(raw)
    columns = [_column_key(cell) for cell in raw.iloc[header_index]]
    body = raw.iloc[header_index + 1:]
    body.columns = columns

    rows = []
    for _, record in body.iterrows():
        rows.append(PlanSheetRow(
            day=parse_day(record.get(DAY_COLUMN)),
            stage=_cell(record.get("stage")),
            action=_cell(record.get("action")),
            translations=_translations(record),
        ))
    return rows
