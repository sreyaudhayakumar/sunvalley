"""Old import path. The code now lives in notifications.services.firebase; this name is an alias of that module."""
import sys

from notifications.services import firebase as _module

sys.modules[__name__] = _module
