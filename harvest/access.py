"""Old import path. The code now lives in harvest.services.access; this name is an alias of that module."""
import sys

from harvest.services import access as _module

sys.modules[__name__] = _module
