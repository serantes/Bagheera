"""
Tag aliases in the user interface of the Bagheera applications.

The aliases of a tag (see bagheerainfo.core.aliases and
bagheerainfo.core.store), whatever it stands for (a person, a place...), appear in
the tag tree and in the region browser as children of the tag, marked as
aliases: "↪" before the name, italic and in a dimmed color. "★" marks the
real name, on the tag or on one of the aliases. The marks are painted by AliasDelegate, so the text of the items
stays the plain name.

Classes:
    AliasDelegate: Paints the alias and real name marks.
    NormalizedFilterProxyModel: Tree filter ignoring case, accents and
        katakana versus hiragana.

Functions:
    stored_alias_index: The aliases of the tag information store.
    is_real_name: Whether a name is the real name of a tag.
    alias_tooltip: Tooltip listing the names of a tag.
    style_alias_font: Font of an alias item.
    alias_brush: Color of an alias item.
    ask_alias: Ask for a valid alias.
    alias_display_names: "alias → name" texts of a tag, for completers.
"""
import logging

from PySide6.QtCore import QSortFilterProxyModel
from PySide6.QtGui import QBrush, QPalette
from PySide6.QtWidgets import (
    QApplication, QInputDialog, QLineEdit, QMessageBox, QStyledItemDelegate)

from bagheerainfo.core.aliases import (
    AliasError, AliasIndex, clean_alias, normalize_name, tag_name)
from bagheerainfo.core.store import get_tag_information_store

from .i18n import i18nc
from .roles import ALIAS_OF_ROLE, NORMALIZED_TEXT_ROLE, REAL_NAME_ROLE

logger = logging.getLogger(__name__)

ALIAS_MARK = "↪"
REAL_NAME_MARK = "★"


def stored_alias_index():
    """Return the aliases of the tag information store.

    Returns:
        AliasIndex: The aliases; empty when they cannot be read.
    """
    try:
        return get_tag_information_store().alias_index()
    except Exception:  # noqa: BLE001 - the interface works without aliases
        logger.warning("Could not read the tag aliases", exc_info=True)
        return AliasIndex()


def is_real_name(alias_index, tag, name):
    """Return whether a name is the one marked as the real name of a tag."""
    real_name = alias_index.real_name(tag) if alias_index else None
    return bool(real_name) and normalize_name(real_name) == normalize_name(name)


def alias_tooltip(alias_index, tag):
    """Return a tooltip with the full tag, its aliases and its real name."""
    lines = [tag]
    aliases = alias_index.aliases(tag) if alias_index else []
    if aliases:
        lines.append(i18nc("@info:tooltip", "Aliases: %1", "; ".join(aliases)))
    real_name = alias_index.real_name(tag) if alias_index else None
    if real_name:
        lines.append(i18nc("@info:tooltip", "Real name: %1", real_name))
    return "\n".join(lines)


def style_alias_font(font):
    """Return a font marked as the font of an alias."""
    font.setItalic(True)
    return font


def alias_brush():
    """Return the dimmed color of the alias items, from the palette."""
    return QBrush(QApplication.palette().color(QPalette.PlaceholderText))


class AliasDelegate(QStyledItemDelegate):
    """Item delegate adding the alias and real name marks to the text.

    Items with ALIAS_OF_ROLE are aliases ("↪ name"); items with
    REAL_NAME_ROLE carry the real name ("★ name").
    """

    def initStyleOption(self, option, index):
        """Add the marks to the displayed text."""
        super().initStyleOption(option, index)
        marks = []
        if index.data(ALIAS_OF_ROLE):
            marks.append(ALIAS_MARK)
        if index.data(REAL_NAME_ROLE):
            marks.append(REAL_NAME_MARK)
        if marks:
            option.text = " ".join([*marks, option.text])


class NormalizedFilterProxyModel(QSortFilterProxyModel):
    """Recursive tree filter comparing the comparison form of the names.

    Case, Latin diacritics, full-width forms and katakana versus hiragana
    are ignored (see alias_tools.normalize_name). Items may store their
    comparison form in NORMALIZED_TEXT_ROLE.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._needle = ""
        self.setRecursiveFilteringEnabled(True)

    def set_filter_text(self, text):
        """Show the items whose name contains a text (all for an empty one)."""
        if hasattr(self, "beginFilterChange"):  # Qt 6.10 and later
            self.beginFilterChange()
            self._needle = normalize_name(text)
            self.endFilterChange()
        else:
            self._needle = normalize_name(text)
            self.invalidateFilter()

    def filterAcceptsRow(self, source_row, source_parent):
        """Accept the rows whose comparison form contains the filter text."""
        if not self._needle:
            return True
        index = self.sourceModel().index(source_row, 0, source_parent)
        key = index.data(NORMALIZED_TEXT_ROLE)
        if key is None:
            key = normalize_name(index.data() or "")
        return self._needle in key


def ask_alias(parent, title, label, text=""):
    """Ask for an alias until a valid one is given or the user cancels.

    Args:
        parent (QWidget): Parent of the dialogs.
        title (str): Title of the dialog.
        label (str): Text above the field.
        text (str): Initial alias.

    Returns:
        str | None: The alias, tidied (see alias_tools.clean_alias), or
        ``None`` when cancelled.
    """
    while True:
        text, accepted = QInputDialog.getText(
            parent, title, label, QLineEdit.Normal, text)
        if not accepted:
            return None
        try:
            return clean_alias(text)
        except AliasError as exc:
            if exc.reason == "empty":
                return None
            QMessageBox.warning(parent, title, i18nc(
                "@info", "An alias cannot contain \"/\", \",\" or \";\"."))


def alias_display_names(alias_index, tag):
    """Return the names of a tag shown with the alias mark, for completers.

    Returns:
        list[tuple[str, str]]: ``(text, alias)`` for each alias of the tag,
        where the text is "alias → name", with "★" before the real name.
    """
    name = tag_name(tag)
    result = []
    for alias in alias_index.aliases(tag) if alias_index else []:
        mark = f"{REAL_NAME_MARK} " if is_real_name(alias_index, tag, alias) else ""
        result.append((f"{mark}{alias} → {name}", alias))
    return result
