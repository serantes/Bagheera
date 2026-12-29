"""
The tabs of the left panel of Bagheera Manager.

EntitySection shows an entity section (see model) with its filter;
TagSection the tag tree of Bagheera Image Viewer in browse mode.

Classes:
    Selected: An entity or name selected in a section.
    EntitySection: A section of entities.
    TagSection: The tags.
"""
import logging
from dataclasses import dataclass

from PySide6.QtCore import QItemSelectionModel, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMenu, QToolButton, QTreeView, QVBoxLayout, QWidget)

from bagheerainfo.gui.aliasui import AliasDelegate

from .i18n import i18nc
from .model import UNLINKED_TAG_KIND, SectionFilterProxy, build_model

logger = logging.getLogger(__name__)

# Delay of the filter after a key, so that typing a name filters once.
FILTER_DELAY_MS = 200


@dataclass(frozen=True)
class Selected:
    """An entity selected in a section, one of its names, or a tag.

    Attributes:
        entity_id (str | None): The entity; None for a tag.
        name (str | None): The name row selected below it, if any.
        name_kind (str | None): Kind of that name ("alias", "spelling"...).
        tag (str | None): The tag of a row of a tag linked to nobody.
    """

    entity_id: str | None
    name: str | None = None
    name_kind: str | None = None
    tag: str | None = None

    @property
    def key(self):
        """Return what identifies the row: the entity or ("tag", tag)."""
        return self.entity_id if self.tag is None else ("tag", self.tag)


class EntitySection(QWidget):
    """A section of entities: filter, kind, suggestions and the tree.

    The model is built the first time the section is shown after the
    catalog changes (see set_catalog).

    Persons also has a button to create a person, and a choice of its kind
    filter showing the person tags linked to nobody (see set_catalog).

    Signals:
        selection_changed(): The selected entities changed.
        context_menu_requested(object, object): The menu of the selection
            was asked for (the section and the global position).
        new_requested(): The button to create an entity was clicked.
    """

    selection_changed = Signal()
    context_menu_requested = Signal(object, object)
    new_requested = Signal()

    #: Kinds shown by each choice of the kind filter of Persons.
    KIND_CHOICES = (
        ("people", ("person", "")),
        ("persons", ("person",)),
        ("untyped", ("",)),
        ("groups", ("group", "organization")),
        ("all", None),
        ("tags", (UNLINKED_TAG_KIND,)),
    )

    def __init__(self, section, settings=None, parent=None):
        """Build the section.

        Args:
            section (Section): What it shows.
            settings (QSettings | None): Where the columns are kept.
            parent (QWidget | None): The parent widget.
        """
        super().__init__(parent)
        self.section = section
        self.settings = settings
        self.catalog = None
        self.tag_rows = ()
        self._dirty = False
        self._model = None
        self._expanded = set()  # Keys of the rows whose names are shown.

        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText(i18nc("@info:placeholder", "Filter…"))
        self.filter_edit.setClearButtonEnabled(True)
        bar.addWidget(self.filter_edit, 1)
        self.kind_combo = None
        if section.key == "persons":
            self.kind_combo = QComboBox()
            for key, _kinds in self.KIND_CHOICES:
                self.kind_combo.addItem(self._kind_choice_title(key), key)
            # Groups and organizations too, so no name seems to be missing.
            self.kind_combo.setCurrentIndex(self.kind_combo.findData("all"))
            self.kind_combo.setToolTip(i18nc("@info:tooltip", "Kinds of entity shown"))
            bar.addWidget(self.kind_combo)
        self.new_button = None
        if section.key == "persons":
            self.new_button = QToolButton()
            self.new_button.setIcon(QIcon.fromTheme("list-add-user",
                                                    QIcon.fromTheme("list-add")))
            self.new_button.setToolTip(i18nc("@info:tooltip", "New person"))
            self.new_button.clicked.connect(self.new_requested)
            bar.addWidget(self.new_button)
        self.suggestions_button = QToolButton()
        self.suggestions_button.setText("💡")
        self.suggestions_button.setCheckable(True)
        self.suggestions_button.setToolTip(i18nc(
            "@info:tooltip", "Show only the names that may be the same as another one"))
        bar.addWidget(self.suggestions_button)
        if section.is_albums:
            self.suggestions_button.hide()
        layout.addLayout(bar)

        self.proxy = SectionFilterProxy(self)
        self.view = QTreeView()
        self.view.setModel(self.proxy)
        self.view.setItemDelegate(AliasDelegate(self.view))
        self.view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.setUniformRowHeights(True)
        self.view.setSortingEnabled(True)
        self.view.setAlternatingRowColors(True)
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)
        header = self.view.header()
        header.setContextMenuPolicy(Qt.CustomContextMenu)
        header.setStretchLastSection(False)
        layout.addWidget(self.view, 1)
        self.count_label = QLabel()
        layout.addWidget(self.count_label)

        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(FILTER_DELAY_MS)
        self._filter_timer.timeout.connect(self._apply_filter)
        self.filter_edit.textChanged.connect(self._filter_timer.start)
        if self.kind_combo is not None:
            self.kind_combo.currentIndexChanged.connect(self._apply_kinds)
            self._apply_kinds()
        self.suggestions_button.toggled.connect(self._apply_suggestions)
        self.view.customContextMenuRequested.connect(self._on_context_menu)
        header.customContextMenuRequested.connect(self._on_header_menu)
        self.view.selectionModel().selectionChanged.connect(
            self._on_selection_changed)
        self.view.expanded.connect(self._on_expanded)
        self.view.collapsed.connect(self._on_collapsed)

    @staticmethod
    def _kind_choice_title(key):
        return {
            "people": i18nc("@item:inlistbox kinds of entity", "Persons and untyped"),
            "persons": i18nc("@item:inlistbox kinds of entity", "Persons only"),
            "untyped": i18nc("@item:inlistbox kinds of entity", "Untyped only"),
            "groups": i18nc("@item:inlistbox kinds of entity", "Groups and organizations"),
            "all": i18nc("@item:inlistbox kinds of entity", "All"),
            "tags": i18nc("@item:inlistbox kinds of entity",
                          "Person tags linked to nobody"),
        }[key]

    # --- Data ---

    def set_catalog(self, catalog, tag_rows=()):
        """Show a new catalog; the model is rebuilt when the tab is seen.

        Args:
            catalog (Catalog): The entities and the harvest.
            tag_rows (Iterable[TagRow]): The person tags linked to nobody
                (Persons only).
        """
        self.catalog = catalog
        # The other sections do not show them, nor count them.
        self.tag_rows = tuple(tag_rows) if self.section.key == "persons" else ()
        self._dirty = True
        if self.isVisible():
            self.refresh()

    def showEvent(self, event):
        """Build the model the first time the section is shown."""
        super().showEvent(event)
        if self._dirty:
            # After the tab is painted, so switching tabs feels instant.
            QTimer.singleShot(0, self.refresh)

    def is_pending(self):
        """Return whether the names are still to be shown."""
        return self._dirty and self.catalog is not None

    @Slot()
    def refresh(self):
        """Rebuild the model, keeping what the user sees: the selection, the
        names expanded, the sort order and the place in the list."""
        if not self._dirty or self.catalog is None:
            return
        self._dirty = False
        selected = [item.key for item in self.selected()]
        current = self.view.currentIndex()
        current_id = self._row_key(current) if current.isValid() else None
        position = self.view.verticalScrollBar().value()
        was_seen = current.isValid() and self.view.visualRect(
            current).intersects(self.view.viewport().rect())
        header = self.view.header()
        first = self._model is None
        if first:
            state, titles = self._saved_header()
            sort_title, sort_order = None, Qt.AscendingOrder
        else:
            state, titles = header.saveState(), self._titles()
            sort_title = self._title(header.sortIndicatorSection())
            sort_order = header.sortIndicatorOrder()
        model = build_model(self.catalog, self.section, self, self.tag_rows)
        if not first:
            known, current_id = selected, self._moved_key(current_id, model)
            selected = [self._moved_key(key, model) for key in known]
            self._expanded = {self._moved_key(key, model)
                              for key in self._expanded}
        else:
            known = selected
        selection_model = self.view.selectionModel()
        selection_model.blockSignals(True)
        try:
            self.proxy.setSourceModel(model)
            if self._model is not None:
                self._model.deleteLater()
            self._model = model
            # A state of other columns would size and sort the wrong ones.
            if titles != self._titles() or (
                    state is not None and not header.restoreState(state)):
                state = None
            # The saved state also has the modes of an older version.
            self._set_resize_modes()
            if state is not None and first:
                sort_title = self._title(header.sortIndicatorSection())
                sort_order = header.sortIndicatorOrder()
            sort_column = self._column(sort_title)
            if sort_column is None:
                sort_column, sort_order = self._default_sort()
            self.view.sortByColumn(sort_column, sort_order)
            self._restore_expanded()
            self.select_entities(selected, current_id, emit=False)
            if not first:
                # Scrolling to a row lays out the new ones first.
                self.view.scrollTo(self.proxy.index(0, 0))
                self.view.verticalScrollBar().setValue(position)
                if was_seen:
                    self.view.scrollTo(self.view.currentIndex())
        finally:
            selection_model.blockSignals(False)
        self._update_count()
        if known and [item.key for item in self.selected()] != known:
            self.selection_changed.emit()

    def _moved_key(self, key, model):
        """Return the key that a row of the model shown has in a new one.

        An entity gets another identifier when it is stored, joined into
        another one or forgotten: it is then the one with its name.
        """
        if key is None or model.row_of_key(key) is not None:
            return key
        row = self._model.row_of_key(key)
        entity = getattr(row, "entity", None)
        if entity is None:
            return key
        if entity.is_album:
            return self.catalog.index.resolve_album(
                entity.name, entity.artist, entity.folder).id
        found = self.catalog.find_persons(entity.name)
        return found[0].entity.id if len(found) == 1 else key

    @Slot(object)
    def _on_expanded(self, index):
        self._expanded.add(self._row_key(index))

    @Slot(object)
    def _on_collapsed(self, index):
        self._expanded.discard(self._row_key(index))

    def _restore_expanded(self):
        """Show again the names of the rows that the user expanded."""
        if self._model is None or not self._expanded:
            return
        for source in self._model.indexes_of(set(self._expanded)).values():
            index = self.proxy.mapFromSource(source)
            if index.isValid():
                self.view.expand(index)

    def _set_resize_modes(self):
        """Share the width among the columns of names; fit the others."""
        header = self.view.header()
        # The columns fitted to their contents measure the rows on screen
        # only: measuring a thousand rows of each one at every sort, filter
        # or rebuild took seconds (11 s to show 7,000 names). They are
        # counts, whose widest values are the largest ones, shown first.
        # Set here: restoreState() brings back the precision saved.
        header.setResizeContentsPrecision(0)
        # In Albums, the album and its artist.
        names = 2 if self.section.is_albums else 1
        for column in range(self.proxy.columnCount()):
            header.setSectionResizeMode(
                column, QHeaderView.Stretch if column < names
                else QHeaderView.ResizeToContents)

    def _default_sort(self):
        """Return the first sort: by title for albums, else most files first."""
        if self.section.is_albums:
            return 0, Qt.AscendingOrder
        return self.proxy.columnCount() - 1, Qt.DescendingOrder

    def _titles(self):
        """Return the titles of the columns of the tree."""
        return [self._title(column)
                for column in range(self.proxy.columnCount())]

    def _title(self, column):
        if not 0 <= column < self.proxy.columnCount():
            return None
        return self.proxy.headerData(column, Qt.Horizontal)

    def _column(self, title):
        """Return the column with a title, or None."""
        titles = self._titles()
        return titles.index(title) if title in titles else None

    def _settings_key(self, name="header"):
        return f"sections/{self.section.key}/{name}"

    def _saved_header(self):
        """Return the saved header state and the titles of its columns."""
        if self.settings is None:
            return None, None
        state = self.settings.value(self._settings_key())
        titles = self.settings.value(self._settings_key("columns"))
        if not state or not isinstance(titles, str):
            return None, None
        return state, titles.split("\n")

    def save_state(self):
        """Keep the columns of the tree in the settings."""
        if self.settings is not None and self._model is not None:
            self.settings.setValue(self._settings_key(),
                                   self.view.header().saveState())
            self.settings.setValue(self._settings_key("columns"),
                                   "\n".join(self._titles()))

    # --- Filters ---

    @Slot()
    def _apply_filter(self):
        self.proxy.set_text(self.filter_edit.text())
        self._filtered()

    @Slot()
    def _apply_kinds(self):
        key = self.kind_combo.currentData()
        kinds = dict(self.KIND_CHOICES).get(key)
        self.proxy.set_kinds(kinds)
        self._filtered()

    @Slot(bool)
    def _apply_suggestions(self, enabled):
        self.proxy.set_suggestions_only(enabled)
        self._filtered()

    def _filtered(self):
        # The view forgets the rows that a filter hides.
        self._restore_expanded()
        self._update_count()

    def reveal_entities(self, entity_ids):
        """Select some entities, removing the filters that hide them.

        Args:
            entity_ids (Iterable[str]): The entities.
        """
        entity_ids = list(entity_ids)
        self.refresh()
        if self.kind_combo is not None:
            self.kind_combo.setCurrentIndex(self.kind_combo.findData("all"))
        if self._filter_timer.isActive():
            self._filter_timer.stop()
            self._apply_filter()
        shown = self._model.indexes_of(entity_ids).values() \
            if self._model is not None else ()
        if not all(self.proxy.mapFromSource(source).isValid()
                   for source in shown):
            self.filter_edit.clear()
            self._filter_timer.stop()
            self._apply_filter()
            self.suggestions_button.setChecked(False)
        self.select_entities(entity_ids)

    def showing_tags(self):
        """Return whether the person tags linked to nobody are shown."""
        return (self.kind_combo is not None
                and self.kind_combo.currentData() == "tags")

    def _update_count(self):
        shown = self.proxy.rowCount()
        total = self._model.rowCount() if self._model is not None else 0
        tags = len(self.tag_rows) if self._model is not None else 0
        if self.showing_tags():
            self.count_label.setText(i18nc(
                "@info:status %1 tags shown, %2 tags in all",
                "%1 of %2 tags", shown, tags))
            return
        self.count_label.setText(i18nc(
            "@info:status %1 names shown, %2 names in all",
            "%1 of %2 names", shown, total - tags))

    # --- Selection ---

    def _row_key(self, proxy_index):
        """Return the key (see Selected.key) of the entity of an index."""
        return self._model.row_of(self.proxy.mapToSource(proxy_index))[1].key

    def selected(self):
        """Return the selected entities, each once, in the order of the tree.

        A selected name row stands for its entity, with the name.

        Returns:
            list[Selected]: The selection.
        """
        result = {}
        for position, below in self._selected_rows():
            index = self.proxy.index(position, 0) if below is None else \
                self.proxy.index(below, 0, self.proxy.index(position, 0))
            row, entity_row = self._model.row_of(self.proxy.mapToSource(index))
            key = entity_row.key
            if key in result:
                continue
            if row is not entity_row:
                result[key] = Selected(key, row.name, row.kind)
            elif isinstance(key, tuple):
                result[key] = Selected(None, tag=key[1])
            else:
                result[key] = Selected(key)
        return list(result.values())

    def _selected_rows(self):
        """Return the rows selected, the entities first.

        They are read from the ranges of the selection: asking for the index
        of each one took seconds with everything selected.

        Returns:
            list[tuple[int, int | None]]: The row of each entity, and that
            of the name below it if a name is what is selected.
        """
        entities, names = set(), set()
        for selected in self.view.selectionModel().selection():
            rows = range(selected.top(), selected.bottom() + 1)
            parent = selected.parent()
            if parent.isValid():
                names.update((parent.row(), row) for row in rows)
            else:
                entities.update(rows)
        return [*((row, None) for row in sorted(entities)), *sorted(names)]

    def select_entities(self, entity_ids, current_id=None, emit=True):
        """Select some entities (the ones in the tree).

        Args:
            entity_ids (Iterable[str | tuple]): The entities, or the keys of
                the rows (see Selected.key).
            current_id (str | tuple | None): The one made current.
            emit (bool): Emit selection_changed.
        """
        wanted = list(dict.fromkeys(entity_ids))
        positions = {}
        if self._model is not None:
            for key, source in self._model.indexes_of(wanted).items():
                index = self.proxy.mapFromSource(source)
                if index.isValid():
                    positions[key] = index
        selection_model = self.view.selectionModel()
        blocked = selection_model.blockSignals(not emit)
        try:
            selection_model.clearSelection()
            flags = QItemSelectionModel.Select | QItemSelectionModel.Rows
            for entity_id in wanted:
                index = positions.get(entity_id)
                if index is not None:
                    selection_model.select(index, flags)
            current = positions.get(current_id) or next(
                (positions[entity_id] for entity_id in wanted
                 if entity_id in positions), None)
            if current is not None:
                selection_model.setCurrentIndex(current, QItemSelectionModel.NoUpdate)
                self.view.scrollTo(current)
        finally:
            selection_model.blockSignals(blocked)
        if emit:
            self.selection_changed.emit()

    def selected_row(self):
        """Return the row of the first entity selected in the tree, or -1."""
        return min((row for row, _below in self._selected_rows()), default=-1)

    def select_row(self, row):
        """Select the entity of a row of the tree (the last one if past it).

        Returns:
            bool: Whether a row was selected.
        """
        count = self.proxy.rowCount()
        if row < 0 or count == 0:
            return False
        index = self.proxy.index(min(row, count - 1), 0)
        self.view.selectionModel().setCurrentIndex(
            index, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        self.view.scrollTo(index)
        return True

    @Slot(object, object)
    def _on_selection_changed(self, selected, deselected):
        # Filtering out the rows above an expanded selected one emits once
        # per removed range with nothing changed: each would rebuild the card.
        if selected.isEmpty() and deselected.isEmpty():
            return
        self.selection_changed.emit()

    @Slot(object)
    def _on_context_menu(self, position):
        if self.view.indexAt(position).isValid():
            self.context_menu_requested.emit(
                self, self.view.viewport().mapToGlobal(position))

    @Slot(object)
    def _on_header_menu(self, position):
        """Show or hide the columns (the first one always stays)."""
        header = self.view.header()
        menu = QMenu(self)
        for column in range(1, self.proxy.columnCount()):
            title = self.proxy.headerData(column, Qt.Horizontal)
            action = menu.addAction(str(title))
            action.setCheckable(True)
            action.setChecked(not header.isSectionHidden(column))
            action.toggled.connect(
                lambda checked, column=column:
                    header.setSectionHidden(column, not checked))
        menu.exec(header.mapToGlobal(position))
        menu.deleteLater()


class TagSection(QWidget):
    """The tag tree of Bagheera Image Viewer, in browse mode.

    Signals:
        current_tag_changed(str): The current tag changed ("" for none).
        tag_activated(str): The information of a tag was asked for.
    """

    current_tag_changed = Signal(str)
    tag_activated = Signal(str)

    def __init__(self, menu_extender=None, parent=None, before_rename=None):
        """Build the tree.

        Args:
            menu_extender (Callable[[QMenu, str], None] | None): Adds
                entries to the menu of a tag.
            parent (QWidget | None): The parent widget.
            before_rename (Callable[[], bool] | None): Asked before renaming
                a tag, which does not go on if it returns False.
        """
        super().__init__(parent)
        from bagheeraview.core.widgets import TagEditWidget

        layout = QVBoxLayout(self)
        self.tag_widget = TagEditWidget(browse=True)
        self.tag_widget.before_rename = before_rename
        layout.addWidget(self.tag_widget)
        self._loaded = False  # Or about to be.
        self._filled = False
        self._menu_extender = menu_extender
        if menu_extender is not None:
            self.tag_widget.tree_view.menu_extender = self._extend_menu
        self.tag_widget.current_tag_changed.connect(self.current_tag_changed)
        self.tag_widget.tag_activated.connect(self.tag_activated)
        self.tag_widget.tags_renamed.connect(self._on_tags_renamed)

    def _extend_menu(self, menu, proxy_index):
        tag = self.tag_widget._get_tag_path_from_proxy_index(proxy_index)
        if tag:
            self._menu_extender(menu, tag)

    def showEvent(self, event):
        """Read the tags of Baloo the first time the tab is shown."""
        super().showEvent(event)
        if not self._loaded:
            self._loaded = True
            QTimer.singleShot(0, self._load)

    def is_pending(self):
        """Return whether the tags are about to be read."""
        return self._loaded and not self._filled

    @Slot()
    def _load(self):
        if self._filled:
            return  # Already done by select_tag.
        self._filled = True
        self.tag_widget.set_files_data({})

    def current_tag(self):
        """Return the current tag, or ""."""
        return self.tag_widget.current_tag()

    def select_tag(self, tag):
        """Make a tag the current one, reading the tags if needed.

        Returns:
            bool: Whether the tag is in the tree.
        """
        self._loaded = True
        self._load()
        return self.tag_widget.select_tag(tag)

    def tags(self):
        """Return the known tags."""
        return list(self.tag_widget.available_tags)

    def refresh_aliases(self):
        """Show again the aliases of the tags (they changed elsewhere)."""
        if self._loaded:
            self.tag_widget.refresh_aliases()

    def refresh(self):
        """Read the tags of Baloo again, keeping the current one."""
        if not self._loaded:
            return
        tag = self.current_tag()
        # The tree is emptied and filled again: the tag has not changed.
        blocked = self.blockSignals(True)
        try:
            self.tag_widget.refresh_available_tags()
            if tag and self.current_tag() != tag:
                self.tag_widget.select_tag(tag)
        finally:
            self.blockSignals(blocked)
        if self.current_tag() != tag:
            self.current_tag_changed.emit(self.current_tag())

    @Slot(str, str)
    def _on_tags_renamed(self, _old, _new):
        self.current_tag_changed.emit(self.current_tag())
