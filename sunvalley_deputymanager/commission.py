"""Old import path. The code now lives in sunvalley_deputymanager.services.commission; this name is an alias of that module."""
import sys

from sunvalley_deputymanager.services import commission as _module

sys.modules[__name__] = _module
