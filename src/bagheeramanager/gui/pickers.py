"""
Dialogs of Bagheera Manager that choose a name, a tag or a card.

Classes:
    FilteredListDialog: Choose one item of a long list, with a filter.
    MainNameDialog: Choose the name kept when joining entities.
    CreditsDialog: How a value of the files is split into names.

Functions:
    choose_entity: Choose an entity of the catalog.
    choose_tag: Choose a tag.
    ask_card_choice: Which card to keep when two are joined.
"""
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout)

from bagheerainfo.core.names import (
    PERSON_ROLES, clean_name, name_key, split_credits)

from .i18n import i18nc

# Roots of the tags of people in Bagheera Image Viewer: listed first when a
# tag is linked to a person.
PERSON_TAG_ROOTS = ("People", "Person", "Persons", "Gals", "Trans")


class FilteredListDialog(QDialog):
    """Choose one item of a long list, filtered by name.

    Each item is (text, value, filter key); the filter compares name_key
    forms.
    """

    def __init__(self, title, label, items, parent=None):
        """Build the dialog.

        Args:
            title (str): Window title.
            label (str): Text above the list.
            items (Iterable[tuple[str, object, str]]): Text, value and
                filter key of each item, in order.
            parent (QWidget | None): The parent widget.
        """
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(480, 520)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(label))
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText(i18nc("@info:placeholder", "Filter…"))
        self.filter_edit.setClearButtonEnabled(True)
        layout.addWidget(self.filter_edit)
        self.list = QListWidget()
        self.list.setUniformItemSizes(True)
        layout.addWidget(self.list, 1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        layout.addWidget(self.buttons)
        self._keys = []
        for text, value, key in items:
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, value)
            self.list.addItem(item)
            self._keys.append(key)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._apply_filter)
        self.filter_edit.textChanged.connect(self._timer.start)
        self.list.itemDoubleClicked.connect(self.accept)
        self.list.currentItemChanged.connect(self._update_ok)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self._update_ok()

    def _apply_filter(self):
        needle = name_key(self.filter_edit.text())
        first = None
        for row, key in enumerate(self._keys):
            item = self.list.item(row)
            hidden = bool(needle) and needle not in key
            item.setHidden(hidden)
            if not hidden and first is None:
                first = item
        current = self.list.currentItem()
        if first is not None and (current is None or current.isHidden()):
            self.list.setCurrentItem(first)
        self._update_ok()

    def _update_ok(self, *_args):
        item = self.list.currentItem()
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(
            item is not None and not item.isHidden())

    def set_filter(self, text):
        """Fill the filter (and apply it now)."""
        self.filter_edit.setText(text)
        self._apply_filter()

    def value(self):
        """Return the value of the chosen item, or None."""
        item = self.list.currentItem()
        if item is None or item.isHidden():
            return None
        return item.data(Qt.UserRole)


def choose_entity(parent, catalog, title, exclude=(), initial_filter=""):
    """Choose a person entity of the catalog.

    Args:
        parent (QWidget): The parent widget.
        catalog (Catalog): The entities.
        title (str): Window title.
        exclude (Iterable[str]): Identifiers left out.
        initial_filter (str): Text of the filter.

    Returns:
        str | None: The identifier chosen.
    """
    excluded = set(exclude)
    rows = sorted((row for row in catalog.persons.values()
                   if row.entity.id not in excluded
                   and (row.count(PERSON_ROLES) or row.entity.stored
                        or row.tag_files)),
                  key=lambda row: (-row.count(PERSON_ROLES),
                                   row.entity.name.casefold()))
    items = []
    for row in rows:
        count = row.count(PERSON_ROLES)
        text = f"{row.entity.name} ({count})" if count else row.entity.name
        names = [*catalog.index.person_names(row.entity), *row.spellings]
        items.append((text, row.entity.id,
                      " ".join(name_key(name) for name in names)))
    dialog = FilteredListDialog(title, i18nc("@label", "Name:"), items, parent)
    if initial_filter:
        dialog.set_filter(initial_filter)
    if dialog.exec() != QDialog.Accepted:
        return None
    return dialog.value()


def choose_tag(parent, tags, title, alias_index=None, initial_filter=""):
    """Choose a tag; the tags of people are listed first.

    Args:
        parent (QWidget): The parent widget.
        tags (Iterable[str]): The tags.
        title (str): Window title.
        alias_index (AliasIndex | None): Aliases, also used by the filter.
        initial_filter (str): Text of the filter.

    Returns:
        str | None: The tag chosen.
    """
    def is_person_tag(tag):
        return tag.split("/", 1)[0] in PERSON_TAG_ROOTS

    ordered = sorted(set(tags), key=lambda tag: (not is_person_tag(tag),
                                                 tag.casefold()))
    items = []
    for tag in ordered:
        names = [tag]
        if alias_index is not None:
            names += alias_index.aliases(tag)
        items.append((tag, tag, " ".join(name_key(name) for name in names)))
    dialog = FilteredListDialog(title, i18nc("@label", "Tag:"), items, parent)
    if initial_filter:
        dialog.set_filter(initial_filter)
    if dialog.exec() != QDialog.Accepted:
        return None
    return dialog.value()


class MainNameDialog(QDialog):
    """Choose the name kept when joining entities; the others become aliases."""

    def __init__(self, names, parent=None):
        """Build the dialog.

        Args:
            names (Sequence[tuple[str, int]]): The names and their numbers of
                files; the first one is chosen.
            parent (QWidget | None): The parent widget.
        """
        super().__init__(parent)
        self.setWindowTitle(i18nc("@title:window", "Join as the Same Entity"))
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(i18nc(
            "@label", "Name of the entity (the other names become aliases):")))
        self.list = QListWidget()
        for name, count in names:
            item = QListWidgetItem(f"{name} ({count})" if count else name)
            item.setData(Qt.UserRole, name)
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        layout.addWidget(self.list)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.list.itemDoubleClicked.connect(self.accept)
        layout.addWidget(buttons)

    def name(self):
        """Return the chosen name."""
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item is not None else None


class CreditsDialog(QDialog):
    """How a value of the files is split into names.

    OK keeps the names typed (separated by semicolons); "Ignore" makes the
    value credit nobody; "Default" goes back to the automatic split.
    """

    DEFAULT = "default"
    IGNORE = "ignore"

    def __init__(self, values, index, parent=None):
        """Build the dialog.

        Args:
            values (Sequence[tuple[str, str]]): Each value with its property.
            index (EntityIndex): The credits stored.
            parent (QWidget | None): The parent widget.
        """
        super().__init__(parent)
        self.setWindowTitle(i18nc("@title:window", "Split Credits"))
        self.resize(520, 0)
        self.index = index
        self.result_kind = None
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.value_combo = QComboBox()
        for value, role in values:
            self.value_combo.addItem(value, (value, role))
        self.names_edit = QLineEdit()
        self.names_edit.setPlaceholderText(i18nc(
            "@info:placeholder", "Names, separated by semicolons"))
        form.addRow(i18nc("@label", "Value:"), self.value_combo)
        form.addRow(i18nc("@label", "Names:"), self.names_edit)
        layout.addLayout(form)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ignore_button = QPushButton(i18nc("@action:button", "Ignore"))
        self.ignore_button.setToolTip(i18nc(
            "@info:tooltip", "The value credits nobody (\"Various artists\")"))
        self.default_button = QPushButton(i18nc("@action:button", "Default"))
        self.default_button.setToolTip(i18nc(
            "@info:tooltip", "Split the value automatically again"))
        buttons.addButton(self.ignore_button, QDialogButtonBox.ActionRole)
        buttons.addButton(self.default_button, QDialogButtonBox.ActionRole)
        layout.addWidget(buttons)
        buttons.accepted.connect(self._accept_names)
        buttons.rejected.connect(self.reject)
        self.ignore_button.clicked.connect(lambda: self._finish(self.IGNORE))
        self.default_button.clicked.connect(lambda: self._finish(self.DEFAULT))
        self.value_combo.currentIndexChanged.connect(self._load_value)
        self._load_value()

    def _load_value(self, *_args):
        value, role = self.value_combo.currentData()
        stored = self.index.credit_record(value)
        names = stored if stored is not None else split_credits(value, role)
        self.names_edit.setText("; ".join(names))
        self.default_button.setEnabled(stored is not None)
        self.note.setText(
            i18nc("@info", "This value has its own split.") if stored is not None
            else i18nc("@info", "This value is split automatically."))

    def _accept_names(self):
        self._finish("names")

    def _finish(self, kind):
        self.result_kind = kind
        self.accept()

    def value(self):
        """Return the value edited."""
        return self.value_combo.currentData()[0]

    def names(self):
        """Return the names chosen: a list, [] to ignore, None for default."""
        if self.result_kind == self.DEFAULT:
            return None
        if self.result_kind == self.IGNORE:
            return []
        names = [clean_name(name) for name in self.names_edit.text().split(";")]
        return [name for name in names if name]


def ask_card_choice(parent, tag, entity_name):
    """Ask which card to keep when a tag and an entity with cards are linked.

    Returns:
        str | None: "tag", "entity" or "join"; None when cancelled.
    """
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Question)
    box.setWindowTitle(i18nc("@title:window", "Different Information"))
    box.setText(i18nc(
        "@info", "The tag '%1' and '%2' have different information. Which one is kept?",
        tag, entity_name))
    tag_button = box.addButton(i18nc("@action:button", "The Tag's"),
                               QMessageBox.AcceptRole)
    entity_button = box.addButton(i18nc("@action:button", "The Name's"),
                                  QMessageBox.AcceptRole)
    join_button = box.addButton(i18nc("@action:button", "Join Both"),
                                QMessageBox.AcceptRole)
    box.addButton(QMessageBox.Cancel)
    box.exec()
    return {tag_button: "tag", entity_button: "entity",
            join_button: "join"}.get(box.clickedButton())
