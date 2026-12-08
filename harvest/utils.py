"""Old import path. The code now lives in harvest.services.plan_rows; this name is an alias of that module."""
import sys

from harvest.services import plan_rows as _module

sys.modules[__name__] = _module
