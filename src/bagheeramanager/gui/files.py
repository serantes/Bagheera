"""
The Files tab of Bagheera Manager: the files of the selection.

The search runs only while the tab is visible: a new selection with the tab
hidden only marks the list as out of date, and the search starts when the
tab is shown. With the tab visible, a new selection waits a moment (several
quick clicks search once) and drops the search still running.

Classes:
    FilesPanel: The query, the files found and their actions.
"""
import logging
import os
import shlex

from PySide6.QtCore import QProcess, QTimer, QUrl, Qt, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QLabel, QMenu, QPushButton, QToolButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from bagheerainfo.core.programs import suite_command

from .i18n import i18nc, i18ncp
from .workers import FileSearchWorker

try:
    from bagheeragui.gui.fileinfo import BalooInfoDialog
except ImportError:  # Without Bagheera Search GUI, or the lmdb module.
    BalooInfoDialog = None

logger = logging.getLogger(__name__)

# Most characters of the query shown above the files.
_QUERY_TEXT_LENGTH = 2000

#: Delay before searching after the selection changes.
SEARCH_DELAY_MS = 300
#: Most files listed.
FILE_LIMIT = 5000
#: Most files opened at once.
OPEN_LIMIT = 20


def bagheera_search_command():
    """Return the program and first arguments of Bagheera Search GUI."""
    return suite_command("bagheeragui")


def bagheera_view_command():
    """Return the program and first arguments of Bagheera View."""
    return suite_command("bagheeraview")


def bagheera_view_term(query, folder=None):
    """Return the argument that makes Bagheera View search a query.

    The viewer splits its searches as a shell does, so a backslash of a name
    is escaped, and the folder is an option inside the search.

    Args:
        query (str): The Baloo query, with its names in double quotes.
        folder (str | None): Folder the search is limited to.

    Returns:
        str: A "search:/" term.
    """
    term = "search:/" + query.replace("\\", "\\\\")
    if folder:
        term += f" --directory {shlex.quote(folder)}"
    return term


class FilesPanel(QWidget):
    """The files found by the query of the selection.

    Signals:
        count_changed(object, bool): The number of files found (an int), or
            None while unknown, and whether there are more.
    """

    count_changed = Signal(object, bool)

    def __init__(self, alias_index=None, parent=None, entities=None):
        """Build the panel.

        Args:
            alias_index (Callable[[], AliasIndex | None] | None): Returns the
                tag aliases used by the searches.
            parent (QWidget | None): The parent widget.
            entities (Callable[[], tuple[EntityIndex, Catalog]] | None):
                Returns the entities and the catalog the searches look for
                names with, as Bagheera Search GUI does.
        """
        super().__init__(parent)
        self._alias_index = alias_index or (lambda: None)
        self._entities = entities or (lambda: (None, None))
        self._query = ""
        self._folder = None
        self._selected = 0
        self._make_query = None
        self._stale = False
        self._request = 0
        self._workers = []

        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        self.query_label = QLabel()
        self.query_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.query_label.setWordWrap(True)
        top.addWidget(self.query_label, 1)
        # A click opens Bagheera Search; the arrow shows both programs.
        self.open_search_button = QToolButton()
        self.open_search_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.open_search_button.setPopupMode(QToolButton.MenuButtonPopup)
        open_menu = QMenu(self.open_search_button)
        self.open_search_action = open_menu.addAction(
            QIcon.fromTheme("system-search"),
            i18nc("@action:inmenu", "Open in Bagheera Search"))
        self.open_view_action = open_menu.addAction(
            QIcon.fromTheme("bagheeraview", QIcon.fromTheme("view-preview")),
            i18nc("@action:inmenu", "Open in Bagheera View"))
        self.open_search_button.setMenu(open_menu)
        self.open_search_button.setDefaultAction(self.open_search_action)
        self.open_search_button.setEnabled(False)
        self.search_button = QPushButton(
            QIcon.fromTheme("system-search"),
            i18nc("@action:button", "Search Their Files"))
        self.search_button.clicked.connect(self._search_postponed)
        self.search_button.hide()
        top.addWidget(self.search_button)
        top.addWidget(self.open_search_button)
        layout.addLayout(top)

        self.list = QTreeWidget()
        self.list.setColumnCount(2)
        self.list.setHeaderLabels([i18nc("@title:column", "Name"),
                                   i18nc("@title:column", "Folder")])
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.setSortingEnabled(True)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.setTextElideMode(Qt.ElideMiddle)
        layout.addWidget(self.list, 1)
        self.status_label = QLabel()
        layout.addWidget(self.status_label)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(SEARCH_DELAY_MS)
        self._timer.timeout.connect(self._search)
        self.open_search_action.triggered.connect(self.open_in_bagheera_search)
        self.open_view_action.triggered.connect(self.open_in_bagheera_view)
        self.list.itemActivated.connect(self._on_item_activated)
        self.list.customContextMenuRequested.connect(self._on_context_menu)

    # --- Request ---

    @property
    def query(self):
        """Return the query of the selection."""
        return self._query

    def set_request(self, query, folder=None, selected=1):
        """Show the files of a query (searched when the tab is visible).

        Args:
            query (str): The Baloo query; empty for none.
            folder (str | None): Folder the search is limited to.
            selected (int): How many names it is of.
        """
        query = query or ""
        if query == self._query and folder == self._folder and \
                bool(selected) == bool(self._selected) and \
                self._make_query is None and not self._stale:
            return
        self._make_query = None
        self._start_request(query, folder, selected)

    def postpone_request(self, selected, make_query):
        """Show that many names are selected; search when the user asks.

        Args:
            selected (int): How many names are selected.
            make_query (Callable[[], str]): Returns the query of their files.
        """
        self._make_query = make_query
        self._start_request("", None, selected)

    @Slot()
    def _search_postponed(self):
        make_query, selected = self._make_query, self._selected
        if make_query is None:
            return
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.set_request(make_query(), selected=selected)
        finally:
            QGuiApplication.restoreOverrideCursor()

    def _start_request(self, query, folder, selected):
        self._query = query
        self._folder = folder
        self._selected = selected
        self._request += 1
        self._cancel_running()
        self.list.clear()
        self.query_label.setText(self._query_text())
        self.open_search_button.setEnabled(bool(query))
        self.search_button.setVisible(self._make_query is not None)
        if not query:
            self._stale = False
            self.status_label.setText("")
            self.count_changed.emit(None, False)
            return
        self._mark_stale()

    def _mark_stale(self):
        """Search the query again when the tab is visible."""
        self._stale = True
        self.status_label.setText(i18nc("@info:status", "Not searched yet"))
        self.count_changed.emit(None, False)
        if self.isVisible():
            self._timer.start()

    def refresh(self):
        """Search the current query again: the files have changed."""
        if self._query:
            self._request += 1
            self._cancel_running()
            self._mark_stale()

    def _query_text(self):
        if self._make_query is not None:
            return i18ncp(
                "@info", "%1 name selected. Searching its files may take a while.",
                "%1 names selected. Searching their files may take a while.",
                self._selected)
        if not self._query:
            return i18nc("@info", "No files can be found for the selection.") \
                if self._selected else \
                i18nc("@info", "Select a name to see its files.")
        # The text of thousands of names takes seconds to be laid out.
        query = self._query if len(self._query) <= _QUERY_TEXT_LENGTH \
            else self._query[:_QUERY_TEXT_LENGTH] + "…"
        if self._folder:
            return i18nc("@info %1 is a query, %2 a folder", "%1 in %2",
                         query, self._folder)
        return query

    def showEvent(self, event):
        """Search when the tab is shown with the list out of date."""
        super().showEvent(event)
        if self._stale:
            self._timer.start(0)

    def is_pending(self):
        """Return whether the files of the query are being searched."""
        return bool(self._workers) or (
            self._stale and bool(self._query) and self.isVisible())

    # --- Search ---

    @Slot()
    def _search(self):
        if not self._stale or not self._query or not self.isVisible():
            return
        self._stale = False
        self._cancel_running()
        self.status_label.setText(i18nc("@info:status", "Searching…"))
        try:
            alias_index = self._alias_index()
        except Exception:  # noqa: BLE001 - search the tags as written
            logger.warning("Could not read the tag aliases", exc_info=True)
            alias_index = None
        entity_index, catalog = self._entities()
        worker = FileSearchWorker(self._request, self._query, self._folder,
                                  FILE_LIMIT, alias_index, self,
                                  entity_index, catalog)
        worker.found.connect(self._on_found)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(lambda worker=worker: self._forget(worker))
        self._workers.append(worker)
        worker.start()

    def _cancel_running(self):
        self._timer.stop()
        for worker in self._workers:
            worker.cancel()

    def _forget(self, worker):
        if worker in self._workers:
            self._workers.remove(worker)
        worker.deleteLater()

    @Slot(int, list, bool)
    def _on_found(self, request, paths, more):
        if request != self._request:
            return
        self.list.setSortingEnabled(False)
        self.list.clear()
        items = []
        for path in paths:
            folder, _sep, name = path.rpartition("/")
            item = QTreeWidgetItem([name, folder])
            item.setData(0, Qt.UserRole, path)
            item.setToolTip(0, path)
            item.setToolTip(1, folder)
            items.append(item)
        self.list.addTopLevelItems(items)
        self.list.setSortingEnabled(True)
        self.list.sortByColumn(1, Qt.AscendingOrder)
        self.list.resizeColumnToContents(0)
        if more:
            self.status_label.setText(i18nc(
                "@info:status", "Only the first %1 files are listed.", len(paths)))
        else:
            self.status_label.setText(i18ncp(
                "@info:status", "%1 file", "%1 files", len(paths)))
        self.count_changed.emit(len(paths), more)

    @Slot(int, str)
    def _on_failed(self, request, message):
        if request != self._request:
            return
        self.status_label.setText(i18nc("@info:status", "Search error: %1", message))
        self.count_changed.emit(None, False)

    def stop(self):
        """Stop the searches and wait for them (the window is closing)."""
        self._cancel_running()
        for worker in list(self._workers):
            worker.wait()

    # --- Files ---

    def selected_paths(self):
        """Return the paths of the selected files."""
        return [item.data(0, Qt.UserRole) for item in self.list.selectedItems()]

    @Slot(object)
    def _on_item_activated(self, item, _column=0):
        self._open_paths([item.data(0, Qt.UserRole)])

    def _open_paths(self, paths):
        for path in paths[:OPEN_LIMIT]:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        if len(paths) > OPEN_LIMIT:
            self.status_label.setText(i18nc(
                "@info:status", "Only the first %1 were opened.", OPEN_LIMIT))

    @Slot(object)
    def _on_context_menu(self, position):
        paths = self.selected_paths()
        if not paths:
            return
        menu = QMenu(self)
        open_action = menu.addAction(QIcon.fromTheme("document-open"),
                                     i18nc("@action:inmenu", "Open"))
        folder_action = menu.addAction(QIcon.fromTheme("folder-open"),
                                       i18nc("@action:inmenu", "Open Containing Folder"))
        info_action = None
        if BalooInfoDialog is not None:
            info_action = menu.addAction(
                QIcon.fromTheme("documentinfo", QIcon.fromTheme("dialog-information")),
                i18nc("@action:inmenu", "Baloo Information…"))
            # The information of one file, as in Bagheera Search GUI.
            info_action.setEnabled(len(paths) == 1)
        menu.addSeparator()
        copy_action = menu.addAction(QIcon.fromTheme("edit-copy"),
                                     i18nc("@action:inmenu", "Copy Path"))
        action = menu.exec(self.list.viewport().mapToGlobal(position))
        menu.deleteLater()
        if action is open_action:
            self._open_paths(paths)
        elif action is folder_action:
            folders = dict.fromkeys(os.path.dirname(path) for path in paths)
            self._open_paths(list(folders))
        elif action is copy_action:
            QGuiApplication.clipboard().setText("\n".join(paths))
        elif action is not None and action is info_action:
            self.show_baloo_info(paths[0])

    def show_baloo_info(self, path):
        """Show what the Baloo index knows about a file.

        Returns:
            BalooInfoDialog: The window, which can index the file again.
        """
        dialog = BalooInfoDialog(path, self.window())
        dialog.show()
        return dialog

    @Slot()
    def open_in_bagheera_search(self):
        """Open the query in Bagheera Search GUI."""
        if not self._query:
            return
        program, arguments = bagheera_search_command()
        # In one argument: a query may start with a hyphen.
        arguments = [*arguments, f"--query={self._query}"]
        if self._folder:
            arguments += ["--directory", self._folder]
        started, _pid = QProcess.startDetached(program, arguments)
        if not started:
            self.status_label.setText(i18nc(
                "@info:status", "Bagheera Search could not be started."))

    @Slot()
    def open_in_bagheera_view(self):
        """Open the query in Bagheera View, which shows only the images."""
        if not self._query:
            return
        program, arguments = bagheera_view_command()
        started, _pid = QProcess.startDetached(
            program, [*arguments, bagheera_view_term(self._query, self._folder)])
        if not started:
            self.status_label.setText(i18nc(
                "@info:status", "Bagheera View could not be started."))
