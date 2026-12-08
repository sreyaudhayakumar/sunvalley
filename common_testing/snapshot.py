"""
Recorded-response ("snapshot") tests.

    self.assert_snapshot("login_ok", response)

The first run writes <app>/tests/snapshots/login_ok.json with the status code and the JSON
body exactly as a client (Postman, the apps) receives it. Later runs compare against that
file and fail on any difference, including key order.

Values that change on every run are replaced before saving/comparing:
  * primary keys and foreign keys (int or digit-string values under "id", "pk", "*_id" and FK-style keys)
  * JWT / device tokens
  * timestamps (ISO datetimes) and today's date
Everything else (keys, messages, amounts, statuses) is compared exactly.

Re-record on purpose only:  UPDATE_SNAPSHOTS=1 python manage.py test <app>
"""
import difflib
import inspect
import json
import os
import re

from django.utils import timezone

TOKEN_KEYS = {"access", "refresh", "token", "access_token", "refresh_token", "device_token"}
ID_KEYS = {
    "id", "pk", "user", "farmer", "trader", "sunvalley", "sunvalleys", "crop", "settlement",
    "variety", "group", "lot", "batch", "payment", "farmer_settlement", "trader_settlement",
    "created_by", "updated_by", "added_by", "registered_by", "verified_by", "trashed_by", "cancelled_by", "acting_admin",
    "user_crop_plan", "default_plan", "crop_plan_row", "farm", "soil_type", "zone_type", "owner",
    "sunvalley_crop", "crop_variety", "crop_master", "harvest", "harvest_crop", "master_crop", "organization", "zone", "subzone",
}
# Keys that hold a list of ids in some responses but a plain count in others ("crops": 3 in the
# deputy stock report). Only the list form is normalised, so counts are still compared exactly.
LIST_ID_KEYS = {"crops"}
DATETIME_RE =re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$")
CLOCK_TIME_RE = re.compile(r"^\d{2}:\d{2}:\d{2}\.\d+$")  # only times with microseconds; "09:00:00" stays
INLINE_PATTERNS = [
    # random UUID primary keys (farms, zones, sub-zones, crop clinic queries), also inside URLs and messages
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"), "<uuid>"),
    (re.compile(r"BATCH-\d{12}"), "BATCH-<stamp>"),
    (re.compile(r"\b(SETTLEMENT|LOT|SALE|PAY)_\d+\b"), r"\1_<id>"),
    (re.compile(r"\bLot \d+\b"), "Lot <id>"),  # "Lot 6 insufficient stock"
    (re.compile(r"\b([Cc]rop) \d+\b"), r"\1 <id>"),  # "Crop 5 is already cancelled", "Harvest crop 11 not found"
    (re.compile(r"\bCRCAT-[A-Za-z0-9]+"), "CRCAT-<code>"),  # farmer crop code, random per crop
    (re.compile(r"\b(variety) \d+\b"), r"\1 <id>"),  # "Invalid variety 6 for Banana"
]


def _is_id_key(key):
    return key in ID_KEYS or key.endswith("_id") or key.endswith("_ids")


def normalize(value, key=None):
    today = str(timezone.localdate())
    if isinstance(value, dict):
        return {k: normalize(v, k) for k, v in value.items()}
    if isinstance(value, list):
        if key is not None and (_is_id_key(key) or key in LIST_ID_KEYS) and all(isinstance(v, int) for v in value):
            return ["<id>" for _ in value]
        return [normalize(v, key if not isinstance(v, (dict, list)) else None) for v in value]
    if key in TOKEN_KEYS and isinstance(value, str) and value:
        return "<token>"
    if key is not None and _is_id_key(key) and isinstance(value, int) and not isinstance(value, bool):
        return "<id>"
    if key is not None and _is_id_key(key) and isinstance(value, str) and value.isdigit():
        return "<id>"  # ids echoed back from the query string
    if isinstance(value, str):
        if DATETIME_RE.match(value):
            return "<datetime>"
        if CLOCK_TIME_RE.match(value):
            return "<time>"  # TimeField(auto_now_add) uses the real clock, so it changes every run
        if value == today:
            return "<today>"
        for pattern, repl in INLINE_PATTERNS:
            value = pattern.sub(repl, value)
        return value.replace(today, "<today>")
    return value


def sort_unordered(value, keys):
    """Sort the lists stored under `keys` (anywhere in the body) so their order is not compared."""
    if isinstance(value, dict):
        return {
            k: (sorted((sort_unordered(i, keys) for i in v), key=lambda i: json.dumps(i, sort_keys=True))
                if k in keys and isinstance(v, list) else sort_unordered(v, keys))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [sort_unordered(v, keys) for v in value]
    return value


def response_payload(response, unordered=()):
    content_type = response.get("Content-Type", "")
    if "json" in content_type and response.content:
        body = normalize(json.loads(response.content))
        if unordered:
            body = sort_unordered(body, set(unordered))
            if "<root>" in unordered and isinstance(body, list):  # the body itself is an unordered list
                body = sorted(body, key=lambda i: json.dumps(i, sort_keys=True))
    elif response.content:
        body = f"<{content_type or 'no content-type'}, {len(response.content)} bytes>"
    else:
        body = None
    return {"status": response.status_code, "body": body}


class SnapshotMixin:
    """Mixin for TestCase classes. Snapshots go next to the test module, in snapshots/."""

    snapshot_dir = None

    def _snapshot_path(self, name):
        directory = self.snapshot_dir or os.path.join(
            os.path.dirname(inspect.getfile(type(self))), "snapshots"
        )
        return os.path.join(directory, f"{name}.json")

    def assert_snapshot(self, name, response, unordered=()):
        """
        unordered: keys whose lists the endpoint returns in no defined order (no order_by in the code),
        e.g. ("crops",). Those lists are compared as sets; every other list keeps its exact order.
        """
        actual = json.dumps(response_payload(response, unordered), indent=2, ensure_ascii=False) + "\n"
        path = self._snapshot_path(name)
        if os.environ.get("UPDATE_SNAPSHOTS") == "1" or not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf8", newline="\n") as fh:
                fh.write(actual)
            return
        with open(path, encoding="utf8") as fh:
            expected = fh.read()
        if actual != expected:
            diff = "".join(
                difflib.unified_diff(
                    expected.splitlines(True), actual.splitlines(True), "recorded", "now"
                )
            )
            self.fail(f"Response for '{name}' changed:\n{diff}")
