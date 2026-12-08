"""Old import path. The code now lives in notifications.services.harvest_triggers; this name is an alias of that module."""
import sys

from notifications.services import harvest_triggers as _module

sys.modules[__name__] = _module
