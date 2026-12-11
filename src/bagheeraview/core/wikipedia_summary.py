"""Compatibility name of bagheerainfo.gui.wikipedia_summary.

The module moved to bagheerainfo, shared by every application of the
suite. This module is the same module object, so the old imports (and the
tests patching its attributes) keep working.
"""
import sys

from bagheerainfo.gui import wikipedia_summary as _module

sys.modules[__name__] = _module
