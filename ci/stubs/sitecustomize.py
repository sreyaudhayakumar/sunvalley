"""
CI only (put this folder on PYTHONPATH): stand-ins for `whisper` and `google.generativeai`.

The real packages are large (whisper pulls in torch) and the tests never call them — speech-to-text
and Gemini are mocked or unreachable in tests — so CI imports these empty modules instead.
They are used only when the real package is NOT installed.
"""
import importlib.abc
import importlib.machinery
import sys
from unittest.mock import MagicMock

STUBBED = {"whisper", "google.generativeai"}


class _StubLoader(importlib.abc.Loader):
    def create_module(self, spec):
        module = MagicMock(name=spec.name)
        module.__path__ = []
        module.__spec__ = spec
        return module

    def exec_module(self, module):
        pass


class _StubFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if not any(name == stub or name.startswith(stub + ".") for stub in STUBBED):
            return None
        return importlib.machinery.ModuleSpec(name, _StubLoader(), is_package=True)


sys.meta_path.append(_StubFinder())  # after the normal finders: a real install always wins
