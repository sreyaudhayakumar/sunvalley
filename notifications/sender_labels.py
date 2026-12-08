"""Old import path. The code now lives in notifications.services.sender_labels; this name is an alias of that module."""
import sys

from notifications.services import sender_labels as _module

sys.modules[__name__] = _module
