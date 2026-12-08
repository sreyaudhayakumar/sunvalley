"""Old import path. The code now lives in sunvalley_deputymanager.services.periods; this name is an alias of that module."""
import sys

from sunvalley_deputymanager.services import periods as _module

sys.modules[__name__] = _module
