"""
Properties Dialog Module for Bagheera Image Viewer.

This module provides the properties dialog for the application, which displays
detailed information about an image file across several tabs: general file
info, editable metadata (extended attributes), and EXIF/XMP/IPTC data.

Classes:
    PropertiesDialog: A QDialog that presents file properties in a tabbed
                      interface.
"""
import os
from datetime import datetime

from PySide6.QtWidgets import (
    QWidget, QLabel, QVBoxLayout, QHBoxLayout, QMessageBox, QMenu, QInputDialog,
    QDialog, QTableWidget, QTableWidgetItem, QHeaderView, QTabWidget,
    QFormLayout, QDialogButtonBox, QApplication, QToolBar, QAbstractItemView,
    QDateTimeEdit, QPushButton
)
from PySide6.QtGui import (
    QImageReader, QIcon, QColor
)
from PySide6.QtCore import (
    QThread, Signal, Qt, QFileInfo, QLocale, QDateTime
)
from .constants import (
    RATING_XATTR_NAME, XATTR_NAME
)
from .i18n import i18nc
from .utils import stop_thread
from .metadatamanager import (
    MetadataManager, HAVE_EXIV2, XattrManager, warn_without_baloo
)


class PropertiesLoader(QThread):
    """Background thread to load metadata (xattrs and EXIF) asynchronously."""
    loaded = Signal(object, object)
    exif_failed = Signal(str)

    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.path = path
        self._abort = False

    def request_stop(self):
        """Signals the thread to stop, without waiting for it."""
        self._abort = True

    def stop(self):
        """Signals the thread to stop and waits for it, for a bounded time."""
        stop_thread(self)

    def run(self):
        from .utils import call_abandonable

        def read(stopped, _progress):
            xattrs = XattrManager.get_all_attributes(self.path)
            if stopped():
                return None
            try:
                return xattrs, MetadataManager.read_all_metadata(self.path), ""
            except Exception as error:
                return xattrs, None, str(error)

        try:
            completed, result = call_abandonable(
                read, lambda: self._abort, name="PropertiesMetadata")
        except Exception as error:
            if not self._abort:
                self.exif_failed.emit(str(error))
            return
        if completed and result is not None and not self._abort:
            xattrs, exif_data, error = result
            self.loaded.emit(xattrs, exif_data)
            if error:
                self.exif_failed.emit(error)


def _attribute_text(value):
    """Return the text shown for an extended attribute.

    One that is not plain text is shown as hexadecimal numbers, unless it is a
    text ended by a zero, as some programs write them.
    """
    if isinstance(value, str):
        return value
    try:
        text = value.rstrip(b"\0").decode("utf-8")
    except UnicodeDecodeError:
        text = ""
    return text if text and text.isprintable() else f"0x{value.hex()}"


def _table_texts(table):
    """Return the (property, value) texts of the rows of a table."""
    # It commits the text still being edited: the buttons of the toolbar do not
    # take the focus from the editor.
    table.setCurrentItem(None)
    items = ((table.item(row, 0), table.item(row, 1))
             for row in range(table.rowCount()))
    return [(key.text(), value.text()) for key, value in items if key and value]


class PropertiesDialog(QDialog):
    """
    A dialog window to display detailed properties of an image file.

    This dialog features multiple tabs:
    - General: Basic file information (size, dates, dimensions). This involves os.stat
    and QImageReader.
    - Metadata: Editable key-value pairs, primarily for extended attributes (xattrs).
    - EXIF: Detailed EXIF, IPTC, and XMP metadata, loaded via the exiv2 library.
    """
    def __init__(self, path, initial_tags=None, initial_rating=0, parent=None):
        """
        Initializes the PropertiesDialog.

        Args:
            path (str): The absolute path to the image file.
            parent (QWidget, optional): The parent widget. Defaults to None.
        """
        super().__init__(parent)
        self.path = path
        self.setWindowTitle(i18nc("@title:window", "Properties"))
        self._initial_tags = initial_tags if initial_tags is not None else []
        self._initial_rating = initial_rating
        self.original_xattrs = {}
        self.original_exif = {}
        self.loader = None
        self._exif_loaded = False
        self.resize(520, 500)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)

        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)

        # --- General Tab ---
        general_widget = QWidget()
        form_layout = QFormLayout(general_widget)
        form_layout.setLabelAlignment(Qt.AlignRight)
        form_layout.setFormAlignment(Qt.AlignLeft | Qt.AlignTop)
        form_layout.setContentsMargins(20, 20, 20, 20)
        form_layout.setSpacing(10)

        info = QFileInfo(path)
        reader = QImageReader(path)
        reader.setAutoTransform(True)

        # Basic info
        form_layout.addRow(i18nc("@label", "File Name:"), QLabel(info.fileName()))
        form_layout.addRow(i18nc("@label", "Location:"), QLabel(info.path()))
        form_layout.addRow(i18nc("@label", "Size:"),
                           QLabel(self.format_size(info.size())))

        # Dates
        form_layout.addRow(i18nc("@label", "Created:"),
                           QLabel(QLocale.system().toString(info.birthTime(),
                                                            QLocale.ShortFormat)))
        self.modified_date_row = QWidget()
        modified_date_layout = QHBoxLayout(self.modified_date_row)
        modified_date_layout.setContentsMargins(0, 0, 0, 0)
        self.modified_date_label = QLabel(
            QLocale.system().toString(info.lastModified(), QLocale.ShortFormat))
        self.exiv_datetime_edit = QDateTimeEdit()
        self.exiv_datetime_edit.setCalendarPopup(True)
        self.exiv_datetime_edit.setDisplayFormat(
            QLocale.system().dateTimeFormat(QLocale.LongFormat))
        self.assign_exiv_date_button = QPushButton(
            i18nc("@action:button", "Assign exiv date"))
        self.assign_exiv_date_button.clicked.connect(self.assign_exiv_date)
        self.exiv_datetime_edit.hide()
        self.assign_exiv_date_button.hide()
        modified_date_layout.addWidget(self.modified_date_label)
        modified_date_layout.addWidget(self.exiv_datetime_edit)
        modified_date_layout.addWidget(self.assign_exiv_date_button)
        form_layout.addRow(i18nc("@label", "Modified:"), self.modified_date_row)

        # Image info
        size = reader.size()
        fmt = reader.format().data().decode('utf-8').upper()
        if size.isValid():
            form_layout.addRow(i18nc("@label", "Dimensions:"),
                               QLabel(f"{size.width()} x {size.height()} px"))
            megapixels = (size.width() * size.height()) / 1_000_000
            form_layout.addRow(i18nc("@label", "Megapixels:"),
                               QLabel(f"{megapixels:.2f} MP"))

            # Read image to get depth
            img = reader.read()
            if not img.isNull():
                form_layout.addRow(i18nc("@label", "Color Depth:"),
                                   QLabel(f"{img.depth()} {i18nc("@label", "bits")}"))

        if fmt:
            form_layout.addRow(i18nc("@label", "Format:"), QLabel(fmt))

        tabs.addTab(general_widget, QIcon.fromTheme("dialog-information"),
                    i18nc("@title:tab", "General"))

        # --- Metadata Tab ---
        meta_widget = QWidget()
        meta_layout = QVBoxLayout(meta_widget)

        self.meta_toolbar = QToolBar()
        self._setup_table_toolbar(
            self.meta_toolbar, self.on_add_meta, self.on_delete_meta,
            self.on_delete_all_meta, self.on_save_meta, self.on_cancel_meta)
        meta_layout.addWidget(self.meta_toolbar)

        self.table = QTableWidget()
        self.table.setColumnCount(2)
        self.table.setHorizontalHeaderLabels([i18nc("@title:column", "Property"), i18nc("@title:column", "Value")])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked |
                                   QAbstractItemView.EditKeyPressed |
                                   QAbstractItemView.AnyKeyPressed)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)

        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.show_context_menu)

        # Initial partial load (synchronous, just passed args)
        self.update_metadata_table({}, initial_only=True)
        meta_layout.addWidget(self.table)
        tabs.addTab(meta_widget, QIcon.fromTheme("document-properties"),
                    i18nc("@title:tab", "Metadata"))

        # --- EXIF Tab ---
        exif_widget = QWidget()
        exif_layout = QVBoxLayout(exif_widget)

        self.exif_toolbar = QToolBar()
        self._setup_table_toolbar(
            self.exif_toolbar, self.on_add_exif, self.on_delete_exif,
            self.on_delete_all_exif, self.on_save_exif, self.on_cancel_exif)
        exif_layout.addWidget(self.exif_toolbar)

        self.exif_table = QTableWidget()
        # This table will display EXIF/XMP/IPTC data.
        # Reading this data involves opening the file with exiv2, which is a disk read.
        # This is generally acceptable for a properties dialog, as it's an explicit
        # user request for detailed information. Caching all possible EXIF data
        # for every image might be too memory intensive if not frequently accessed.
        # Therefore, this disk read is considered necessary and not easily optimizable
        # without a significant architectural change (e.g., a dedicated metadata DB).
        self.exif_table.setColumnCount(2)
        self.exif_table.setHorizontalHeaderLabels([i18nc("@title:column", "Property"), i18nc("@title:column", "Value")])
        self.exif_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.exif_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.exif_table.verticalHeader().setVisible(False)
        self.exif_table.setAlternatingRowColors(True)
        self.exif_table.setEditTriggers(QAbstractItemView.DoubleClicked |
                                        QAbstractItemView.EditKeyPressed |
                                        QAbstractItemView.AnyKeyPressed)
        self.exif_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.exif_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.exif_table.setContextMenuPolicy(Qt.CustomContextMenu)
        # This is a disk read.
        self.exif_table.customContextMenuRequested.connect(self.show_exif_context_menu)

        # Placeholder for EXIF
        self.update_exif_table(None)

        exif_layout.addWidget(self.exif_table)
        tabs.addTab(exif_widget, QIcon.fromTheme("view-details"),
                    i18nc("@title:tab", "EXIF"))

        # Buttons
        btn_box = QDialogButtonBox(QDialogButtonBox.Close)
        close_button = btn_box.button(QDialogButtonBox.Close)
        if close_button:
            close_button.setIcon(QIcon.fromTheme("window-close"))
        btn_box.rejected.connect(self.close)
        layout.addWidget(btn_box)

        # Start background loading
        self.reload_metadata()

    def _setup_table_toolbar(self, toolbar, add_slot, del_slot, del_all_slot, save_slot,
                             cancel_slot):
        """Helper to populate toolbars with buttons."""
        toolbar.addAction(QIcon.fromTheme("list-add"), i18nc("@action:inmenu", "Create"), add_slot)
        toolbar.addAction(QIcon.fromTheme("list-remove"), i18nc("@action:inmenu", "Delete"), del_slot)
        toolbar.addAction(
            QIcon.fromTheme("edit-clear-all"), i18nc("@action:inmenu", "Delete All"),
            del_all_slot)
        toolbar.addSeparator()
        toolbar.addAction(QIcon.fromTheme("document-save"), i18nc("@action:inmenu", "Save"), save_slot)
        toolbar.addAction(QIcon.fromTheme("edit-undo"), i18nc("@action:inmenu", "Cancel"), cancel_slot)

    def on_add_meta(self):
        key, ok = QInputDialog.getText(
            self, i18nc("@title:window", "Add Attribute"), i18nc("@label:textbox", "Attribute Name (e.g. user.comment):"))
        if ok and key:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(key))
            v_item = QTableWidgetItem("")
            self.table.setItem(row, 1, v_item)
            self.table.setCurrentItem(v_item)
            self.table.editItem(v_item)

    def on_delete_meta(self):
        rows = sorted(set(index.row() for index in self.table.selectedIndexes()),
                      reverse=True)
        for row in rows:
            self.table.removeRow(row)

    def on_delete_all_meta(self):
        self.table.setRowCount(0)

    def on_save_meta(self):
        new_attrs = dict(_table_texts(self.table))
        try:
            # Only what was changed: the text of a binary attribute is not its
            # value, and an empty one would be removed.
            for k, v in new_attrs.items():
                if v != _attribute_text(self.original_xattrs.get(k, "")):
                    XattrManager.set_attribute(self.path, k, v)
            # At the end, so a renamed one is not lost when the new name is
            # not valid.
            for k in self.original_xattrs:
                if k not in new_attrs:
                    XattrManager.set_attribute(self.path, k, None)
            self.reload_metadata()
        except Exception as e:
            QMessageBox.critical(self, i18nc("@title:window", "Error"), str(e))

    def on_cancel_meta(self):
        self.update_metadata_table(self.original_xattrs)

    def on_add_exif(self):
        key, ok = QInputDialog.getText(
            self, i18nc("@title:window", "Add Attribute"), i18nc("@label:textbox", "Attribute Name (e.g. user.comment):"))
        if ok and key:
            row = self.exif_table.rowCount()
            self.exif_table.insertRow(row)
            self.exif_table.setItem(row, 0, QTableWidgetItem(key))
            v_item = QTableWidgetItem("")
            self.exif_table.setItem(row, 1, v_item)
            self.exif_table.setCurrentItem(v_item)
            self.exif_table.editItem(v_item)

    def on_delete_exif(self):
        rows = sorted(
            set(index.row() for index in self.exif_table.selectedIndexes()),
            reverse=True)
        for row in rows:
            self.exif_table.removeRow(row)

    def on_delete_all_exif(self):
        self.exif_table.setRowCount(0)

    def on_save_exif(self):
        if not self._exif_loaded:
            return
        new_exif = {}
        for key, text in _table_texts(self.exif_table):
            if key in new_exif and MetadataManager.is_list(key):
                # Another item for the list, added as a new property.
                text = f"{new_exif[key]}, {text}"
            new_exif[key] = text
        try:
            if new_exif != self.original_exif:
                MetadataManager.write_metadata(
                    self.path, new_exif, self.original_exif)
            self.reload_metadata()
        except Exception as e:
            QMessageBox.critical(self, i18nc("@title:window", "Error"), str(e))

    def on_cancel_exif(self):
        self.update_exif_table(self.original_exif)

    def done(self, r):
        if self.loader and self.loader.isRunning():
            self.loader.stop()
        super().done(r)

    def closeEvent(self, event):
        if self.loader and self.loader.isRunning():
            self.loader.stop()
        super().closeEvent(event)

    def update_metadata_table(self, disk_xattrs, initial_only=False):
        """
        Updates the metadata table with extended attributes.

        Args:
            disk_xattrs (dict): The attributes read from the file.
            initial_only (bool): Show the tags and the rating that the caller
                knew, while those of the file are read.
        """
        if initial_only:
            shown_xattrs = {}
            if self._initial_tags:
                shown_xattrs[XATTR_NAME] = ", ".join(self._initial_tags)
            if self._initial_rating > 0:
                shown_xattrs[RATING_XATTR_NAME] = str(self._initial_rating)
        else:
            shown_xattrs = self.original_xattrs = dict(disk_xattrs)

        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self.table.setRowCount(len(shown_xattrs))
        for row, (key, value) in enumerate(shown_xattrs.items()):
            for column, text in enumerate((key, _attribute_text(value))):
                item = QTableWidgetItem(text)
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                if isinstance(value, str):
                    item.setFlags(item.flags() | Qt.ItemIsEditable)
                else:
                    item.setToolTip(i18nc(
                        "@info:tooltip", "Binary data: it can be deleted, but not edited."))
                self.table.setItem(row, column, item)
        self.table.blockSignals(False)

    def reload_metadata(self):
        """Starts the background thread to load metadata."""
        if self.loader and self.loader.isRunning():
            # Already running
            return
        self._exif_loaded = False
        for widget in (self.meta_toolbar, self.table, self.exif_toolbar,
                       self.exif_table):
            widget.setEnabled(False)
        self.loader = PropertiesLoader(self.path, self)
        self.loader.loaded.connect(self.on_data_loaded)
        self.loader.exif_failed.connect(self.on_exif_load_failed)
        self.loader.start()

    def on_data_loaded(self, xattrs, exif_data):
        """Slot called when metadata is loaded from the thread."""
        self.update_metadata_table(xattrs)
        self.meta_toolbar.setEnabled(True)
        self.table.setEnabled(True)
        self.update_exif_table(exif_data)
        self._exif_loaded = exif_data is not None and HAVE_EXIV2
        self.exif_toolbar.setEnabled(self._exif_loaded)
        self.exif_table.setEnabled(self._exif_loaded)
        if exif_data is not None:
            self.update_exiv_date_controls(exif_data)

    def on_exif_load_failed(self, error):
        self.exif_table.setRowCount(1)
        self.exif_table.setItem(
            0, 0, QTableWidgetItem(i18nc("@info", "Error")))
        self.exif_table.setItem(0, 1, QTableWidgetItem(error))

    def update_exiv_date_controls(self, exif_data):
        """Shows a date editor when the EXIF and filesystem times differ."""
        exiv_datetime_text = MetadataManager.parse_datetime(exif_data)
        if not exiv_datetime_text:
            self.exiv_datetime_edit.hide()
            self.assign_exiv_date_button.hide()
            return

        exiv_datetime = datetime.strptime(
            exiv_datetime_text, "%Y-%m-%d %H:%M:%S")
        exiv_timestamp = int(exiv_datetime.timestamp())
        self.exiv_datetime_edit.setDateTime(
            QDateTime.fromSecsSinceEpoch(exiv_timestamp))

        modified_datetime = QFileInfo(self.path).lastModified()
        has_different_time = (
            not modified_datetime.isValid()
            or abs(
                modified_datetime.toMSecsSinceEpoch()
                - exiv_timestamp * 1_000) > 60_000)
        self.exiv_datetime_edit.setVisible(has_different_time)
        self.assign_exiv_date_button.setVisible(has_different_time)

    def assign_exiv_date(self):
        """Assigns the selected date and time as the file's modification time."""
        try:
            stat_result = os.stat(self.path)
            modified_time_ns = (
                self.exiv_datetime_edit.dateTime().toSecsSinceEpoch()
                * 1_000_000_000)
            os.utime(
                self.path,
                ns=(stat_result.st_atime_ns, modified_time_ns))
        except OSError as error:
            QMessageBox.critical(self, i18nc("@title:window", "Error"), str(error))
            return

        # Not marked as modified by the application: the thumbnails show the new
        # date like those that other programs set.
        warn_without_baloo()
        modified_datetime = QFileInfo(self.path).lastModified()
        self.modified_date_label.setText(
            QLocale.system().toString(modified_datetime, QLocale.ShortFormat))
        self.exiv_datetime_edit.hide()
        self.assign_exiv_date_button.hide()

    def update_exif_table(self, exif_data):
        """Updates the EXIF table with loaded data."""
        self.exif_table.blockSignals(True)
        self.exif_table.setRowCount(0)

        if exif_data is None:
            # Loading state
            self.exif_table.setRowCount(1)
            item = QTableWidgetItem(i18nc("@info:status", "Loading data..."))
            item.setFlags(Qt.ItemIsEnabled)
            self.exif_table.setItem(0, 0, item)
            self.exif_table.blockSignals(False)
            return

        if not HAVE_EXIV2:
            self.exif_table.setRowCount(1)
            error_color = QColor("red")
            item = QTableWidgetItem(i18nc("@info", "Error"))
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            item.setForeground(error_color)
            self.exif_table.setItem(0, 0, item)
            msg_item = QTableWidgetItem(i18nc("@info", "exiv2 library not installed. Install python exiv2."))
            msg_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            msg_item.setForeground(error_color)
            self.exif_table.setItem(0, 1, msg_item)
            self.exif_table.blockSignals(False)
            return

        self.original_exif = exif_data.copy()
        if not exif_data:
            self.exif_table.setRowCount(1)
            item = QTableWidgetItem(i18nc("@label", "Info"))
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.exif_table.setItem(0, 0, item)
            msg_item = QTableWidgetItem(i18nc("@label", "No metadata found (EXIF/XMP/IPTC)."))
            msg_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.exif_table.setItem(0, 1, msg_item)
            self.exif_table.blockSignals(False)
            return

        self.exif_table.setRowCount(len(exif_data))
        error_color = QColor("red")
        error_text_lower = i18nc("@info", "Error").lower()
        warning_text_lower = i18nc("@info", "Warning").lower()

        for row, (key, value) in enumerate(sorted(exif_data.items())):
            k_item = QTableWidgetItem(str(key))
            k_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable)
            v_item = QTableWidgetItem(str(value))
            v_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable)
            # Those of structures, such as the regions, are not edited as a text.
            if MetadataManager.is_list(key) and not str(value).startswith("type="):
                v_item.setToolTip(i18nc(
                    "@info:tooltip",
                    "Separate the items with commas. An item that contains a comma goes in quotes."))

            key_str_lower = str(key).lower()
            val_str_lower = str(value).lower()
            if (error_text_lower in key_str_lower or warning_text_lower
                in key_str_lower or
                    error_text_lower in val_str_lower
                    or warning_text_lower in val_str_lower):
                k_item.setForeground(error_color)
                v_item.setForeground(error_color)

            self.exif_table.setItem(row, 0, k_item)
            self.exif_table.setItem(row, 1, v_item)

        self.exif_table.blockSignals(False)

    def show_context_menu(self, pos):
        """
        Displays a context menu in the metadata table.

        Args:
            pos (QPoint): The position where the context menu was requested.
        """
        menu = QMenu()
        add_action = menu.addAction(QIcon.fromTheme("list-add"),
                                    i18nc("@action:inmenu", "Add Attribute"))

        item = self.table.itemAt(pos)
        copy_action = None
        delete_action = None

        if item:
            copy_action = menu.addAction(QIcon.fromTheme("edit-copy"),
                                         i18nc("@action:inmenu", "Copy"))
            delete_action = menu.addAction(QIcon.fromTheme("list-remove"),
                                           i18nc("@action:inmenu", "Delete Attribute"))

        action = menu.exec(self.table.mapToGlobal(pos))
        if action == add_action:
            self.add_attribute()
        elif copy_action and action == copy_action:
            val = self.table.item(item.row(), 1).text()
            QApplication.clipboard().setText(val)
        elif delete_action and action == delete_action:
            self.delete_attribute(item.row())

    def show_exif_context_menu(self, pos):
        """Displays a context menu in the EXIF table (Copy only)."""
        menu = QMenu()
        item = self.exif_table.itemAt(pos)
        if item:
            copy_action = menu.addAction(QIcon.fromTheme("edit-copy"), i18nc("@action:inmenu", "Copy"))
            action = menu.exec(self.exif_table.mapToGlobal(pos))
            if action == copy_action:
                val = self.exif_table.item(item.row(), 1).text()
                QApplication.clipboard().setText(val)

    def add_attribute(self):
        """
        Opens dialogs to get a key and value for a new extended attribute and applies
        it.
        """
        key, ok = QInputDialog.getText(self, i18nc("@title:window", "Add Attribute"),
                                       i18nc("@label:textbox", "Attribute Name (e.g. user.comment):"))
        if ok and key:
            val, ok2 = QInputDialog.getText(self, i18nc("@title:window", "Add Attribute"),
                                            i18nc("@label:textbox", "Value for %1:", key))
            if ok2:
                try:
                    XattrManager.set_attribute(self.path, key, val)
                    self.reload_metadata()
                except Exception as e:
                    QMessageBox.warning(self, i18nc("@title:window", "Error"),
                                        i18nc("@info", "Failed to add xattr: %1", e))

    def delete_attribute(self, row):
        """
        Deletes the extended attribute corresponding to the given table row.

        Args:
            row (int): The row index of the attribute to delete.
        """
        key = self.table.item(row, 0).text()
        try:
            XattrManager.set_attribute(self.path, key, None)
            self.original_xattrs.pop(key, None)
            self.table.removeRow(row)
        except Exception as e:
            QMessageBox.warning(self, i18nc("@title:window", "Error"),
                                i18nc("@info", "Failed to remove xattr: %1", e))

    def format_size(self, size):
        """
        Formats a size in bytes into a human-readable string (B, KiB, MiB, etc.).

        Args:
            size (int): The size in bytes.

        Returns:
            str: The formatted size string.
        """
        for unit in ['B', 'KiB', 'MiB', 'GiB']:
            if size < 1024:
                return f"{size:.2f} {unit}"
            size /= 1024
        return f"{size:.2f} TiB"
