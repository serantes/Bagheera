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
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMenu, QToolButton, QTreeView, QVBoxLayout, QWidget)

from bagheerainfo.gui.aliasui import AliasDelegate

from .i18n import i18nc
from .model import (
    ENTITY_ROLE, NAME_KIND_ROLE, NAME_ROLE, SectionFilterProxy, build_model)

logger = logging.getLogger(__name__)

# Delay of the filter after a key, so that typing a name filters once.
FILTER_DELAY_MS = 200


@dataclass(frozen=True)
class Selected:
    """An entity selected in a section, or one of its names.

    Attributes:
        entity_id (str): The entity.
        name (str | None): The name row selected below it, if any.
        name_kind (str | None): Kind of that name ("alias", "spelling"...).
    """

    entity_id: str
    name: str | None = None
    name_kind: str | None = None


class EntitySection(QWidget):
    """A section of entities: filter, kind, suggestions and the tree.

    The model is built the first time the section is shown after the
    catalog changes (see set_catalog).

    Signals:
        selection_changed(): The selected entities changed.
        context_menu_requested(object, object): The menu of the selection
            was asked for (the section and the global position).
    """

    selection_changed = Signal()
    context_menu_requested = Signal(object, object)

    #: Kinds shown by each choice of the kind filter of Persons.
    KIND_CHOICES = (
        ("people", ("person", "")),
        ("persons", ("person",)),
        ("untyped", ("",)),
        ("groups", ("group", "organization")),
        ("all", None),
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
        self._dirty = False
        self._model = None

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
            self.kind_combo.setToolTip(i18nc("@info:tooltip", "Kinds of entity shown"))
            bar.addWidget(self.kind_combo)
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

    @staticmethod
    def _kind_choice_title(key):
        return {
            "people": i18nc("@item:inlistbox kinds of entity", "Persons and untyped"),
            "persons": i18nc("@item:inlistbox kinds of entity", "Persons only"),
            "untyped": i18nc("@item:inlistbox kinds of entity", "Untyped only"),
            "groups": i18nc("@item:inlistbox kinds of entity", "Groups and organizations"),
            "all": i18nc("@item:inlistbox kinds of entity", "All"),
        }[key]

    # --- Data ---

    def set_catalog(self, catalog):
        """Show a new catalog; the model is rebuilt when the tab is seen."""
        self.catalog = catalog
        self._dirty = True
        if self.isVisible():
            self.refresh()

    def showEvent(self, event):
        """Build the model the first time the section is shown."""
        super().showEvent(event)
        if self._dirty:
            # After the tab is painted, so switching tabs feels instant.
            QTimer.singleShot(0, self.refresh)

    @Slot()
    def refresh(self):
        """Rebuild the model, keeping the selection and the sort order."""
        if not self._dirty or self.catalog is None:
            return
        self._dirty = False
        selected = [item.entity_id for item in self.selected()]
        current = self.view.currentIndex()
        current_id = self._entity_id(current) if current.isValid() else None
        header = self.view.header()
        first = self._model is None
        state = header.saveState() if not first else self._saved_header()
        sort_column = header.sortIndicatorSection() if not first else 0
        sort_order = header.sortIndicatorOrder() if not first else Qt.AscendingOrder
        model = build_model(self.catalog, self.section, self)
        selection_model = self.view.selectionModel()
        selection_model.blockSignals(True)
        try:
            self.proxy.setSourceModel(model)
            if self._model is not None:
                self._model.deleteLater()
            self._model = model
            if state is not None and not header.restoreState(state):
                state = None
            if state is None:
                self._default_columns(first)
            elif first:
                sort_column = header.sortIndicatorSection()
                sort_order = header.sortIndicatorOrder()
            self.view.sortByColumn(sort_column, sort_order)
            self.select_entities(selected, current_id, emit=False)
        finally:
            selection_model.blockSignals(False)
        self._update_count()
        if selected and [item.entity_id for item in self.selected()] != selected:
            self.selection_changed.emit()

    def _default_columns(self, first):
        header = self.view.header()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for column in range(1, self.proxy.columnCount()):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        if first and not self.section.is_albums:
            # The entities with most files first.
            last = self.proxy.columnCount() - 1
            header.setSortIndicator(last, Qt.DescendingOrder)

    def _settings_key(self):
        return f"sections/{self.section.key}/header"

    def _saved_header(self):
        if self.settings is None:
            return None
        value = self.settings.value(self._settings_key())
        return value if value else None

    def save_state(self):
        """Keep the columns of the tree in the settings."""
        if self.settings is not None and self._model is not None:
            self.settings.setValue(self._settings_key(),
                                   self.view.header().saveState())

    # --- Filters ---

    @Slot()
    def _apply_filter(self):
        self.proxy.set_text(self.filter_edit.text())
        self._update_count()

    @Slot()
    def _apply_kinds(self):
        key = self.kind_combo.currentData()
        kinds = dict(self.KIND_CHOICES).get(key)
        self.proxy.set_kinds(kinds)
        self._update_count()

    @Slot(bool)
    def _apply_suggestions(self, enabled):
        self.proxy.set_suggestions_only(enabled)
        self._update_count()

    def _update_count(self):
        shown = self.proxy.rowCount()
        total = self._model.rowCount() if self._model is not None else 0
        self.count_label.setText(i18nc(
            "@info:status %1 names shown, %2 names in all",
            "%1 of %2 names", shown, total))

    # --- Selection ---

    def _entity_id(self, proxy_index):
        index = proxy_index.siblingAtColumn(0)
        if index.parent().isValid():
            index = index.parent()
        return index.data(ENTITY_ROLE)

    def selected(self):
        """Return the selected entities, each once, in the order of the tree.

        A selected name row stands for its entity, with the name.

        Returns:
            list[Selected]: The selection.
        """
        result = {}
        rows = sorted(self.view.selectionModel().selectedRows(0),
                      key=lambda index: (index.parent().row(), index.row()))
        for index in rows:
            parent = index.parent()
            if parent.isValid():
                entity_id = parent.data(ENTITY_ROLE)
                if entity_id and entity_id not in result:
                    result[entity_id] = Selected(
                        entity_id, index.data(NAME_ROLE),
                        index.data(NAME_KIND_ROLE))
            else:
                entity_id = index.data(ENTITY_ROLE)
                if entity_id:
                    result[entity_id] = Selected(entity_id)
        return list(result.values())

    def select_entities(self, entity_ids, current_id=None, emit=True):
        """Select some entities (the ones in the tree).

        Args:
            entity_ids (Iterable[str]): The entities.
            current_id (str | None): The one made current.
            emit (bool): Emit selection_changed.
        """
        wanted = list(dict.fromkeys(entity_ids))
        positions = {}
        for row in range(self.proxy.rowCount()):
            index = self.proxy.index(row, 0)
            entity_id = index.data(ENTITY_ROLE)
            if entity_id in wanted:
                positions[entity_id] = index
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

    @Slot()
    def _on_selection_changed(self, *_args):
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


class TagSection(QWidget):
    """The tag tree of Bagheera Image Viewer, in browse mode.

    Signals:
        current_tag_changed(str): The current tag changed ("" for none).
        tag_activated(str): The information of a tag was asked for.
    """

    current_tag_changed = Signal(str)
    tag_activated = Signal(str)

    def __init__(self, menu_extender=None, parent=None):
        """Build the tree.

        Args:
            menu_extender (Callable[[QMenu, str], None] | None): Adds
                entries to the menu of a tag.
            parent (QWidget | None): The parent widget.
        """
        super().__init__(parent)
        from bagheeraview.core.widgets import TagEditWidget

        layout = QVBoxLayout(self)
        self.tag_widget = TagEditWidget(browse=True)
        layout.addWidget(self.tag_widget)
        self._loaded = False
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

    @Slot()
    def _load(self):
        self.tag_widget.set_files_data({})

    def current_tag(self):
        """Return the current tag, or ""."""
        return self.tag_widget.current_tag()

    def tags(self):
        """Return the known tags."""
        return list(self.tag_widget.available_tags)

    def refresh_aliases(self):
        """Show again the aliases of the tags (they changed elsewhere)."""
        if self._loaded:
            self.tag_widget.refresh_aliases()

    def refresh(self):
        """Read the tags of Baloo again."""
        if self._loaded:
            self.tag_widget.refresh_available_tags()

    @Slot()
    def _on_tags_renamed(self):
        self.current_tag_changed.emit(self.current_tag())
