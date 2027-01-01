"""
User manuals and About windows of the Bagheera applications.

Each application has a Markdown manual per language in ``doc/`` of the
source tree (``Bagheera Manager User Manual (en).md``, ``Manual de uso de
Bagheera Manager (es).md``...), installed with their pictures in
``<data dir>/bagheera/doc`` (see "manual" in pyproject.toml).
``show_manual()`` opens the one of the current language, or the English one
when there is none, in a ``ManualDialog``.

Classes:
    ManualDialog: Window that shows a Markdown manual, with its contents in
        a tree and a search field.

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
from functools import cache
from pathlib import Path

from PySide6.QtCore import QRegularExpression, Qt, QUrl
from PySide6.QtGui import (
    QDesktopServices, QIcon, QKeySequence, QShortcut, QTextCursor, QTextDocument,
    QTextLength)
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLineEdit, QMessageBox, QPushButton, QSplitter,
    QTextBrowser, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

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


@cache
def _accented_letters() -> dict[str, str]:
    """Return the accented letters of each plain one, in lower case."""
    letters = {}
    for code in range(0xC0, 0x180):
        plain, *accents = unicodedata.normalize("NFD", chr(code))
        if accents and chr(code).islower():
            letters[plain] = letters.get(plain, "") + chr(code)
    return letters


def search_expression(text: str) -> QRegularExpression:
    """Return the expression that finds a text typed without its accents.

    ``"busqueda"`` also finds ``"Búsqueda"``, but a letter typed with its
    accent is only found with it: ``"año"`` is not in ``"verano"``.

    Args:
        text (str): The text to find.

    Returns:
        QRegularExpression: The expression, which ignores the case.
    """
    accented = _accented_letters()
    pattern = ""
    for char in unicodedata.normalize("NFC", text):
        others = accented.get(char.lower())
        pattern += f"[{char}{others}]" if others else QRegularExpression.escape(char)
    return QRegularExpression(
        pattern, QRegularExpression.PatternOption.CaseInsensitiveOption
        | QRegularExpression.PatternOption.UseUnicodePropertiesOption)


class ManualDialog(QDialog):
    """Window that shows a Markdown manual with its pictures.

    The sections of the manual are in a tree at the left, and the field at
    the top searches its text. The links to sections of the manual move to
    them; the others open in the program of the desktop.
    """

    # The shortcuts of the viewer work in all its windows but in these.
    handles_own_shortcuts = True

    def __init__(self, path, title, parent=None):
        """Show a manual.

        Args:
            path (Path): The Markdown file.
            title (str): Title of the window.
            parent (QWidget | None): The window it belongs to.
        """
        super().__init__(parent, Qt.Window)
        self.setWindowTitle(title)
        self.setWindowIcon(QIcon.fromTheme("help-contents"))
        self.resize(1100, 760)
        self.path = Path(path)
        # Position in the document of each section, by its anchor.
        self._positions = {}

        self.browser = QTextBrowser()
        self.browser.setOpenLinks(False)
        self.browser.anchorClicked.connect(self._on_anchor_clicked)
        self.contents = QTreeWidget()
        self.contents.setHeaderHidden(True)
        self.contents.setAccessibleName(i18nc("@label", "Contents"))
        self.contents.itemClicked.connect(self._on_section_chosen)
        self.contents.itemActivated.connect(self._on_section_chosen)

        self.search = QLineEdit()
        self.search.setPlaceholderText(
            i18nc("@info:placeholder", "Search the manual, then Enter"))
        self.search.setClearButtonEnabled(True)
        self.search.returnPressed.connect(self.find_next)
        search_row = QHBoxLayout()
        search_row.addWidget(self.search)
        for text, icon, slot in (
                (i18nc("@action:button Previous match in the manual", "Previous"),
                 "go-up-search", self.find_previous),
                (i18nc("@action:button Next match in the manual", "Next"),
                 "go-down-search", self.find_next)):
            button = QPushButton(QIcon.fromTheme(icon), text)
            # Otherwise Enter in the search field would also press it.
            button.setAutoDefault(False)
            button.clicked.connect(slot)
            search_row.addWidget(button)
        QShortcut(QKeySequence(QKeySequence.Find), self, self._focus_search)
        QShortcut(QKeySequence(QKeySequence.FindNext), self, self.find_next)
        QShortcut(QKeySequence(QKeySequence.FindPrevious), self, self.find_previous)

        splitter = QSplitter()
        splitter.addWidget(self.contents)
        splitter.addWidget(self.browser)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([320, 780])
        layout = QVBoxLayout(self)
        layout.addLayout(search_row)
        layout.addWidget(splitter)
        self._load(QUrl.fromLocalFile(str(self.path)))

    def _load(self, url):
        """Show a manual and its contents.

        Args:
            url (QUrl): The Markdown file. Its relative pictures are found
                next to it.
        """
        self.browser.setSource(url, QTextDocument.MarkdownResource)
        self.browser.document().setDocumentMargin(16)
        self._fit_pictures()
        self._fill_contents()

    def _fit_pictures(self):
        """Shrink the pictures that are wider than the view."""
        whole_width = QTextLength(QTextLength.PercentageLength, 100)
        cursor = QTextCursor(self.browser.document())
        block = self.browser.document().begin()
        while block.isValid():
            for fragment in [part.fragment() for part in block]:
                if fragment.charFormat().isImageFormat():
                    picture = fragment.charFormat().toImageFormat()
                    picture.setMaximumWidth(whole_width)
                    cursor.setPosition(fragment.position())
                    cursor.setPosition(fragment.position() + fragment.length(),
                                       QTextCursor.KeepAnchor)
                    cursor.setCharFormat(picture)
            block = block.next()

    def _fill_contents(self):
        """Build the tree of sections from the headings of the document."""
        self.contents.clear()
        self._positions.clear()
        parents = {0: self.contents.invisibleRootItem()}
        block = self.browser.document().begin()
        while block.isValid():
            level = block.blockFormat().headingLevel()
            if level:
                text = block.text()
                parents = {key: item for key, item in parents.items() if key < level}
                item = QTreeWidgetItem(parents[max(parents)], [text])
                item.setToolTip(0, text)
                item.setData(0, Qt.UserRole, block.position())
                parents[level] = item
                self._positions.setdefault(heading_anchor(text), block.position())
            block = block.next()
        self.contents.expandToDepth(0)

    def _on_section_chosen(self, item, _column=0):
        self._go_to(item.data(0, Qt.UserRole))

    def _go_to(self, position):
        """Show a position of the document at the top of the view."""
        cursor = QTextCursor(self.browser.document())
        cursor.setPosition(position)
        self.browser.setTextCursor(cursor)
        bar = self.browser.verticalScrollBar()
        bar.setValue(bar.value() + self.browser.cursorRect().top())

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
            self._load(_without_fragment(url))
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
        position = self._positions.get(unicodedata.normalize("NFC", anchor.lower()))
        if position is None:
            return False
        self._go_to(position)
        return True

    def _focus_search(self):
        self.search.setFocus(Qt.ShortcutFocusReason)
        self.search.selectAll()

    def find_next(self):
        """Go to the next match of the searched text."""
        self._find(QTextDocument.FindFlag(0), QTextCursor.Start)

    def find_previous(self):
        """Go to the previous match of the searched text."""
        self._find(QTextDocument.FindBackward, QTextCursor.End)

    def _find(self, flags, other_end):
        """Search the text, and again from the other end when it is not found.

        Args:
            flags (QTextDocument.FindFlag): The direction.
            other_end (QTextCursor.MoveOperation): Where the search goes on.
        """
        if not self.search.text():
            return
        expression = search_expression(self.search.text())
        if self.browser.find(expression, flags):
            return
        previous = self.browser.textCursor()
        bar = self.browser.verticalScrollBar()
        scrolled = bar.value()
        self.browser.moveCursor(other_end)
        if not self.browser.find(expression, flags):
            self.browser.setTextCursor(previous)
            bar.setValue(scrolled)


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
