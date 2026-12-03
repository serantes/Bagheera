"""
Command line entry point of Bagheera Image Viewer.

Reads the folder options (see bagheeraview.paths) before the application is
imported, because its constants are computed on import.
"""
import sys

from .paths import apply_dir_options


def main():
    """Apply the folder options and start the application."""
    try:
        sys.argv[1:] = apply_dir_options(sys.argv[1:])
    except ValueError as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(2)
    from .core.app import main as app_main
    app_main()
