"""
Private folder of bundled third-party libraries.

Distribution packages may ship the Python libraries that the distribution
lacks, or ships broken, in ``<prefix>/<platlibdir>/bagheera/vendor`` (for
example ``/usr/lib64/bagheera/vendor``). The folder is outside site-packages,
so other programs never see those libraries and they never clash with a
system package of the same name published later.
"""
import os
import sys

VENDOR_DIR = os.path.join(sys.prefix, sys.platlibdir, "bagheera", "vendor")


def add_vendor_path(vendor_dir=VENDOR_DIR):
    """
    Puts the bundled libraries first on sys.path, when they are installed.

    They go before site-packages so that a bundled library wins over a system
    copy of the same library, which may be broken. Does nothing when the
    folder does not exist (development checkouts, virtual environments).

    Args:
        vendor_dir (str): The folder holding the bundled libraries.

    Returns:
        bool: True when the folder is on sys.path.
    """
    if not os.path.isdir(vendor_dir):
        return False
    if vendor_dir not in sys.path:
        sys.path.insert(0, vendor_dir)
    return True
