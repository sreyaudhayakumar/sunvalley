"""Old import path. The code now lives in sunvalley_deputymanager.services.stock_summary; this name is an alias of that module."""
import sys

from sunvalley_deputymanager.services import stock_summary as _module

sys.modules[__name__] = _module
