#!/usr/bin/env python3
"""
Command line entry point of Bagheera Manager.

The folder options of Bagheera Image Viewer (``--config-dir`` and
``--data-dir``) are read before the viewer's modules are imported, because
their constants (the configuration, the tag information store) are
computed on import.
"""
import argparse
import os
import sys

from .. import __version__
from .i18n import i18nc, set_language

PROG_ID = "bagheeramanager"


def build_parser() -> argparse.ArgumentParser:
    """Return the parser of the command line arguments."""
    parser = argparse.ArgumentParser(
        prog=PROG_ID,
        description=i18nc(
            "@info:shell",
            "Manage the people, groups, albums and tags of the files."))
    parser.add_argument(
        "--config-dir", metavar="DIR",
        help=i18nc("@info:shell", "folder of the Bagheera configuration"))
    parser.add_argument(
        "--data-dir", metavar="DIR",
        help=i18nc("@info:shell", "folder of the Bagheera data (tag information and aliases)"))
    parser.add_argument(
        "--no-read", action="store_true",
        help=i18nc("@info:shell", "do not read the names of the files at start (F5 reads them)"))
    parser.add_argument(
        "--tag", metavar="TAG",
        help=i18nc("@info:shell", "show this tag, or the person linked to it"))
    parser.add_argument("--version", action="version",
                        version=f"%(prog)s {__version__}")
    return parser


def main():
    """Parse the arguments and open the window."""
    args = build_parser().parse_args()
    from bagheerainfo.core.paths import (
        CONFIG_DIR_ENV, DATA_DIR_ENV, migrate_legacy_dirs)
    for value, variable in ((args.config_dir, CONFIG_DIR_ENV),
                            (args.data_dir, DATA_DIR_ENV)):
        if value:
            os.environ[variable] = os.path.abspath(os.path.expanduser(value))
    migrate_legacy_dirs()

    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv[:1])
    app.setApplicationName("Bagheera Manager")
    app.setDesktopFileName(PROG_ID)
    if QIcon.themeName() == "":
        QIcon.setThemeName("breeze-dark")
    icon_path = os.path.join(os.path.dirname(__file__), "..", "assets",
                             f"{PROG_ID}.svg")
    app.setWindowIcon(QIcon.fromTheme(PROG_ID, QIcon(icon_path)))

    # Importing the viewer's modules loads its configuration, and with it
    # the language chosen in the viewer, used here too.
    from bagheeraview.core.constants import APP_CONFIG
    from bagheeraview.core.i18n import SYSTEM_LANGUAGE
    language = (os.getenv("BAGHEERA_LANG")
                or APP_CONFIG.get("language", SYSTEM_LANGUAGE))
    set_language(language)
    try:
        # Its window with the Baloo information of a file is used here.
        from bagheeragui.gui.i18n import set_language as set_gui_language
        set_gui_language(language)
    except ImportError:
        pass

    from .splash import StartupSplash
    splash = StartupSplash("Bagheera Manager", __version__, app.windowIcon(), 3)
    splash.show()
    splash.set_step(0, i18nc("@info:progress", "Loading the modules…"))
    from .app import ManagerWindow

    splash.set_step(1, i18nc("@info:progress", "Reading the people, groups and albums…"))
    window = ManagerWindow(harvest_on_start=not args.no_read)
    splash.set_step(2, i18nc("@info:progress", "Showing the names…"))
    window.show()
    if args.tag:
        window.show_tag(args.tag)
    # The names are shown, and the Baloo index read again if it changed,
    # once the event loop runs: the splash closes when the window has all
    # its data and is painted.
    splash.set_busy()
    splash.wait_for(window)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
