"""Old import path. The code now lives in notifications.services.device_push; this name is an alias of that module."""
import sys

from notifications.services import device_push as _module

sys.modules[__name__] = _module
