"""
Dialogs of Bagheera Manager that choose a name, a tag or a card.

Classes:
    FilteredListDialog: Choose one item of a long list, with a filter.
    MainNameDialog: Choose the name kept when joining entities.
    CreditsDialog: How a value of the files is split into names.
    TagCandidate: A tag to create a person for.
    PersonsFromTagsDialog: Choose the tags to create persons for.

Functions:
    shown: Show a dialog and free it once its answer is read.
    person_tag_roots: The roots of the tags of people.
    choose_entity: Choose an entity of the catalog.
    choose_ignored_value: Choose a value that credits nobody.
    choose_tag: Choose a tag.
    ask_card_choice: Which card to keep when two are joined.
"""
import logging
from contextlib import contextmanager
from dataclasses import dataclass

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from bagheerainfo.core.names import clean_name, name_key, split_credits

from .i18n import i18nc

logger = logging.getLogger(__name__)

# Usual roots of the tags of people, besides the ones of the settings of
# Bagheera Image Viewer (see person_tag_roots).
PERSON_TAG_ROOTS = ("People", "Person", "Persons", "Gals", "Trans")


@contextmanager
def shown(dialog):
    """Show a dialog and wait for the user; free it at the end.

    Its window would keep it until it is closed, and a list of thousands of
    names takes several megabytes.

    Args:
        dialog (QDialog): The dialog.

    Yields:
        bool: Whether it was accepted. Its answer can be read meanwhile.
    """
    try:
        yield dialog.exec() == QDialog.Accepted
    finally:
        dialog.deleteLater()


def person_tag_roots():
    """Return the roots of the tags of people.

    They are the person tag roots of the settings of Bagheera Image Viewer,
    then the usual ones (PERSON_TAG_ROOTS) not set there for another kind
    of region (pets, objects...).

    Returns:
        tuple[str, ...]: The roots.
    """
    try:
        from bagheeraview.core.constants import (
            REGION_ROOT_TAG_KEYS, get_region_roots)
    except ImportError:
        logger.warning("Bagheera Image Viewer settings not available")
        return PERSON_TAG_ROOTS
    roots = get_region_roots("person_tags")
    others = {root for key in REGION_ROOT_TAG_KEYS if key != "person_tags"
              for root in get_region_roots(key)}
    return tuple(dict.fromkeys(
        [*roots, *(root for root in PERSON_TAG_ROOTS if root not in others)]))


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
                   and (row.total_count() or row.entity.stored
                        or row.tag_files)),
                  key=lambda row: (-row.total_count(),
                                   row.entity.name.casefold()))
    items = []
    for row in rows:
        count = row.total_count()
        text = f"{row.entity.name} ({count})" if count else row.entity.name
        names = [*catalog.index.person_names(row.entity), *row.spellings]
        items.append((text, row.entity.id,
                      " ".join(name_key(name) for name in names)))
    dialog = FilteredListDialog(title, i18nc("@label", "Name:"), items, parent)
    if initial_filter:
        dialog.set_filter(initial_filter)
    with shown(dialog) as accepted:
        return dialog.value() if accepted else None


def choose_ignored_value(parent, catalog):
    """Choose a value that credits nobody.

    They are those ignored by the user, with or without files, and the ones
    ignored automatically ("Various artists").

    Args:
        parent (QWidget): The parent widget.
        catalog (Catalog): The entities.

    Returns:
        tuple[str, str] | None: The value and one of its properties (empty
        for a value without files).
    """
    found = {}
    for value, counts in catalog.ignored.items():
        role = max(counts, key=counts.get)
        found[value] = (role, sum(counts.values()))
    known = {name_key(value) for value in found}
    for key, (value, names) in catalog.index.credits().items():
        if not names and key not in known:
            found[value] = ("", 0)
    items = [(f"{value} ({count})" if count else value, (value, role),
              name_key(value))
             for value, (role, count) in sorted(
                 found.items(), key=lambda item: item[0].casefold())]
    dialog = FilteredListDialog(
        i18nc("@title:window", "Ignored Values"),
        i18nc("@label", "Values that credit nobody:"), items, parent)
    with shown(dialog) as accepted:
        return dialog.value() if accepted else None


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
    roots = person_tag_roots()

    def is_person_tag(tag):
        return tag.split("/", 1)[0] in roots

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
    with shown(dialog) as accepted:
        return dialog.value() if accepted else None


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
    with shown(box):
        return {tag_button: "tag", entity_button: "entity",
                join_button: "join"}.get(box.clickedButton())


@dataclass(frozen=True)
class TagCandidate:
    """A tag to create a person for.

    Attributes:
        tag (str): The full tag.
        name (str): The name of its person.
        count (int): Its number of files.
        matches (tuple[tuple[str, str, int], ...]): The people already
            called that name: identifier, name and number of files.
    """

    tag: str
    name: str
    count: int = 0
    matches: tuple = ()


class PersonsFromTagsDialog(QDialog):
    """Choose the tags to create persons for, seeing what is done to each.

    A tag named like nobody gets a new person (tags with the same name, the
    same one); a tag named like someone is linked to them; a tag named like
    several people cannot be checked: it is linked by hand.
    """

    def __init__(self, candidates, parent=None):
        """Build the dialog.

        Args:
            candidates (Iterable[TagCandidate]): The tags.
            parent (QWidget | None): The parent widget.
        """
        super().__init__(parent)
        self.setWindowTitle(i18nc("@title:window", "Create Persons from Tags"))
        self.resize(680, 480)
        layout = QVBoxLayout(self)
        note = QLabel(i18nc(
            "@info", "Check the tags to create persons for. A tag named like "
            "someone already known is linked to that person, and tags with "
            "the same name are linked to the same new person."))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setHeaderLabels([i18nc("@title:column", "Tag"),
                                   i18nc("@title:column", "Files"),
                                   i18nc("@title:column", "Person")])
        for candidate in candidates:
            self.tree.addTopLevelItem(self._item(candidate))
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        layout.addWidget(self.tree, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok_button = buttons.button(QDialogButtonBox.Ok)
        self.ok_button.setText(i18nc("@action:button", "Create"))
        check_all = QPushButton(i18nc("@action:button", "Check All"))
        uncheck_all = QPushButton(i18nc("@action:button", "Uncheck All"))
        buttons.addButton(check_all, QDialogButtonBox.ActionRole)
        buttons.addButton(uncheck_all, QDialogButtonBox.ActionRole)
        layout.addWidget(buttons)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        check_all.clicked.connect(lambda: self._check_all(Qt.Checked))
        uncheck_all.clicked.connect(lambda: self._check_all(Qt.Unchecked))
        self.tree.itemChanged.connect(self._update_ok)
        self._update_ok()

    @staticmethod
    def _item(candidate):
        count = str(candidate.count) if candidate.count else "–"
        item = QTreeWidgetItem([candidate.tag, count, ""])
        item.setData(0, Qt.UserRole, candidate)
        item.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
        if not candidate.matches:
            item.setText(2, i18nc("@item %1 is a name", "New person: %1",
                                  candidate.name))
            item.setIcon(2, QIcon.fromTheme("list-add-user"))
            item.setCheckState(0, Qt.Checked)
        elif len(candidate.matches) == 1:
            _entity_id, name, files = candidate.matches[0]
            item.setText(2, i18nc(
                "@item %1 is a person, %2 their number of files",
                "Link to %1 (%2)", name, files))
            item.setIcon(2, QIcon.fromTheme("im-user"))
            item.setCheckState(0, Qt.Checked)
        else:
            item.setText(2, i18nc("@item %1 is a name",
                                  "Several people are called %1",
                                  candidate.name))
            item.setToolTip(2, i18nc(
                "@info:tooltip", "Link the tag to one of them from its menu"))
            item.setCheckState(0, Qt.Unchecked)
            item.setFlags(item.flags() & ~Qt.ItemIsEnabled)
        return item

    def _items(self):
        return [self.tree.topLevelItem(row)
                for row in range(self.tree.topLevelItemCount())]

    def _check_all(self, state):
        # One update at the end: each one looks for a checked tag.
        blocked = self.tree.blockSignals(True)
        try:
            for item in self._items():
                if item.flags() & Qt.ItemIsEnabled:
                    item.setCheckState(0, state)
        finally:
            self.tree.blockSignals(blocked)
        self.tree.viewport().update()
        self._update_ok()

    @staticmethod
    def _is_chosen(item):
        return bool(item.flags() & Qt.ItemIsEnabled
                    and item.checkState(0) == Qt.Checked)

    def _update_ok(self, *_args):
        self.ok_button.setEnabled(any(
            self._is_chosen(self.tree.topLevelItem(row))
            for row in range(self.tree.topLevelItemCount())))

    def chosen(self):
        """Return the tags checked and what is done to each.

        Returns:
            list[tuple[TagCandidate, str | None]]: Each tag with the
            identifier of the person it is linked to, or None for a new one.
        """
        result = []
        for item in self._items():
            if not self._is_chosen(item):
                continue
            candidate = item.data(0, Qt.UserRole)
            entity_id = candidate.matches[0][0] if candidate.matches else None
            result.append((candidate, entity_id))
        return result
