"""
User manuals and About windows of the Bagheera applications.

Each application has a Markdown manual per language in ``doc/`` of the
source tree (``Bagheera Manager User Manual (en).md``, ``Manual de uso de
Bagheera Manager (es).md``...), installed with their pictures in
``<data dir>/bagheera/doc`` (see "manual" in pyproject.toml).
``show_manual()`` opens the one of the current language, or the English one
when there is none, in a ``ManualDialog``.

Classes:
    ManualDialog: Window that shows a Markdown manual.

Functions:
    manual_dirs: The folders searched for the manuals.
    find_manual: The manual of an application in a language.
    show_manual: Open the manual of an application.
    show_about: The About window of an application.
    menu_button: The "…" button of a menu.
"""
import logging
import os
import re
import sys
import unicodedata
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import (
    QDesktopServices, QIcon, QKeySequence, QTextCursor, QTextDocument)
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QMessageBox, QTextBrowser, QToolButton,
    QVBoxLayout)

from .i18n import i18nc

logger = logging.getLogger(__name__)

# Folder of the manuals, before the installed ones.
DOC_DIR_ENV = "BAGHEERA_DOC_DIR"
# The manuals of the source tree: src/bagheerainfo/gui -> doc.
SOURCE_DOC_DIR = Path(__file__).resolve().parents[3] / "doc"
FALLBACK_LANGUAGE = "en"
AUTHOR = "Ignacio Serantes"

# Applications whose manual can be shown, by the name in its file.
MANAGER = "Manager"
IMAGE_VIEWER = "Image Viewer"
SEARCH = "Search"
TAGS = "Tags"

_PUNCTUATION = re.compile(r"[^\w\- ]")


def manual_dirs() -> list[Path]:
    """Return the folders searched for the manuals, in order."""
    dirs = []
    if os.environ.get(DOC_DIR_ENV):
        dirs.append(Path(os.environ[DOC_DIR_ENV]))
    dirs.append(SOURCE_DOC_DIR)
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.expanduser(
        "~/.local/share")
    data_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    # pip installs the data files under its prefix (a virtual environment).
    prefix_share = os.path.join(sys.prefix, "share")
    for base in [data_home, prefix_share, *data_dirs.split(":")]:
        if base:
            folder = Path(base) / "bagheera" / "doc"
            if folder not in dirs:
                dirs.append(folder)
    return dirs


def _file_names(application: str, language: str) -> list[str]:
    """Return the names the manual of an application can have."""
    return [f"Bagheera {application} User Manual ({language}).md",
            f"Manual de uso de Bagheera {application} ({language}).md"]


def find_manual(application: str, language: str | None) -> Path | None:
    """Return the manual of an application in a language.

    Args:
        application (str): The application, as in the name of its manual
            (MANAGER, IMAGE_VIEWER, SEARCH, TAGS).
        language (str | None): A language code such as ``"es"`` or
            ``"gl_ES"``.

    Returns:
        Path | None: The manual in the language, else the English one;
            None when neither is found.
    """
    languages = []
    if language:
        languages.append(language.split("_")[0].split(".")[0].lower())
    if FALLBACK_LANGUAGE not in languages:
        languages.append(FALLBACK_LANGUAGE)
    folders = manual_dirs()
    for code in languages:
        for folder in folders:
            for name in _file_names(application, code):
                path = folder / name
                if path.is_file():
                    return path
    return None


def heading_anchor(text: str) -> str:
    """Return the anchor of a heading as GitHub makes it.

    ``"8. Pestaña Etiquetas"`` becomes ``"8-pestaña-etiquetas"``: the
    manuals link their sections this way.
    """
    text = unicodedata.normalize("NFC", text.strip().lower())
    return _PUNCTUATION.sub("", text).replace(" ", "-")


class ManualDialog(QDialog):
    """Window that shows a Markdown manual with its pictures.

    The links to sections of the manual move to them; the others open in
    the program of the desktop.
    """

    def __init__(self, path, title, parent=None):
        """Show a manual.

        Args:
            path (Path): The Markdown file.
            title (str): Title of the window.
            parent (QWidget | None): The window it belongs to.
        """
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowIcon(QIcon.fromTheme("help-contents"))
        self.resize(900, 760)
        self.path = Path(path)
        self.browser = QTextBrowser()
        self.browser.setOpenLinks(False)
        self.browser.anchorClicked.connect(self._on_anchor_clicked)
        # The relative pictures are found next to the file.
        self.browser.setSource(QUrl.fromLocalFile(str(self.path)),
                               QTextDocument.MarkdownResource)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.close)
        layout = QVBoxLayout(self)
        layout.addWidget(self.browser)
        layout.addWidget(buttons)

    def _on_anchor_clicked(self, url):
        source = self.browser.source()
        if url.fragment() and (
                url.isRelative() and not url.path()
                or _without_fragment(url) == source):
            self.scroll_to_section(url.fragment(QUrl.FullyDecoded))
            return
        if url.isRelative():
            url = source.resolved(url)
        if url.isLocalFile() and url.path().endswith(".md"):
            # Another manual: shown here, if it is installed.
            if not Path(url.toLocalFile()).is_file():
                logger.warning("Linked manual not found: %s", url.toLocalFile())
                return
            fragment = url.fragment(QUrl.FullyDecoded)
            self.browser.setSource(_without_fragment(url),
                                   QTextDocument.MarkdownResource)
            if fragment:
                self.scroll_to_section(fragment)
            return
        QDesktopServices.openUrl(url)

    def scroll_to_section(self, anchor):
        """Move to the heading whose anchor is the given one.

        Args:
            anchor (str): The anchor, as GitHub makes it from the heading.

        Returns:
            bool: Whether the heading was found.
        """
        anchor = unicodedata.normalize("NFC", anchor.lower())
        block = self.browser.document().begin()
        while block.isValid():
            if block.blockFormat().headingLevel() and \
                    heading_anchor(block.text()) == anchor:
                # At the end first, so that the heading is left at the top.
                self.browser.moveCursor(QTextCursor.End)
                cursor = QTextCursor(block)
                self.browser.setTextCursor(cursor)
                self.browser.ensureCursorVisible()
                return True
            block = block.next()
        return False


def _without_fragment(url):
    """Return the URL without its fragment."""
    # PySide accepts only the flags type here, not the bare option.
    return url.adjusted(QUrl.FormattingOptions(QUrl.RemoveFragment))


def show_manual(parent, application, language, title=None):
    """Open the manual of an application in the window it belongs to.

    The window is kept and shown again while it is open.

    Args:
        parent (QWidget): The main window of the application.
        application (str): MANAGER, IMAGE_VIEWER, SEARCH or TAGS.
        language (str | None): The language of the application.
        title (str | None): Title of the window; "Bagheera <application>
            Help" by default.

    Returns:
        ManualDialog | None: The window, or None when the manual was not
            found (the user is told).
    """
    path = find_manual(application, language)
    if path is None:
        logger.warning("No manual of Bagheera %s in %s", application,
                       [str(folder) for folder in manual_dirs()])
        QMessageBox.warning(parent, i18nc("@title:window", "Help"), i18nc(
            "@info", "The manual of Bagheera %1 was not found.", application))
        return None
    dialog = getattr(parent, "_manual_dialog", None)
    if dialog is not None and dialog.path == path:
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog
    if dialog is not None:
        dialog.close()
    dialog = ManualDialog(path, title or i18nc(
        "@title:window", "Bagheera %1 Help", application), parent)
    dialog.setAttribute(Qt.WA_DeleteOnClose)
    dialog.destroyed.connect(lambda: _forget_dialog(parent, dialog))
    parent._manual_dialog = dialog
    dialog.show()
    return dialog


def _forget_dialog(parent, dialog):
    if getattr(parent, "_manual_dialog", None) is dialog:
        parent._manual_dialog = None


def help_shortcut():
    """Return the standard shortcut of the help (F1)."""
    return QKeySequence(QKeySequence.HelpContents)


def show_about(parent, name, version, description):
    """Show the About window of an application.

    Args:
        parent (QWidget): The main window of the application.
        name (str): The name of the application.
        version (str): Its version.
        description (str): What it is, already translated.
    """
    import html  # Its table of entities is only needed here.
    credits = i18nc(
        "@info", "Vibe-coded by %1 (the AI did the typing), but mostly thanks to "
        "the work of the good people at KDE and Qt.", AUTHOR)
    QMessageBox.about(
        parent, i18nc("@title:window", "About %1", name),
        f"<b>{html.escape(name)}</b> v{html.escape(version)}<br><br>"
        f"{html.escape(description)}<br><br>{html.escape(credits)}")


def menu_button(menu):
    """Return the "…" button that opens a menu at once.

    Args:
        menu (QMenu): The menu, which the caller keeps.

    Returns:
        QToolButton: The button, with the overflow icon of the theme or
            "…" when the theme has none.
    """
    button = QToolButton()
    button.setText("…")
    button.setIcon(QIcon.fromTheme("overflow-menu", QIcon.fromTheme("application-menu")))
    button.setToolTip(i18nc("@info:tooltip", "Menu"))
    button.setAccessibleName(i18nc("@label", "Menu"))
    button.setFocusPolicy(Qt.NoFocus)
    button.setPopupMode(QToolButton.InstantPopup)
    button.setStyleSheet("QToolButton::menu-indicator { image: none; }")
    button.setMenu(menu)
    return button
