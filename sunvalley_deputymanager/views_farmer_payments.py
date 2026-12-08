"""Old import path. The code now lives in sunvalley_deputymanager.views.farmer_payment_views; this name is an alias of that module."""
import sys

from sunvalley_deputymanager.views import farmer_payment_views as _module

sys.modules[__name__] = _module
