"""Compatibility name of bagheerainfo.gui.aliasui.

The module moved to bagheerainfo, shared by every application of the
suite. This module is the same module object, so the old imports (and the
tests patching its attributes) keep working.
"""
import sys

from bagheerainfo.gui import aliasui as _module

sys.modules[__name__] = _module
