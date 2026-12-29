#!/usr/bin/env python3
"""Dual-mode Markdown editor: rendered view and plain text editing.

The module can be used in two ways.

Standalone::

    python md_editor.py [file.md]

Embedded in another PySide6 project::

    from md_editor import MarkdownEditorWidget

    editor = MarkdownEditorWidget(filepath="notes.md")
    layout.addWidget(editor)
    editor.status_message.connect(statusbar.showMessage)
    text = editor.get_markdown_text()

Importing the module has no side effects: no ``QApplication`` is created
and nothing is shown until ``main()`` is called.
"""

import base64
import os
import re
import shlex
import sys
from typing import Callable, List, Optional
from urllib.parse import quote

from PySide6.QtCore import QEvent, QMimeDatabase, QObject, Qt, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QDesktopServices,
    QFont,
    QFontDatabase,
    QKeyEvent,
    QKeySequence,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QSizePolicy,
    QStackedWidget,
    QTextBrowser,
    QToolBar,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

if __package__:
    from ..core.files import replace_file
    from ..core.plugins import list_plugins
    from .background import BackgroundCall
    from .i18n import i18nc, i18ncp
    from .wikipedia_summary import (
        WikipediaError,
        fetch_image,
        select_wikipedia_summary,
    )
else:
    from bagheerainfo.core.files import replace_file
    from bagheerainfo.core.plugins import list_plugins
    from background import BackgroundCall
    from i18n import i18nc, i18ncp
    from wikipedia_summary import (
        WikipediaError,
        fetch_image,
        select_wikipedia_summary,
    )

__all__ = [
    "DualModeMarkdownWidget",
    "MainWindow",
    "MarkdownEditorWidget",
    "PROFILE_TEMPLATE",
    "PlainTextEdit",
    "main",
]

EDITOR_FONT_SIZE = 10
WEB_SCHEMES = ("http", "https", "mailto")
HEADING_MARKER = re.compile(r"^#{1,6} ")
BULLET_MARKER = re.compile(r"^- ")
NUMBER_MARKER = re.compile(r"^\d+\. ")
QUOTE_MARKER = re.compile(r"^> ")
PROFILE_TEMPLATE = (
    ""
)


class PlainTextEdit(QPlainTextEdit):
    """Plain text editor with a fixed font that cannot be zoomed.

    ``QPlainTextEdit`` stores and pastes only unformatted text, so no
    colors, styles or rich content can ever enter the document. Undo and
    redo (Ctrl+Z, Ctrl+Y, Ctrl+Shift+Z) are built in.
    """

    def __init__(self, font: QFont, parent: Optional[QWidget] = None):
        """Create the editor with a fixed font.

        Args:
            font: The font and size used for all the text.
            parent: Optional parent widget.
        """
        super().__init__(parent)
        self.setFont(font)
        self.document().setDefaultFont(font)

        # A style sheet takes precedence over the application font and
        # style, so the font cannot be altered from outside.
        self.setStyleSheet(
            "QPlainTextEdit {"
            f" font-family: '{font.family()}';"
            f" font-size: {font.pointSize()}pt;"
            " }"
        )

    def wheelEvent(self, event):
        """Ignore Ctrl+wheel so the font size is never changed.

        Args:
            event: The wheel event.
        """
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            event.ignore()
            return
        super().wheelEvent(event)

    @staticmethod
    def _qt_len(text: str) -> int:
        """Return the length of ``text`` in Qt units (UTF-16 code units).

        Args:
            text: Any string.

        Returns:
            The number of UTF-16 code units, which is what Qt uses for
            cursor positions.
        """
        return len(text.encode("utf-16-le")) // 2

    def _replace_selection(
        self, new_text: str, select_offset: int, select_text: str
    ):
        """Replace the selection and select part of the new text.

        The whole change is a single undo step.

        Args:
            new_text: Text that replaces the current selection.
            select_offset: Offset in ``new_text`` where the new selection
                starts, in characters.
            select_text: The part of ``new_text`` to select afterwards.
        """
        cursor = self.textCursor()
        start = cursor.selectionStart()
        cursor.beginEditBlock()
        cursor.insertText(new_text)
        cursor.endEditBlock()

        begin = start + self._qt_len(new_text[:select_offset])
        cursor.setPosition(begin)
        cursor.setPosition(
            begin + self._qt_len(select_text),
            QTextCursor.MoveMode.KeepAnchor,
        )
        self.setTextCursor(cursor)

    def _selected_text(self) -> str:
        """Return the selected text with ``\\n`` as line separator.

        Returns:
            The selected text, or an empty string.
        """
        return self.textCursor().selectedText().replace("\u2029", "\n")

    def wrap_selection(self, before: str, after: str, placeholder: str):
        """Wrap the selection with Markdown markers, or unwrap it.

        With no selection, ``placeholder`` is inserted between the markers
        and selected. If the selection already starts with ``before`` and
        ends with ``after``, the markers are removed instead.

        Args:
            before: Marker inserted before the text.
            after: Marker inserted after the text.
            placeholder: Text used when nothing is selected.
        """
        selected = self._selected_text()
        wrapped = (
            len(selected) >= len(before) + len(after)
            and selected.startswith(before)
            and selected.endswith(after)
        )
        if wrapped:
            inner = selected[len(before):len(selected) - len(after)]
            self._replace_selection(inner, 0, inner)
        else:
            inner = selected or placeholder
            self._replace_selection(
                before + inner + after, len(before), inner
            )

    def _target_blocks(self) -> list:
        """Return the non-blank lines touched by the selection.

        Returns:
            The text blocks to format. If every touched line is blank,
            all of them are returned.
        """
        cursor = self.textCursor()
        document = self.document()
        first = document.findBlock(cursor.selectionStart())
        last = document.findBlock(cursor.selectionEnd())
        if (
            cursor.hasSelection()
            and last.blockNumber() != first.blockNumber()
            and cursor.selectionEnd() == last.position()
        ):
            # The selection ends at the very start of a line: ignore it.
            last = last.previous()

        blocks = []
        block = first
        while block.isValid():
            blocks.append(block)
            if block.blockNumber() == last.blockNumber():
                break
            block = block.next()

        return [blk for blk in blocks if blk.text().strip()] or blocks

    def toggle_line_prefix(
        self, make_prefix: Callable[[int], str], marker: "re.Pattern"
    ):
        """Add, replace or remove a Markdown prefix on the selected lines.

        If every line already has exactly the requested prefix, the prefix
        is removed. Otherwise any existing marker is replaced.

        Args:
            make_prefix: Function that gives the prefix for the n-th line
                of the selection, starting at 0.
            marker: Pattern that matches an existing prefix of the same
                kind at the start of a line.
        """
        blocks = self._target_blocks()
        prefixes = [make_prefix(index) for index in range(len(blocks))]

        def existing(block) -> str:
            match = marker.match(block.text())
            return match.group(0) if match else ""

        remove_all = all(
            existing(block) == prefix
            for block, prefix in zip(blocks, prefixes)
        )

        cursor = self.textCursor()
        cursor.beginEditBlock()
        for block, prefix in zip(blocks, prefixes):
            edit = QTextCursor(block)
            old = existing(block)
            if old:
                edit.movePosition(
                    QTextCursor.MoveOperation.NextCharacter,
                    QTextCursor.MoveMode.KeepAnchor,
                    len(old),
                )
                edit.removeSelectedText()
            if not remove_all:
                edit.insertText(prefix)
        cursor.endEditBlock()

    def set_heading(self, level: int):
        """Turn the selected lines into headings of the given level.

        Args:
            level: Heading level, from 1 to 6.
        """
        prefix = "#" * level + " "
        self.toggle_line_prefix(lambda _index: prefix, HEADING_MARKER)

    def toggle_bullet_list(self):
        """Toggle a bullet list on the selected lines."""
        self.toggle_line_prefix(lambda _index: "- ", BULLET_MARKER)

    def toggle_numbered_list(self):
        """Toggle a numbered list on the selected lines."""
        self.toggle_line_prefix(
            lambda index: f"{index + 1}. ", NUMBER_MARKER
        )

    def toggle_quote(self):
        """Toggle a block quote on the selected lines."""
        self.toggle_line_prefix(lambda _index: "> ", QUOTE_MARKER)

    def insert_link(self):
        """Insert a Markdown link and select its address.

        The selected text, if any, becomes the link text.
        """
        text = self._selected_text() or "link text"
        address = "https://"
        self._replace_selection(
            f"[{text}]({address})", len(text) + 3, address
        )

    def insert_code_block(self):
        """Wrap the selection in a fenced code block, or unwrap it."""
        cursor = self.textCursor()
        block = self.document().findBlock(cursor.selectionStart())
        at_line_start = cursor.selectionStart() == block.position()
        before = "```\n" if at_line_start else "\n```\n"
        self.wrap_selection(before, "\n```", "code")

    def insert_rule(self):
        """Insert a horizontal rule after the current line."""
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        cursor.insertText("\n\n---\n")
        self.setTextCursor(cursor)


# Downloaded images by URL, shared by every editor (bounded).
_IMAGE_CACHE = {}
_IMAGE_CACHE_MAX = 64

# A Markdown image from the web: ![text](url), ![text](<url>) and an optional
# title. The address may have balanced parentheses, as in "Cat_(2).jpg".
_WEB_IMAGE = re.compile(
    r"!\[([^\]]*)\]\(\s*"
    r"(?:<(https://[^<>\n]+)>|(https://(?:[^\s()<>]|\([^\s()<>]*\))+))"
    r"(?:\s+(?:\"[^\"\n]*\"|'[^'\n]*'))?\s*\)")


def _image_mime_type(data):
    """Return the MIME type of an image from its content, "" if it is not one."""
    name = QMimeDatabase().mimeTypeForData(data).name()
    return name if name.startswith("image/") else ""


def _fetch_images(urls):
    """Download some images; return {url: bytes} and the error messages."""
    images, errors = {}, []
    for url in urls:
        try:
            # Addresses copied from a browser may have spaces or letters that
            # are not ASCII, which a request does not admit.
            data = fetch_image(quote(url, safe="%/:=&?~#+!$,;'@()*[]"))
        except (WikipediaError, ValueError) as exception:
            errors.append(str(exception))
            continue
        if _image_mime_type(data):
            images[url] = data
        else:
            errors.append(f"Not an image: {url}")
    return images, errors


class DualModeMarkdownWidget(QStackedWidget):
    """Widget that toggles between rendered Markdown and plain text editing.

    In view mode the Markdown is rendered read-only in a ``QTextBrowser``
    and links are clickable. In edit mode a separate ``QPlainTextEdit``
    shows the raw Markdown as pure plain text with a fixed monospace font
    and size: no formatting and no colors. Because the two modes use
    different widgets, nothing from the rendered view can leak into the
    editor.

    Attributes:
        raw_markdown: Last known Markdown source of the document.
        edit_mode: True while the widget is in plain text edit mode.
        viewer: The ``QTextBrowser`` used in view mode.
        editor: The ``PlainTextEdit`` used in edit mode.
    """

    image_load_failed = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None):
        """Initialize the widget in view mode.

        Args:
            parent: Optional parent widget.
        """
        super().__init__(parent)
        self.raw_markdown = ""
        self.edit_mode = False
        # Images being downloaded, and those that failed since the view was
        # last shown: these are tried again the next time it is.
        self._fetching_urls = set()
        self._failed_urls = set()

        edit_font = QFontDatabase.systemFont(
            QFontDatabase.SystemFont.FixedFont
        )
        edit_font.setPointSize(EDITOR_FONT_SIZE)

        self.viewer = QTextBrowser()
        self.editor = PlainTextEdit(edit_font)
        self.addWidget(self.viewer)
        self.addWidget(self.editor)

        # Links are handled manually in ``_on_anchor_clicked`` so that
        # local files never replace the document content.
        self.viewer.setOpenLinks(False)
        self.viewer.setOpenExternalLinks(False)
        self.viewer.anchorClicked.connect(self._on_anchor_clicked)

        self.set_view_mode()

    def get_markdown_text(self) -> str:
        """Return the current Markdown source, including unsaved edits.

        Returns:
            The Markdown text of the document.
        """
        if self.edit_mode:
            self.raw_markdown = self.editor.toPlainText()
        return self.raw_markdown

    def set_markdown_text(self, text: str):
        """Replace the document with ``text``, keeping the current mode.

        Args:
            text: The new Markdown source.
        """
        self.raw_markdown = text
        if self.edit_mode:
            self.set_edit_mode()
        else:
            self.set_view_mode()

    def _release_selection_and_focus(self):
        """Deselect any selected text and remove focus from the viewer."""
        cursor = self.viewer.textCursor()
        cursor.clearSelection()
        self.viewer.setTextCursor(cursor)
        self.viewer.clearFocus()
        self.editor.clearFocus()

    def set_view_mode(self):
        """Switch to the rendered Markdown view with clickable links."""
        if self.edit_mode:
            self.raw_markdown = self.editor.toPlainText()

        self._release_selection_and_focus()

        self.edit_mode = False
        self._failed_urls.clear()
        self.viewer.setMarkdown(self._markdown_for_view(self.raw_markdown))
        self.setCurrentWidget(self.viewer)

    def _on_images_fetched(self, urls, result, error):
        """Caches downloaded images and re-renders the view with them."""
        images, errors = result or ({}, [str(error)])
        for url, data in images.items():
            if len(_IMAGE_CACHE) >= _IMAGE_CACHE_MAX:
                _IMAGE_CACHE.pop(next(iter(_IMAGE_CACHE)))
            _IMAGE_CACHE[url] = data
        for message in errors:
            self.image_load_failed.emit(message)
        self._fetching_urls.difference_update(urls)
        self._failed_urls.update(set(urls) - set(images))
        if images and not self.edit_mode:
            self.viewer.setMarkdown(self._markdown_for_view(self.raw_markdown))

    def _markdown_for_view(self, markdown: str) -> str:
        """Embed the web images in rendered Markdown without editing source."""
        missing = []

        def embed_image(match: re.Match) -> str:
            url = match.group(2) or match.group(3)
            image_data = _IMAGE_CACHE.get(url)
            if image_data is None:
                # Downloaded in the background; the view is re-rendered then
                if (url not in self._fetching_urls
                        and url not in self._failed_urls):
                    missing.append(url)
                return match.group(0)

            image_src = (
                f"data:{_image_mime_type(image_data)};base64,"
                f"{base64.b64encode(image_data).decode('ascii')}"
            )
            return f"![{match.group(1)}]({image_src})"

        rendered = _WEB_IMAGE.sub(embed_image, markdown)
        if missing:
            self._fetching_urls.update(missing)
            urls = list(dict.fromkeys(missing))
            call = BackgroundCall(lambda: _fetch_images(urls), urls)
            call.done.connect(self._on_images_fetched)
            call.start()
        return rendered

    def set_edit_mode(self):
        """Switch to plain text editing with a fixed monospace font.

        Before switching, any selected text is deselected and the widgets
        lose focus, which avoids rendering glitches from the view mode.
        Loading the text resets the undo history, so the user can only
        undo their own edits.
        """
        self._release_selection_and_focus()

        self.edit_mode = True
        self.editor.setPlainText(self.raw_markdown)

        cursor = self.editor.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        self.editor.setTextCursor(cursor)
        self.setCurrentWidget(self.editor)

    def toggle_mode(self) -> bool:
        """Toggle between view and edit modes.

        Returns:
            True if the widget is now in edit mode, False otherwise.
        """
        if self.edit_mode:
            self.set_view_mode()
        else:
            self.set_edit_mode()
        return self.edit_mode

    def _on_anchor_clicked(self, url: QUrl):
        """Open web links externally and report local file links.

        Args:
            url: The link that was clicked in the rendered view.
        """
        if url.scheme() in WEB_SCHEMES:
            QDesktopServices.openUrl(url)
        else:
            QMessageBox.information(
                self,
                i18nc("@title:window", "Local File Detected"),
                i18nc("@info", "Accessing file path:\n%1",
                      url.toLocalFile() or url.toString()),
            )


class MarkdownEditorWidget(QWidget):
    """Reusable editor with toolbar, dual-mode text area and file handling.

    It is a plain ``QWidget``, so it can be placed in any layout, dialog or
    main window. It never touches the host application: user feedback is
    published through signals instead of a status bar.

    If ``filepath`` exists, its content is loaded. Otherwise the editor
    starts with a template, chosen in this order: the content of
    ``template_file`` if it exists, then ``template_text`` if given, and
    finally ``PROFILE_TEMPLATE``.

    Signals:
        status_message(str, int): Message and timeout in milliseconds.
        file_loaded(str): Emitted with the path after a file is loaded.
        file_saved(str): Emitted with the path after a file is saved.
        mode_changed(bool): Emitted with True when entering edit mode.

    Attributes:
        text_area: The inner ``DualModeMarkdownWidget``.
        toolbar: The toolbar with the save, mode and Markdown
            formatting controls.
        save_action: The save action. A host that already uses Ctrl+S can
            free the shortcut with ``save_action.setShortcut(QKeySequence())``.
        filepath: Path of the current document, or None.

    While the editor is shown and ``capture_keys`` is True, it keeps all
    key presses and shortcuts for itself. Only Ctrl+Q is passed on, and
    the editor's own shortcuts (save, bold, italic, link) keep working.
    System shortcuts such as Alt+Tab cannot be captured by any
    application.

    When the window that contains the editor is closed, the user is asked
    about unsaved changes automatically, and the window stays open if
    they cancel. A host does not need extra code for this, but it can
    call ``maybe_save`` or ``has_unsaved_changes`` itself, for example
    before closing a tab.
    """

    status_message = Signal(str, int)
    file_loaded = Signal(str)
    file_saved = Signal(str)
    mode_changed = Signal(bool)

    def __init__(
        self,
        filepath: Optional[str] = None,
        template_text: Optional[str] = None,
        template_file: Optional[str] = None,
        parent: Optional[QWidget] = None,
        show_toolbar: bool = True,
        auto_load: bool = True,
        capture_keys: bool = True,
        tag: Optional[str] = None,
        split_toolbars: bool = False,
        confirm_close: bool = True,
    ):
        """Create the editor.

        Args:
            filepath: Optional path of a Markdown file to open.
            template_text: Optional Markdown text used as template instead
                of ``PROFILE_TEMPLATE``. An empty string gives an empty
                editor.
            template_file: Optional path of a file whose content is used
                as template when it exists.
            parent: Optional parent widget.
            show_toolbar: Whether to show the built-in toolbar. The
                ``save_file`` and ``toggle_mode`` methods stay available
                when it is hidden.
            auto_load: Whether to load the document on creation. Pass
                False to connect signals first and call ``load_file``
                later.
            capture_keys: Whether the editor takes every key press while
                it is shown, so the host application cannot react to
                them. Ctrl+Q is always left to the host.
            tag: Optional tag path used to search Wikipedia by its last
                path component.
            split_toolbars: Place Markdown formatting controls on a
                separate toolbar below the editor.
            confirm_close: Whether to ask the editor's file-save question
                when the containing window closes.
        """
        super().__init__(parent)
        self.capture_keys = capture_keys
        self.confirm_close = confirm_close
        self.wikipedia_query = (
            tag.rsplit("/", 1)[-1].strip() if tag else ""
        )
        self.filepath = filepath
        self.template_text = template_text
        self.template_file = template_file
        self.split_toolbars = split_toolbars
        # Text as last loaded or saved, to detect unsaved changes.
        self._saved_text = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.text_area = DualModeMarkdownWidget()
        self.text_area.image_load_failed.connect(self._on_image_failed)
        self.toolbar = self._create_toolbar()
        self.toolbar.setVisible(show_toolbar)

        layout.addWidget(self.toolbar)
        if self.split_toolbars:
            self.format_toolbar = QToolBar("Markdown Formatting", self)
            self._add_format_actions(self.format_toolbar)
            self.format_toolbar.setVisible(show_toolbar)
            layout.addWidget(self.format_toolbar)
        else:
            self.format_toolbar = self.toolbar
        layout.addWidget(self.text_area)

        # A host may not show status_message, as the information cards.
        self.image_notice = QLabel(self)
        self.image_notice.setTextFormat(Qt.TextFormat.PlainText)
        self.image_notice.setWordWrap(True)
        self.image_notice.setContentsMargins(8, 4, 8, 4)
        # A long address must not make the window wider.
        policy = self.image_notice.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
        self.image_notice.setSizePolicy(policy)
        layout.addWidget(self.image_notice)
        self._clear_image_notice()

        if auto_load:
            self.load_file()

    def _create_toolbar(self) -> QToolBar:
        """Create the toolbar with save, mode and formatting controls.

        Returns:
            The configured toolbar.
        """
        toolbar = QToolBar("Main Toolbar", self)

        self.save_action = QAction("💾", self)
        self.save_action.setShortcut(QKeySequence.StandardKey.Save)
        self.save_action.setToolTip(
            i18nc("@info:tooltip", "Save the document (Ctrl+S)"))
        self.save_action.triggered.connect(self.save_file)
        toolbar.addAction(self.save_action)
        # Also register it on the widget so the shortcut keeps working
        # when the toolbar is hidden.
        self.addAction(self.save_action)

        toolbar.addSeparator()

        self.mode_btn = QAction("👁️", self)
        self.mode_btn.setToolTip(
            i18nc("@info:tooltip", "Switch to Edit Mode (plain text)"))
        self.mode_btn.setCheckable(True)
        self.mode_btn.triggered.connect(
            lambda _checked=False: self.toggle_mode()
        )
        toolbar.addAction(self.mode_btn)
        mode_button = toolbar.widgetForAction(self.mode_btn)
        save_button = toolbar.widgetForAction(self.save_action)
        if mode_button is not None and save_button is not None:
            button_size = save_button.sizeHint()
            save_button.setFixedSize(button_size)
            mode_button.setFixedSize(button_size)

        self.wikipedia_action = QAction("Wikipedia", self)
        self.wikipedia_action.setToolTip(i18nc("@info:tooltip", "Search Wikipedia for the current tag"))
        self.wikipedia_action.setEnabled(bool(self.wikipedia_query))
        self.wikipedia_action.triggered.connect(
            lambda _checked=False: self._search_wikipedia()
        )
        # The button opens Wikipedia; its arrow, the list with the plugins.
        self.sources_menu = QMenu(self)
        self.sources_menu.setToolTipsVisible(True)
        self.sources_menu.aboutToShow.connect(self._list_sources)
        self.wikipedia_action.setMenu(self.sources_menu)
        toolbar.addAction(self.wikipedia_action)

        self._format_actions: List[QAction] = []
        if not self.split_toolbars:
            self._add_format_actions(toolbar)
        self._set_format_enabled(False)
        return toolbar

    def _add_format_actions(self, toolbar: QToolBar):
        """Add the Markdown formatting buttons to the toolbar.

        The buttons only work in edit mode and are disabled otherwise.

        Args:
            toolbar: The toolbar that receives the buttons.
        """
        editor = self.text_area.editor
        groups = [
            [
                ("B",
                 i18nc("@info:tooltip", "Bold (Ctrl+B)"), "Ctrl+B", "bold",
                 lambda: editor.wrap_selection("**", "**", "bold text")),
                ("I",
                 i18nc("@info:tooltip", "Italic (Ctrl+I)"), "Ctrl+I", "italic",
                 lambda: editor.wrap_selection("*", "*", "italic text")),
                ("S",
                 i18nc("@info:tooltip", "Strikethrough"), None, "strike",
                 lambda: editor.wrap_selection("~~", "~~", "text")),
                ("<>",
                 i18nc("@info:tooltip", "Inline code"), None, None,
                 lambda: editor.wrap_selection("`", "`", "code")),
            ],
            [
                ("H1",
                 i18nc("@info:tooltip", "Heading 1"), None, None,
                 lambda: editor.set_heading(1)),
                ("H2",
                 i18nc("@info:tooltip", "Heading 2"), None, None,
                 lambda: editor.set_heading(2)),
                ("H3",
                 i18nc("@info:tooltip", "Heading 3"), None, None,
                 lambda: editor.set_heading(3)),
            ],
            [
                (i18nc("@action:button", "• List"),
                 i18nc("@info:tooltip", "Bullet list"), None, None,
                 editor.toggle_bullet_list),
                (i18nc("@action:button", "1. List"),
                 i18nc("@info:tooltip", "Numbered list"), None, None,
                 editor.toggle_numbered_list),
                (i18nc("@action:button", "❝ Quote"),
                 i18nc("@info:tooltip", "Block quote"), None, None,
                 editor.toggle_quote),
            ],
            [
                (i18nc("@action:button", "🔗 Link"),
                 i18nc("@info:tooltip", "Link (Ctrl+K)"), "Ctrl+K", None,
                 editor.insert_link),
                (i18nc("@action:button", "{ } Block"),
                 i18nc("@info:tooltip", "Code block"), None, None,
                 editor.insert_code_block),
                (i18nc("@action:button", "― Rule"),
                 i18nc("@info:tooltip", "Horizontal rule"), None, None,
                 editor.insert_rule),
            ],
        ]

        for group in groups:
            toolbar.addSeparator()
            for label, tip, shortcut, style, callback in group:
                self._add_format_action(
                    toolbar, label, tip, shortcut, style, callback
                )

    def _add_format_action(
        self,
        toolbar: QToolBar,
        label: str,
        tooltip: str,
        shortcut: Optional[str],
        style: Optional[str],
        callback: Callable[[], None],
    ):
        """Create one formatting action and add it to the toolbar.

        Args:
            toolbar: The toolbar that receives the button.
            label: Text of the button.
            tooltip: Tooltip of the button.
            shortcut: Optional key sequence, active while the focus is
                inside the editor.
            style: ``"bold"``, ``"italic"``, ``"strike"`` or None; the
                font style of the button text.
            callback: Function that applies the formatting.
        """
        action = QAction(label, self)
        action.setToolTip(tooltip)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
            action.setShortcutContext(
                Qt.ShortcutContext.WidgetWithChildrenShortcut
            )
        action.triggered.connect(
            lambda _checked=False: self._apply_format(callback)
        )
        toolbar.addAction(action)
        # Also register it on the widget so the shortcut keeps working
        # when the toolbar is hidden.
        self.addAction(action)
        self._format_actions.append(action)

        button = toolbar.widgetForAction(action)
        if button is not None and style:
            font = button.font()
            font.setBold(style == "bold")
            font.setItalic(style == "italic")
            font.setStrikeOut(style == "strike")
            button.setFont(font)

    def _apply_format(self, callback: Callable[[], None]):
        """Run a formatting function and return the focus to the editor.

        Args:
            callback: Function that applies the formatting.
        """
        if not self.text_area.edit_mode:
            return
        callback()
        self.text_area.editor.setFocus()

    def _set_format_enabled(self, enabled: bool):
        """Enable or disable all the formatting actions.

        Args:
            enabled: True to enable them, False to disable them.
        """
        for action in self._format_actions:
            action.setEnabled(enabled)

    def get_markdown_text(self) -> str:
        """Return the current Markdown source, including unsaved edits.

        Returns:
            The Markdown text of the document.
        """
        return self.text_area.get_markdown_text()

    def set_markdown_text(self, text: str):
        """Replace the document content, keeping the current mode.

        Args:
            text: The new Markdown source.
        """
        self._clear_image_notice()
        self.text_area.set_markdown_text(text)

    def _clear_image_notice(self):
        """Forget the images that failed: the text is going to be shown."""
        self._failed_images = 0
        self.image_notice.clear()
        self.image_notice.hide()

    def _on_image_failed(self, error: str):
        """Tell that an image of the text could not be loaded.

        Args:
            error: Why, with its address.
        """
        self._failed_images += 1
        notice = i18ncp(
            "@info:status %2 is an error", "Could not load the image: %2",
            "Could not load %1 images. The last error is: %2",
            self._failed_images, error)
        self.image_notice.setText(notice)
        self.image_notice.show()
        self.status_message.emit(notice, 5000)

    def toggle_mode(self) -> bool:
        """Toggle between view and edit modes and update the toolbar.

        Returns:
            True if the editor is now in edit mode, False otherwise.
        """
        self._clear_image_notice()
        is_editing = self.text_area.toggle_mode()
        self.mode_btn.setChecked(is_editing)
        self._set_format_enabled(is_editing)
        if is_editing:
            self.mode_btn.setText("📖")
            self.mode_btn.setToolTip(i18nc(
                "@info:tooltip", "Switch to View Mode (rendered Markdown)"))
            self.status_message.emit(
                i18nc("@info:status", "Edit mode activated (Plain text)"), 2000)
        else:
            self.mode_btn.setText("👁️")
            self.mode_btn.setToolTip(
                i18nc("@info:tooltip", "Switch to Edit Mode (plain text)"))
            self.status_message.emit(
                i18nc("@info:status", "View mode activated (Rendered Markdown)"),
                2000)
        self.mode_changed.emit(is_editing)
        return is_editing

    def _list_sources(self):
        """Fill the list of where to look for the name.

        It is made again each time, so new plugins need no restart.
        """
        self.sources_menu.clear()
        self.sources_menu.addAction("Wikipedia", self._search_wikipedia)
        plugins = list_plugins()
        if plugins:
            self.sources_menu.addSeparator()
        for plugin in plugins:
            name = plugin.name.replace("&", "&&")
            if plugin.runnable:
                action = self.sources_menu.addAction(name)
                action.setToolTip(plugin.path)
                action.triggered.connect(
                    lambda _checked=False, chosen=plugin:
                        self._search_plugin(chosen)
                )
                continue
            action = self.sources_menu.addAction(i18nc(
                "@action:inmenu %1 is a program",
                "%1 (without execution permission)", name))
            action.setToolTip(i18nc(
                "@info:tooltip %1 is a command", "To use it, run: %1",
                f"chmod +x {shlex.quote(plugin.path)}"))
            action.setEnabled(False)

    def _search_wikipedia(self):
        """Insert the selected Wikipedia article into the document."""
        self._insert_found("Wikipedia", select_wikipedia_summary(
            self.wikipedia_query, parent=self
        ))

    def _search_plugin(self, plugin):
        """Insert what a plugin finds into the document.

        Args:
            plugin: The ``Plugin`` chosen in the list.
        """
        # Here: its dialog shows the text with the widget of this module.
        from bagheerainfo.gui.plugin_dialog import select_plugin_text
        self._insert_found(plugin.name, select_plugin_text(
            plugin, self.wikipedia_query, parent=self
        ))

    def _insert_found(self, source: str, markdown: Optional[str]):
        """Insert a text found, asking what to do with the current one.

        Args:
            source: Where it was found, for the question.
            markdown: The text accepted, or None.
        """
        if not markdown or not markdown.strip():
            return
        if not isValid(self):
            return  # The host replaced the editor during the search.

        current_text = self.get_markdown_text()
        if not current_text.strip():
            self.set_markdown_text(markdown)
            return

        message_box = QMessageBox(self)
        message_box.setIcon(QMessageBox.Icon.Question)
        message_box.setWindowTitle(source)
        message_box.setText(i18nc(
            "@info",
            "The editor already contains text. What would you like to do with the content of %1?",
            source))
        overwrite_button = message_box.addButton(
            i18nc("@label", "Overwrite"), QMessageBox.ButtonRole.AcceptRole
        )
        append_button = message_box.addButton(
            i18nc("@label", "Append"), QMessageBox.ButtonRole.ActionRole
        )
        message_box.addButton(
            i18nc("@label", "Cancel"), QMessageBox.ButtonRole.RejectRole
        )
        message_box.setDefaultButton(overwrite_button)
        message_box.exec()

        selected_button = message_box.clickedButton()
        if selected_button is overwrite_button:
            self.set_markdown_text(markdown)
        elif selected_button is append_button:
            separator = (
                "" if current_text.endswith("\n")
                else "\n\n"
            )
            self.set_markdown_text(current_text + separator + markdown)

    def get_template(self) -> str:
        """Return the template used when there is no document to load.

        Returns:
            The content of ``template_file`` if it exists and is readable,
            else ``template_text`` if it was given, else
            ``PROFILE_TEMPLATE``.
        """
        if self.template_file and os.path.exists(self.template_file):
            try:
                with open(self.template_file, "r", encoding="utf-8") as obj:
                    return obj.read()
            except (OSError, UnicodeDecodeError) as exception:
                QMessageBox.warning(
                    self,
                    i18nc("@title:window", "Template Error"),
                    i18nc("@info", "Could not read the template file:\n%1",
                          exception),
                )

        if self.template_text is not None:
            return self.template_text
        return PROFILE_TEMPLATE

    def load_file(self, path: Optional[str] = None) -> bool:
        """Load the document if it exists; otherwise load the template.

        Args:
            path: Optional new document path. If omitted, the current
                ``filepath`` is used.

        Returns:
            True if the document was read from a file, False if the
            template was loaded or the file could not be read.
        """
        if path is not None:
            self.filepath = path

        if self.filepath and os.path.exists(self.filepath):
            try:
                with open(self.filepath, "r", encoding="utf-8") as file_obj:
                    content = file_obj.read()
            except (OSError, UnicodeDecodeError) as exception:
                QMessageBox.critical(
                    self, i18nc("@title:window", "Error"),
                    i18nc("@info", "Could not read the file:\n%1", exception))
                return False

            self.set_markdown_text(content)
            self._saved_text = self.get_markdown_text()
            self.status_message.emit(
                i18nc("@info:status", "File loaded: %1", self.filepath), 4000)
            self.file_loaded.emit(self.filepath)
            return True

        self.set_markdown_text(self.get_template())
        self._saved_text = self.get_markdown_text()
        return True

    def save_file(self, path: Optional[str] = None) -> bool:
        """Save the document, asking for a path if none is known.

        Args:
            path: Optional target path. If omitted, the current
                ``filepath`` is used, or a save dialog is shown.

        Returns:
            True if the document was saved, False if the user cancelled
            the dialog or the file could not be written.
        """
        target = path or self.filepath
        if not target:
            target, _ = QFileDialog.getSaveFileName(
                self,
                "Save Markdown File",
                "",
                "Markdown Files (*.md);;All Files (*)",
            )
            if not target:
                return False

        text = self.get_markdown_text()
        try:
            with replace_file(target) as file_obj:
                file_obj.write(text)
        except OSError as exception:
            QMessageBox.critical(
                self,
                i18nc("@title:window", "Save Error"),
                i18nc("@info", "Could not write to the file:\n%1", exception),
            )
            return False

        self.filepath = target
        self._saved_text = text
        self.status_message.emit(
            i18nc("@info:status", "Changes saved to: %1", target), 4000)
        self.file_saved.emit(target)
        return True

    @staticmethod
    def _is_free_key(event: QKeyEvent) -> bool:
        """Tell whether a key press is the one that is never captured.

        Args:
            event: The key event.

        Returns:
            True for Ctrl+Q.
        """
        return (
            event.key() == Qt.Key.Key_Q
            and event.modifiers() == Qt.KeyboardModifier.ControlModifier
        )

    def _is_own_shortcut(self, event: QKeyEvent) -> bool:
        """Tell whether a key press is a shortcut of this editor.

        Args:
            event: The key event.

        Returns:
            True if an enabled action of the editor uses that shortcut.
        """
        pressed = QKeySequence(event.keyCombination())
        return any(
            action.isEnabled() and pressed in action.shortcuts()
            for action in self.actions()
        )

    def showEvent(self, event):
        """Start watching application events while the editor is shown.

        The filter is installed on the whole application, so it is only
        kept while it is needed: an editor that is never shown, or that
        was hidden, does not see the events of the rest of the
        application.

        Args:
            event: The show event.
        """
        super().showEvent(event)
        app = QApplication.instance()
        if app is not None:
            # Installing the same filter again only moves it to the front.
            app.installEventFilter(self)

    def hideEvent(self, event):
        """Stop watching application events when the editor is hidden.

        A spontaneous hide, such as minimizing the window, keeps the
        filter: the window can still be closed from the task bar and the
        unsaved changes question must be asked.

        Args:
            event: The hide event.
        """
        super().hideEvent(event)
        if not event.spontaneous():
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Ask about unsaved changes on close and claim shortcuts.

        Closing: when the window that contains the editor is closed, the
        user is asked about unsaved changes, and the window stays open if
        they cancel. This works in any host window, with no extra code.

        Keys: Qt first offers every key to the shortcuts of the whole
        window. Accepting the ``ShortcutOverride`` event makes Qt deliver
        the key to the focused widget instead. Only widgets of this
        editor, in the same window, are affected; dialogs keep their own
        keys.

        Args:
            watched: The object that received the event.
            event: The event.

        Returns:
            True if the event was claimed, False to let it continue.
        """
        if (
            self.confirm_close
            and
            event.type() == QEvent.Type.Close
            and isinstance(watched, QWidget)
            and watched is self.window()
        ):
            if not self.maybe_save():
                event.ignore()
                return True
            return False

        if (
            self.capture_keys
            and event.type() == QEvent.Type.ShortcutOverride
            and isinstance(watched, QWidget)
            and watched.window() is self.window()
            and (watched is self or self.isAncestorOf(watched))
            and not self._is_free_key(event)
            and not self._is_own_shortcut(event)
        ):
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event: QKeyEvent):
        """Stop key presses that no inner widget used from going further.

        Args:
            event: The key event.
        """
        super().keyPressEvent(event)
        if self.capture_keys and not self._is_free_key(event):
            event.accept()

    def keyReleaseEvent(self, event: QKeyEvent):
        """Stop key releases from reaching the host application.

        Args:
            event: The key event.
        """
        super().keyReleaseEvent(event)
        if self.capture_keys and not self._is_free_key(event):
            event.accept()

    def has_unsaved_changes(self) -> bool:
        """Tell whether the document differs from the last load or save.

        Returns:
            True if there are changes that were not saved.
        """
        return self.get_markdown_text() != self._saved_text

    def maybe_save(self) -> bool:
        """Ask what to do with unsaved changes before leaving the document.

        It runs automatically when the window is closed. A host can also
        call it before closing only the editor, for example a tab.

        Returns:
            True if it is safe to continue: there were no changes, they
            were saved, or the user chose to discard them. False if the
            user cancelled or the save failed.
        """
        if not self.has_unsaved_changes():
            return True

        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(
            self,
            i18nc("@title:window", "Unsaved Changes"),
            i18nc("@info", "The document has unsaved changes.\n"
                  "Do you want to save them before closing?"),
            buttons.Save | buttons.Discard | buttons.Cancel,
            buttons.Save,
        )
        if answer == buttons.Save:
            return self.save_file()
        return answer == buttons.Discard


class MainWindow(QMainWindow):
    """Standalone application window hosting a ``MarkdownEditorWidget``."""

    def __init__(
        self,
        filepath: Optional[str] = None,
        template_text: Optional[str] = None,
        template_file: Optional[str] = None,
    ):
        """Create the window and load the given file, if any.

        Args:
            filepath: Optional path of a Markdown file to open.
            template_text: Optional template text, see
                ``MarkdownEditorWidget``.
            template_file: Optional template file, see
                ``MarkdownEditorWidget``.
        """
        super().__init__()
        self.setWindowTitle(
            i18nc("@title:window", "Dual-Mode Markdown Editor (View / Edit)"))
        self.resize(900, 650)

        self.markdown_editor = MarkdownEditorWidget(
            filepath=filepath,
            template_text=template_text,
            template_file=template_file,
            parent=self,
            auto_load=False,
        )
        self.setCentralWidget(self.markdown_editor)

        # Ctrl+Q is the one key the editor never captures. It closes the
        # window; the editor asks about unsaved changes before that.
        quit_action = QAction("Quit", self)
        quit_action.setShortcut(QKeySequence("Ctrl+Q"))
        quit_action.triggered.connect(self.close)
        self.addAction(quit_action)

        # Connect first so the "File loaded" message is not lost.
        self.markdown_editor.status_message.connect(
            self.statusBar().showMessage
        )
        self.markdown_editor.load_file()


def main(argv: Optional[List[str]] = None) -> int:
    """Run the editor as a standalone application.

    Args:
        argv: Command line arguments, ``sys.argv`` by default. The first
            argument after the program name is an optional Markdown file.

    Returns:
        The application exit code.
    """
    args = sys.argv if argv is None else argv
    app = QApplication.instance() or QApplication(args)

    file_arg = args[1] if len(args) > 1 else None
    template_file = args[2] if len(args) > 2 else None

    window = MainWindow(file_arg, template_file=template_file)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
