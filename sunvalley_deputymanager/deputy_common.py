"""Old import path. The code now lives in sunvalley_deputymanager.services.deputy_common; this name is an alias of that module."""
import sys

from sunvalley_deputymanager.services import deputy_common as _module

sys.modules[__name__] = _module
