"""
Command line entry point of Bagheera Image Viewer.

Reads the folder options (see bagheeraview.paths) before the application is
imported, because its constants are computed on import.
"""
import sys

from .core.i18n import i18nc
from .paths import apply_dir_options


def main():
    """Apply the folder options and start the application."""
    try:
        sys.argv[1:] = apply_dir_options(sys.argv[1:])
    except ValueError as error:
        # The configuration (and its language) is not loaded yet: the
        # message follows BAGHEERA_LANG or the system language.
        print(i18nc("@info:shell", "Error: %1", error), file=sys.stderr)
        sys.exit(2)
    from bagheerainfo.core.paths import migrate_legacy_dirs
    migrate_legacy_dirs()
    from .core.app import main as app_main
    app_main()
