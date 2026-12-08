"""Old import path. The code now lives in farmzone.services.external_data; this name is an alias of that module."""
import sys

from farmzone.services import external_data as _module

sys.modules[__name__] = _module
