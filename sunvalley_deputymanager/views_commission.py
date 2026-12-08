"""Old import path. The code now lives in sunvalley_deputymanager.views.commission_views; this name is an alias of that module."""
import sys

from sunvalley_deputymanager.views import commission_views as _module

sys.modules[__name__] = _module
