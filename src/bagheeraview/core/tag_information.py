"""Compatibility name of bagheerainfo.core.store.

The tag information store moved to bagheerainfo, shared by every
application of the suite. This module is the same module object, so the
old imports (and the tests patching its attributes) keep working.
"""
import sys

from bagheerainfo.core import store as _store

sys.modules[__name__] = _store
