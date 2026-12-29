"""
Main window of Bagheera Tags.

Two tabs: the tag editor of Bagheera Image Viewer, working on the checked
files, and the list of files. Changes are written only with Apply or OK;
Escape, Cancel and closing the window discard the changes not applied.
"""
import logging
import os

from PySide6.QtCore import QSettings, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QMainWindow, QMenu, QMessageBox, QPushButton, QTableView, QTabWidget,
    QVBoxLayout, QWidget)

from bagheerainfo.gui.help import TAGS, help_shortcut, menu_button, show_about, show_manual
from bagheeraview.core.widgets import TagEditWidget
from bagheeraview.paths import config_dir

from .. import __version__
from .filelist import (
    CHECK_COLUMN, PATH_COLUMN, TAGS_COLUMN, FileListModel, TagReading,
    read_index_tags)
from .i18n import current_language, i18nc, i18ncp

logger = logging.getLogger(__name__)

PROG_ID = "bagheeratags"
PROG_NAME = "Bagheera Tags"
# Delay before the tag editor follows the checked files, so that several
# quick clicks rebuild the tag tree only once.
REFRESH_DELAY_MS = 150
# Time given to read the tags of new files before showing them with those of
# the Baloo index. It is enough for thousands of files that are in memory.
READ_WAIT_SECONDS = 0.05
# How often the tags read after that are shown.
READ_INTERVAL_MS = 300


def settings_path() -> str:
    """Return the file where the window keeps its size and last folder.

    It is in the configuration folder of the suite, or in that of
    ``--config-dir`` (or ``BAGHEERA_CONFIG_DIR``), so each Bagheera
    configuration keeps its own.
    """
    return os.path.join(config_dir(), f"{PROG_ID}rc")


def _icon_button(icon_name: str, tooltip: str) -> QPushButton:
    """Return a button that shows only an icon, with its text as tooltip.

    Without the icon in the theme, the button shows the text instead.
    """
    icon = QIcon.fromTheme(icon_name)
    button = QPushButton(icon, "" if not icon.isNull() else tooltip)
    button.setToolTip(tooltip)
    button.setAccessibleName(tooltip)
    return button


class FileTableView(QTableView):
    """Table of files with keys for the selected rows.

    Space toggles their checks and Delete removes them. Files can be
    dropped on it from other applications.

    Signals:
        remove_requested(): Delete was pressed.
        files_dropped(list): The absolute paths of the files dropped.
    """

    remove_requested = Signal()
    files_dropped = Signal(list)

    def __init__(self, parent=None):
        """Create the table.

        Args:
            parent (QWidget | None): The parent widget.
        """
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        """Accept drags with local files."""
        self._accept_local_files(event)

    def dragMoveEvent(self, event):
        """Accept local files anywhere: the list is always sorted."""
        self._accept_local_files(event)

    def dropEvent(self, event):
        """Announce the files dropped; folders are left out."""
        if not self._accept_local_files(event):
            return
        paths = [os.path.abspath(url.toLocalFile())
                 for url in event.mimeData().urls() if url.isLocalFile()]
        files = [path for path in paths if os.path.isfile(path)]
        if files:
            self.files_dropped.emit(files)

    @staticmethod
    def _accept_local_files(event) -> bool:
        """Accept or ignore a drag event and return whether it was accepted."""
        if not any(url.isLocalFile() for url in event.mimeData().urls()):
            event.ignore()
            return False
        # Never a move: the source application could delete the files.
        event.setDropAction(Qt.CopyAction)
        event.accept()
        return True

    def selected_rows(self) -> list[int]:
        """Return the selected rows, sorted."""
        return sorted(index.row() for index in self.selectionModel().selectedRows())

    def keyPressEvent(self, event):
        """Handle Space and Delete on the selected rows."""
        if event.key() == Qt.Key_Space and event.modifiers() == Qt.NoModifier:
            rows = self.selected_rows()
            if rows:
                self.model().toggle_rows(rows)
                return
        if event.key() == Qt.Key_Delete and event.modifiers() == Qt.NoModifier:
            self.remove_requested.emit()
            return
        super().keyPressEvent(event)


class FilesPanel(QWidget):
    """The list of files with the buttons that check, add and remove them."""

    def __init__(self, model: FileListModel, parent=None):
        """Build the panel.

        Args:
            model: The list of files.
            parent (QWidget | None): The parent widget.
        """
        super().__init__(parent)
        self.model = model

        layout = QVBoxLayout(self)
        buttons = QHBoxLayout()
        # Icon-only buttons: their texts are the tooltips.
        self.btn_all = _icon_button(
            "edit-select-all", i18nc("@info:tooltip", "Select All"))
        self.btn_none = _icon_button(
            "edit-select-none", i18nc("@info:tooltip", "Select None"))
        self.btn_invert = _icon_button(
            "edit-select-invert", i18nc("@info:tooltip", "Invert Selection"))
        self.btn_add = _icon_button(
            "list-add", i18nc("@info:tooltip", "Add Files…"))
        self.btn_remove = _icon_button(
            "list-remove", i18nc("@info:tooltip", "Remove the highlighted files from the list (Delete)"))
        for button in (self.btn_all, self.btn_none, self.btn_invert):
            buttons.addWidget(button)
        buttons.addStretch()
        buttons.addWidget(self.btn_add)
        buttons.addWidget(self.btn_remove)
        layout.addLayout(buttons)

        self.table = FileTableView()
        self.table.setModel(model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(CHECK_COLUMN, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(PATH_COLUMN, QHeaderView.Stretch)
        header.setSectionResizeMode(TAGS_COLUMN, QHeaderView.Interactive)
        header.resizeSection(TAGS_COLUMN, 150)
        self.table.setTextElideMode(Qt.ElideMiddle)
        layout.addWidget(self.table)

        self.btn_all.clicked.connect(model.check_all)
        self.btn_none.clicked.connect(model.check_none)
        self.btn_invert.clicked.connect(model.invert_checks)
        self.btn_remove.clicked.connect(self.remove_selected)
        self.table.remove_requested.connect(self.remove_selected)
        self.table.doubleClicked.connect(self._on_double_clicked)
        self.table.selectionModel().selectionChanged.connect(self._update_buttons)
        model.rowsInserted.connect(self._update_buttons)
        model.rowsRemoved.connect(self._update_buttons)
        self._update_buttons()

    @Slot()
    def remove_selected(self):
        """Remove the highlighted files from the list."""
        self.model.remove_rows(self.table.selected_rows())

    @Slot(object)
    def _on_double_clicked(self, index):
        if index.isValid() and index.column() != CHECK_COLUMN:
            self.model.toggle_rows([index.row()])

    @Slot()
    def _update_buttons(self, *_args):
        has_files = self.model.rowCount() > 0
        for button in (self.btn_all, self.btn_none, self.btn_invert):
            button.setEnabled(has_files)
        self.btn_remove.setEnabled(self.table.selectionModel().hasSelection())


class TagManagerWindow(QMainWindow):
    """Bagheera Tags: edit the tags of the checked files."""

    def __init__(self, paths=(), settings: QSettings | None = None):
        """Build the window and load the files.

        Args:
            paths (Iterable[str]): Absolute paths of the files to edit.
            settings: Where the size of the window and the last folder are
                kept; the user's configuration file by default.
        """
        super().__init__()
        self.settings = settings if settings is not None else QSettings(
            settings_path(), QSettings.IniFormat)
        self.setWindowTitle(f"{PROG_NAME} v{__version__}")

        self.files_model = FileListModel(self)
        self.tag_widget = TagEditWidget(standalone=True)
        # The window has its own Apply and OK buttons.
        self.tag_widget.btn_apply.hide()
        self.files_panel = FilesPanel(self.files_model)

        self.tabs = QTabWidget()
        self.tabs.addTab(self.tag_widget, QIcon.fromTheme("tag"),
                         i18nc("@title:tab", "Tags"))
        self.tabs.addTab(self.files_panel, QIcon.fromTheme("document-multiple"), "")
        self.tabs.setCornerWidget(self._create_menu_button(), Qt.TopRightCorner)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addWidget(self.tabs)
        buttons = QHBoxLayout()
        self.lbl_status = QLabel()
        self.btn_ok = QPushButton(QIcon.fromTheme("dialog-ok"), i18nc("@action:button", "OK"))
        self.btn_apply = QPushButton(QIcon.fromTheme("dialog-ok-apply"), i18nc("@action:button", "Apply"))
        self.btn_cancel = QPushButton(QIcon.fromTheme("dialog-cancel"), i18nc("@action:button", "Cancel"))
        buttons.addWidget(self.lbl_status)
        buttons.addStretch()
        buttons.addWidget(self.btn_ok)
        buttons.addWidget(self.btn_apply)
        buttons.addWidget(self.btn_cancel)
        layout.addLayout(buttons)
        self.setCentralWidget(central)

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(REFRESH_DELAY_MS)
        self._refresh_timer.timeout.connect(self.refresh_tags)
        self._saved_files = None

        # Files shown with the tags of the index, or without them, until
        # their own are read.
        self._unread = set()
        self._readings = []
        self._reading_timer = QTimer(self)
        self._reading_timer.setInterval(READ_INTERVAL_MS)
        self._reading_timer.timeout.connect(self._show_read_tags)
        # A rename looks for the tag in the files of the list.
        self.tag_widget.before_rename = self.finish_reading

        self.btn_ok.clicked.connect(self.accept)
        self.btn_apply.clicked.connect(self.apply)
        self.btn_cancel.clicked.connect(self.close)
        self.files_panel.btn_add.clicked.connect(self.ask_files)
        self.files_panel.table.files_dropped.connect(self.add_files)
        self.files_model.selection_changed.connect(self._on_selection_changed)
        self.files_model.rowsInserted.connect(self._update_status)
        self.files_model.rowsRemoved.connect(self._update_status)
        self.tag_widget.tags_updated.connect(self._on_tags_updated)
        self.tag_widget.tags_renamed.connect(self._on_tags_renamed)
        # Escape closes without applying anything, wherever the focus is.
        self.escape_shortcut = QShortcut(QKeySequence(Qt.Key_Escape), self)
        self.escape_shortcut.setContext(Qt.WindowShortcut)
        self.escape_shortcut.activated.connect(self.close)

        self.resize(450, 600)
        geometry = self.settings.value("geometry")
        if geometry:
            self.restoreGeometry(geometry)

        self.add_files(paths)
        if not paths:
            self.refresh_tags()
        self._update_status()

    def _create_menu_button(self):
        """Return the "…" button with the manual and the About window."""
        menu = QMenu(self)
        self.handbook_action = menu.addAction(
            QIcon.fromTheme("help-contents"), i18nc("@action:inmenu", "%1 Handbook", PROG_NAME))
        self.handbook_action.setShortcut(help_shortcut())
        self.handbook_action.triggered.connect(self.show_handbook)
        # The shortcut works with the menu closed too.
        self.addAction(self.handbook_action)
        about_action = menu.addAction(
            QIcon.fromTheme("help-about"), i18nc("@action:inmenu", "About %1", PROG_NAME))
        about_action.triggered.connect(self.show_about)
        self.menu_button = menu_button(menu)
        return self.menu_button

    def show_handbook(self):
        """Show the manual of Bagheera Tags in the current language."""
        show_manual(self, TAGS, current_language(),
                    i18nc("@title:window", "%1 Handbook", PROG_NAME))

    def show_about(self):
        """Show the version and the purpose of Bagheera Tags."""
        show_about(self, PROG_NAME, __version__, i18nc(
            "@info", "A tag manager for files, part of the Bagheera Suite."))

    # --- Files ---

    def add_files(self, paths) -> int:
        """Add files to the list, checked, and read their tags.

        The files whose tags take long to read are shown meanwhile with
        those of the Baloo index. Nothing is written from them: saving reads
        each file again.

        Args:
            paths (Iterable[str]): Absolute paths.

        Returns:
            The number of files added.
        """
        known = set(self.files_model.paths())
        new = [path for path in dict.fromkeys(paths) if path not in known]
        if not new:
            return 0
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            reading = TagReading(new)
            finished = reading.wait(READ_WAIT_SECONDS)
            files = reading.take()
            if not finished:
                late = [path for path in new if path not in files]
                files.update(dict.fromkeys(late, set()))
                files.update(read_index_tags(late))
                self._unread.update(late)
                self._readings.append(reading)
                self._reading_timer.start()
                self.setCursor(Qt.BusyCursor)
        finally:
            QApplication.restoreOverrideCursor()
        added = self.files_model.add_files(files)
        # The first files are shown right away, not after the delay.
        if self._refresh_timer.isActive():
            self._refresh_timer.stop()
            self.refresh_tags()
        return added

    @Slot()
    def _show_read_tags(self):
        """Show the tags read since the last time that were not the ones shown."""
        changed = {}
        for reading in list(self._readings):
            finished = reading.is_finished()  # Before taking the last ones.
            for path, tags in reading.take().items():
                # Not those of a file saved, renamed or removed meanwhile.
                if path in self._unread:
                    self._unread.discard(path)
                    if tags != self.files_model.tags(path):
                        changed[path] = tags
            if finished:
                self._readings.remove(reading)
        if not self._readings:
            self._stop_reading()
        if changed:
            self.files_model.set_tags(changed)
            if any(map(self.files_model.is_checked, changed)):
                self.refresh_tags()

    def _stop_reading(self):
        """Forget the files that are still being read."""
        for reading in self._readings:
            reading.stop()
        self._readings.clear()
        self._unread.clear()
        self._reading_timer.stop()
        self.unsetCursor()

    def finish_reading(self) -> bool:
        """Wait until the tags shown are those of the files.

        Returns:
            True, what the tag editor needs to go on with a rename.
        """
        if self._readings:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                for reading in self._readings:
                    reading.wait()
                self._show_read_tags()
            finally:
                QApplication.restoreOverrideCursor()
        return True

    @Slot()
    def ask_files(self):
        """Ask for more files and add them to the list."""
        folder = self.settings.value("last_folder", "") or os.path.expanduser("~")
        paths, _filter = QFileDialog.getOpenFileNames(
            self, i18nc("@title:window", "Add Files"), folder)
        if not paths:
            return
        self.settings.setValue("last_folder", os.path.dirname(paths[0]))
        self.add_files([os.path.abspath(path) for path in paths])

    # --- Tags ---

    @Slot()
    def refresh_tags(self):
        """Show in the tag editor the tags of the checked files.

        Changes not applied yet are kept, so they apply to the new files.
        """
        self._refresh_timer.stop()
        files = {path: self.files_model.tags(path)
                 for path in self.files_model.checked_paths()}
        self.tag_widget.set_files_data(files, keep_pending=True)
        self._update_status()

    @Slot()
    def apply(self) -> bool:
        """Write the changes to the checked files.

        Returns:
            True when every file was written, or there was nothing to write.
            Changes without a checked file are told, and kept.
        """
        if self._refresh_timer.isActive():
            self.refresh_tags()
        if not self.tag_widget.pending_changes():
            return True
        checked = self.files_model.checked_paths()
        if not checked:
            QMessageBox.warning(
                self, i18nc("@title:window", "Tags Not Saved"),
                i18nc("@info", "The changes have not been applied because no file is selected."))
            return False
        self._saved_files = None
        self.tag_widget.save_changes()
        saved = self._saved_files or {}
        failed = [path for path in checked if path not in saved]
        if failed:
            QMessageBox.warning(
                self, i18nc("@title:window", "Error"),
                i18ncp("@info", "The tags of %1 file could not be saved:\n%2",
                       "The tags of %1 files could not be saved:\n%2",
                       len(failed), "\n".join(failed[:20])))
            return False
        return True

    @Slot()
    def accept(self):
        """Apply the changes and close the window."""
        if self.apply():
            self.close()

    @Slot(object)
    def _on_tags_updated(self, files):
        self._saved_files = files
        self._unread.difference_update(files)
        self.files_model.set_tags(files)

    @Slot()
    def _on_tags_renamed(self):
        # A rename can change files that are not checked.
        self._stop_reading()
        self.files_model.reload_tags()
        files = {path: self.files_model.tags(path)
                 for path in self.files_model.checked_paths()}
        self.tag_widget.set_files_data(files, keep_pending=True)

    @Slot()
    def _on_selection_changed(self):
        self._update_status()
        self._refresh_timer.start()

    @Slot()
    def _update_status(self, *_args):
        total = self.files_model.rowCount()
        checked = self.files_model.checked_count()
        self.tabs.setTabText(1, i18nc("@title:tab %1 checked files, %2 files",
                                      "Files (%1/%2)", checked, total))
        self.lbl_status.setText(i18ncp(
            "@info:status %1 is the number of files in the list, %2 the checked ones",
            "%2 of %1 file selected", "%2 of %1 files selected", total, checked)
            if total else i18nc("@info:status", "No files"))
        self.btn_apply.setEnabled(checked > 0)

    def closeEvent(self, event):
        """Keep the size of the window; changes not applied are lost."""
        self._stop_reading()
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.sync()
        super().closeEvent(event)
