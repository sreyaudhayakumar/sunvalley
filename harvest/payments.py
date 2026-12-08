"""Old import path. The code now lives in harvest.services.payments; this name is an alias of that module."""
import sys

from harvest.services import payments as _module

sys.modules[__name__] = _module
