#!/usr/bin/env python3
import argparse
import sys
import os
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QIcon
from .app import BagheeraSearchWindow, PROG_ID, leave_application


def _parse_arguments(argv):
    """Return the options of the command line; Qt keeps the rest."""
    parser = argparse.ArgumentParser(prog="bagheeragui", add_help=False)
    # Bagheera Manager opens the files of a name here (see its Files tab).
    parser.add_argument("--query", help=argparse.SUPPRESS)
    parser.add_argument("--directory", help=argparse.SUPPRESS)
    args, _unknown = parser.parse_known_args(argv[1:])
    return args


def main():
    args = _parse_arguments(sys.argv)
    from bagheerainfo.core.paths import migrate_legacy_dirs
    migrate_legacy_dirs()
    app = QApplication(sys.argv)
    app.setApplicationName("Bagheera Search GUI")
    app.setDesktopFileName(PROG_ID)

    # Attempt to use system icon theme (default to KDE Breeze)
    if QIcon.themeName() == "":
        QIcon.setThemeName("breeze-dark")

    # The installed icon of the theme, else the one of the package.
    icon_path = os.path.join(
        os.path.dirname(__file__), "..", "assets", f"{PROG_ID}.svg")
    app.setWindowIcon(QIcon.fromTheme(PROG_ID, QIcon(icon_path)))

    window = BagheeraSearchWindow()
    window.show()
    if args.directory:
        window.dir_input.setEditText(args.directory)
    if args.query:
        window.query_input.setEditText(args.query)
        QTimer.singleShot(0, window.perform_search)

    leave_application(app.exec())


if __name__ == "__main__":
    main()
