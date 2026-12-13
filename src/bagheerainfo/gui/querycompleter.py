"""Popup with what can be written at the cursor of a search field.

Shared by the applications that have one; see querycompletion.py.
"""
from PySide6.QtCore import QEvent, QModelIndex, QObject, Qt, Slot
from PySide6.QtGui import QPalette, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication, QComboBox, QCompleter, QListView, QStyle, QStyledItemDelegate,
    QStyleOptionViewItem)

from .i18n import current_language, i18nc
from .querycompletion import HAVING, QUERY, apply_suggestion, complete

_SUGGESTION_ROLE = Qt.UserRole + 1
_DESCRIPTION_ROLE = Qt.UserRole + 2


def describe(suggestion, section):
    """Return the translated description of a suggestion."""
    if suggestion.kind == "operator":
        # Only HAVING tells uppercase from lowercase, and only with "==".
        if suggestion.text == "==" and section == HAVING:
            return i18nc("@info comparison operator", "equal, case-sensitive")
        return {
            ":": i18nc("@info comparison operator", "contains"),
            "!:": i18nc("@info comparison operator", "does not contain"),
            "=": i18nc("@info comparison operator", "equal"),
            "==": i18nc("@info comparison operator", "equal, the same as ="),
            "!=": i18nc("@info comparison operator", "not equal"),
            ">": i18nc("@info comparison operator", "greater than"),
            ">=": i18nc("@info comparison operator", "greater than or equal to"),
            "<": i18nc("@info comparison operator", "less than"),
            "<=": i18nc("@info comparison operator", "less than or equal to"),
        }[suggestion.text]
    if suggestion.kind == "logical":
        return {
            "AND": i18nc("@info logical operator", "both conditions"),
            "OR": i18nc("@info logical operator", "either condition"),
            "NOT": i18nc("@info logical operator", "negates the next condition"),
        }[suggestion.text]
    if suggestion.kind == "clause":
        if suggestion.text == "HAVING":
            return i18nc("@info query clause", "filters the results")
        if "EXCLUSIVE" in suggestion.text:
            return i18nc("@info query clause", "files found only on one side")
        if "NOT" in suggestion.text:
            return i18nc("@info query clause", "the files it does not find")
        return i18nc("@info query clause", "searches inside the folders found")
    return {
        "property": i18nc("@info kind of suggestion", "property"),
        "date": i18nc("@info kind of suggestion", "modification date"),
        "type": i18nc("@info kind of suggestion", "file type"),
        "history": i18nc("@info kind of suggestion", "previous search"),
    }[suggestion.kind]


class _SuggestionDelegate(QStyledItemDelegate):
    """Draws the description of a suggestion at the right of its row."""

    _GAP = 24

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        description = index.data(_DESCRIPTION_ROLE) or ""
        size.setWidth(size.width() + self._GAP
                      + option.fontMetrics.horizontalAdvance(description))
        return size

    def paint(self, painter, option, index):
        item = QStyleOptionViewItem(option)
        self.initStyleOption(item, index)
        text, item.text = item.text, ""
        style = item.widget.style()
        # The background and the selection, then both texts.
        style.drawControl(QStyle.CE_ItemViewItem, item, painter, item.widget)
        margin = style.pixelMetric(QStyle.PM_FocusFrameHMargin, None, item.widget) + 1
        rect = item.rect.adjusted(margin, 0, -margin, 0)
        selected = bool(item.state & QStyle.State_Selected)
        description = index.data(_DESCRIPTION_ROLE) or ""
        width = item.fontMetrics.horizontalAdvance(description)
        painter.save()
        painter.setPen(item.palette.color(
            QPalette.HighlightedText if selected else QPalette.PlaceholderText))
        painter.drawText(rect, Qt.AlignRight | Qt.AlignVCenter, description)
        painter.setPen(item.palette.color(
            QPalette.HighlightedText if selected else QPalette.Text))
        rect.setRight(rect.right() - width - self._GAP // 2)
        painter.drawText(
            rect, Qt.AlignLeft | Qt.AlignVCenter,
            item.fontMetrics.elidedText(text, Qt.ElideRight, rect.width()))
        painter.restore()


class QueryCompleter(QObject):
    """Offers what can be written at the cursor of a search field.

    The popup opens while the user writes and with Ctrl+Space. Enter writes
    the selected suggestion, or searches if none is selected; Tab also
    writes the first one when it completes the word being written.
    """

    def __init__(self, field, section=QUERY, clauses=False, engine=None):
        """Attach the completer to a field.

        Args:
            field: A QLineEdit, or an editable QComboBox whose items are the
                previous searches.
            section: What the field holds, QUERY or HAVING.
            clauses: Whether the field admits HAVING and SUBQUERY.
            engine: Function that tells whether the query is for Bagheera
                Search, called each time; otherwise it is for Baloo alone,
                which has no clauses. None if it always is for Bagheera.
        """
        super().__init__(field)
        self._combo = field if isinstance(field, QComboBox) else None
        self._line_edit = field if self._combo is None else field.lineEdit()
        self._engine = engine
        self._section = section
        self._clauses = clauses
        self._prefix = ""
        self._accepting = False  # While a suggestion is being written.
        # The completer of the combo box would write a previous search after
        # the cursor while this one shows its suggestions.
        field.setCompleter(None)

        self._model = QStandardItemModel(self)
        self._completer = QCompleter(self._model, self)
        self._completer.setCompletionMode(QCompleter.UnfilteredPopupCompletion)
        self._completer.setMaxVisibleItems(12)
        popup = QListView()
        popup.setEditTriggers(QListView.NoEditTriggers)
        self._completer.setPopup(popup)
        # After setPopup, which sets the delegate of the completer.
        popup.setItemDelegate(_SuggestionDelegate(popup))
        self._completer.setWidget(self._line_edit)
        self._completer.activated[QModelIndex].connect(self._on_activated)
        # After the completer: the last filter installed runs first.
        popup.installEventFilter(self)
        self._line_edit.installEventFilter(self)
        self._line_edit.textEdited.connect(self._on_text_edited)

    @property
    def popup(self):
        """The list view of the suggestions."""
        return self._completer.popup()

    def suggestions(self):
        """Return the suggestions on the list."""
        return [self._model.item(row).data(_SUGGESTION_ROLE)
                for row in range(self._model.rowCount())]

    @Slot(str)
    def _on_text_edited(self, text):
        if self._accepting:
            return
        if text[:self._line_edit.cursorPosition()].strip():
            self.show_suggestions()
        else:
            self.popup.hide()

    def show_suggestions(self):
        """Show what can be written at the cursor, if there is anything."""
        combo = self._combo
        line_edit = self._line_edit
        history = [] if combo is None else [
            combo.itemText(i) for i in range(combo.count())]
        bagheera = self._engine is None or self._engine()
        completion = complete(
            line_edit.text(), line_edit.cursorPosition(), self._section,
            self._clauses and bagheera, history, virtual=bagheera,
            language=current_language().split("_")[0])
        self._prefix = completion.prefix
        self._model.clear()
        for suggestion in completion.suggestions:
            item = QStandardItem(suggestion.text)
            item.setData(suggestion, _SUGGESTION_ROLE)
            item.setData(describe(suggestion, completion.section), _DESCRIPTION_ROLE)
            self._model.appendRow(item)
        if not completion.suggestions:
            self.popup.hide()
            return
        rect = line_edit.cursorRect()
        rect.setWidth(min(
            max(320, self.popup.sizeHintForColumn(0)
                + self.popup.verticalScrollBar().sizeHint().width() + 8),
            max(320, line_edit.width())))
        self._completer.complete(rect)
        # Opening the popup selects its first row, and Enter would write it
        # instead of searching.
        self.popup.setCurrentIndex(QModelIndex())
        self.popup.scrollToTop()

    @Slot(QModelIndex)
    def _on_activated(self, index):
        self._accept(index.data(_SUGGESTION_ROLE))

    def _accept(self, suggestion):
        """Write a suggestion and offer what can follow it."""
        self.popup.hide()
        if suggestion is None:
            return
        line_edit = self._line_edit
        text, cursor = apply_suggestion(line_edit.text(), suggestion)
        # Unlike setText, insert can be undone.
        self._accepting = True
        line_edit.selectAll()
        line_edit.insert(text)
        self._accepting = False
        line_edit.setCursorPosition(cursor)
        if suggestion.kind != "history":
            self.show_suggestions()

    def _tab_suggestion(self):
        """Return the suggestion that completes the word being written."""
        item = self._model.item(0)
        if item is None or not self._prefix:
            return None
        suggestion = item.data(_SUGGESTION_ROLE)
        if suggestion.kind == "date":
            return suggestion  # It continues more than the last word.
        if suggestion.kind in ("operator", "history") or \
                not suggestion.text.lower().startswith(self._prefix.lower()):
            return None
        return suggestion

    def eventFilter(self, watched, event):
        """Handle the keys that open the popup and choose a suggestion."""
        if event.type() != QEvent.KeyPress:
            return super().eventFilter(watched, event)
        key = event.key()
        if key == Qt.Key_Space and event.modifiers() == Qt.ControlModifier:
            self.show_suggestions()
            return True
        if watched is self._line_edit and self._combo is not None \
                and key in (Qt.Key_Return, Qt.Key_Enter):
            # The field ignores Enter after emitting returnPressed, and the
            # combo box would give it the key again: two searches.
            self._line_edit.event(event)
            event.accept()
            return True
        if watched is self._line_edit or not self.popup.isVisible():
            return super().eventFilter(watched, event)
        if key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Tab):
            # QCompleter gives Enter to the field first, which would search
            # before the suggestion is written.
            index = self.popup.currentIndex()
            suggestion = index.data(_SUGGESTION_ROLE) if index.isValid() else None
            if suggestion is None and key == Qt.Key_Tab:
                suggestion = self._tab_suggestion()
            if suggestion is not None:
                self._accept(suggestion)
                return True
            # Nothing chosen: the key does what it does without the popup.
            self.popup.hide()
            QApplication.sendEvent(self._line_edit, event)
            return True
        return super().eventFilter(watched, event)
