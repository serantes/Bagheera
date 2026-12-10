"""
Identify an entity in Wikidata.

The dialog looks for the items with a name (in the background) and gives
the one chosen; nothing is sent until the user searches.

Classes:
    WikidataDialog: Choose the Wikidata item of an entity.
"""
import functools

from PySide6.QtCore import QUrl, Qt, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPushButton, QVBoxLayout)

from bagheerainfo.core.wikidata import search_items

from .i18n import i18nc
from .workers import CallWorker, start_worker


class WikidataDialog(QDialog):
    """Choose the Wikidata item of an entity."""

    def __init__(self, name, languages, parent=None):
        """Build the dialog and search the name.

        Args:
            name (str): The name searched first.
            languages (Sequence[str]): Languages of the results.
            parent (QWidget | None): The parent widget.
        """
        super().__init__(parent)
        self.languages = list(languages)
        self.setWindowTitle(i18nc("@title:window", "Identify in Wikidata"))
        self.resize(560, 420)
        self._request = 0
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.name_edit = QLineEdit(name)
        self.name_edit.setClearButtonEnabled(True)
        self.search_button = QPushButton(i18nc("@action:button", "Search"))
        bar.addWidget(self.name_edit, 1)
        bar.addWidget(self.search_button)
        layout.addLayout(bar)
        self.list = QListWidget()
        self.list.setWordWrap(True)
        layout.addWidget(self.list, 1)
        self.status_label = QLabel()
        layout.addWidget(self.status_label)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.open_button = QPushButton(i18nc("@action:button", "Open in Browser"))
        self.buttons.addButton(self.open_button, QDialogButtonBox.ActionRole)
        layout.addWidget(self.buttons)
        self.search_button.clicked.connect(self.search)
        self.name_edit.returnPressed.connect(self.search)
        self.list.itemDoubleClicked.connect(self.accept)
        self.list.currentItemChanged.connect(self._update_buttons)
        self.open_button.clicked.connect(self._open_item)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self._update_buttons()
        if name.strip():
            self.search()

    @Slot()
    def search(self):
        """Look for the items with the name typed."""
        text = self.name_edit.text().strip()
        if not text:
            return
        self._request += 1
        request = self._request
        self.list.clear()
        self.status_label.setText(i18nc("@info:status", "Searching…"))
        worker = CallWorker(functools.partial(
            search_items, text, self.languages, 15))
        worker.succeeded.connect(
            lambda found: self._on_found(request, found))
        worker.failed.connect(
            lambda message: self._on_failed(request, message))
        start_worker(worker)

    def _on_found(self, request, found):
        if request != self._request:
            return
        self.list.clear()
        for result in found:
            text = result["label"] or result["id"]
            if result["description"]:
                text = f"{text} — {result['description']}"
            item = QListWidgetItem(f"{text} ({result['id']})")
            item.setData(Qt.UserRole, result["id"])
            self.list.addItem(item)
        if found:
            self.list.setCurrentRow(0)
            self.status_label.setText("")
        else:
            self.status_label.setText(i18nc("@info:status", "Nothing found."))
        self._update_buttons()

    def _on_failed(self, request, message):
        if request == self._request:
            self.status_label.setText(i18nc(
                "@info:status", "Wikidata could not be read: %1", message))

    def _update_buttons(self, *_args):
        chosen = self.item_id() is not None
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(chosen)
        self.open_button.setEnabled(chosen)

    def _open_item(self):
        item_id = self.item_id()
        if item_id:
            QDesktopServices.openUrl(
                QUrl(f"https://www.wikidata.org/wiki/{item_id}"))

    def item_id(self):
        """Return the item chosen ("Q456"), or None."""
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item is not None else None

    def done(self, result):
        """Close; a search still running is ignored."""
        self._request += 1
        super().done(result)
