"""
Main window of Bagheera Manager.

On the left, a tab per kind of name: Persons, Authors, Musicians, Albums
(see sections and model) and Tags (the tag tree of Bagheera Image Viewer in
browse mode). On the right, the information card of the selection and the
files it is found in (see files).

The names come from a harvest of the Baloo index (see
bagheerasearch.tools.harvest_tools), read again in the background when the
index has changed, joined with the entities of the tag information store
(see bagheerainfo.core.catalog). Every action only writes the store; the
files are never changed, except by renaming a tag.
"""
import html
import json
import logging
import os
import threading
import time
from collections import defaultdict

from PySide6.QtCore import QEvent, QSettings, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QAction, QIcon, QKeySequence, QUndoStack
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QInputDialog, QLabel, QLineEdit,
    QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton, QSplitter,
    QStackedWidget, QTabWidget, QVBoxLayout, QWidget)

from bagheerainfo.core.aliases import tag_name
from bagheerainfo.core.backup import BackupError, read_backup
from bagheerainfo.core.catalog import Catalog, Harvest
from bagheerainfo.core.entities import (
    PERSON_KINDS, Entity, EntityIndex, entity_of_record, implicit_person)
from bagheerainfo.core.files import replace_file
from bagheerainfo.core.integrity import NOTE, find_problems
from bagheerainfo.core.names import PERSON_ROLES, name_key, split_credits
from bagheerainfo.core.store import (
    TagInformationConflict, entity_changes, get_store)
from bagheerainfo.core.wikidata import apply_item, entity_links, get_item
from bagheerainfo.gui.card import CardWidget, EntitySubject, TagSubject
from bagheerainfo.gui.help import MANAGER, help_shortcut, show_about, show_manual
from bagheerasearch.tools.entity_tools import (
    album_query, entity_query, entity_tools)

from .. import __version__
from .backup_dialogs import (
    NAMES_PART, BusyDialog, ReportDialog, RestoreDialog, create_backup, error_text,
    run_restore)
from .commands import EntitiesCommand
from .files import FilesPanel
from .i18n import current_language, i18nc, i18ncp
from .integrity_dialog import IntegrityDialog
from .model import (
    kind_title, leaf_tags, role_title, sections, tag_person_name,
    unlinked_person_tags)
from .pickers import (
    CreditsDialog, MainNameDialog, PersonsFromTagsDialog, TagCandidate,
    ask_card_choice, choose_entity, choose_ignored_value, choose_tag,
    person_tag_roots, shown)
from .sections import EntitySection, TagSection
from .wikidata_dialog import WikidataDialog
from .workers import CallWorker, HarvestWorker

logger = logging.getLogger(__name__)

PROG_ID = "bagheeramanager"
PROG_NAME = "Bagheera Manager"
EXPORT_VERSION = 1
# The splash screen waits for the tabs shown to load their data, looking
# every LOADING_POLL_MS, for LOADING_WAIT_MS at most (the reading of the
# Baloo index is waited for apart).
LOADING_POLL_MS = 50
LOADING_WAIT_MS = 60000
# The files of more names than these are searched only when the user asks: the
# query of all of them takes several seconds.
MOST_NAMES_SEARCHED = 200


def settings_path():
    """Return the file where the window keeps its size and columns."""
    from bagheerainfo.core.paths import config_dir
    return os.path.join(config_dir(), f"{PROG_ID}rc")


def grouped(term):
    """Return a query term in parentheses, unless it is in one pair."""
    if term.startswith("(") and term.endswith(")"):
        depth = 0
        quoted = False
        for index, char in enumerate(term):
            if char == '"':
                quoted = not quoted
            elif not quoted and char in "()":
                depth += 1 if char == "(" else -1
                if depth == 0 and index < len(term) - 1:
                    break
        else:
            return term
    return f"({term})"


def tag_query(tag):
    """Return the query of the files of a tag (as the viewer searches it)."""
    return f'tags="{tag}"' if tag and '"' not in tag else ""


def exported_names(data):
    """Return the names of a file written by ManagerWindow.export_entities.

    Args:
        data (object): What the file has.

    Returns:
        tuple[list[Entity], list[tuple[str, list[str]]], int]: The entities,
        the values with their names, and how many records are damaged.

    Raises:
        ValueError: It is not a file of exported names.
    """
    records = data if isinstance(data, dict) else {}
    entities, credits = records.get("entities", {}), records.get("credits", [])
    if records.get("version") != EXPORT_VERSION or \
            not isinstance(entities, dict) or not isinstance(credits, list):
        raise ValueError(i18nc("@info", "This is not a file of exported names."))

    def has_text(record, field):
        return isinstance(record, dict) and \
            isinstance(record.get(field), str) and bool(name_key(record[field]))

    found = [entity_of_record(entity_id, record)
             for entity_id, record in entities.items()
             if has_text(record, "name")]
    # Without the list of names, the value would credit nobody.
    splits = [(credit["value"], [name for name in credit["names"]
                                 if isinstance(name, str)])
              for credit in credits if has_text(credit, "value")
              and isinstance(credit.get("names"), list)]
    return found, splits, (len(entities) - len(found)
                           + len(credits) - len(splits))


class SelectionPanel(QWidget):
    """Several entities or tags selected: their names and what to do.

    The entities can be joined; persons can be created for the tags.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.RichText)
        self.label.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        layout.addWidget(self.label)
        self.join_button = QPushButton(QIcon.fromTheme("merge"), i18nc(
            "@action:button", "Join as the Same Entity…"))
        layout.addWidget(self.join_button, 0, Qt.AlignLeft)
        self.create_button = QPushButton(QIcon.fromTheme("list-add-user"), i18nc(
            "@action:button", "Create Persons for the Tags…"))
        layout.addWidget(self.create_button, 0, Qt.AlignLeft)
        layout.addStretch(1)

    def set_names(self, names, can_join, can_create=False):
        """Show the names selected and the actions they allow."""
        items = "".join(f"<li>{html.escape(name)}</li>" for name in names[:50])
        more = len(names) - 50
        extra = (f"<p>{html.escape(i18nc('@info', 'And %1 more.', more))}</p>"
                 if more > 0 else "")
        self.label.setText(
            f"<p>{html.escape(i18ncp('@info', '%1 name selected:', '%1 names selected:', len(names)))}"
            f"</p><ul>{items}</ul>{extra}")
        self.join_button.setVisible(can_join)
        self.create_button.setVisible(can_create)


class ManagerWindow(QMainWindow):
    """Bagheera Manager: the names of the metadata and the tags.

    Signals:
        status_changed(str): The text of the status bar changed.
        loading_finished(): The window is shown with all its data: the
            Baloo index read, if it was read at start, the names, tags and
            files of the tabs shown, and the check of the names.
    """

    status_changed = Signal(str)
    loading_finished = Signal()

    def __init__(self, store=None, settings=None, harvest_file=None,
                 harvest_on_start=True):
        """Build the window and show the names.

        Args:
            store (TagInformationStore | None): The store of the cards,
                aliases and entities; the shared one by default.
            settings (QSettings | None): Where the window keeps its state;
                the user's configuration file by default.
            harvest_file (str | None): The names harvest; the default one of
                Bagheera Search when None.
            harvest_on_start (bool): Read the Baloo index again when it has
                changed since the harvest.
        """
        super().__init__()
        self.store = store or get_store()
        self.settings = settings if settings is not None else QSettings(
            settings_path(), QSettings.IniFormat)
        self.harvest_file = harvest_file or entity_tools.DEFAULT_HARVEST_PATH
        self.harvest = None
        self.person_roots = person_tag_roots()
        self.person_tags = []
        self.index = EntityIndex()
        self.catalog = Catalog(None, self.index)
        self.alias_index = None
        self._generation = None
        self._harvest_worker = None
        self._card = None
        self._card_key = None
        self._saved_card = None  # The card, when it has just been saved.
        self._selection_state = None
        self._restoring = False
        self._busy = False
        self._loading = True
        self._loading_since = None
        self.problems = []
        self._dismissed = self._load_dismissed()
        self._integrity_dialog = None
        # The check runs once after several changes, not inside them.
        self._integrity_timer = QTimer(self)
        self._integrity_timer.setSingleShot(True)
        self._integrity_timer.setInterval(300)
        self._integrity_timer.timeout.connect(self.check_names)
        self.undo_stack = QUndoStack(self)
        self._undo_conflict = None
        # Not while the card is still in its own signal.
        self._card_saved_timer = QTimer(self)
        self._card_saved_timer.setSingleShot(True)
        self._card_saved_timer.setInterval(0)
        self._card_saved_timer.timeout.connect(self._after_card_saved)
        self.setWindowTitle(f"{PROG_NAME} v{__version__}")

        self.left_tabs = QTabWidget()
        self.sections = []
        for section in sections():
            widget = EntitySection(section, self.settings)
            widget.selection_changed.connect(self._on_selection_changed)
            widget.context_menu_requested.connect(self._show_entity_menu)
            widget.new_requested.connect(self.new_person)
            self.sections.append(widget)
            self.left_tabs.addTab(widget, section.title())
        self.tag_section = TagSection(
            menu_extender=self._extend_tag_menu,
            before_rename=lambda: self._settle_card() is not None)
        self.tag_section.current_tag_changed.connect(self._on_tag_changed)
        self.tag_section.tag_activated.connect(self._show_info_tab)
        self.tag_section.tag_widget.tags_renamed.connect(self._on_tags_renamed)
        self.left_tabs.addTab(self.tag_section, QIcon.fromTheme("tag"),
                              i18nc("@title:tab", "Tags"))
        self.left_tabs.currentChanged.connect(self._on_left_tab_changed)

        self.info_stack = QStackedWidget()
        self.placeholder = QLabel(i18nc(
            "@info", "Select a name or a tag to see its information."))
        self.placeholder.setAlignment(Qt.AlignCenter)
        self.placeholder.setWordWrap(True)
        self.info_stack.addWidget(self.placeholder)
        self.selection_panel = SelectionPanel()
        self.selection_panel.join_button.clicked.connect(self.join_selected)
        self.selection_panel.create_button.clicked.connect(
            self._create_persons_for_selected_tags)
        self.info_stack.addWidget(self.selection_panel)
        self.files_panel = FilesPanel(
            lambda: self.alias_index, entities=lambda: (self.index, self.catalog))
        self.files_panel.count_changed.connect(self._on_files_count)
        self.right_tabs = QTabWidget()
        self.right_tabs.addTab(self.info_stack, QIcon.fromTheme("documentinfo"),
                               i18nc("@title:tab", "Information"))
        self.right_tabs.addTab(self.files_panel, QIcon.fromTheme("document-multiple"),
                               i18nc("@title:tab", "Files"))

        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.addWidget(self.left_tabs)
        self.splitter.addWidget(self.right_tabs)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 1)
        self.setCentralWidget(self.splitter)

        self.status_label = QLabel()
        self.harvest_progress = QProgressBar()
        self.harvest_progress.setRange(0, 0)
        self.harvest_progress.setMaximumWidth(120)
        self.harvest_progress.hide()
        self.statusBar().addWidget(self.status_label, 1)
        self.statusBar().addPermanentWidget(self.harvest_progress)
        self.problems_button = QPushButton(QIcon.fromTheme("dialog-warning"), "")
        self.problems_button.setFlat(True)
        self.problems_button.setToolTip(i18nc(
            "@info:tooltip", "Names that contradict each other or may be wrong"))
        self.problems_button.clicked.connect(self.show_problems)
        self.problems_button.hide()
        self.statusBar().addPermanentWidget(self.problems_button)
        self._create_menus()

        self.resize(1200, 760)
        geometry = self.settings.value("geometry")
        if geometry:
            self.restoreGeometry(geometry)
        splitter_state = self.settings.value("splitter")
        if splitter_state:
            self.splitter.restoreState(splitter_state)

        self.harvest = Harvest.load(self.harvest_file)
        self.reload()
        if harvest_on_start:
            QTimer.singleShot(0, lambda: self.read_index(only_if_changed=True))
        elif self.harvest is None:
            self._set_status(i18nc(
                "@info:status", "The names of the files have not been read yet (F5)."))
        # After the reading of the index, which starts first.
        QTimer.singleShot(0, self._finish_loading)

    # --- Menus ---

    def _create_menus(self):
        file_menu = self.menuBar().addMenu(i18nc("@title:menu", "&File"))
        self.read_action = QAction(QIcon.fromTheme("view-refresh"), i18nc(
            "@action:inmenu", "Read the Names of the Files Again"), self)
        self.read_action.setShortcut(QKeySequence(Qt.Key_F5))
        self.read_action.triggered.connect(lambda: self.read_index())
        file_menu.addAction(self.read_action)
        file_menu.addSeparator()
        export_action = file_menu.addAction(QIcon.fromTheme("document-export"), i18nc(
            "@action:inmenu", "Export Names…"))
        export_action.triggered.connect(self.export_entities)
        import_action = file_menu.addAction(QIcon.fromTheme("document-import"), i18nc(
            "@action:inmenu", "Import Names…"))
        import_action.triggered.connect(self.import_entities)
        file_menu.addSeparator()
        backup_action = file_menu.addAction(QIcon.fromTheme("document-save-all"), i18nc(
            "@action:inmenu", "Make Backup…"))
        backup_action.triggered.connect(self.make_backup)
        restore_action = file_menu.addAction(QIcon.fromTheme("document-revert"), i18nc(
            "@action:inmenu", "Restore Backup…"))
        restore_action.triggered.connect(self.restore_backup)
        file_menu.addSeparator()
        quit_action = file_menu.addAction(QIcon.fromTheme("application-exit"), i18nc(
            "@action:inmenu", "Quit"))
        quit_action.setShortcut(QKeySequence.Quit)
        quit_action.triggered.connect(self.close)

        edit_menu = self.menuBar().addMenu(i18nc("@title:menu", "&Edit"))
        undo_action = self.undo_stack.createUndoAction(
            self, i18nc("@action:inmenu", "Undo"))
        undo_action.setIcon(QIcon.fromTheme("edit-undo"))
        undo_action.setShortcut(QKeySequence.Undo)
        # Through the window, which looks first at the card being written.
        undo_action.triggered.disconnect()
        undo_action.triggered.connect(self.undo)
        redo_action = self.undo_stack.createRedoAction(
            self, i18nc("@action:inmenu", "Redo"))
        redo_action.setIcon(QIcon.fromTheme("edit-redo"))
        redo_action.setShortcut(QKeySequence.Redo)
        redo_action.triggered.disconnect()
        redo_action.triggered.connect(self.redo)
        edit_menu.addAction(undo_action)
        edit_menu.addAction(redo_action)
        edit_menu.addSeparator()
        new_action = edit_menu.addAction(QIcon.fromTheme("list-add-user"), i18nc(
            "@action:inmenu", "New Person…"))
        new_action.setShortcut(QKeySequence.New)
        new_action.triggered.connect(self.new_person)
        ignored_action = edit_menu.addAction(i18nc(
            "@action:inmenu", "Ignored Values…"))
        ignored_action.triggered.connect(self.edit_ignored_value)
        check_action = edit_menu.addAction(QIcon.fromTheme("tools-check-spelling"), i18nc(
            "@action:inmenu", "Check Names…"))
        check_action.triggered.connect(self.show_problems)

        help_menu = self.menuBar().addMenu(i18nc("@title:menu", "&Help"))
        handbook_action = help_menu.addAction(QIcon.fromTheme("help-contents"), i18nc(
            "@action:inmenu", "%1 &Handbook", PROG_NAME))
        handbook_action.setShortcut(help_shortcut())
        handbook_action.triggered.connect(self.show_handbook)
        help_menu.addSeparator()
        about_action = help_menu.addAction(QIcon.fromTheme("help-about"), i18nc(
            "@action:inmenu", "&About %1", PROG_NAME))
        about_action.triggered.connect(self.show_about)

    def show_handbook(self):
        """Show the manual of Bagheera Manager in the current language."""
        show_manual(self, MANAGER, current_language(),
                    i18nc("@title:window", "%1 Handbook", PROG_NAME))

    def show_about(self):
        """Show the version and the purpose of Bagheera Manager."""
        show_about(self, PROG_NAME, __version__, i18nc(
            "@info", "A manager for people, groups, albums, and tags of files indexed by "
            "Baloo, as well as the names Bagheera finds in their metadata, part of the "
            "Bagheera Suite."))

    # --- Data ---

    def reload(self, show=True):
        """Read the entities again and show them with the harvest.

        Args:
            show (bool): Show the selection again (its card and files).
        """
        self.alias_index = self.store.alias_index()
        entities, credits = self.store.entity_records()
        # Copies: the store shares its lists, and the actions modify the
        # entities they save.
        entities = [entity.copy() for entity in entities]
        self.index = EntityIndex(entities, credits, self.alias_index)
        self.catalog = Catalog(self.harvest, self.index)
        self._generation = self.store.generation()
        self.person_tags = unlinked_person_tags(
            self.catalog, self._known_tags(), self.person_roots, self.alias_index)
        for section in self.sections:
            section.set_catalog(self.catalog, self.person_tags)
        self.tag_section.refresh_aliases()
        self._integrity_timer.start()
        if show:
            self._show_selection(rebuild_card=False)

    def read_index(self, only_if_changed=False):
        """Read the names of the Baloo index in the background.

        Args:
            only_if_changed (bool): Only when the index changed since the
                harvest.
        """
        if self._harvest_worker is not None:
            return
        known = self.harvest.index_mtime if (
            only_if_changed and self.harvest is not None) else None
        worker = HarvestWorker(self.harvest_file, known, self)
        worker.harvested.connect(self._on_harvested)
        worker.failed.connect(self._on_harvest_failed)
        worker.finished.connect(self._on_harvest_finished)
        self._harvest_worker = worker
        self.read_action.setEnabled(False)
        self.harvest_progress.show()
        self._set_status(i18nc("@info:status", "Reading the names of the files…"))
        worker.start()

    @Slot(object)
    def _on_harvested(self, harvest):
        if harvest is None:  # The index has not changed.
            self._set_status("")
            return
        self.harvest = harvest
        if self._writing_card():
            # Shown when the card is saved or left (see _check_generation).
            self._generation = None
        else:
            self.reload()
        self.files_panel.refresh()
        self.tag_section.refresh()
        self._set_status(i18nc("@info:status", "Names read: %1 people and groups, %2 albums.",
                               len(self.catalog.persons), len(self.catalog.albums)))

    @Slot(str)
    def _on_harvest_failed(self, message):
        self._set_status(i18nc("@info:status", "The names could not be read: %1", message))

    @Slot()
    def _on_harvest_finished(self):
        worker = self._harvest_worker
        self._harvest_worker = None
        if worker is not None:
            worker.deleteLater()
        self.read_action.setEnabled(True)
        self.harvest_progress.hide()
        self._finish_loading()

    def showEvent(self, event):
        """Look whether the data is loaded once the window is shown."""
        super().showEvent(event)
        if self._loading:
            QTimer.singleShot(0, self._finish_loading)

    def _loading_pending(self):
        """Return whether some data of the window is still being loaded."""
        if self._harvest_worker is not None or self._integrity_timer.isActive():
            return True
        if self.files_panel.is_pending():
            return True
        section = self.left_tabs.currentWidget()
        return bool(getattr(section, "is_pending", None) and section.is_pending())

    @Slot()
    def _finish_loading(self):
        """Tell that the window has its data, the first time only.

        Called when the reading of the index ends and when the window is
        shown; while the tabs shown still load their data it looks again a
        moment later, for LOADING_WAIT_MS at most.
        """
        if not self._loading or not self.isVisible():
            return
        if self._harvest_worker is not None:
            return  # Called again when the reading ends.
        if self._loading_since is None:
            self._loading_since = time.monotonic()
        waited_ms = (time.monotonic() - self._loading_since) * 1000
        if self._loading_pending() and waited_ms < LOADING_WAIT_MS:
            QTimer.singleShot(LOADING_POLL_MS, self._finish_loading)
            return
        self._loading = False
        # Painted now, so that nothing is left to show when told.
        self.repaint()
        self.loading_finished.emit()

    def is_loading(self):
        """Return whether the window is still getting its data."""
        return self._loading

    def _set_status(self, text):
        self.status_label.setText(text)
        self.status_changed.emit(text)

    def _known_tags(self):
        """Return the tags of the harvest and of the tag tree."""
        tags = set(self.harvest.tags) if self.harvest is not None else set()
        tags.update(self.tag_section.tags())
        return tags

    def changeEvent(self, event):
        """Show the changes made by other windows when coming back."""
        super().changeEvent(event)
        if event.type() == QEvent.ActivationChange and self.isActiveWindow():
            QTimer.singleShot(0, self._check_generation)

    @Slot()
    def _check_generation(self):
        try:
            generation = self.store.generation()
        except Exception:  # noqa: BLE001 - checked again later
            logger.warning("Could not read the store generation", exc_info=True)
            return
        if generation == self._generation:
            return
        if self._writing_card():
            return
        if self._generation is not None:
            # Another window changed the names, not only the index read.
            self.undo_stack.clear()
        self.reload()

    # --- Selection ---

    def _current_section(self):
        widget = self.left_tabs.currentWidget()
        return widget if isinstance(widget, EntitySection) else None

    def _selection_key(self, selected=None):
        """Return the widget shown and the keys of what is selected in it.

        Args:
            selected (list[Selected] | None): What section.selected() gives,
                when it is already known.
        """
        section = self._current_section()
        if section is None:
            return self.tag_section, (self.tag_section.current_tag(),)
        if selected is None:
            selected = section.selected()
        return section, tuple(item.key for item in selected)

    @Slot()
    def _on_left_tab_changed(self, _index):
        self._on_selection_changed()

    @Slot()
    def _on_tag_changed(self, *_args):
        # The tree also changes while another tab is shown.
        if self.left_tabs.currentWidget() is self.tag_section:
            self._on_selection_changed()

    @Slot()
    def _on_selection_changed(self, *_args):
        if self._restoring:
            return
        writing = self._writing_card()
        if writing and not self._card.maybe_save():
            self._restore_selection()
            return
        self._show_selection()
        if writing:
            # The index may have been read meanwhile. Not while the list is
            # in its own signal.
            QTimer.singleShot(0, self._check_generation)

    def _restore_selection(self):
        state = self._selection_state
        if state is None:
            return
        widget, keys = state
        self._restoring = True
        try:
            self.left_tabs.setCurrentWidget(widget)
            if isinstance(widget, EntitySection):
                widget.select_entities(keys, emit=False)
            elif keys and keys[0]:
                self.tag_section.tag_widget.select_tag(keys[0])
        finally:
            self._restoring = False

    def _selected_items(self, selected=None):
        """Return what is selected: ("tag", tag) or (section, row) items.

        Args:
            selected (list[Selected] | None): See _selection_key.
        """
        section = self._current_section()
        if section is None:
            tag = self.tag_section.current_tag()
            return [("tag", tag)] if tag else []
        items = []
        for item in section.selected() if selected is None else selected:
            if item.tag:
                items.append(("tag", item.tag))
                continue
            row = (self.catalog.album(item.entity_id)
                   if section.section.is_albums
                   else self.catalog.person(item.entity_id))
            if row is not None:
                items.append((section, row))
        return items

    def _show_selection(self, rebuild_card=True, saved=False):
        """Show the card and the files of the selection.

        Args:
            rebuild_card (bool): Show the card again even when it has
                changes that are not saved, which are lost.
            saved (bool): The card has just been saved: it stays as it is.
        """
        section = self._current_section()
        selected = section.selected() if section is not None else None
        items = self._selected_items(selected)
        self._selection_state = self._selection_key(selected)
        keep_card = saved or not rebuild_card and self._writing_card()
        if keep_card and [
                self._item_key(item) for item in items] != [self._card_key]:
            return  # Its row is not shown now: the text would be lost.
        if not items:
            self._set_card(None)
            self.info_stack.setCurrentWidget(self.placeholder)
            self.files_panel.set_request("", selected=0)
            return
        if len(items) == 1:
            query, folder = self._query(items[0])
            self._show_card(items[0], keep_card)
            self.files_panel.set_request(query, folder)
            return
        self._set_card(None)
        tags = [value for kind, value in items if kind == "tag"]
        names = [value if kind == "tag" else value.entity.name
                 for kind, value in items]
        # Albums are not joined: each title of an album goes with its artist.
        can_join = not tags and not items[0][0].section.is_albums
        self.selection_panel.set_names(names, can_join,
                                       can_create=len(tags) == len(items))
        self.info_stack.setCurrentWidget(self.selection_panel)
        if len(items) > MOST_NAMES_SEARCHED:
            self.files_panel.postpone_request(
                len(items), lambda: self._joined_query(items))
            return
        self.files_panel.set_request(self._joined_query(items),
                                     selected=len(items))

    def _joined_query(self, items):
        """Return the query of the files of several selected items."""
        terms = [query for query, _folder in map(self._query, items) if query]
        return terms[0] if len(terms) == 1 else " OR ".join(
            grouped(term) for term in terms)

    def _query(self, item):
        """Return the query and folder of the files of a selected item."""
        kind, value = item
        if kind == "tag":
            return tag_query(value), None
        section = kind.section
        if section.is_albums:
            return album_query(value)
        return entity_query(value.entity, section.roles, self.catalog,
                            section.include_tags), None

    # --- Information card ---

    def _languages(self):
        language = (current_language() or "en").split("_")[0]
        return list(dict.fromkeys([language, "en"]))

    def _summary(self, section, row):
        entity = row.entity
        parts = []
        head = [f"<b>{html.escape(entity.name)}</b>",
                html.escape(kind_title(entity.kind))]
        if entity.real and entity.real != entity.name:
            head.insert(1, "★ " + html.escape(entity.real))
        if entity.description:
            head.append(html.escape(entity.description))
        parts.append(" · ".join(head))
        if section.section.is_albums:
            details = []
            if row.artist:
                details.append(html.escape(row.artist))
            elif row.folder:
                details.append(html.escape(row.folder))
            if row.year:
                details.append(html.escape(str(row.year)))
            details.append(html.escape(i18ncp(
                "@info", "%1 track", "%1 tracks", len(row.files))))
            parts.append(" · ".join(details))
        else:
            roles = ", ".join(f"{role_title(role)} ({len(row.role_files[role])})"
                              for role in row.roles())
            if roles:
                parts.append(html.escape(i18nc(
                    "@info %1 is a list of properties with their numbers of files",
                    "Appears as: %1", roles)))
            if row.tag_files:
                tags = ", ".join(f"{tag} ({len(files)})"
                                 for tag, files in sorted(row.tag_files.items()))
                parts.append(html.escape(i18nc(
                    "@info %1 is a list of tags with their numbers of files",
                    "Linked tags: %1", tags)))
        links = entity_links(entity, self._languages())
        if links:
            parts.append(" · ".join(
                f'<a href="{html.escape(url, quote=True)}">{html.escape(label)}</a>'
                for label, url in links))
        return "<br>".join(parts)

    @staticmethod
    def _item_key(item):
        """Return what identifies the card of a selected item."""
        kind, value = item
        return ("tag", value) if kind == "tag" else ("entity", value.entity.id)

    def _writing_card(self):
        """Return whether the card shown has changes that are not saved."""
        return self._card is not None and self._card.has_unsaved_changes()

    def _settle_card(self, *entities):
        """Ask for the changes of the card that are not saved.

        Called before every action that shows the card again, and before
        reading what the action starts from: the card may save it.

        Args:
            *entities (Entity): The entities of the action.

        Returns:
            list[Entity] | None: The entities as they are now (saving the
            card stores an implicit one); None when the user cancelled.
        """
        if not self._writing_card():
            return list(entities)
        card, old_id = self._card, self._card.subject.key
        if not card.maybe_save():
            return None
        new_id = card.subject.key
        if self._card_saved_timer.isActive():
            # Now: it clears the history, which the action is added to.
            self._card_saved_timer.stop()
            self._after_card_saved()
        else:
            self._show_selection()
            # Waiting for the card to be saved or left.
            self._check_generation()
        ids = [new_id if entity.id == old_id else entity.id
               for entity in entities]
        return [self._entity(entity_id) or entity
                for entity_id, entity in zip(ids, entities)]

    def _show_card(self, item, keep):
        """Show the card of a selected item.

        Args:
            item (tuple): The item (see _selected_items).
            keep (bool): It is the one shown, and it stays: only what comes
                from the files is shown again.
        """
        kind, value = item
        if kind != "tag":
            summary = self._summary(kind, value)
            spellings = ([name for name, _count in value.spelling_counts()]
                         if hasattr(value, "spelling_counts") else [])
        if keep:
            if kind != "tag":
                self._card.set_summary(summary)
                self._card.subject.set_extra_names(spellings)
            self.info_stack.setCurrentWidget(self._card)
            return
        if kind == "tag":
            subject = TagSubject(self.store, value)
        else:
            subject = EntitySubject(self.store, value.entity.copy(), summary,
                                    spellings)
        card = CardWidget(subject, self.store)
        card.information_changed.connect(self._on_information_changed)
        card.aliases_changed.connect(self._on_aliases_changed)
        self._set_card(card, self._item_key(item))
        self.info_stack.setCurrentWidget(card)

    def _set_card(self, card, key=None):
        old = self._card
        self._card = card
        self._card_key = key
        if card is not None:
            self.info_stack.addWidget(card)
        if old is not None:
            self.info_stack.removeWidget(old)
            old.deleteLater()

    @Slot(str, bool)
    def _on_information_changed(self, _key, has_information):
        # The card of a deleted information is shown again, as a new one.
        self._saved_card = self._card if has_information else None
        self._card_saved_timer.start()

    @Slot(str)
    def _on_aliases_changed(self, _key):
        self._saved_card = self._card
        self._card_saved_timer.start()

    @Slot()
    def _after_card_saved(self):
        card, saved = self._card, self._card is self._saved_card
        self._saved_card = None
        if card is None:
            return
        # Saving a card is not undone; undoing what was done before would
        # bring back records that point to an older card.
        self.undo_stack.clear()
        subject = card.subject
        section = self._current_section()
        self._restoring = True
        try:
            self.reload(show=False)
            if isinstance(subject, EntitySubject) and section is not None:
                section.refresh()
                # An implicit entity is stored with a new identifier.
                section.select_entities([subject.entity.id], emit=False)
        finally:
            self._restoring = False
        if saved:
            # The user may go on writing where the cursor is.
            if isinstance(subject, EntitySubject):
                self._card_key = ("entity", subject.entity.id)
            self._show_selection(saved=True)
        elif not card.has_unsaved_changes():
            self._show_selection(rebuild_card=True)

    @Slot(str)
    def _show_info_tab(self, _tag=""):
        self.right_tabs.setCurrentWidget(self.info_stack)

    @Slot(object, bool)
    def _on_files_count(self, count, more):
        title = i18nc("@title:tab", "Files")
        if count is not None:
            title = i18nc("@title:tab %1 is a number of files", "Files (%1)",
                          f"{count}+" if more else count)
        self.right_tabs.setTabText(self.right_tabs.indexOf(self.files_panel), title)

    @Slot(str, str)
    def _on_tags_renamed(self, old, new):
        if self.harvest is not None:
            # Its files have the new name before the index is read again.
            self.harvest.rename_tag(old, new)
        self.undo_stack.clear()
        self.reload()

    # --- Actions ---

    def run_action(self, text, function, undoable=True, follow=None):
        """Do an action on the entities, with undo, and show the result.

        Args:
            text (str): Name of the action, for the Edit menu.
            function (Callable[[], object]): Writes the store.
            undoable (bool): False for actions that also change the cards
                (they clear the history).
            follow (str | None): The identifier of the only entity changed,
                when the action ends on its own while the user does
                something else: the selection does not move to it, and the
                card being written stays.

        Returns:
            object: What the function returned, or None when it failed. The
            entities it returns (one or a list) are selected afterwards.
        """
        changes = {}
        selects = follow is None or self._selection_key()[1] == (follow,)
        place = self._place()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            with self.store.batch():
                before = self.store.snapshot_entities() if undoable else None
                result = function()
                if undoable:
                    changes = entity_changes(
                        before, self.store.snapshot_entities())
        except Exception as error:  # noqa: BLE001 - reported to the user
            QApplication.restoreOverrideCursor()
            logger.warning("Action failed: %s", text, exc_info=True)
            QMessageBox.warning(self, text, str(error))
            return None
        try:
            if changes:
                self.undo_stack.push(EntitiesCommand(
                    self.store, changes, text, self._after_undo,
                    self._on_undo_conflict))
            elif not undoable:
                self.undo_stack.clear()
            if self._card_key == ("entity", follow) and self._writing_card():
                # An implicit entity has another identifier once stored.
                self._card.subject.entity.id = result.id
                self._card_key = ("entity", result.id)
            self._restoring = True
            try:
                self.reload(show=False)
                if selects:
                    self._select_result(result)
                    self._keep_place(place)
            finally:
                self._restoring = False
            self._show_selection(rebuild_card=follow is None)
        finally:
            QApplication.restoreOverrideCursor()
        return result

    def _select_result(self, result):
        """Select the entities an action returned, in the current section."""
        entities = result if isinstance(result, list) else [result]
        ids = [entity.id for entity in entities if isinstance(entity, Entity)]
        section = self._current_section()
        if ids and section is not None:
            section.refresh()
            section.select_entities(ids, emit=False)

    def _place(self):
        """Return the section shown and the first row selected in it."""
        section = self._current_section()
        return section, section.selected_row() if section is not None else -1

    def _keep_place(self, place):
        """Select another row if an action took the selected ones from the
        list: the one now in their place, so that it can be gone through.

        Args:
            place (tuple[EntitySection | None, int]): The place before the
                action (see _place).
        """
        section, row = place
        if section is not None and section is self._current_section() and \
                not section.selected():
            section.select_row(row)

    @Slot()
    def undo(self):
        """Undo the last action."""
        self._step_history(self.undo_stack.undo)

    @Slot()
    def redo(self):
        """Do the last action undone again."""
        self._step_history(self.undo_stack.redo)

    def _step_history(self, step):
        """Undo or redo, and tell it when it is no longer possible."""
        if self._settle_card() is None:
            return
        self._undo_conflict = None
        place = self._place()
        step()
        self._keep_place(place)
        if self._undo_conflict is not None:
            QMessageBox.warning(
                self, PROG_NAME,
                i18nc("@info %1 is the name of an action", "'%1' can no longer be "
                      "undone or redone: another window has changed the same names "
                      "since.", self._undo_conflict))

    def _on_undo_conflict(self, text):
        self._undo_conflict = text

    def _after_undo(self):
        self.reload()

    def _entity(self, entity_id):
        """Return a copy of an entity of the catalog, or None."""
        row = self.catalog.person(entity_id) or self.catalog.album(entity_id)
        return row.entity.copy() if row is not None else None

    def _has_card(self, entities, tags=()):
        return any(entity.info for entity in entities) or any(
            self.store.has_info(tag) for tag in tags)

    @Slot(object, object)
    def _show_entity_menu(self, section, position):
        selected = section.selected()
        if not selected:
            return
        tags = [item.tag for item in selected if item.tag]
        if tags:
            self._show_tag_rows_menu(tags, position)
            return
        entities = [self._entity(item.entity_id) for item in selected]
        entities = [entity for entity in entities if entity is not None]
        if not entities:
            return
        is_albums = section.section.is_albums
        menu = QMenu(self)
        if len(entities) == 1:
            entity = entities[0]
            item = selected[0]
            menu.addAction(QIcon.fromTheme("list-add"), i18nc(
                "@action:inmenu", "Add Alias…"),
                lambda: self.add_alias(entity))
            if item.name:
                self._add_name_actions(menu, entity, item)
            if not is_albums:
                menu.addAction(QIcon.fromTheme("merge"), i18nc(
                    "@action:inmenu", "Is Alias of…"),
                    lambda: self.make_alias_of(entity))
            menu.addSeparator()
        else:
            menu.addAction(QIcon.fromTheme("merge"), i18nc(
                "@action:inmenu", "Join as the Same Entity…"), self.join_selected)
            menu.addSeparator()
        if not is_albums:
            kind_menu = menu.addMenu(i18nc("@title:menu", "Kind"))
            for kind in (*PERSON_KINDS, ""):
                action = kind_menu.addAction(kind_title(kind))
                action.setCheckable(True)
                action.setChecked(all(entity.kind == kind for entity in entities))
                action.triggered.connect(
                    lambda _checked=False, kind=kind: self.set_kind(entities, kind))
        if len(entities) == 1 and not is_albums:
            entity = entities[0]
            menu.addAction(QIcon.fromTheme("tag"), i18nc(
                "@action:inmenu", "Link Tag…"), lambda: self.link_tag_to(entity))
            if entity.tags:
                unlink_menu = menu.addMenu(i18nc("@title:menu", "Unlink Tag"))
                for tag in entity.tags:
                    unlink_menu.addAction(
                        tag, lambda tag=tag: self.unlink_tag(entity, tag))
            row = self.catalog.person(entity.id)
            if row is not None and row.values:
                menu.addAction(i18nc("@action:inmenu", "Split Credits…"),
                               lambda: self.edit_credits(row))
        if len(entities) == 1:
            entity = entities[0]
            menu.addSeparator()
            menu.addAction(QIcon.fromTheme("internet-services"), i18nc(
                "@action:inmenu", "Identify in Wikidata…"),
                lambda: self.identify_in_wikidata(entity))
            if entity.stored:
                menu.addAction(QIcon.fromTheme("edit-clear-history"), i18nc(
                    "@action:inmenu", "Forget Aliases and Links…"),
                    lambda: self.forget_entity(entity))
        menu.exec(position)
        menu.deleteLater()

    def _add_name_actions(self, menu, entity, item):
        name = item.name
        if item.name_kind == "tag":
            menu.addAction(QIcon.fromTheme("tag"), i18nc(
                "@action:inmenu", "Unlink Tag"),
                lambda: self.unlink_tag(entity, name))
            return
        if item.name_kind == "alias":
            menu.addAction(QIcon.fromTheme("list-remove"), i18nc(
                "@action:inmenu", "Remove Alias"),
                lambda: self.remove_alias(entity, name))
        menu.addAction(QIcon.fromTheme("edit-rename"), i18nc(
            "@action:inmenu", "Use as Name"),
            lambda: self.use_as_name(entity, name))
        menu.addAction(QIcon.fromTheme("starred-symbolic"),
                       i18nc("@action:inmenu", "Unmark as Real Name")
                       if entity.real == name else
                       i18nc("@action:inmenu", "Mark as Real Name"),
                       lambda: self.toggle_real_name(entity, name))

    def add_alias(self, entity):
        """Ask for an alias of an entity and save it."""
        settled = self._settle_card(entity)
        if settled is None:
            return
        entity, = settled
        text, ok = QInputDialog.getText(
            self, i18nc("@title:window", "Add Alias"),
            i18nc("@label:textbox", "Other name of '%1':", entity.name),
            QLineEdit.Normal)
        text = text.strip()
        if not ok or not text:
            return

        def save():
            entity.aliases = [*entity.aliases, text]
            return self.store.save_entity(entity)

        self.run_action(i18nc("@action", "Add alias"), save)

    def remove_alias(self, entity, name):
        """Remove an alias of an entity."""
        settled = self._settle_card(entity)
        if settled is None:
            return
        entity, = settled

        def save():
            entity.aliases = [alias for alias in entity.aliases if alias != name]
            if entity.real == name:
                entity.real = None
            return self.store.save_entity(entity)

        self.run_action(i18nc("@action", "Remove alias"), save)

    def use_as_name(self, entity, name):
        """Make a name the name of the entity; its old name becomes an alias."""
        settled = self._settle_card(entity)
        if settled is None:
            return
        entity, = settled

        def save():
            aliases = [alias for alias in entity.aliases if alias != name]
            entity.aliases = [entity.name, *aliases]
            entity.name = name
            return self.store.save_entity(entity)

        self.run_action(i18nc("@action", "Use as name"), save)

    def toggle_real_name(self, entity, name):
        """Mark a name as the real name of the entity, or unmark it."""
        settled = self._settle_card(entity)
        if settled is None:
            return
        entity, = settled

        def save():
            if entity.real == name:
                entity.real = None
            else:
                if name != entity.name and name not in entity.aliases:
                    entity.aliases = [*entity.aliases, name]
                entity.real = name
            return self.store.save_entity(entity)

        self.run_action(i18nc("@action", "Real name"), save)

    def set_kind(self, entities, kind):
        """Give some entities a kind."""
        entities = self._settle_card(*entities)
        if entities is None:
            return

        def save():
            stored = []
            for entity in entities:
                entity.kind = kind
                stored.append(self.store.save_entity(entity))
            return stored

        self.run_action(i18nc("@action", "Change kind"), save)

    def make_alias_of(self, entity):
        """Join an entity into another one chosen by the user."""
        settled = self._settle_card(entity)
        if settled is None:
            return
        entity, = settled
        target_id = choose_entity(
            self, self.catalog, i18nc("@title:window", "'%1' Is Alias of…", entity.name),
            exclude=[entity.id])
        target = self._entity(target_id) if target_id else None
        if target is None:
            return
        self.run_action(
            i18nc("@action", "Join names"),
            lambda: self.store.merge_entities(target, [entity]),
            undoable=not self._has_card([target, entity]))

    @Slot()
    def join_selected(self):
        """Join the selected entities into one, with the name chosen."""
        section = self._current_section()
        if section is None:
            return
        rows = [self.catalog.album(item.entity_id) if section.section.is_albums
                else self.catalog.person(item.entity_id)
                for item in section.selected()]
        self._join_rows([row for row in rows if row is not None],
                        section.section.roles)

    def _join_rows(self, rows, roles=None):
        """Join the entities of some rows into one, with the name chosen.

        Args:
            rows (list[PersonRow] | list[AlbumRow]): The rows.
            roles (Sequence[str] | None): The properties whose files are
                counted; all of them when None.
        """
        if len(rows) < 2:
            return
        counts = {}
        for row in rows:
            if row.entity.is_album:
                counts.setdefault(row.entity.name, len(row.files))
                continue
            counts.setdefault(row.entity.name, row.count(roles))
            for name, count in row.spelling_counts():
                counts[name] = max(counts.get(name, 0), count)
        names = sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold()))
        dialog = MainNameDialog(names, self)
        with shown(dialog) as accepted:
            if not accepted:
                return
            name = dialog.name()
        # The stored entity with most files is kept (its card and links).
        rows = sorted(rows, key=lambda row: (
            not row.entity.stored,
            -(len(row.files) if row.entity.is_album else row.total_count())))
        entities = [row.entity.copy() for row in rows]
        target, sources = entities[0], entities[1:]

        def join():
            stored = self.store.merge_entities(target, sources)
            if name and stored.name != name:
                stored.aliases = [stored.name, *[alias for alias in stored.aliases
                                                 if alias != name]]
                stored.name = name
                stored = self.store.save_entity(stored)
            return stored

        self.run_action(i18nc("@action", "Join names"), join,
                        undoable=not self._has_card(entities))

    def link_tag_to(self, entity):
        """Link a tag chosen by the user to an entity."""
        settled = self._settle_card(entity)
        if settled is None:
            return
        entity, = settled
        tags = set(self.tag_section.tags()) | set(
            self.harvest.tags if self.harvest is not None else ())
        tag = choose_tag(self, tags, i18nc("@title:window", "Link Tag to '%1'", entity.name),
                         self.alias_index, initial_filter=entity.name)
        if tag:
            self.link_tag(entity, tag)

    def link_tag(self, entity, tag, text=None):
        """Link a tag to an entity, asking which card to keep if needed.

        Args:
            entity (Entity): The entity (implicit or stored).
            tag (str): The full tag.
            text (str | None): Name of the action, for the Edit menu.

        Returns:
            Entity | None: The stored entity; None when cancelled or failed.
        """
        settled = self._settle_card(entity)
        if settled is None:
            return None
        entity, = settled
        information = None
        if entity.info and self.store.has_info(tag) and \
                self.store.get_info_key(tag) != entity.info:
            information = ask_card_choice(self, tag, entity.name)
            if information is None:
                return None

        conflicts = []

        def link():
            try:
                return self.store.link_tag(entity, tag, information)
            except TagInformationConflict as conflict:
                conflicts.append(conflict)
                return None

        # Without a card of the entity only its record is written (the
        # entity takes the card of the tag, if any): it can be undone.
        stored = self.run_action(text or i18nc("@action", "Link tag"), link,
                                 undoable=not entity.info)
        if conflicts and self._entity(entity.id) is not None:
            # Another window has just written one of the cards: ask now.
            return self.link_tag(self._entity(entity.id), tag, text)
        return stored

    def unlink_tag(self, entity, tag):
        """Unlink a tag from an entity."""
        settled = self._settle_card(entity)
        if settled is None:
            return
        entity, = settled
        self.run_action(i18nc("@action", "Unlink tag"),
                        lambda: self.store.unlink_tag(entity, tag))

    def edit_credits(self, row):
        """Change how the values of an entity are split into names."""
        settled = self._settle_card(row.entity)
        if settled is None:
            return
        row = self.catalog.person(settled[0].id) or row
        values = sorted({(value, role) for role, found in row.values.items()
                         for value in found}, key=lambda item: item[0].casefold())
        self._edit_credit_values(values)

    @Slot()
    def edit_ignored_value(self):
        """Change the split of a value that credits nobody.

        No name has those values, so the menu of a name cannot reach them.
        """
        if self._settle_card() is None:
            return
        value = choose_ignored_value(self, self.catalog)
        if value is not None:
            self._edit_credit_values([value])

    def _edit_credit_values(self, values):
        """Ask how one of some values is split, and save it.

        Args:
            values (list[tuple[str, str]]): Each value with its property.
        """
        dialog = CreditsDialog(values, self.index, self)
        with shown(dialog) as accepted:
            if not accepted:
                return
            value, names = dialog.value(), dialog.names()
        leftovers = self._split_leftovers(value, names)
        removed = [entity for entity in leftovers if entity.only_kind()]
        kept = [entity for entity in leftovers if not entity.only_kind()]

        def save():
            self.store.set_credit(value, names)
            for entity in removed:
                self.store.delete_entity(entity.id)
            return True

        if self.run_action(i18nc("@action", "Split credits"), save) and kept:
            self._set_status(i18nc(
                "@info:status", "'%1' has no files now, but it is kept "
                "because it has more information.", kept[0].name))

    def _split_leftovers(self, value, names):
        """Return the stored entities of a value left without files.

        Args:
            value (str): The value whose split changes.
            names (list[str] | None): The names it will credit; None for the
                automatic split.

        Returns:
            list[Entity]: The entities named like the value that no file
            will credit and whose linked tags have no files.
        """
        if self.harvest is None:
            return []
        key = name_key(value)
        result = []
        for entity in self.index.stored_for_name(value):
            row = self.catalog.person(entity.id)
            if row is None or name_key(entity.name) != key or row.tag_count():
                continue
            if any(name_key(found) != key
                   for values in row.values.values() for found in values):
                continue
            credited = names if names is not None else [
                name for role in row.values or PERSON_ROLES
                for name in split_credits(value, role)]
            own = {name_key(name)
                   for name in self.index.person_names(entity)}
            if own.isdisjoint(name_key(name) for name in credited):
                result.append(entity)
        return result

    def identify_in_wikidata(self, entity):
        """Choose the Wikidata item of an entity and import its data."""
        dialog = WikidataDialog(entity.real or entity.name, self._languages(), self)
        with shown(dialog) as accepted:
            item_id = dialog.item_id() if accepted else None
        if not item_id:
            return
        languages = self._languages()
        self._set_status(i18nc("@info:status", "Reading %1 from Wikidata…", item_id))
        worker = CallWorker(lambda: get_item(item_id, [*languages, "es", "gl"]))
        worker.succeeded.connect(lambda item: self._apply_wikidata(entity, item))
        worker.failed.connect(lambda message: self._set_status(i18nc(
            "@info:status", "Wikidata could not be read: %1", message)))
        worker.start()

    def _apply_wikidata(self, entity, item):
        """Save the data of an entity, which the user did not wait for."""
        self._set_status("")
        entity = self._entity_now(entity)
        self.run_action(
            i18nc("@action", "Identify in Wikidata"),
            lambda: self.store.save_entity(apply_item(entity, item)),
            follow=entity.id)

    def _entity_now(self, entity):
        """Return an entity read some time ago as it is now.

        Meanwhile it may have been stored, joined into another one or
        forgotten: it is then looked for by its name.
        """
        stored = self.store.get_entity(entity.id) if entity.stored else None
        if stored is None and not entity.is_album:
            stored = next(iter(self.index.stored_for_name(entity.name)), None)
            entity = stored.copy() if stored is not None \
                else implicit_person(entity.name)
        return stored or entity

    def forget_entity(self, entity):
        """Delete a stored entity: its names are implicit again."""
        settled = self._settle_card(entity)
        if settled is None:
            return
        entity, = settled
        answer = QMessageBox.question(
            self, i18nc("@title:window", "Forget"),
            i18nc("@info", "Forget the aliases, links, kind and Wikidata data of '%1'? "
                  "Its information card is deleted if nothing else uses it.", entity.name))
        if answer != QMessageBox.Yes:
            return
        self.run_action(i18nc("@action", "Forget"),
                        lambda: self.store.delete_entity(entity.id),
                        undoable=not entity.info)

    # --- Tags ---

    def _extend_tag_menu(self, menu, tag):
        linked = self.index.entities_for_tag(tag)
        subtags = self._unlinked_subtags(tag)
        if not linked:
            menu.addAction(QIcon.fromTheme("list-add-user"), i18nc(
                "@action:inmenu", "Create Person from Tag"),
                lambda: self.create_person_from_tag(tag))
        if subtags:
            menu.addAction(QIcon.fromTheme("list-add-user"), i18nc(
                "@action:inmenu", "Create Persons for the Subtags…"),
                lambda: self.create_persons_for_tags(subtags))
        menu.addAction(QIcon.fromTheme("im-user"), i18nc(
            "@action:inmenu", "Link to Person…"), lambda: self.link_tag_to_entity(tag))
        for entity in linked:
            menu.addAction(i18nc("@action:inmenu", "Unlink from '%1'", entity.name),
                           lambda entity=entity: self.unlink_tag(entity.copy(), tag))
            menu.addAction(i18nc("@action:inmenu", "Show '%1'", entity.name),
                           lambda entity=entity: self.show_entity(entity.id))

    def create_person_from_tag(self, tag):
        """Create a person linked to a tag, for people only found in tags.

        The person is named after the real name of the tag, or its last
        level; the aliases of the tag are names of the person too. When
        someone with that name is already found in the files, the tag is
        linked to them instead, if the user agrees: two people with the same
        name cannot be told apart yet.

        Returns:
            Entity | None: The stored person; None when cancelled or failed.
        """
        if self._settle_card() is None:
            return None
        name = tag_person_name(tag, self.alias_index)
        rows = self.catalog.find_persons(name)
        if rows:
            details = ", ".join(f"{row.entity.name} ({row.total_count()})"
                                for row in rows[:5])
            answer = QMessageBox.question(
                self, i18nc("@title:window", "Create Person from Tag"),
                i18nc("@info %1 is a name, %2 the people with that name and their numbers of files",
                      "There is already someone called '%1': %2. Link the tag to that person?",
                      name, details))
            if answer != QMessageBox.Yes:
                return None
            entity_id = rows[0].entity.id if len(rows) == 1 else choose_entity(
                self, self.catalog, i18nc("@title:window", "Link '%1' to…", tag),
                initial_filter=name)
            entity = self._entity(entity_id) if entity_id else None
            return self.link_tag(entity, tag) if entity is not None else None
        entity = implicit_person(name)
        entity.kind = "person"
        stored = self.link_tag(entity, tag, i18nc("@action", "Create person"))
        if stored is not None:
            self._set_status(i18nc("@info:status", "Person '%1' created.", stored.name))
        return stored

    def _unlinked_subtags(self, tag):
        """Return the tags below a tag with no tags below them, unlinked."""
        prefix = tag + "/"
        return [subtag for subtag in leaf_tags(
                    known for known in self._known_tags() if known.startswith(prefix))
                if not self.index.entities_for_tag(subtag)]

    def create_persons_for_tags(self, tags):
        """Create a person for each tag linked to nobody, as the user checks.

        A dialog shows what is done to each tag: a new person (one for the
        tags with the same name), a link to the only person with its name,
        or nothing when several people have it. A tag whose card differs
        from the card of its person is not linked.

        Args:
            tags (Iterable[str]): The tags.

        Returns:
            list[Entity] | None: The persons the tags were linked to; None
            when cancelled or failed.
        """
        if self._settle_card() is None:
            return None
        title = i18nc("@title:window", "Create Persons from Tags")
        tag_files = self.harvest.tags if self.harvest is not None else {}
        candidates = []
        for tag in tags:
            if self.index.entities_for_tag(tag):
                continue
            name = tag_person_name(tag, self.alias_index)
            matches = tuple((row.entity.id, row.entity.name, row.total_count())
                            for row in self.catalog.find_persons(name))
            candidates.append(TagCandidate(
                tag, name, len(tag_files.get(tag, ())), matches))
        if not candidates:
            QMessageBox.information(self, title, i18nc(
                "@info", "These tags are already linked to someone."))
            return None
        dialog = PersonsFromTagsDialog(candidates, self)
        with shown(dialog) as accepted:
            if not accepted:
                return None
            chosen = dialog.chosen()
        existing = {}
        groups = defaultdict(list)
        for candidate, entity_id in chosen:
            if entity_id and entity_id not in existing:
                existing[entity_id] = self._entity(entity_id)
            key = entity_id or ("new", name_key(candidate.name))
            groups[key].append(candidate.tag)
        skipped = []
        created = []
        known = []

        def create():
            linked = {}
            for candidate, entity_id in chosen:
                key = entity_id or ("new", name_key(candidate.name))
                entity = linked.get(key)
                if entity is None and entity_id:
                    entity = existing.get(entity_id)
                    if entity is None:
                        continue
                elif entity is None:
                    entity = implicit_person(candidate.name)
                    entity.kind = "person"
                try:
                    stored = self.store.link_tag(entity, candidate.tag)
                except TagInformationConflict:
                    skipped.append(candidate.tag)
                    continue
                if entity_id:
                    known.append(candidate.tag)
                elif key not in linked:
                    created.append(stored)
                linked[key] = stored
            return list(linked.values())

        # Undone when only entity records are written: a tag takes the card
        # of its person when the person has one.
        undoable = not self._has_card([entity for entity in existing.values()
                                       if entity is not None]) and not any(
            len(group) > 1 and any(self.store.has_info(tag) for tag in group)
            for group in groups.values())
        result = self.run_action(i18nc("@action", "Create persons"), create,
                                 undoable=undoable)
        if result is None:
            return None
        status = [i18ncp("@info:status", "%1 person created.", "%1 persons created.",
                         len(created))]
        if known:
            status.append(i18ncp("@info:status", "%1 tag linked to a known person.",
                                 "%1 tags linked to known people.", len(known)))
        if skipped:
            status.append(i18ncp(
                "@info:status", "%1 tag not linked: its information card is another one.",
                "%1 tags not linked: their information cards are other ones.",
                len(skipped)))
        self._set_status(" ".join(status))
        return result

    @Slot()
    def _create_persons_for_selected_tags(self):
        section = self._current_section()
        if section is None:
            return
        tags = [item.tag for item in section.selected() if item.tag]
        if tags:
            self.create_persons_for_tags(tags)

    def _show_tag_rows_menu(self, tags, position):
        """Show the menu of the rows of tags linked to nobody (Persons)."""
        menu = QMenu(self)
        if len(tags) == 1:
            tag = tags[0]
            menu.addAction(QIcon.fromTheme("list-add-user"), i18nc(
                "@action:inmenu", "Create Person from Tag"),
                lambda: self.create_person_from_tag(tag))
            menu.addAction(QIcon.fromTheme("im-user"), i18nc(
                "@action:inmenu", "Link to Person…"),
                lambda: self.link_tag_to_entity(tag))
        else:
            menu.addAction(QIcon.fromTheme("list-add-user"), i18nc(
                "@action:inmenu", "Create Persons for the Tags…"),
                lambda: self.create_persons_for_tags(tags))
        menu.exec(position)
        menu.deleteLater()

    def link_tag_to_entity(self, tag):
        """Link a tag to an entity chosen by the user."""
        if self._settle_card() is None:
            return
        entity_id = choose_entity(
            self, self.catalog, i18nc("@title:window", "Link '%1' to…", tag),
            initial_filter=tag_name(tag))
        entity = self._entity(entity_id) if entity_id else None
        if entity is not None:
            self.link_tag(entity, tag)

    @Slot()
    def new_person(self):
        """Create a person with a name, in no file and with no tag.

        When someone already has that name, it can be shown instead: two
        people with the same name cannot be told apart yet.

        Returns:
            Entity | None: The stored person; None when cancelled or failed.
        """
        if self._settle_card() is None:
            return None
        title = i18nc("@title:window", "New Person")
        text, ok = QInputDialog.getText(self, title, i18nc("@label:textbox", "Name:"),
                                        QLineEdit.Normal)
        name = " ".join(text.split())
        if not ok or not name:
            return None
        rows = self.catalog.find_persons(name)
        if rows:
            details = ", ".join(f"{row.entity.name} ({row.total_count()})"
                                for row in rows[:5])
            answer = QMessageBox.question(
                self, title,
                i18nc("@info %1 is a name, %2 the people with that name and their numbers of files",
                      "There is already someone called '%1': %2. Show that person?",
                      name, details))
            if answer == QMessageBox.Yes:
                self.show_entity(rows[0].entity.id)
            return None
        entity = implicit_person(name)
        entity.kind = "person"
        stored = self.run_action(i18nc("@action", "New person"),
                                 lambda: self.store.save_entity(entity))
        if stored is not None:
            self.show_entity(stored.id)
            self._set_status(i18nc("@info:status", "Person '%1' created.", stored.name))
        return stored

    def show_tag(self, tag):
        """Show the persons linked to a tag in Persons, or the tag in Tags.

        Args:
            tag (str): The full tag.
        """
        linked = [entity.id for entity in self.index.entities_for_tag(tag)
                  if not entity.is_album]
        if linked:
            self.show_entity(*linked)
            return
        self.left_tabs.setCurrentWidget(self.tag_section)
        if not self.tag_section.select_tag(tag):
            self._set_status(i18nc(
                "@info:status", "The tag '%1' is not in the list.", tag))

    def show_entity(self, *entity_ids):
        """Show one or more entities in Persons, whatever is filtered."""
        persons = self.sections[0]
        self.left_tabs.setCurrentWidget(persons)
        persons.reveal_entities(entity_ids)

    # --- Integrity ---

    def _load_dismissed(self):
        """Return the keys of the problems dismissed by the user."""
        try:
            keys = json.loads(self.settings.value("dismissed_problems") or "[]")
        except (TypeError, ValueError):
            logger.warning("Ignoring the unreadable list of dismissed problems")
            return set()
        return {str(key) for key in keys} if isinstance(keys, list) else set()

    @Slot()
    def check_names(self):
        """Look for problems in the names and tell how many there are."""
        self._integrity_timer.stop()
        self.problems = find_problems(
            self.catalog, self.alias_index, self.store.check_records(),
            self._known_tags() if self.harvest is not None else None)
        self._show_problem_count()

    def _show_problem_count(self):
        count = sum(problem.severity != NOTE and problem.key not in self._dismissed
                    for problem in self.problems)
        self.problems_button.setText(i18ncp(
            "@action:button", "%1 problem", "%1 problems", count))
        self.problems_button.setVisible(bool(count))
        if self._integrity_dialog is not None:
            self._integrity_dialog.set_problems(
                self.problems, self._dismissed, self._entity_name)

    def _entity_name(self, entity_id):
        row = self.catalog.person(entity_id) or self.catalog.album(entity_id)
        return row.entity.name if row is not None else entity_id

    @Slot()
    def show_problems(self):
        """Check the names now and show the problems found."""
        if self._integrity_dialog is None:
            dialog = IntegrityDialog(self)
            dialog.show_requested.connect(self._show_problem_entity)
            dialog.fixes_requested.connect(self.apply_fixes)
            dialog.dismiss_requested.connect(self.dismiss_problems)
            self._integrity_dialog = dialog
        self.check_names()
        self._integrity_dialog.show()
        self._integrity_dialog.raise_()
        self._integrity_dialog.activateWindow()

    @Slot(str)
    def _show_problem_entity(self, entity_id):
        if self.catalog.person(entity_id) is not None:
            self.show_entity(entity_id)
        elif self.catalog.album(entity_id) is not None:
            albums = next(widget for widget in self.sections
                          if widget.section.is_albums)
            self.left_tabs.setCurrentWidget(albums)
            albums.reveal_entities([entity_id])

    @Slot(object, bool)
    def dismiss_problems(self, problems, dismissed):
        """Stop telling some problems, or tell them again.

        Args:
            problems (list[Problem]): The problems.
            dismissed (bool): Dismiss them.
        """
        keys = {problem.key for problem in problems}
        self._set_dismissed(self._dismissed | keys if dismissed
                            else self._dismissed - keys)

    def _set_dismissed(self, keys):
        self._dismissed = set(keys)
        self.settings.setValue("dismissed_problems",
                               json.dumps(sorted(self._dismissed)))
        self._show_problem_count()

    @Slot(object)
    def apply_fixes(self, chosen):
        """Do the fixes chosen for some problems.

        Args:
            chosen (list[tuple[Problem, Fix]]): Each problem with its fix.
                Those that ask something come alone.
        """
        if self._settle_card() is None:
            return
        problem, fix = chosen[0]
        if fix.action == "join":
            self._join_rows([row for row in map(self.catalog.person, problem.entity_ids)
                             if row is not None])
        elif fix.action == "share_card":
            entity = self._entity(fix.entity_id)
            if entity is not None:
                self.link_tag(entity, fix.text)
        else:
            fixes = [fix for _problem, fix in chosen]
            self.run_action(i18nc("@action", "Fix names"),
                            lambda: self._write_fixes(fixes))
        self.check_names()

    def _write_fixes(self, fixes):
        """Write the fixes that ask nothing."""
        for fix in fixes:
            if fix.action == "set_credit":
                self.store.set_credit(fix.text, list(fix.names))
            elif fix.action == "delete_credit":
                self.store.set_credit(fix.text, None)
            elif fix.action == "move_credit":
                key, *names = fix.names
                self.store.move_credit(key, fix.text, names)
            elif fix.action == "delete_entity":
                self.store.delete_entity(fix.entity_id)
            else:
                # Read again: an entity may have several fixes.
                entity = self.store.get_entity(fix.entity_id)
                if entity is None:
                    continue
                if fix.action == "remove_name":
                    entity.remove_name(fix.text)
                elif fix.action == "unlink_tag":
                    entity.tags = [tag for tag in entity.tags if tag != fix.text]
                elif fix.action == "forget_card":
                    entity.info = None
                elif fix.action == "clear_kind":
                    entity.kind = ""
                self.store.save_entity(entity)
        return True

    # --- Export and import ---

    def export_entities(self):
        """Write the entities and credits to a JSON file (without cards)."""
        path, _filter = QFileDialog.getSaveFileName(
            self, i18nc("@title:window", "Export Names"),
            os.path.expanduser("~/bagheera-names.json"),
            i18nc("@item:inlistbox file type", "JSON files (*.json)"))
        if not path:
            return
        entities, credits = self.store.entity_records()
        data = {
            "version": EXPORT_VERSION,
            "entities": {entity.id: entity.to_record() for entity in entities},
            "credits": [{"value": value, "names": list(names)}
                        for value, names in credits.values()],
        }
        try:
            with replace_file(path) as file:
                json.dump(data, file, ensure_ascii=False, indent=1)
        except OSError as error:
            QMessageBox.warning(self, i18nc("@title:window", "Export Names"), str(error))
            return
        self._set_status(i18ncp("@info:status", "%1 name exported.",
                                "%1 names exported.", len(entities)))

    def import_entities(self):
        """Read entities and credits from a JSON file written by export."""
        if self._settle_card() is None:
            return
        path, _filter = QFileDialog.getOpenFileName(
            self, i18nc("@title:window", "Import Names"), os.path.expanduser("~"),
            i18nc("@item:inlistbox file type", "JSON files (*.json)"))
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as file:
                entities, credits, unreadable = exported_names(json.load(file))
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, i18nc("@title:window", "Import Names"), str(error))
            return

        def load():
            for entity in entities:
                if entity.info and self.store.get_entity_info(entity) is None:
                    entity.info = None  # The card is not in this store.
                if not entity.info:
                    # Written after the file was exported.
                    known = self.store.get_entity(entity.id)
                    entity.info = known.info if known is not None else None
                self.store.save_entity(entity, shared=False)
            self.store.share_all_names()
            for value, names in credits:
                self.store.set_credit(value, names)
            return True

        if self.run_action(i18nc("@action", "Import names"), load):
            status = [i18ncp("@info:status", "%1 name imported.",
                             "%1 names imported.", len(entities))]
            if unreadable:
                status.append(i18ncp(
                    "@info:status", "%1 record could not be read.",
                    "%1 records could not be read.", unreadable))
            self._set_status(" ".join(status))

    # --- Backup ---

    def _run_blocking(self, title, text, function, on_done, stop=None):
        """Run a job in the background while the window waits for it.

        Args:
            title (str): What is done.
            text (str): Shown meanwhile.
            function (Callable[[], object]): The job; it shows nothing.
            on_done (Callable[[object], None]): Called with its result.
            stop (Callable[[], None] | None): See BusyDialog.
        """
        progress = BusyDialog(title, text, stop, self)
        self._busy = True

        def finish():
            self._busy = False
            progress.hide()
            progress.deleteLater()

        def succeed(result):
            finish()
            on_done(result)

        def fail(message):
            finish()
            QMessageBox.warning(self, title, message)

        worker = CallWorker(function)
        worker.succeeded.connect(succeed)
        worker.failed.connect(fail)
        # The progress dialog holds it until it answers.
        progress.worker = worker
        progress.show()
        worker.start()

    @Slot()
    def make_backup(self):
        """Write everything that the files do not have to a .tar.gz file."""
        if self._card is not None and not self._card.maybe_save():
            return
        title = i18nc("@title:window", "Make Backup")
        name = time.strftime("bagheera-backup-%Y-%m-%d.tar.gz")
        path, _filter = QFileDialog.getSaveFileName(
            self, title, os.path.expanduser(f"~/{name}"),
            i18nc("@item:inlistbox file type", "Backups (*.tar.gz)"))
        if not path:
            return
        if not path.endswith((".tar.gz", ".tgz")):
            path += ".tar.gz"
            if os.path.exists(path) and QMessageBox.question(
                    self, title, i18nc("@info", "%1 already exists. Replace it?", path)
                    ) != QMessageBox.Yes:
                return
        store, dismissed = self.store, sorted(self._dismissed)
        self._run_blocking(
            title, i18nc("@info:progress", "Making the backup…"),
            lambda: create_backup(store, path, dismissed), self._on_backup_made)

    def _on_backup_made(self, summary):
        self._set_status(i18nc("@info:status", "Backup written to %1", summary.path))
        if summary.problems:
            QMessageBox.warning(
                self, i18nc("@title:window", "Make Backup"),
                i18nc("@info", "The backup was made, but this could not be saved:")
                + "\n\n" + "\n".join(summary.problems))

    @Slot()
    def restore_backup(self):
        """Put back what a backup has, and tell what was done."""
        if self._card is not None and not self._card.maybe_save():
            return
        title = i18nc("@title:window", "Restore Backup")
        path, _filter = QFileDialog.getOpenFileName(
            self, title, os.path.expanduser("~"),
            i18nc("@item:inlistbox file type", "Backups (*.tar.gz *.tgz *.tar)"))
        if not path:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            backup = read_backup(path)
            message = ""
        except BackupError as error:
            message = error_text(error)
        except OSError as error:
            message = str(error)
        finally:
            QApplication.restoreOverrideCursor()
        if message:
            QMessageBox.warning(self, title, message)
            return
        dialog = RestoreDialog(backup, self)
        accepted = dialog.exec() == QDialog.Accepted
        parts, remove_others = dialog.parts(), dialog.remove_others()
        dialog.deleteLater()
        if not accepted or not parts:
            return
        store, harvest = self.store, self.harvest
        known_tags = self._known_tags()
        dismissed = sorted(self._dismissed)
        stopped = threading.Event()
        self._run_blocking(
            title, i18nc("@info:progress", "Restoring the backup…"),
            lambda: run_restore(store, backup, parts, remove_others, harvest,
                                known_tags, dismissed, stopped.is_set),
            lambda result: self._on_restored(backup, parts, remove_others, *result),
            stopped.set if "pairs" in parts else None)

    def _on_restored(self, backup, parts, remove_others, report, previous, log):
        if NAMES_PART in parts:
            self._set_dismissed(backup.dismissed if remove_others
                                else self._dismissed.union(backup.dismissed))
        if "settings" in parts:
            # This process keeps a copy, which it may write later.
            from bagheeraview.core import constants
            settings = constants.load_app_config()
            constants.APP_CONFIG.clear()
            constants.APP_CONFIG.update(settings)
            self.person_roots = person_tag_roots()
        self.undo_stack.clear()
        # The card shown may have another text now.
        self._set_card(None)
        self.reload(show=False)
        self._show_selection()
        self._set_status(i18nc("@info:status", "Backup restored"))
        dialog = ReportDialog(report, backup, previous, log, self)
        dialog.exec()
        dialog.deleteLater()

    # --- Closing ---

    def closeEvent(self, event):
        """Ask for unsaved card changes; stop the background work."""
        if self._busy:  # A backup is being written or restored.
            event.ignore()
            return
        if self._card is not None and not self._card.maybe_save():
            event.ignore()
            return
        if self._harvest_worker is not None:
            self._harvest_worker.stop()
        self._integrity_timer.stop()
        self._card_saved_timer.stop()
        if self._integrity_dialog is not None:
            self._integrity_dialog.close()
        self.files_panel.stop()
        for section in self.sections:
            section.save_state()
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("splitter", self.splitter.saveState())
        self.settings.sync()
        super().closeEvent(event)
