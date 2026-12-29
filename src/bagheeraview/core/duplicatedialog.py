"""
Duplicate Management Dialog Module for Bagheera.

This module implements the DuplicateManagerDialog, a specialized interface
for comparing and resolving duplicate image pairs identified by the
DuplicateDetector. It provides side-by-side viewing with synchronized
zooming and scrolling.

Classes:
    DuplicateManagerDialog: A dialog to review and manage duplicate image pairs.
"""
import logging
import os
import subprocess
import threading
from datetime import datetime
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QWidget, QMessageBox, QApplication, QMenu,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QTabWidget, QSlider, QSizePolicy, QComboBox, QProgressDialog,
    QToolButton
)
from PySide6.QtGui import (
    QBrush, QColor, QDesktopServices, QIcon, QImage, QImageReader,
    QKeySequence, QShortcut, QPixmap
)
from PySide6.QtCore import QEventLoop, Qt, QTimer, QUrl
from .imageviewer import ImagePane
from .overlaycanvas import OverlayCanvas
from .constants import (
    APP_CONFIG, DEFAULT_DIALOG_SHORTCUTS,
    DUPLICATE_METHOD_HASH, DUPLICATE_METHOD_AI, DUPLICATE_METHOD_BOTH
)
from .i18n import i18nc
from .duplicatecache import duplicate_sort_key
from .duplicategroups import (
    DEFAULT_MAX_GROUP_SIZE, find_transitive_ignores, group_pairs, pair_key,
    primary_score
)
from .propertiesdialog import PropertiesDialog
from .widgets import MiddleElidedLabel

# Role used to store the numeric sort key of a row's primary column.
# SORT_KEY_ROLE = Qt.UserRole + 1 keeps the original index in Qt.UserRole.
SORT_KEY_ROLE = Qt.UserRole + 1

# Sort key weight of a pair's group rank. It must exceed any value returned
# by ``duplicate_sort_key`` so pairs of the same group stay together while
# keeping the confidence order inside each group.
GROUP_SORT_WEIGHT = 10000

# Milliseconds the deduced-ignores notice stays visible.
NOTICE_TIMEOUT_MS = 6000

logger = logging.getLogger(__name__)


class SortKeyItem(QTableWidgetItem):
    """
    QTableWidgetItem that sorts numerically by a stored sort key.

    The primary column stores both the original index (Qt.UserRole) and a
    numeric sort key (SORT_KEY_ROLE). This class compares rows using the sort
    key so the table can be ordered by detection confidence instead of by
    the visible text (which is localized).
    """

    def __lt__(self, other):
        """Compares two items using their stored numeric sort key."""
        if isinstance(other, QTableWidgetItem):
            left = self.data(SORT_KEY_ROLE)
            right = other.data(SORT_KEY_ROLE)
            if left is None and right is None:
                return self.text() < other.text()
            if left is None:
                return True
            if right is None:
                return False
            return int(left) < int(right)
        return super().__lt__(other)


class DuplicateManagerDialog(QDialog):
    """
    A dialog to review and manage duplicate image pairs found by the detector.
    """

    # The dialog resolves its own keyboard shortcuts (deletion, etc.), so the
    # application-wide shortcut controller must not intercept those keys.
    handles_own_shortcuts = True

    # Default region type requested by the FaceCanvas API. The dialog never
    # offers region editing, but this value is read while drawing with the
    # middle mouse button, so it must exist.
    _next_region_type = "Face"

    def __init__(self, duplicates, duplicate_cache, main_win, review_mode=False):
        """
        Initializes the DuplicateManagerDialog.

        Args:
            duplicates (list): List of DuplicateResult tuples.
            duplicate_cache (DuplicateCache): The persistent hash/exception cache.
            main_win (MainWindow): Reference to the main application window.
            review_mode (bool, optional): If True, shows previously ignored duplicates.
        """
        super().__init__(main_win)
        self.duplicates = duplicates  # List of DuplicateResult
        self.cache = duplicate_cache
        self.main_win = main_win
        self.review_mode = review_mode
        # Undo history of the pair actions, oldest first. Each entry is a dict
        # with the action "kind" ("skip", "ignore", "unignore", "trash" or
        # "overwrite"), the "pairs" it removed from the list as
        # (original_index, pair) tuples and, for "trash", the trashed "path"
        # and whether it was deleted "permanently"; for "overwrite", the
        # "source", "target" and "final" paths and the "mode" used. Both also
        # hold the stored "ignored" pairs of the image sent to the trash.
        self._undo_history = []
        # Ignored pairs known to the dialog (``pair_key -> score``): those
        # stored before it opened plus those ignored while it is open. They
        # are the evidence used to deduce further ignores.
        self._ignored_scores = {}
        # Group of each pair in ``self.duplicates`` and per-group
        # ``(file_count, pair_count)``; rebuilt by ``_populate_list``.
        self._group_ids = []
        self._group_info = {}
        if not review_mode:
            self._load_ignored_evidence()

        self.active_pane = None  # Track the focused pane
        self.current_dup_pair = None  # Stores the current DuplicateResult object
        self.panes_linked = True  # Default to linked
        self._user_link_preference = True  # Persists user intent
        self._is_syncing = False  # Guard to prevent recursion during synchronization
        self._can_link = True  # Whether linking is allowed for the current pair
        self._dirty = {"side": True, "overlay": True}  # Lazy update flags
        self._tab_shortcut = None  # Tab shortcut for the Overlay toggle mode

        self.setWindowTitle(i18nc("@title:window", "Manage Duplicate Images"))
        self.resize(1000, 700)

        self._setup_ui()
        self._populate_list()
        self._setup_dialog_shortcuts()

        if self.main_win and hasattr(self.main_win, 'fs_watcher'):
            self.main_win.fs_watcher.file_deleted.connect(
                self._on_file_deleted_externally)
            self.main_win.fs_watcher.file_moved.connect(
                self._on_file_moved_externally)

        if self.duplicates:
            self.table_widget.setCurrentCell(0, 0)

    def _setup_ui(self):
        """Sets up the user interface components for the duplicate manager."""
        layout = QHBoxLayout(self)

        # Left side: List of pairs (always visible, outside any tab widget)
        self.left_panel = QWidget()
        self.left_panel.setMinimumWidth(260)
        left_layout = QVBoxLayout(self.left_panel)

        header_layout = QHBoxLayout()
        header_layout.addWidget(QLabel(i18nc("@label", "Duplicate Pairs")))
        self.counter_lbl = QLabel()
        self.counter_lbl.setStyleSheet("color: #3498db; font-weight: bold;")
        # Filter combo (hidden in review mode, where the list is static).
        self.filter_combo = QComboBox()
        self.filter_combo.addItems([
            i18nc("@item:inlistbox", "Show all"),
            i18nc("@item:inlistbox", "Duplicates only"),
            i18nc("@item:inlistbox", "Similar only"),
            i18nc("@item:inlistbox", "Confirmed by both"),
        ])
        self.filter_combo.currentIndexChanged.connect(
            self._on_filter_changed)
        if self.review_mode:
            self.filter_combo.hide()
        header_layout.addWidget(self.filter_combo)
        header_layout.addStretch()
        header_layout.addWidget(self.counter_lbl)
        left_layout.addLayout(header_layout)

        self.table_widget = QTableWidget()
        self.table_widget.setTextElideMode(Qt.ElideMiddle)
        if self.review_mode:
            columns = 3
            self.table_widget.setColumnCount(columns)
            self.table_widget.setHorizontalHeaderLabels(
                [i18nc("@title:column", "Ignored Date"), "%", i18nc("@title:column", "Open")])
            self.table_widget.horizontalHeader().setSectionResizeMode(
                0, QHeaderView.ResizeToContents)
            self.table_widget.horizontalHeader().setSectionResizeMode(
                1, QHeaderView.ResizeToContents)
            self.table_widget.horizontalHeader().setSectionResizeMode(
                2, QHeaderView.Stretch)
        else:
            columns = 5
            self.table_widget.setColumnCount(columns)
            self.table_widget.setHorizontalHeaderLabels([
                i18nc("@title:column", "Type"), i18nc("@title:column", "Hash %"),
                i18nc("@title:column", "AI %"), i18nc("@title:column", "Group"),
                i18nc("@title:column", "Open")])
            header = self.table_widget.horizontalHeader()
            for col in range(columns - 1):
                header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
            header.setSectionResizeMode(columns - 1, QHeaderView.Stretch)

        self.table_widget.verticalHeader().setVisible(False)
        self.table_widget.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_widget.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table_widget.currentCellChanged.connect(self._on_cell_changed)
        self.table_widget.setSortingEnabled(True)
        left_layout.addWidget(self.table_widget)

        # Transient notice shown when ignores were deduced automatically.
        self.notice_lbl = QLabel()
        self.notice_lbl.setWordWrap(True)
        self.notice_lbl.hide()
        left_layout.addWidget(self.notice_lbl)
        self._notice_timer = QTimer(self)
        self._notice_timer.setSingleShot(True)
        self._notice_timer.timeout.connect(self.notice_lbl.hide)

        # Right side: Main tabs + bottom action bar
        self.main_tabs = QTabWidget()
        self.main_tabs.setDocumentMode(True)

        # Tab 1: Side by Side comparison (existing panes)
        self.comparison_widget = QWidget()
        comp_layout = QHBoxLayout(self.comparison_widget)
        self.left_pane_widget = self._create_comparison_pane_widget()
        comp_layout.addWidget(self.left_pane_widget)
        self.right_pane_widget = self._create_comparison_pane_widget()
        comp_layout.addWidget(self.right_pane_widget)
        self.main_tabs.addTab(self.comparison_widget,
                              i18nc("@title:tab", "Side by Side"))

        # Tab 2: Overlay comparison modes
        self.main_tabs.addTab(self._create_overlay_page(),
                              i18nc("@title:tab", "Overlay"))
        self.main_tabs.currentChanged.connect(self._on_main_tab_changed)

        # Right side: Comparison area
        # Bottom action bar: fixed, independent of the active tab
        self.btn_link_panes = QPushButton(
            QIcon.fromTheme("object-link"), i18nc("@action:button", "Link Panes"))
        self.btn_link_panes.setCheckable(True)
        self.btn_link_panes.setChecked(self.panes_linked)
        self.btn_link_panes.clicked.connect(self._toggle_link_panes)
        self._set_button_shortcut_tooltip(self.btn_link_panes,
                                          i18nc("@info:tooltip", "Synchronize zoom and scroll (Side by Side only)"),
                                          "dup_link_panes")

        self.btn_del_left = QPushButton(
            QIcon.fromTheme("user-trash"), i18nc("@action:button", "Trash Left"))
        self.btn_del_left.clicked.connect(self._delete_left)
        self._set_button_shortcut_tooltip(self.btn_del_left,
                                          i18nc("@label", "Trash Left"),
                                          "dup_delete_left")

        self.btn_del_right = QPushButton(
            QIcon.fromTheme("user-trash"), i18nc("@action:button", "Trash Right"))
        self.btn_del_right.clicked.connect(self._delete_right)
        self._set_button_shortcut_tooltip(self.btn_del_right,
                                          i18nc("@label", "Trash Right"),
                                          "dup_delete_right")

        self.btn_overwrite = QPushButton(
            QIcon.fromTheme("document-save-as"), i18nc("@action:button", "Overwrite"))
        self.btn_overwrite.clicked.connect(self._overwrite_selected)
        self._set_button_shortcut_tooltip(self.btn_overwrite,
                                          i18nc(
                                              "@info:tooltip",
                                              "Rename the selected image to the name of the other one, replacing it"),
                                          "dup_overwrite")

        self.btn_keep_both = QPushButton(
            QIcon.fromTheme("emblem-important"), i18nc("@action:button", "Keep Both (Ignore)"))
        self.btn_keep_both.clicked.connect(self._keep_both_button_clicked)
        self._set_button_shortcut_tooltip(self.btn_keep_both,
                                          i18nc(
                                              "@info:tooltip",
                                              "Keep Both (Ignore). Ctrl+click: ignore every listed pair. Shift+click: undo "
                                              "the last action"),
                                          "dup_keep_both")

        self.btn_keep_group = QPushButton(
            QIcon.fromTheme("emblem-important"), i18nc("@action:button", "Keep Group"))
        self.btn_keep_group.clicked.connect(self._keep_group)
        self._set_button_shortcut_tooltip(self.btn_keep_group,
                                          i18nc(
                                              "@info:tooltip",
                                              "Keep every image of the current group (ignore all its pairs)"),
                                          "dup_keep_group")

        # Skip with a drop-down menu holding Undo.
        self.btn_skip = QToolButton()
        self.btn_skip.setText(i18nc("@action:button", "Skip"))
        self.btn_skip.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_skip.setPopupMode(QToolButton.MenuButtonPopup)
        self.btn_skip.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.btn_skip.clicked.connect(self._skip)
        self._set_button_shortcut_tooltip(self.btn_skip,
                                          i18nc("@label", "Skip"),
                                          "dup_skip")
        skip_menu = QMenu(self.btn_skip)
        self.action_undo = skip_menu.addAction(
            QIcon.fromTheme("edit-undo"), i18nc("@action:inmenu", "Undo"))
        self.action_undo.triggered.connect(self._undo_last_action)
        skip_menu.aboutToShow.connect(self._update_undo_action)
        self.btn_skip.setMenu(skip_menu)
        self._update_undo_action()

        bottom_bar = QWidget()
        bottom_bar.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        btn_layout = QHBoxLayout(bottom_bar)
        btn_layout.setContentsMargins(0, 0, 0, 0)
        btn_layout.addWidget(self.btn_link_panes)
        btn_layout.addWidget(self.btn_del_left)
        btn_layout.addWidget(self.btn_del_right)
        btn_layout.addWidget(self.btn_overwrite)
        btn_layout.addStretch()
        btn_layout.addWidget(self.btn_keep_both)
        btn_layout.addWidget(self.btn_keep_group)
        btn_layout.addWidget(self.btn_skip)

        if self.review_mode:
            self.btn_keep_both.hide()
            self.btn_keep_group.hide()
            self.btn_skip.setText(i18nc("@label", "Remove from ignored"))
            self.btn_skip.setIcon(QIcon.fromTheme("list-remove"))
            self._set_button_shortcut_tooltip(self.btn_skip,
                                              i18nc("@label", "Remove from ignored"),
                                              "dup_skip")

        main_right_layout = QVBoxLayout()
        main_right_layout.addWidget(self.main_tabs, 1)
        main_right_layout.addWidget(bottom_bar)

        right_container = QWidget()
        right_container.setLayout(main_right_layout)

        layout.addWidget(self.left_panel, 1)
        layout.addWidget(right_container, 4)

        # Store references to the actual ImagePane instances
        self.left_pane = self.left_pane_widget.pane
        self.right_pane = self.right_pane_widget.pane

    def _disconnect_fs_watcher(self):
        """
        Disconnects the file system watcher signals exactly once.

        Safe to call multiple times; subsequent calls are no-ops, which
        avoids libpyside warnings about failed disconnections.
        """
        if getattr(self, '_fs_signals_disconnected', False):
            return
        self._fs_signals_disconnected = True
        watcher = getattr(self.main_win, 'fs_watcher', None)
        if watcher is None:
            return
        for signal, slot in (
                (watcher.file_deleted, self._on_file_deleted_externally),
                (watcher.file_moved, self._on_file_moved_externally)):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass

    def closeEvent(self, event):
        """Releases the resources of the dialog when it is closed."""
        self._release_resources()
        super().closeEvent(event)

    def done(self, result):
        """
        Releases the resources of the dialog when it is finished.

        Escape finishes the dialog without a close event.

        Args:
            result (int): Result code passed by the dialog's close mechanism.
        """
        self._release_resources()
        super().done(result)

    def _release_resources(self):
        """
        Disconnects the file system watcher and stops the image panes.

        Safe to call multiple times.
        """
        self._disconnect_fs_watcher()

        if hasattr(self, 'left_pane') and self.left_pane:
            self.left_pane.cleanup()
        if hasattr(self, 'right_pane') and self.right_pane:
            self.right_pane.cleanup()
        if hasattr(self, 'overlay_canvas'):
            self.overlay_canvas.set_pixmaps(QPixmap(), QPixmap())

    def resizeEvent(self, event):
        """
        Handles the dialog resize event.

        Triggers a recalculation of the image scaling only when the Side by
        Side tab is active; otherwise the view is marked dirty and refreshed
        lazily when the tab becomes active again.
        """
        super().resizeEvent(event)  # Call base class resizeEvent
        self._fit_side_view()

    def showEvent(self, event):
        """Fits the images once the panes have their final size."""
        super().showEvent(event)
        if not event.spontaneous():
            QTimer.singleShot(0, self._fit_shown_images)

    def _fit_shown_images(self):
        """Fits the images, unless the dialog was closed meanwhile."""
        if self.isVisible():
            self._fit_side_view()

    def _fit_side_view(self):
        """Scales the images to their panes, or later if they are hidden."""
        if self.main_tabs.currentIndex() == 0:
            self._apply_linked_scaling()
        else:
            self._dirty["side"] = True

    def _apply_linked_scaling(self):
        """Applies custom linked scaling logic to both panels."""
        if not self.left_pane or not self.right_pane:
            return

        # Ensure images are loaded to get original dimensions.
        # This also ensures pane.controller.pixmap_original is populated.
        self.left_pane.controller.load_image()
        self.right_pane.controller.load_image()

        p_l = self.left_pane.controller.pixmap_original
        p_r = self.right_pane.controller.pixmap_original

        # If panels are not linked or any image is null, adjust independently
        if not self.panes_linked or p_l.isNull() or p_r.isNull():
            self._is_syncing = True  # Avoid recursion in _sync_zoom
            try:
                self.load_and_fit_image_for_pane(self.left_pane)
                self.load_and_fit_image_for_pane(self.right_pane)
            finally:
                self._is_syncing = False
            return

        self._is_syncing = True
        try:
            # Get original dimensions
            w_l_orig, h_l_orig = p_l.width(), p_l.height()
            w_r_orig, h_r_orig = p_r.width(), p_r.height()

            # Get available viewport size for each panel
            viewport_l = self.left_pane.scroll_area.viewport()
            viewport_r = self.right_pane.scroll_area.viewport()
            vp_w_l, vp_h_l = viewport_l.width(), viewport_l.height()
            vp_w_r, vp_h_r = viewport_r.width(), viewport_r.height()

            # Determine the highest resolution image
            res_l = w_l_orig * h_l_orig
            res_r = w_r_orig * h_r_orig

            if res_l >= res_r:
                high_res_pane = self.left_pane
                low_res_pane = self.right_pane
                high_res_w, high_res_h = w_l_orig, h_l_orig
                low_res_w, low_res_h = w_r_orig, h_r_orig
                vp_w_high, vp_h_high = vp_w_l, vp_h_l
            else:
                high_res_pane = self.right_pane
                low_res_pane = self.left_pane
                high_res_w, high_res_h = w_r_orig, h_r_orig
                low_res_w, low_res_h = w_l_orig, h_l_orig
                vp_w_high, vp_h_high = vp_w_r, vp_h_r

            # Calculate zoom factor for high-res image to fit its panel
            zoom_high = 1.0
            if high_res_w > 0 and high_res_h > 0:
                zoom_high = min(vp_w_high / high_res_w, vp_h_high / high_res_h)

            high_res_pane.controller.zoom_factor = zoom_high
            high_res_pane.update_view(resize_win=False)

            # Calculate and apply zoom for low-res image relative to high-res
            zoom_low = 1.0
            if high_res_w > 0 and high_res_h > 0:
                relative_scale_factor = min(low_res_w / high_res_w,
                                            low_res_h / high_res_h)
                zoom_low = zoom_high * relative_scale_factor
            low_res_pane.controller.zoom_factor = zoom_low
            low_res_pane.update_view(resize_win=False)
        finally:
            self._is_syncing = False

    def wheelEvent(self, event):
        """
        Handles mouse wheel events for zooming.

        If the Control modifier is held and the visible tab is Side by Side,
        zooms the active image pane centered on the mouse cursor position.
        The Overlay tab handles its own wheel events inside the canvas.
        """
        if (event.modifiers() & Qt.ControlModifier
                and self.active_pane
                and self.main_tabs.currentIndex() == 0):
            # Calculate the focus point relative to the active pane.
            focus_pos = self.active_pane.mapFromGlobal(event.globalPosition().toPoint())
            if event.angleDelta().y() > 0:
                self.active_pane.zoom_manager.zoom(1.1, focus_point=focus_pos)
            else:
                self.active_pane.zoom_manager.zoom(0.9, focus_point=focus_pos)
            event.accept()
        else:
            super().wheelEvent(event)

    def _dialog_key_matches(self, event, action):
        """Checks whether a key event matches the configured dialog shortcut.

        The shortcut is read from the main window configuration (falling back
        to the defaults when no main window is present), so the dialog keys
        stay configurable through the "Configure keyboard shortcuts" dialog.

        Args:
            event (QKeyEvent): The key event to test.
            action (str): One of the keys in ``DIALOG_ACTIONS``.

        Returns:
            bool: ``True`` when the event's key and modifiers match the
            configured shortcut.
        """
        key, mods = self._dialog_shortcut(action)
        mods_mask = (Qt.ShiftModifier | Qt.ControlModifier
                     | Qt.AltModifier | Qt.MetaModifier)
        return (event.key() == key
                and event.modifiers() & mods_mask == mods)

    def _dialog_shortcut(self, action):
        """Returns the ``(key, modifiers)`` tuple configured for an action."""
        main_win = getattr(self, "main_win", None)
        getter = getattr(main_win, "get_dialog_shortcut", None)
        if getter is not None:
            return getter(action)
        return DEFAULT_DIALOG_SHORTCUTS.get(
            action, (Qt.Key_unknown, Qt.NoModifier))

    def _set_button_shortcut_tooltip(self, button, base_text, action):
        """Appends the configured shortcut to a button's tooltip.

        Args:
            button (QPushButton): The button whose tooltip is updated.
            base_text (str): The descriptive text shown before the shortcut.
            action (str): The dialog action whose shortcut is displayed.
        """
        key, mods = self._dialog_shortcut(action)
        try:
            mod_val = int(mods)
        except TypeError:
            mod_val = mods.value
        seq = QKeySequence(mod_val | key)
        shortcut_str = seq.toString(QKeySequence.NativeText)
        if shortcut_str:
            button.setToolTip(f"{base_text} ({shortcut_str})")
        else:
            button.setToolTip(base_text)

    def keyPressEvent(self, event):
        """
        Handles keyboard shortcuts for navigation and actions.

        Provides quick access to deletion (``dup_delete_left`` /
        ``dup_delete_right``), keep-both (``dup_keep_both``), keep-group
        (``dup_keep_group``), skip (``dup_skip``) and undo (``dup_undo``), as
        well as standard zoom controls
        (``dup_zoom_in``/``dup_zoom_out``/``dup_reset_zoom``). All of these
        keys are configurable through the "Configure keyboard shortcuts"
        dialog. ``Delete``/``Shift+Delete`` move the active pane's image to
        the trash or delete it permanently, reusing the global shortcuts.
        ``=`` is kept as a hard-coded alias of the zoom-in key.

        Args:
            event (QKeyEvent): The key event to handle.
        """
        key = event.key()
        if self._dialog_key_matches(event, "dup_delete_left"):
            self._delete_left()
            event.accept()
            return
        elif self._dialog_key_matches(event, "dup_delete_right"):
            self._delete_right()
            event.accept()
            return
        elif self._dialog_key_matches(event, "dup_keep_both"):
            if not self.review_mode:
                self._keep_both()
                event.accept()
            return
        elif self._dialog_key_matches(event, "dup_keep_group"):
            if not self.review_mode:
                self._keep_group()
                event.accept()
            return
        elif self._dialog_key_matches(event, "dup_skip"):
            self._skip()
            event.accept()
            return
        elif self._dialog_key_matches(event, "dup_undo"):
            self._undo_last_action()
            event.accept()
            return
        elif self._dialog_key_matches(event, "dup_toggle_fit"):
            if self.main_tabs.currentIndex() == 1:
                self.overlay_canvas.toggle_fit_actual()
            elif self.active_pane:
                self.active_pane.zoom_manager.toggle_fit_to_screen()
            event.accept()
            return
        elif self._dialog_key_matches(event, "dup_swap_layers"):
            if self.main_tabs.currentIndex() == 1:
                self._swap_overlay_layers()
            event.accept()
            return
        elif self._dialog_key_matches(event, "dup_link_panes"):
            if self.main_tabs.currentIndex() == 0 and self.btn_link_panes.isEnabled():
                self.btn_link_panes.click()
            event.accept()
            return
        elif self._dialog_key_matches(event, "dup_overwrite"):
            self._overwrite_selected()
            event.accept()
            return
        elif key == Qt.Key_Delete:
            if event.modifiers() & Qt.ShiftModifier:
                self._shortcut_delete()
            else:
                self._shortcut_trash()
            event.accept()
            return

        # In the Overlay tab the zoom shortcuts do not depend on a pane.
        if self.main_tabs.currentIndex() == 1:
            if self._dialog_key_matches(event, "dup_zoom_in") \
                    or key == Qt.Key_Equal:
                self.overlay_canvas.zoom_view(1.1)
            elif self._dialog_key_matches(event, "dup_zoom_out"):
                self.overlay_canvas.zoom_view(0.9)
            elif self._dialog_key_matches(event, "dup_reset_zoom"):
                self._on_overlay_reset()
            else:
                super().keyPressEvent(event)
            return

        if not self.active_pane:
            super().keyPressEvent(event)
            return

        if self._dialog_key_matches(event, "dup_zoom_in") \
                or key == Qt.Key_Equal:
            self.active_pane.zoom_manager.zoom(1.1)
        elif self._dialog_key_matches(event, "dup_zoom_out"):
            self.active_pane.zoom_manager.zoom(0.9)
        elif self._dialog_key_matches(event, "dup_reset_zoom"):
            self.active_pane.zoom_manager.zoom(reset=True)
        else:
            super().keyPressEvent(event)

    # --- Viewer API Implementation for ImagePane ---

    def set_active_pane(self, pane):
        """
        Sets the currently focused pane for synchronization reference.

        Args:
            pane (ImagePane): The pane that gained focus.
        """
        self.active_pane = pane
        self.update_highlight()

    def update_highlight(self):
        """Applies visual feedback (border) to the active pane."""
        for pw in [self.left_pane_widget, self.right_pane_widget]:
            pw.setStyleSheet("border: 2px solid #3498db;" if pw.pane == self.active_pane
                             else "border: 2px solid transparent;")

    def on_metadata_changed(self, path, metadata=None):
        """
        Updates labels when image metadata is modified.

        Args:
            path (str): The file path.
            metadata (dict, optional): The updated metadata.
        """
        # Find the widget displaying this path and update its labels
        for pw in [self.left_pane_widget, self.right_pane_widget]:
            if pw.pane.controller.get_current_path() == path:
                size_str = self._format_size(os.path.getsize(path))
                pw.size_lbl.setText(
                    i18nc("@label", "Size: %1", size_str))
                pw.res_lbl.setText(i18nc(
                    "@label",
                    "Resolution: %1x%2",
                    pw.pane.controller.pixmap_original.width(),
                    pw.pane.controller.pixmap_original.height()))

        if self.main_win:
            self.main_win.update_metadata_for_path(path, metadata)

    def on_controller_list_updated(self, index):
        """Required by ImagePane API, no-op in this dialog."""
        pass

    def update_view_for_pane(self, pane, resize_win=False):
        """
        Refreshes the canvas for a specific pane.

        Args:
            pane (ImagePane): The pane to update.
            resize_win (bool): Ignored in this context.
        """
        pixmap = pane.controller.get_display_pixmap()
        if pixmap.isNull():
            # Without an image the previous one must not stay on screen.
            pane.canvas.clear()
        else:
            pane.canvas.setPixmap(pixmap)
        pane.canvas.adjustSize()

    def load_and_fit_image_for_pane(self, pane, restore_config=None):
        """
        Loads and calculates initial zoom to fit the pane viewport.

        Args:
            pane (ImagePane): The target pane.
            restore_config (dict, optional): Unused here.
        """
        success, _ = pane.controller.load_image()
        if success:
            viewport = pane.scroll_area.viewport()
            w, h = viewport.width(), viewport.height()
            # If not yet laid out, defer to next event loop
            if w <= 1 or h <= 1:
                QTimer.singleShot(0, lambda: self.load_and_fit_image_for_pane(pane))
                return
            pane.zoom_manager.calculate_initial_zoom(w, h, True)
        self.update_view_for_pane(pane)

    def reset_inactivity_timer(self):
        """Required by ImagePane API, no-op in this dialog."""
        pass

    def sync_filmstrip_selection(self, index):
        """Required by ImagePane API, no-op in this dialog."""
        pass

    def _get_clicked_face_for_pane(self, pane, pos):
        """
        Returns the face region under the given canvas position, if any.

        Args:
            pane (ImagePane): The pane whose regions are inspected.
            pos (QPoint): Position in canvas coordinates.

        Returns:
            dict or None: The clicked face/pet region or ``None``.
        """
        if pane is None:
            return None
        for face in pane.controller.regions:
            rect = pane.canvas.map_from_source(face)
            if rect.contains(pos):
                return face
        return None

    @property
    def zoom_manager(self):
        """
        Zoom manager of the active pane (ImagePane API compatibility).

        Returns:
            ZoomManager or None: The active pane zoom manager.
        """
        pane = self.active_pane or self.left_pane
        return pane.zoom_manager if pane else None

    def _update_person_recognition_for_face(self, face_region, new_tag):
        """
        No-op implementation required by the FaceCanvas drawing flow.

        Person recognition is a viewer-level feature; the duplicate
        management dialog only displays and compares images.

        Args:
            face_region (dict): The face region data.
            new_tag (str): The name assigned to the face.
        """
        pass

    def rename_face(self, face):
        """Required by ImagePane API, no-op in this dialog."""
        pass

    def toggle_faces(self):
        """Required by the FaceCanvas API, no-op in this dialog."""
        pass

    def set_next_region_type(self, region_type):
        """
        Required by the FaceCanvas API, no-op in this dialog.

        Args:
            region_type (str): Region type identifier (e.g. "Face").
        """
        pass

    def toggle_fullscreen(self):
        """Required by ImagePane API, no-op in this dialog."""
        pass

    def _create_comparison_pane_widget(self):
        """
        Factory method to create a pane widget containing an ImagePane and
        metadata labels arranged below the image (size, resolution, filename,
        directory).
        """
        widget = QWidget()
        v_layout = QVBoxLayout(widget)
        v_layout.setContentsMargins(0, 0, 0, 0)
        v_layout.setSpacing(2)

        # Create ImagePane (image area at the top)
        pane = ImagePane(self, self.main_win.cache, [], 0, None, 0)
        pane.setContextMenuPolicy(Qt.CustomContextMenu)
        pane.controller.show_regions = False  # Disable showing and adding areas
        pane.customContextMenuRequested.connect(self._show_pane_context_menu)
        v_layout.addWidget(pane, 1)

        # Metadata labels below the image, above the directory path
        size_lbl = QLabel()
        size_lbl.setAlignment(Qt.AlignCenter)
        size_lbl.setStyleSheet("font-size: 11px; font-weight: bold; color: #aaa;")
        v_layout.addWidget(size_lbl)

        res_lbl = QLabel()
        res_lbl.setAlignment(Qt.AlignCenter)
        res_lbl.setStyleSheet("font-size: 11px; font-weight: bold; color: #aaa;")
        v_layout.addWidget(res_lbl)

        filename_lbl = MiddleElidedLabel()
        filename_lbl.setAlignment(Qt.AlignCenter)
        filename_lbl.setStyleSheet("font-size: 11px; font-weight: bold;")
        v_layout.addWidget(filename_lbl)

        dir_lbl = MiddleElidedLabel()
        dir_lbl.setAlignment(Qt.AlignCenter)
        dir_lbl.setStyleSheet("font-size: 9px; color: #888;")
        v_layout.addWidget(dir_lbl)

        # Attach references
        widget.pane = pane
        widget.size_lbl = size_lbl
        widget.res_lbl = res_lbl
        widget.filename_lbl = filename_lbl
        widget.dir_lbl = dir_lbl

        # Connect signals for synchronization
        pane.scrolled.connect(self._sync_scroll)
        pane.zoom_manager.zoomed.connect(self._sync_zoom)
        pane.activated.connect(self._on_pane_activated)
        return widget

    def _create_overlay_page(self):
        """
        Builds the Overlay page: mode tabs, alignment tools and the shared
        OverlayCanvas used by all overlay sub-modes.
        """
        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(4)

        # Controls bar
        controls_bar = QWidget()
        controls_layout = QHBoxLayout(controls_bar)
        controls_layout.setContentsMargins(0, 0, 0, 0)

        self.btn_overlay_swap = QPushButton(
            QIcon.fromTheme("object-flip-horizontal"),
            i18nc("@action:button", "Swap Layers"))
        self.btn_overlay_swap.clicked.connect(self._swap_overlay_layers)
        self._set_button_shortcut_tooltip(self.btn_overlay_swap,
                                          i18nc("@info:tooltip", "Swap which image acts as top and bottom layer"),
                                          "dup_swap_layers")
        controls_layout.addWidget(self.btn_overlay_swap)

        self.btn_overlay_reset = QPushButton(
            QIcon.fromTheme("view-restore"), i18nc("@action:button", "Reset View / Alignment"))
        self.btn_overlay_reset.clicked.connect(self._on_overlay_reset)
        self._set_button_shortcut_tooltip(self.btn_overlay_reset,
                                          i18nc("@info:tooltip", "Reset zoom and position of the top layer"),
                                          "dup_reset_zoom")
        controls_layout.addWidget(self.btn_overlay_reset)

        self.opacity_slider = QSlider(Qt.Horizontal)
        self.opacity_slider.setRange(0, 100)
        self.opacity_slider.setValue(50)
        self.opacity_slider.setFixedWidth(220)
        controls_layout.addWidget(self.opacity_slider)

        self.opacity_lbl = QLabel()
        self.opacity_lbl.setStyleSheet("color: #bbbbbb;")
        self.opacity_lbl.setText(
            i18nc("@label", "Top layer opacity: %1%", 50))
        controls_layout.addWidget(self.opacity_lbl)

        controls_layout.addStretch()

        # Secondary document-style tabs: only the tab bar is visible, the
        # canvas below is shared by all sub-modes.
        self.overlay_tabs = QTabWidget()
        self.overlay_tabs.setDocumentMode(True)
        self.overlay_tabs.addTab(QWidget(), i18nc("@title:tab", "Toggle"))
        self.overlay_tabs.addTab(QWidget(), i18nc("@title:tab", "Split"))
        self.overlay_tabs.addTab(QWidget(),
                                 i18nc("@title:tab", "Difference"))
        self.overlay_tabs.addTab(QWidget(), i18nc("@title:tab", "Opacity"))
        tab_bar_height = self.overlay_tabs.tabBar().sizeHint().height()
        self.overlay_tabs.setMaximumHeight(tab_bar_height + 2)

        self.overlay_canvas = OverlayCanvas()
        self.overlay_canvas.setToolTip(i18nc(
            "@info:tooltip",
            "Wheel/drag: both layers · Shift: top layer only · Ctrl: bottom layer only · Double click: fit / 1:1"))

        legend_layout = QHBoxLayout()
        self.overlay_legend_lbl = MiddleElidedLabel()
        self.overlay_legend_lbl.setAlignment(Qt.AlignCenter)
        self.overlay_bottom_legend_lbl = MiddleElidedLabel()
        self.overlay_bottom_legend_lbl.setAlignment(Qt.AlignCenter)
        legend_layout.addWidget(self.overlay_legend_lbl)
        legend_layout.addWidget(self.overlay_bottom_legend_lbl)

        page_layout.addWidget(controls_bar)
        page_layout.addWidget(self.overlay_tabs)
        page_layout.addWidget(self.overlay_canvas, 1)
        page_layout.addLayout(legend_layout)

        # Connections
        self.overlay_tabs.currentChanged.connect(self._on_overlay_tab_changed)
        self.overlay_canvas.layer_changed.connect(self._update_overlay_legend)
        self.opacity_slider.valueChanged.connect(self._on_opacity_changed)

        # The initial sub-tab is Toggle: hide the opacity controls right away,
        # otherwise they would be visible until the user changes sub-tab.
        self._update_overlay_controls(self.overlay_tabs.currentIndex())
        return page

    def _on_main_tab_changed(self, index):
        """
        Reacts to main tab switches, linking the Link Panes button state to
        the Side by Side tab and refreshing the newly shown view lazily.

        Args:
            index (int): The newly active main tab index (0 = Side by Side,
                1 = Overlay).
        """
        is_side = index == 0
        self.btn_link_panes.setEnabled(
            is_side and self._can_link and self._current_index() is not None)
        if is_side:
            self.panes_linked = self._user_link_preference and self._can_link
        else:
            self.panes_linked = False
        self.btn_link_panes.setChecked(self.panes_linked and is_side)
        self._refresh_active_view()

    def _on_overlay_tab_changed(self, index):
        """
        Reacts to overlay sub-tab switches: applies the new mode, shows the
        mode-specific controls and refreshes the canvas only if it is dirty.

        Args:
            index (int): The newly active overlay mode tab index.
        """
        self.overlay_canvas.set_mode(index)
        self._update_overlay_controls(index)
        self._update_overlay_legend()
        self._refresh_active_view()

    def _update_overlay_controls(self, index):
        """
        Shows or hides the mode-specific overlay controls.

        The opacity slider and its label are only visible in the Opacity
        sub-tab, and the Reset tooltip explains the mode-specific behaviour.

        Args:
            index (int): The active overlay mode tab index.
        """
        is_opacity = index == OverlayCanvas.MODE_OPACITY
        self.opacity_slider.setVisible(is_opacity)
        self.opacity_lbl.setVisible(is_opacity)

        if index == OverlayCanvas.MODE_SPLIT:
            tooltip = i18nc("@info:tooltip", "Reset zoom/position and center the splitter")
        elif index == OverlayCanvas.MODE_OPACITY:
            tooltip = i18nc("@info:tooltip", "Reset zoom/position and set opacity to 50%")
        else:
            tooltip = i18nc("@info:tooltip", "Reset zoom and position of the top layer")
        self._set_button_shortcut_tooltip(self.btn_overlay_reset, tooltip,
                                          "dup_reset_zoom")

    def _on_overlay_reset(self):
        """
        Resets the overlay view and the control of the active sub-mode.

        In Split the divider returns to the middle; in Opacity the slider
        returns to 50 %. In every mode the zoom and pan are reset as well.
        """
        self.overlay_canvas.reset_view()
        if self.overlay_tabs.currentIndex() == OverlayCanvas.MODE_SPLIT:
            self.overlay_canvas.reset_split()
        elif self.overlay_tabs.currentIndex() == OverlayCanvas.MODE_OPACITY:
            self.opacity_slider.setValue(50)

    def _reset_overlay_controls(self):
        """
        Resets the overlay control widgets when the image pair changes.

        The canvas itself is reset lazily by ``set_pixmaps`` when the Overlay
        tab is visible; here only the dialog-owned widgets are restored.
        """
        self.opacity_slider.blockSignals(True)
        self.opacity_slider.setValue(50)
        self.opacity_slider.blockSignals(False)
        self.opacity_lbl.setText(
            i18nc("@label", "Top layer opacity: %1%", 50))

    def _refresh_active_view(self):
        """
        Refreshes only the currently visible view, honoring lazy updates.

        Hidden views keep their in-memory cache (the loaded Controller
        pixmaps) and are only updated when their tab becomes active again.
        """
        if self.main_tabs.currentIndex() == 1 and self._dirty["overlay"]:
            if self.current_dup_pair is None:
                self.overlay_canvas.set_pixmaps(None, None)
            else:
                self.overlay_canvas.set_pixmaps(
                    self.left_pane.controller.pixmap_original,
                    self.right_pane.controller.pixmap_original)
            self.overlay_canvas.set_mode(self.overlay_tabs.currentIndex())
            self.overlay_canvas.set_opacity(self.opacity_slider.value())
            self._update_overlay_legend()
            self._dirty["overlay"] = False
        elif self.main_tabs.currentIndex() == 0 and self._dirty["side"]:
            self._apply_linked_scaling()
            self._dirty["side"] = False

    def _apply_comparison_colors(self):
        """
        Colors the size and resolution labels independently to indicate which
        side wins each comparison (green for best, red for worst, neutral
        grey for ties).
        """
        neutral = "#aaa"
        green = "#2ecc71"
        red = "#e74c3c"

        def style(color):
            """Returns a stylesheet string with the given label color."""
            return f"font-weight: bold; color: {color};"

        p_l = self.left_pane.controller.pixmap_original
        p_r = self.right_pane.controller.pixmap_original
        if p_l.isNull() or p_r.isNull():
            self.left_pane_widget.size_lbl.setStyleSheet(style(neutral))
            self.left_pane_widget.res_lbl.setStyleSheet(style(neutral))
            self.right_pane_widget.size_lbl.setStyleSheet(style(neutral))
            self.right_pane_widget.res_lbl.setStyleSheet(style(neutral))
            return

        res_l = p_l.width() * p_l.height()
        res_r = p_r.width() * p_r.height()
        if res_l > res_r:
            self.left_pane_widget.res_lbl.setStyleSheet(style(green))
            self.right_pane_widget.res_lbl.setStyleSheet(style(red))
        elif res_r > res_l:
            self.right_pane_widget.res_lbl.setStyleSheet(style(green))
            self.left_pane_widget.res_lbl.setStyleSheet(style(red))
        else:
            self.left_pane_widget.res_lbl.setStyleSheet(style(neutral))
            self.right_pane_widget.res_lbl.setStyleSheet(style(neutral))

        try:
            size_l = os.path.getsize(self.left_pane.controller.get_current_path())
            size_r = os.path.getsize(self.right_pane.controller.get_current_path())
        except (OSError, AttributeError):
            size_l = size_r = 0
        if size_l > size_r:
            self.left_pane_widget.size_lbl.setStyleSheet(style(green))
            self.right_pane_widget.size_lbl.setStyleSheet(style(red))
        elif size_r > size_l:
            self.right_pane_widget.size_lbl.setStyleSheet(style(green))
            self.left_pane_widget.size_lbl.setStyleSheet(style(red))
        else:
            self.left_pane_widget.size_lbl.setStyleSheet(style(neutral))
            self.right_pane_widget.size_lbl.setStyleSheet(style(neutral))

    def _swap_overlay_layers(self):
        """Swaps the overlay layers; the legend updates via layer_changed."""
        self.overlay_canvas.swap_layers()

    def _on_opacity_changed(self, value):
        """
        Applies a new top-layer opacity from the slider to the canvas.

        Args:
            value (int): The new opacity value in the 0-100 range.
        """
        self.opacity_lbl.setText(
            i18nc("@label", "Top layer opacity: %1%", value))
        self.overlay_canvas.set_opacity(value)

    def _update_overlay_legend(self):
        """
        Refreshes the overlay legend with the current top and bottom layers.

        In Toggle mode the visible layer is highlighted; after a swap the
        names follow the swapped roles. Without a pair it is empty.
        """
        if self.current_dup_pair is None:
            for label in (self.overlay_legend_lbl,
                          self.overlay_bottom_legend_lbl):
                label.setText("")
                label.setToolTip("")
            return

        left_path = self.left_pane.controller.get_current_path()
        right_path = self.right_pane.controller.get_current_path()
        left_name = os.path.basename(left_path) if left_path else "N/A"
        right_name = os.path.basename(right_path) if right_path else "N/A"

        swapped = self.overlay_canvas.is_swapped
        top_name, bottom_name = (right_name, left_name) if swapped else \
            (left_name, right_name)

        active_name = top_name if self.overlay_canvas.shows_top else bottom_name
        is_toggle = (self.overlay_tabs.currentIndex()
                     == OverlayCanvas.MODE_TOGGLE)
        plain = "color: #888;"
        highlighted = "color: #e8e8e8; font-weight: bold;"

        top_style = highlighted if (is_toggle and active_name == top_name) \
            else plain
        bottom_style = highlighted if (is_toggle and active_name == bottom_name) \
            else plain
        marker = "▶ " if is_toggle else ""

        self.overlay_legend_lbl.setText(
            marker + i18nc("@label", "Top: %1", top_name))
        self.overlay_legend_lbl.setStyleSheet(f"font-size: 10px; {top_style}")
        self.overlay_legend_lbl.setToolTip(top_name)
        self.overlay_bottom_legend_lbl.setText(
            marker + i18nc("@label", "Bottom: %1", bottom_name))
        self.overlay_bottom_legend_lbl.setStyleSheet(
            f"font-size: 10px; {bottom_style}")
        self.overlay_bottom_legend_lbl.setToolTip(bottom_name)

    def _populate_list(self):
        """Fills the table widget with the list of duplicate results."""
        self.table_widget.setSortingEnabled(False)
        self.table_widget.blockSignals(True)
        # No repaint per inserted row, and all rows allocated at once
        self.table_widget.setUpdatesEnabled(False)
        self.table_widget.setRowCount(0)
        self.table_widget.setRowCount(len(self.duplicates))
        if self.review_mode:
            self._group_ids, self._group_info = [], {}
        else:
            self._group_ids, self._group_info = group_pairs(
                self.duplicates, self._max_group_size())
        group_count = len(self._group_info)
        for i, dup in enumerate(self.duplicates):
            name1 = os.path.basename(dup.path1)
            name2 = os.path.basename(dup.path2)

            row = i

            if self.review_mode:
                # Column 0: Ignored Date
                ts = dup.timestamp if hasattr(dup, 'timestamp') and dup.timestamp else 0
                date_str = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") \
                    if ts else "-"
                date_item = QTableWidgetItem(date_str)
                # Store original index here for _load_pair
                date_item.setData(Qt.UserRole, i)
                date_item.setTextAlignment(Qt.AlignCenter)
                self.table_widget.setItem(row, 0, date_item)
                col_offset = 1
            else:
                col_offset = 1

            if not self.review_mode:
                # Column 0 (normal mode): detection type with a numeric sort
                # key so the table is ordered by confidence, not by text.
                # Primary sort: group rank (best group first), then the
                # detection confidence inside the group.
                group_id = self._group_ids[i]
                type_item = SortKeyItem(self._type_text(dup))
                type_item.setData(
                    SORT_KEY_ROLE,
                    (group_count - group_id + 1) * GROUP_SORT_WEIGHT
                    + duplicate_sort_key(dup))
                type_item.setData(Qt.UserRole, i)
                type_item.setTextAlignment(Qt.AlignCenter)
                type_color = self._type_color(dup)
                if type_color:
                    type_item.setForeground(QBrush(QColor(type_color)))
                self.table_widget.setItem(row, 0, type_item)

            # Similarity column (DisplayRole with int for numerical sorting,
            # plus a color that mirrors the similarity badge).
            sim_item = QTableWidgetItem()
            sim_item.setData(Qt.DisplayRole, dup.similarity
                             if dup.similarity is not None else 0)
            sim_item.setTextAlignment(Qt.AlignCenter)
            sim_color = self._similarity_color(dup.similarity)
            if sim_color:
                sim_item.setForeground(QBrush(QColor(sim_color)))
            if self.review_mode:
                sim_item.setData(Qt.UserRole, i)
            self.table_widget.setItem(row, col_offset, sim_item)

            # AI similarity column (normal mode only).
            if not self.review_mode:
                ai_item = QTableWidgetItem()
                ai_item.setData(
                    Qt.DisplayRole,
                    dup.ai_similarity if dup.ai_similarity is not None else -1)
                ai_item.setText(
                    str(dup.ai_similarity) if dup.ai_similarity is not None
                    else i18nc("@label", "—"))
                ai_item.setTextAlignment(Qt.AlignCenter)
                ai_color = self._ai_similarity_color(dup.ai_similarity)
                if ai_color:
                    ai_item.setForeground(QBrush(QColor(ai_color)))
                self.table_widget.setItem(row, col_offset + 1, ai_item)
                self.table_widget.setItem(
                    row, col_offset + 2, self._group_item(group_id))

            # Last column: File names
            names_item = QTableWidgetItem(f"{name1} ↔ {name2}")
            if self.review_mode:
                self.table_widget.setItem(row, col_offset + 1, names_item)
            else:
                self.table_widget.setItem(row, col_offset + 3, names_item)

        # Apply the current filter, then sort by detection confidence.
        self._apply_filter_row_visibility()
        self.table_widget.blockSignals(False)
        self.table_widget.setSortingEnabled(True)
        self.table_widget.setUpdatesEnabled(True)
        self.table_widget.sortItems(0, Qt.DescendingOrder)

        # Keep a visible row selected (matches the previous startup behavior).
        for r in range(self.table_widget.rowCount()):
            if not self.table_widget.isRowHidden(r):
                self.table_widget.setCurrentCell(r, 0)
                break

    def _type_text(self, dup):
        """
        Returns the localized label for the detection method of a pair.

        Args:
            dup (DuplicateResult): The result record.

        Returns:
            str: Translated "Both", "Duplicate" or "Similar" label.
        """
        method = getattr(dup, 'method', DUPLICATE_METHOD_HASH)
        if method == DUPLICATE_METHOD_BOTH:
            return i18nc("@label", "Both")
        if method == DUPLICATE_METHOD_AI:
            return i18nc("@label", "Similar")
        return i18nc("@label", "Duplicate")

    def _type_color(self, dup):
        """
        Returns the color used by the detection type column of a pair.

        Args:
            dup (DuplicateResult): The result record.

        Returns:
            str: Hex color, or None to keep the default color.
        """
        method = getattr(dup, 'method', DUPLICATE_METHOD_HASH)
        if method == DUPLICATE_METHOD_BOTH:
            return "#2ecc71"
        if method == DUPLICATE_METHOD_AI:
            return "#3498db"
        return "#f39c12"

    @staticmethod
    def _ai_similarity_color(ai_similarity):
        """
        Maps an AI similarity percentage to the color of the AI % column.

        The AI scale is independent from the hash scale: 95 %+ is green, the
        default configured band is blue and anything below 90 % is gray.

        Args:
            ai_similarity (float or None): The FAISS cosine similarity.

        Returns:
            str or None: Hex color string, or None when similarity is None.
        """
        if ai_similarity is None:
            return None
        if ai_similarity >= 95:
            return "#2ecc71"
        if ai_similarity >= 90:
            return "#3498db"
        return "#7f8c8d"

    def _on_filter_changed(self, index):
        """
        Filters the visible rows by detection method.

        Args:
            index (int): Index of the selected filter entry (0=all,
                1=hash, 2=ai, 3=both).
        """
        self._apply_filter_row_visibility()
        self._select_visible_row(0)

    def _select_visible_row(self, row):
        """
        Selects the first visible row from ``row`` on, or the last visible one.

        Without visible rows nothing is selected and the comparison is cleared.

        Args:
            row (int): The preferred row.
        """
        visible = [r for r in range(self.table_widget.rowCount())
                   if not self.table_widget.isRowHidden(r)]
        if visible:
            new_row = next((r for r in visible if r >= row), visible[-1])
            self.table_widget.selectRow(new_row)
            self.table_widget.setCurrentCell(new_row, 0)
        else:
            # The window stays open, so the last action can still be undone.
            self.table_widget.setCurrentCell(-1, -1)
            self._show_empty_state()

    def _apply_filter_row_visibility(self):
        """Shows or hides each row depending on the active filter."""
        if self.review_mode:
            self.counter_lbl.setText(str(len(self.duplicates)))
            return
        filter_index = self.filter_combo.currentIndex()
        visible = 0
        for r in range(self.table_widget.rowCount()):
            item = self.table_widget.item(r, 0)
            original_index = item.data(Qt.UserRole) if item else None
            show = True
            if original_index is not None and filter_index > 0:
                dup = self.duplicates[original_index]
                method = getattr(dup, 'method', DUPLICATE_METHOD_HASH)
                if filter_index == 1:
                    show = method == DUPLICATE_METHOD_HASH
                elif filter_index == 2:
                    show = method == DUPLICATE_METHOD_AI
                elif filter_index == 3:
                    show = method == DUPLICATE_METHOD_BOTH
            self.table_widget.setRowHidden(r, not show)
            if show:
                visible += 1
        self.counter_lbl.setText(str(visible))

    def _on_cell_changed(self, row, col, prev_row, prev_col):
        """Slot triggered when the selected row in the pairs table changes."""
        if row >= 0:
            self._load_pair(row)
        self._update_action_buttons()
        self._update_keep_group_button()

    @staticmethod
    def _similarity_color(similarity):
        """
        Maps a similarity percentage to the color used in the % column.

        Exact duplicates are green, matches below 80 % are red, anything in
        between is amber, and unknown values keep the default color.

        Args:
            similarity (float or None): The similarity percentage.

        Returns:
            str or None: Hex color string, or None when similarity is None.
        """
        if similarity is None:
            return None
        if similarity == 100:
            return "#2ecc71"
        if similarity < 80:
            return "#e74c3c"
        return "#f39c12"

    def _load_pair(self, row):
        """
        Loads the duplicate pair corresponding to the specified table row.
        """
        if row < 0 or row >= self.table_widget.rowCount():
            return

        # Get the real index of the duplicates list stored in the UserRole of
        # the item. In normal mode the primary column is the detection type;
        # in review mode it is the ignored date.
        item = self.table_widget.item(row, 0)
        if not item:
            return
        original_index = item.data(Qt.UserRole)
        dup = self.duplicates[original_index]
        self.current_dup_pair = dup  # Store the original pair

        # Similar images (AI only) may look alike but differ in content, so
        # the "overwrite" action is only offered for duplicates.
        # NOTE: testing not disable option on similar images.
        # if getattr(self, 'btn_overwrite', None) is not None:
        #     method = getattr(dup, 'method', DUPLICATE_METHOD_HASH)
        #     if method == DUPLICATE_METHOD_AI:
        #         self.btn_overwrite.setEnabled(False)
        #         self.btn_overwrite.setToolTip(
        #             i18nc("@info:tooltip",
        #                   "Overwrite is only available for duplicates (hash % is present). "
        #                   "Similar images may differ."))
        #     else:
        #         self.btn_overwrite.setEnabled(True)
        #         self._set_button_shortcut_tooltip(
        #             self.btn_overwrite,
        #             i18nc("@info:tooltip",
        #                   "Rename the selected image to the name of the other one, replacing it"),
        #             "dup_overwrite")

        # Reset all overlay controls before loading the new pair.
        self._reset_overlay_controls()

        # Get paths and their components
        path_left = dup.path1
        path_right = dup.path2

        filename_left = os.path.basename(path_left)
        dir_left = os.path.dirname(path_left)
        filename_right = os.path.basename(path_right)
        dir_right = os.path.dirname(path_right)

        # Determine colors for comparison
        green_color = "#2ecc71"  # Green for match
        red_color = "#e74c3c"    # Red for mismatch

        filename_color = green_color if filename_left == filename_right else red_color
        dir_color = green_color if dir_left == dir_right else red_color

        # Determine which path goes to which pane based on mtime
        mtime1 = os.path.getmtime(path_left) if os.path.exists(path_left) else 0
        mtime2 = os.path.getmtime(path_right) if os.path.exists(path_right) else 0

        # Recent image to the left, older to the right
        if mtime1 >= mtime2:
            dis_l = self._set_pane_data(
                self.left_pane_widget, path_left, filename_color,
                dir_color, filename_left, dir_left)
            dis_r = self._set_pane_data(
                self.right_pane_widget, path_right, filename_color,
                dir_color, filename_right, dir_right)
        else:
            dis_l = self._set_pane_data(
                self.left_pane_widget, path_right, filename_color,
                dir_color, filename_right, dir_right)
            dis_r = self._set_pane_data(
                self.right_pane_widget, path_left, filename_color,
                dir_color, filename_left, dir_left)

        can_link = not (dis_l or dis_r)
        self._can_link = can_link
        self.panes_linked = self._user_link_preference and can_link
        self.btn_link_panes.setEnabled(
            can_link and self.main_tabs.currentIndex() == 0)
        self.btn_link_panes.setChecked(
            self.panes_linked and self.main_tabs.currentIndex() == 0)

        self._apply_comparison_colors()

        # Mark both views dirty and refresh only the active one (lazy update)
        self._dirty["side"] = True
        self._dirty["overlay"] = True
        self._refresh_active_view()

    def _set_pane_data(self, pane_widget, path, filename_color, dir_color,
                       filename_text, dir_text) -> bool:
        """
        Updates an ImagePane and its labels with file data.

        Args:
            pane_widget (QWidget): The container widget for the pane.
            path (str): File path to load.
            filename_color (str): Hex color for filename label.
            dir_color (str): Hex color for directory label.
            filename_text (str): Name to display.
            dir_text (str): Directory path to display.

        Returns:
            bool: True if linked scaling should be disabled (e.g., animation).
        """
        pane = pane_widget.pane
        size_lbl = pane_widget.size_lbl
        res_lbl = pane_widget.res_lbl
        filename_lbl = pane_widget.filename_lbl
        dir_lbl = pane_widget.dir_lbl

        if not os.path.exists(path):
            size_lbl.setText(i18nc("@info", "File not found"))
            res_lbl.setText(i18nc("@label not available", "N/A"))
            pane.controller.update_list([], 0)  # Clear pane
            pane.controller.load_image()
            filename_lbl.setText(i18nc("@label not available", "N/A"))
            filename_lbl.setToolTip("")
            dir_lbl.setText(i18nc("@label not available", "N/A"))
            return True

        # Load image into pane's controller FIRST to get accurate pixmap state
        pane.controller.update_list([path], 0)
        pane.controller.load_image()

        # Metadata
        size_bytes = os.path.getsize(path)
        size_str = self._format_size(size_bytes)

        # Detection of animated images or invalid resolutions
        reader = QImageReader(path)
        is_animated = reader.supportsAnimation() and reader.imageCount() > 1
        is_invalid = (pane.controller.pixmap_original.isNull() or
                      not pane.controller.pixmap_original.size().isValid())
        disable_linking = is_animated or is_invalid

        # Update size and resolution labels independently
        size_lbl.setText(i18nc("@label", "Size: %1", size_str))
        pixmap = pane.controller.pixmap_original
        if not pixmap.isNull():
            res_lbl.setText(i18nc("@label", "Resolution: %1x%2", pixmap.width(), pixmap.height()))
        else:
            res_lbl.setText(i18nc("@label not available", "N/A"))

        filename_lbl.setText(filename_text)
        filename_lbl.setToolTip(filename_text)
        filename_lbl.setStyleSheet(
            f"font-size: 11px; font-weight: bold; color: {filename_color};")
        dir_lbl.setText(dir_text)
        dir_lbl.setStyleSheet(f"font-size: 9px; color: {dir_color};")
        return disable_linking

    def _show_pane_context_menu(self, pos):
        """
        Displays a context menu for the pane that requested it.

        Args:
            pos (QPoint): Local coordinates of the request.
        """
        pane = self.sender()
        path = pane.controller.get_current_path()
        if not path or not os.path.exists(path):
            return

        menu = QMenu(self)

        action_view = menu.addAction(
            QIcon.fromTheme("image-x-generic"), i18nc("@action:inmenu", "View"))
        action_view.triggered.connect(
            lambda: self.main_win.open_viewer_for_path(path))
        menu.addSeparator()

        # Open with...
        open_menu = menu.addMenu(
            QIcon.fromTheme("document-open"), i18nc("@title:menu", "Open"))
        self.main_win.populate_open_with_submenu(open_menu, path)

        # Open location with the main application
        action_open_bagheeraview = menu.addAction(
            QIcon.fromTheme("system-run"),
            i18nc("@action:inmenu", "Open location with BagheeraView"))
        action_open_bagheeraview.triggered.connect(
            lambda: self._open_location_in_bagheeraview(path))

        # Open location with Dolphin
        action_open_default_app = menu.addAction(
            QIcon.fromTheme("system-run"),
            i18nc("@action:inmenu", "Open location with Dolphin"))
        # action_open_default_app.triggered.connect(
        #     lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path))))
        action_open_default_app.triggered.connect(
            lambda: subprocess.Popen(['dolphin', '--select', path])
            if os.path.isfile(path)
            else QDesktopServices.openUrl(
                QUrl.fromLocalFile(
                    path if os.path.isdir(path) else os.path.dirname(path)
                )
            )
        )

        menu.addSeparator()

        # Clipboard
        clip_menu = menu.addMenu(
            QIcon.fromTheme("edit-copy"), i18nc("@title:menu", "Clipboard"))

        action_copy_image = clip_menu.addAction(
            QIcon.fromTheme("image-x-generic"), i18nc("@action:inmenu", "Copy Image to Clipboard"))
        action_copy_image.triggered.connect(
            lambda: QApplication.clipboard().setImage(QImage(path)))

        action_copy_path = clip_menu.addAction(
            QIcon.fromTheme("document-properties"), i18nc("@action:inmenu", "Copy File Path"))
        action_copy_path.triggered.connect(
            lambda: QApplication.clipboard().setText(path))

        menu.addSeparator()

        # Trash / Delete
        action_trash = menu.addAction(
            QIcon.fromTheme("user-trash"),
            self._menu_text(i18nc("@action:inmenu", "Move to Trash"), "move_to_trash"))
        action_trash.triggered.connect(
            lambda: self._handle_action(delete_path=path, permanent=False))

        action_delete = menu.addAction(
            QIcon.fromTheme("edit-delete"),
            self._menu_text(i18nc("@action:inmenu", "Delete"), "delete_permanently"))
        action_delete.triggered.connect(
            lambda: self._handle_permanent_delete(path))

        menu.addSeparator()

        # Properties
        action_props = menu.addAction(
            QIcon.fromTheme("document-properties"),
            i18nc("@action:inmenu", "Properties"))
        action_props.triggered.connect(
            lambda: self._show_properties(path, pane))

        menu.exec(pane.mapToGlobal(pos))
        menu.deleteLater()

    def _menu_text(self, base_text, action=None):
        """
        Appends the keyboard shortcut assigned to ``action`` to ``base_text``.

        Args:
            base_text (str): Original action text.
            action (str, optional): Action name whose shortcut is displayed,
                if one is configured.

        Returns:
            str: The text with the shortcut hint appended (``\\t<shortcut>``)
            when a shortcut is available.
        """
        key_combo = self._menu_action_shortcuts.get(action) if action else None
        if key_combo is None:
            return base_text
        key, mods = key_combo
        try:
            mod_val = int(mods)
        except TypeError:
            mod_val = mods.value
        seq = QKeySequence(mod_val | key)
        shortcut_str = seq.toString(QKeySequence.NativeText)
        return f"{base_text}\t{shortcut_str}" if shortcut_str else base_text

    def _setup_dialog_shortcuts(self):
        """
        Registers the shortcuts handled exclusively by this dialog.

        Window-scoped shortcuts stay active when a child widget consumes key
        events or no image pane currently has focus.
        """
        self._menu_action_shortcuts = {}
        controller = getattr(self.main_win, "shortcut_controller", None)
        if controller is not None:
            for action in ("move_to_trash", "delete_permanently"):
                key_combo = getattr(
                    controller, "action_to_shortcut", {}).get(action)
                if key_combo is not None:
                    self._menu_action_shortcuts[action] = key_combo

        self._shortcut_objects = []
        handlers = {
            "dup_delete_left": self._delete_left,
            "dup_delete_right": self._delete_right,
            "dup_keep_both": self._keep_both,
            "dup_keep_group": self._keep_group,
            "dup_skip": self._skip,
            "dup_undo": self._undo_last_action,
            "dup_zoom_in": self._shortcut_zoom_in,
            "dup_zoom_out": self._shortcut_zoom_out,
            "dup_reset_zoom": self._shortcut_reset_zoom,
            "dup_toggle_fit": self._shortcut_toggle_fit,
            "dup_swap_layers": self._shortcut_swap_layers,
            "dup_link_panes": self._shortcut_link_panes,
            "dup_overwrite": self._overwrite_selected,
            "move_to_trash": self._shortcut_trash,
            "delete_permanently": self._shortcut_delete,
        }
        for action, handler in handlers.items():
            if action in ("dup_keep_both", "dup_keep_group") \
                    and self.review_mode:
                continue
            key_combo = (self._dialog_shortcut(action)
                         if action.startswith("dup_")
                         else self._menu_action_shortcuts.get(action))
            if key_combo is None:
                continue
            key, mods = key_combo
            if key == Qt.Key_unknown:
                continue
            try:
                mod_val = int(mods)
            except TypeError:
                mod_val = mods.value
            shortcut = QShortcut(
                QKeySequence(mod_val | key), self)
            shortcut.setContext(Qt.WindowShortcut)
            shortcut.activated.connect(handler)
            self._shortcut_objects.append(shortcut)

        # Tab toggles the shown layer while the Overlay Toggle mode is active.
        self._tab_shortcut = QShortcut(QKeySequence(Qt.Key_Tab), self)
        self._tab_shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        self._tab_shortcut.activated.connect(self._on_toggle_shortcut)
        self._shortcut_objects.append(self._tab_shortcut)

    def _shortcut_zoom_in(self):
        """Zooms the active comparison view in."""
        if self.main_tabs.currentIndex() == 1:
            self.overlay_canvas.zoom_view(1.1)
        elif self.active_pane:
            self.active_pane.zoom_manager.zoom(1.1)

    def _shortcut_zoom_out(self):
        """Zooms the active comparison view out."""
        if self.main_tabs.currentIndex() == 1:
            self.overlay_canvas.zoom_view(0.9)
        elif self.active_pane:
            self.active_pane.zoom_manager.zoom(0.9)

    def _shortcut_reset_zoom(self):
        """Resets zoom on the active comparison view."""
        if self.main_tabs.currentIndex() == 1:
            self._on_overlay_reset()
        elif self.active_pane:
            self.active_pane.zoom_manager.zoom(reset=True)

    def _shortcut_toggle_fit(self):
        """Toggles fit-to-screen for the active comparison view."""
        if self.main_tabs.currentIndex() == 1:
            self.overlay_canvas.toggle_fit_actual()
        elif self.active_pane:
            self.active_pane.zoom_manager.toggle_fit_to_screen()

    def _shortcut_swap_layers(self):
        """Swaps overlay layers when the overlay tab is active."""
        if self.main_tabs.currentIndex() == 1:
            self._swap_overlay_layers()

    def _shortcut_link_panes(self):
        """Toggles pane linking when the side-by-side tab is active."""
        if self.main_tabs.currentIndex() == 0 and self.btn_link_panes.isEnabled():
            self.btn_link_panes.click()

    def _on_toggle_shortcut(self):
        """
        Toggles the overlay layer only when the Overlay Toggle mode is active.

        Kept as a no-op in any other context so Tab keeps its normal focus
        traversal behaviour outside the dedicated Toggle sub-mode.
        """
        if (self.main_tabs.currentIndex() == 1
                and self.overlay_tabs.currentIndex() == OverlayCanvas.MODE_TOGGLE):
            self.overlay_canvas.toggle_layer()

    def _shown_pane(self):
        """
        Returns the pane of the image the keys act on.

        The Toggle mode of the overlay shows one image at a time, which may
        not be the one of the active pane.

        Returns:
            ImagePane or None: The pane, if there is any.
        """
        if (self.main_tabs.currentIndex() == 1
                and self.overlay_tabs.currentIndex() == OverlayCanvas.MODE_TOGGLE):
            shows_left = \
                self.overlay_canvas.shows_top != self.overlay_canvas.is_swapped
            return self.left_pane if shows_left else self.right_pane
        return self.active_pane or self.left_pane

    def _active_pane_path(self):
        """
        Returns the path of the image the keys act on, if any.

        Returns:
            str or None: The path of the image.
        """
        pane = self._shown_pane()
        if pane is None:
            return None
        return pane.controller.get_current_path()

    def _shortcut_trash(self):
        """Moves the image the keys act on to the trash."""
        path = self._active_pane_path()
        if path:
            self._handle_action(delete_path=path, permanent=False)

    def _shortcut_delete(self):
        """Permanently deletes the image the keys act on."""
        path = self._active_pane_path()
        if path:
            self._handle_permanent_delete(path)

    def _open_location_in_bagheeraview(self, path):
        """
        Opens the folder containing the given file in the main window and
        positions the thumbnail grid on that image.

        Args:
            path (str): Path of the file whose location is opened.
        """
        self.main_win.locate_path_in_view(path)

    def _handle_permanent_delete(self, path):
        """
        Prompts for and executes permanent deletion of a file.

        Args:
            path (str): File path to delete.
        """
        confirm = QMessageBox(self)
        confirm.setIcon(QMessageBox.Warning)
        confirm.setText(i18nc("@info", "Do you want to permanently delete this image?"))
        confirm.setInformativeText(
            i18nc("@info", "File: %1\n\nThis action CANNOT be undone.", os.path.basename(path)))
        confirm.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        confirm.setDefaultButton(QMessageBox.No)
        if confirm.exec() == QMessageBox.Yes:
            self._handle_action(delete_path=path, permanent=True)

    def _show_properties(self, path, pane):
        """
        Shows the file properties dialog for a pane's image.

        Args:
            path (str): File path.
            pane (ImagePane): The pane containing the image.
        """
        tags = pane.controller._current_tags
        rating = pane.controller._current_rating
        dlg = PropertiesDialog(
            path, initial_tags=tags, initial_rating=rating, parent=self)
        dlg.exec()

    def _on_pane_activated(self):
        """
        Handles pane activation to synchronize viewing state if linked.

        Ensures that the activated pane becomes the leader for synchronization.
        """
        # When a pane is activated, ensure its zoom/scroll is the reference for linking
        if self.panes_linked and self.main_tabs.currentIndex() == 0:
            active_pane = self.sender()  # The pane that emitted activated signal
            other_pane = self.left_pane \
                if active_pane == self.right_pane else self.right_pane
            self._sync_zoom(active_pane.controller.zoom_factor, source_pane=active_pane)
            # Need to get scroll position from active_pane and apply to other
            h_bar = active_pane.scroll_area.horizontalScrollBar()
            v_bar = active_pane.scroll_area.verticalScrollBar()
            x_pct = h_bar.value() / h_bar.maximum() if h_bar.maximum() > 0 else 0
            y_pct = v_bar.value() / v_bar.maximum() if v_bar.maximum() > 0 else 0
            other_pane.set_scroll_relative(x_pct, y_pct)

    def _sync_scroll(self, x_pct, y_pct):
        """
        Synchronizes scroll position between panes if linked.

        Args:
            x_pct (float): Horizontal scroll percentage.
            y_pct (float): Vertical scroll percentage.
        """
        if not self.panes_linked or self.main_tabs.currentIndex() != 0:
            return
        source_pane = self.sender()
        if source_pane == self.left_pane:
            self.right_pane.set_scroll_relative(x_pct, y_pct)
        elif source_pane == self.right_pane:
            self.left_pane.set_scroll_relative(x_pct, y_pct)

    def _sync_zoom(self, factor, source_pane=None):
        """
        Synchronizes zoom factor between panes if linked.

        Args:
            factor (float): New zoom factor.
            source_pane (ImagePane, optional): The leader pane.
        """
        if not self.panes_linked or self._is_syncing \
                or self.main_tabs.currentIndex() != 0:
            return
        if source_pane is None:
            # Emitter is ZoomManager, its parent is ImagePane
            sender = self.sender()
            source_pane = sender.parent() if sender else None

        if not source_pane:
            return

        # Ensure both images are loaded before syncing zoom
        if self.left_pane.controller.pixmap_original.isNull() or \
           self.right_pane.controller.pixmap_original.isNull():
            return

        self._is_syncing = True
        try:
            p_l = self.left_pane.controller.pixmap_original
            p_r = self.right_pane.controller.pixmap_original

            w_l_orig, h_l_orig = p_l.width(), p_l.height()
            w_r_orig, h_r_orig = p_r.width(), p_r.height()

            if w_l_orig == 0 or h_l_orig == 0 or w_r_orig == 0 or h_r_orig == 0:
                return  # Avoid division by zero

            # Calculate original size relationship.
            # Use ratio of "master" (high-res) to "slave" (low-res)
            # to maintain relative size.
            res_l = w_l_orig * h_l_orig
            res_r = w_r_orig * h_r_orig

            if res_l >= res_r:  # Left is same or higher resolution
                high_res_w, high_res_h = w_l_orig, h_l_orig
                low_res_w, low_res_h = w_r_orig, h_r_orig
                high_res_pane = self.left_pane
                low_res_pane = self.right_pane
            else:  # Right is higher resolution
                high_res_w, high_res_h = w_r_orig, h_r_orig
                low_res_w, low_res_h = w_l_orig, h_l_orig
                high_res_pane = self.right_pane
                low_res_pane = self.left_pane

            # 'factor' is the new zoom factor of the source panel.
            # Apply this to the high-res panel, then calculate low-res zoom.
            if source_pane == high_res_pane:
                low_res_pane.controller.zoom_factor = factor * min(
                    low_res_w / high_res_w, low_res_h / high_res_h)
                low_res_pane.update_view(resize_win=False)
            else:  # source_pane == low_res_pane
                high_res_pane.controller.zoom_factor = factor / min(
                    low_res_w / high_res_w, low_res_h / high_res_h)
                high_res_pane.update_view(resize_win=False)
        finally:
            self._is_syncing = False

    def _format_size(self, size):
        """
        Formats a file size in bytes to a human-readable string.

        Args:
            size (int): Size in bytes.
        """
        for unit in ['B', 'KiB', 'MiB', 'GiB']:
            if size < 1024:
                return f"{size:.1f} {unit}"
            size /= 1024
        return f"{size:.1f} TiB"

    def _delete_left(self):
        """Triggers deletion of the image in the left pane."""
        path_to_delete = self.left_pane.controller.get_current_path()
        if path_to_delete:
            self._handle_action(delete_path=path_to_delete)

    def _delete_right(self):
        """Triggers deletion of the image in the right pane."""
        path_to_delete = self.right_pane.controller.get_current_path()
        if path_to_delete:
            self._handle_action(delete_path=path_to_delete)

    def _toggle_link_panes(self):
        """Toggles the synchronized viewing state between panes."""
        self._user_link_preference = self.btn_link_panes.isChecked()
        self.panes_linked = self._user_link_preference
        if self.panes_linked:
            # When linking, synchronize the other pane to the active one
            # For simplicity, let's always sync right to left if linking is enabled
            active_pane = self.left_pane
            self._sync_zoom(active_pane.controller.zoom_factor, source_pane=active_pane)
            h_bar = active_pane.scroll_area.horizontalScrollBar()
            v_bar = active_pane.scroll_area.verticalScrollBar()
            x_pct = h_bar.value() / h_bar.maximum() if h_bar.maximum() > 0 else 0
            y_pct = v_bar.value() / v_bar.maximum() if v_bar.maximum() > 0 else 0
            self.right_pane.set_scroll_relative(x_pct, y_pct)

    def _overwrite_selected(self):
        """
        Renames the selected image to the name of the other one, replacing it.

        The whole flow is confirmed first with a dialog listing both full
        paths. If the direct rename is not possible (e.g. cross-device), the
        file is copied overwriting the target. On success the resolved pair is
        removed from the list because its content (or the very file) changed.
        """
        if self._current_index() is None:
            return
        source = self._active_pane_path()
        if self._shown_pane() is self.right_pane:
            target = self.left_pane.controller.get_current_path()
        else:
            target = self.right_pane.controller.get_current_path()

        if not source or not target or not os.path.exists(source) \
                or not os.path.exists(target):
            QMessageBox.warning(
                self, i18nc("@title:window", "Warning"), i18nc("@info", "Both images must exist to overwrite."))
            return

        try:
            final = self.main_win.resolve_overwrite_target(source, target)
        except AttributeError:
            # Fall back to the plain target when the main window does not
            # expose the helper (tests or partial environments).
            final = target

        text = i18nc(
            "@info",
            "The image:\n"
            "%1\n"
            "will be renamed to:\n"
            "%2\n"
            "replacing the existing file, which will be moved to the trash first.\n"
            "\n"
            "Continue?",
            source,
            target)
        if os.path.splitext(source)[1].lower() != os.path.splitext(target)[1].lower():
            text += "\n\n" + i18nc("@info", "Note: the extensions differ. The final file will be:\n%1", final)

        reply = QMessageBox.question(
            self, i18nc("@title:window", "Confirm overwrite"), text,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply != QMessageBox.Yes:
            return

        current_row = self.table_widget.currentRow()
        affected = [(index, d) for index, d in enumerate(self.duplicates)
                    if d.path1 in (source, target) or d.path2 in (source, target)]
        for _index, p in affected:
            self.cache.mark_as_pending(p.path1, p.path2, False)
        ignored = self.cache.get_ignored_records(target)

        try:
            mode = self.main_win.overwrite_image_file(source, target)
        except Exception as e:
            # Restore the pending marks (with their scores) so the pair can
            # be resolved later.
            for _index, p in affected:
                self._restore_pending(p)
            self.cache.restore_ignored_records(ignored)
            QMessageBox.critical(
                self, i18nc("@title:window", "Error"),
                i18nc("@info", "Could not overwrite the image: %1", e))
            return

        removed = {id(d) for _index, d in affected}
        self.duplicates = [d for d in self.duplicates if id(d) not in removed]
        self._push_undo("overwrite", affected, source=source, target=target,
                        final=final, mode=mode, ignored=ignored)
        self._reselect_after_change(current_row)

    def _restore_pending(self, dup):
        """Marks a pair as pending again, keeping its stored scores."""
        if self.review_mode:
            return  # An ignored pair: see restore_ignored_records.
        self.cache.mark_as_pending(
            dup.path1, dup.path2, True,
            similarity=dup.similarity,
            timestamp=getattr(dup, "timestamp", None) or None,
            method=getattr(dup, "method", None),
            ai_similarity=getattr(dup, "ai_similarity", None))

    def _on_file_deleted_externally(self, path):
        """
        Handles file deletion events from the FileSystemWatcher.

        Args:
            path (str): The deleted path.
        """
        path = os.path.abspath(path)
        # A late event of a file already restored by Undo.
        if os.path.exists(path):
            return

        # 1. Identify pairs to remove and clean up the pending DB
        pairs_to_remove = [d for d in self.duplicates
                           if d.path1 == path or d.path2 == path]
        if not pairs_to_remove:
            return

        for p in pairs_to_remove:
            self.cache.mark_as_pending(p.path1, p.path2, False)

        # 2. Update the local list
        self.duplicates = [d for d in self.duplicates if d not in pairs_to_remove]

        # 3. Refresh UI
        current_row = self.table_widget.currentRow()
        self._reselect_after_change(max(0, current_row))

    def _on_file_moved_externally(self, old_path, new_path):
        """
        Handles file move/rename events from the FileSystemWatcher.

        Args:
            old_path (str): Original path.
            new_path (str): Target path.
        """
        old_path = os.path.abspath(old_path)
        new_path = os.path.abspath(new_path)

        updated = False
        for i, d in enumerate(self.duplicates):
            if d.path1 == old_path or d.path2 == old_path:
                p1 = new_path if d.path1 == old_path else d.path1
                p2 = new_path if d.path2 == old_path else d.path2
                # Update the named tuple using _replace
                self.duplicates[i] = d._replace(path1=p1, path2=p2)
                updated = True

        # Keep the deduction evidence pointing at the current paths.
        for key in [k for k in self._ignored_scores if old_path in k]:
            score = self._ignored_scores.pop(key)
            other = next((p for p in key if p != old_path), old_path)
            self._ignored_scores[pair_key(new_path, other)] = score

        if updated:
            current_row = self.table_widget.currentRow()
            self._populate_list()
            if current_row >= 0:
                new_row = min(current_row, self.table_widget.rowCount() - 1)
                self.table_widget.selectRow(new_row)
                self.table_widget.setCurrentCell(new_row, 0)

    def _keep_both_button_clicked(self):
        """
        Keeps the current pair.

        With Ctrl held every listed pair is ignored; with Shift held the last
        action is undone instead.
        """
        modifiers = QApplication.keyboardModifiers()
        if modifiers & Qt.ShiftModifier:
            self._undo_last_action()
        elif modifiers & Qt.ControlModifier:
            self._keep_all_both()
        else:
            self._keep_both()

    def _update_undo_action(self):
        """Names the action Undo would revert, and enables it if there is one."""
        texts = {
            "skip": i18nc("@action:inmenu", "Undo Skip"),
            "ignore": i18nc("@action:inmenu", "Undo Keep Both (Ignore)"),
            "unignore": i18nc("@action:inmenu", "Undo Remove from Ignored"),
            "trash": i18nc("@action:inmenu", "Undo Trash"),
            "overwrite": i18nc("@action:inmenu", "Undo Overwrite"),
        }
        base = i18nc("@action:inmenu", "Undo")
        if self._undo_history:
            base = texts.get(self._undo_history[-1]["kind"], base)
        key, mods = self._dialog_shortcut("dup_undo")
        try:
            mod_val = int(mods)
        except TypeError:
            mod_val = mods.value
        shortcut_str = QKeySequence(mod_val | key).toString(
            QKeySequence.NativeText) if key != Qt.Key_unknown else ""
        self.action_undo.setText(
            f"{base}\t{shortcut_str}" if shortcut_str else base)
        self.action_undo.setEnabled(bool(self._undo_history))

    def _push_undo(self, kind, pairs, **extra):
        """
        Records an action in the undo history.

        Args:
            kind (str): "skip", "ignore", "unignore" or "trash".
            pairs (list): (original_index, pair) tuples the action removed
                from the list.
            **extra: Additional entry values ("path", "permanent"...).
        """
        entry = {"kind": kind, "pairs": list(pairs)}
        entry.update(extra)
        self._undo_history.append(entry)
        self._update_undo_action()

    def _undo_last_action(self):
        """
        Reverts the last pair action: Skip, Keep Both / Keep Group (Ignore),
        Remove from ignored (review mode), Trash or Overwrite.

        The pairs come back to the list at their original positions and to
        the database: ignored pairs stop being exceptions and are pending
        again, a trashed image is restored from the trash to its place, and
        an overwrite gets the renamed image back to its name and the replaced
        one back from the trash, both with their ignored pairs. An image
        deleted permanently cannot be restored.
        """
        if not self._undo_history:
            QMessageBox.information(self, i18nc("@title:window", "Info"),
                                    i18nc("@info", "There is no action to undo."))
            return

        entry = self._undo_history.pop()
        self._update_undo_action()
        kind = entry["kind"]
        if kind == "trash":
            if entry.get("permanent"):
                QMessageBox.warning(
                    self, i18nc("@title:window", "Warning"),
                    i18nc("@info", "The image was deleted permanently and cannot be restored:\n%1",
                          entry["path"]))
                return
            try:
                self.main_win.restore_trashed_file(entry["path"])
            except Exception as exc:  # noqa: BLE001 - reported to the user
                logger.warning("Cannot restore %s from the trash: %s",
                               entry["path"], exc)
                QMessageBox.warning(
                    self, i18nc("@title:window", "Warning"),
                    i18nc("@info", "Could not restore the image from the trash:\n%1",
                          entry["path"]))
                return
        elif kind == "overwrite":
            try:
                self.main_win.undo_overwrite(
                    entry["source"], entry["target"], entry["final"],
                    entry["mode"])
            except Exception as exc:  # noqa: BLE001 - reported to the user
                logger.warning("Cannot undo the overwrite of %s: %s",
                               entry["target"], exc)
                QMessageBox.warning(
                    self, i18nc("@title:window", "Warning"),
                    i18nc("@info", "Could not undo the overwrite:\n%1", exc))
                return
        if kind in ("trash", "overwrite"):
            self.cache.restore_ignored_records(entry["ignored"])

        restored = []
        failed = False
        with self.cache.batched_writes():
            for index, dup in sorted(entry["pairs"], key=lambda item: item[0]):
                if not (os.path.exists(dup.path1) and os.path.exists(dup.path2)):
                    failed = True
                    continue
                if kind == "ignore":
                    self.cache.mark_as_exception(dup.path1, dup.path2, False)
                    self._ignored_scores.pop(pair_key(dup.path1, dup.path2), None)
                    self._restore_pending(dup)
                elif kind == "unignore":
                    self.cache.mark_as_exception(
                        dup.path1, dup.path2, True,
                        similarity=primary_score(dup),
                        timestamp=getattr(dup, "timestamp", None) or None)
                elif kind in ("trash", "overwrite"):
                    self._restore_pending(dup)
                # A skipped pair never left the pending database.
                index = min(index, len(self.duplicates))
                self.duplicates.insert(index, dup)
                restored.append(dup)

        if failed:
            QMessageBox.warning(self, i18nc("@title:window", "Warning"),
                                i18nc("@info", "Some pairs could not be restored because one of their files no longer exists."))
        if not restored:
            return

        self._populate_list()
        target = restored[0]
        for row in range(self.table_widget.rowCount()):
            item = self.table_widget.item(row, 0)
            idx = item.data(Qt.UserRole) if item else None
            if idx is not None and 0 <= idx < len(self.duplicates) \
                    and self.duplicates[idx] is target:
                self.table_widget.selectRow(row)
                self.table_widget.setCurrentCell(row, 0)
                break

    def _keep_all_both(self):
        """Marks every pair in the current list as an exception."""
        self._ignore_pairs(range(len(self.duplicates)))

    def _keep_both(self):
        """Marks the current pair as an exception to ignore in future scans."""
        index = self._current_index()
        if index is None:
            return
        self._ignore_pairs([index])

    def _keep_group(self):
        """
        Marks every visible pair of the current pair's group as an exception.

        Pairs hidden by the type filter are left untouched: the user has not
        seen them.
        """
        if self.review_mode:
            return
        index = self._current_index()
        if index is None or index >= len(self._group_ids):
            return
        group_id = self._group_ids[index]
        indices = []
        for row in range(self.table_widget.rowCount()):
            if self.table_widget.isRowHidden(row):
                continue
            item = self.table_widget.item(row, 0)
            row_index = item.data(Qt.UserRole) if item else None
            if row_index is not None and self._group_ids[row_index] == group_id:
                indices.append(row_index)
        self._ignore_pairs(sorted(indices))

    def _current_index(self):
        """
        Returns the index in ``self.duplicates`` of the selected row.

        Returns:
            int or None: The index, or None when no valid row is selected.
        """
        row = self.table_widget.currentRow()
        item = self.table_widget.item(row, 0) if row >= 0 else None
        index = item.data(Qt.UserRole) if item else None
        if index is None or not 0 <= index < len(self.duplicates):
            return None
        return index

    def _ignore_pairs(self, indices):
        """
        Ignores the given pairs plus those that can be deduced from them.

        Every pair is stored as an exception and removed from the pending
        database. When transitive ignoring is enabled, pending pairs closing
        a triangle of ignored pairs are ignored too (see
        :func:`find_transitive_ignores`). All of them form a single undo
        entry. Pairs that cannot be stored stay listed.

        Args:
            indices (iterable): Indices in ``self.duplicates``.

        Returns:
            bool: True if at least one pair was ignored.
        """
        current_row = max(0, self.table_widget.currentRow())
        indices = list(indices)
        ignored = []
        new_keys = []
        failed = False
        self._prefetch_digests([self.duplicates[index] for index in indices])
        inferred = []
        # Every pair (and those deduced from them) in one transaction.
        with self.cache.batched_writes():
            for index in indices:
                dup = self.duplicates[index]
                if self._store_ignored(dup):
                    ignored.append(index)
                    new_keys.append(pair_key(dup.path1, dup.path2))
                else:
                    failed = True

            if new_keys and APP_CONFIG.get("duplicate_transitive_ignore", True):
                inferred = self._ignore_deduced(set(ignored), new_keys)

        if failed:
            QMessageBox.warning(self, i18nc("@title:window", "Error"),
                                i18nc("@info", "Could not save the ignored pair. Check that both files are accessible."))
        if not ignored:
            return False

        removed = set(ignored) | set(inferred)
        self._push_undo(
            "ignore",
            [(index, self.duplicates[index]) for index in sorted(removed)])
        self.duplicates = [dup for index, dup in enumerate(self.duplicates)
                           if index not in removed]
        self._reselect_after_change(current_row)
        if inferred:
            self._show_notice(
                i18nc("@label", "%1 more pairs ignored by deduction", len(inferred)))
        return True

    def _prefetch_digests(self, dups):
        """Read the files of several pairs before ignoring them.

        An ignored pair stores a digest of both files, which reads them
        completely (see DuplicateCache.mark_as_exception). For several
        pairs (Keep Group, Keep All) the files are read in a background
        thread, a few at a time, while a progress dialog is shown, instead
        of one after the other in the interface thread.

        Args:
            dups (list): The pairs about to be ignored.
        """
        paths = list(dict.fromkeys(
            path for dup in dups for path in (dup.path1, dup.path2)))
        prefetch = getattr(self.cache, "prefetch_content_digests", None)
        if len(dups) < 2 or not callable(prefetch):
            return
        done = [0]
        thread = threading.Thread(
            target=lambda: prefetch(
                paths, progress=lambda count, _total: done.__setitem__(0, count)),
            name="DuplicateDigests", daemon=True)
        progress = QProgressDialog(
            i18nc("@label", "Reading the images..."), None, 0, len(paths), self)
        progress.setWindowTitle(self.windowTitle())
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(500)
        thread.start()
        try:
            while thread.is_alive():
                progress.setValue(done[0])
                QApplication.processEvents(QEventLoop.AllEvents, 50)
                thread.join(0.05)
        finally:
            progress.close()
            progress.deleteLater()

    def _store_ignored(self, dup):
        """
        Stores a pair as an exception and drops it from the pending database.

        Args:
            dup (DuplicateResult): The pair to ignore.

        Returns:
            bool: True on success.
        """
        # AI-only pairs have no hash similarity; store the AI score so the
        # exceptions table shows a meaningful value.
        score = primary_score(dup)
        if not self.cache.mark_as_exception(
                dup.path1, dup.path2, True, similarity=score):
            return False
        self.cache.mark_as_pending(dup.path1, dup.path2, False)
        self._ignored_scores[pair_key(dup.path1, dup.path2)] = score
        return True

    def _ignore_deduced(self, excluded, new_keys):
        """
        Stores the pending pairs deduced from newly ignored pairs.

        Args:
            excluded (set): Indices already ignored by the current action.
            new_keys (list): Pair keys of the pairs just ignored.

        Returns:
            list: Indices in ``self.duplicates`` of the deduced pairs that
            were stored.
        """
        pending = {}
        index_of = {}
        for index, dup in enumerate(self.duplicates):
            if index in excluded:
                continue
            key = pair_key(dup.path1, dup.path2)
            pending[key] = dup
            index_of[key] = index

        stored = []
        for key in find_transitive_ignores(pending, self._ignored_scores,
                                           new_keys):
            index = index_of[key]
            if self._store_ignored(self.duplicates[index]):
                stored.append(index)
            else:
                logger.warning("Cannot store deduced ignored pair %s",
                               sorted(key))
        return stored

    def _load_ignored_evidence(self):
        """Loads the stored ignored pairs among the listed files."""
        paths = {p for dup in self.duplicates for p in (dup.path1, dup.path2)}
        try:
            scores = self.cache.get_exception_scores(paths)
        except Exception:  # noqa: BLE001 - evidence is optional
            logger.exception("Cannot load ignored pairs for deduction")
            return
        if isinstance(scores, dict):
            self._ignored_scores = dict(scores)

    def _max_group_size(self):
        """Returns the configured maximum number of files per group."""
        try:
            return max(0, int(APP_CONFIG.get("duplicate_group_max_size",
                                             DEFAULT_MAX_GROUP_SIZE)))
        except (TypeError, ValueError):
            return DEFAULT_MAX_GROUP_SIZE

    def _group_item(self, group_id):
        """
        Builds the table item of the group column.

        Single-pair groups show a dash: they are plain pairs.

        Args:
            group_id (int): The group of the row's pair.

        Returns:
            SortKeyItem: The item, sortable by group number.
        """
        files, pairs = self._group_info.get(group_id, (2, 1))
        item = SortKeyItem(str(group_id) if pairs > 1 else "-")
        item.setData(SORT_KEY_ROLE, group_id)
        item.setTextAlignment(Qt.AlignCenter)
        item.setToolTip(i18nc("@info:tooltip", "Group %1: %2 images, %3 pairs", group_id, files, pairs))
        return item

    def _update_keep_group_button(self):
        """Enables Keep Group only when the current group has several pairs."""
        index = self._current_index()
        enabled = False
        if index is not None and index < len(self._group_ids):
            group_id = self._group_ids[index]
            enabled = self._group_info.get(group_id, (0, 0))[1] > 1
        self.btn_keep_group.setEnabled(enabled)

    def _show_notice(self, text):
        """Shows a transient notice below the pairs table."""
        self.notice_lbl.setText(text)
        self.notice_lbl.show()
        self._notice_timer.start(NOTICE_TIMEOUT_MS)

    def _skip(self):
        """Skips the current pair without marking it as an exception."""
        if self.review_mode and self.current_dup_pair:
            self.cache.mark_as_exception(
                self.current_dup_pair.path1, self.current_dup_pair.path2, False)
            # Clear hashes so the detector treats them as new images and
            # forces a new comparison in the next scan. We use
            # clear_relationships=False to preserve other possible matches
            # already identified.
            self.cache.remove_hash_for_path(
                self.current_dup_pair.path1, clear_relationships=False)
            self.cache.remove_hash_for_path(
                self.current_dup_pair.path2, clear_relationships=False)
            self._handle_action(skip=False, permanent=False)
        else:
            self._handle_action(skip=True)

    def _handle_action(self, delete_path=None, skip=False, permanent=None):
        """
        Handles management actions (delete, skip, keep) for duplicate pairs.
        Updates the local list and the persistent databases.

        Args:
            delete_path (str, optional): Path to delete.
            skip (bool): Whether to skip without ignoring permanently.
            permanent (bool, optional): If True, deletes without trash.
        """
        current_row = self.table_widget.currentRow()
        if current_row < 0:
            return

        item = self.table_widget.item(current_row, 0)
        original_index = item.data(Qt.UserRole)

        # Get the pair before potentially popping it
        current_pair = self.duplicates[original_index]

        if delete_path:
            if permanent is not True:
                if APP_CONFIG.get("duplicate_confirm_delete", True):
                    reply = QMessageBox.question(
                        self, i18nc("@title:window", "Move to Trash"),
                        i18nc("@info", "Do you want to move this image to the trash?")
                        + "\n\n" + delete_path,
                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                    if reply != QMessageBox.Yes:
                        return

            # Remove all pairs containing this path from the persistent pending DB
            # because the file will be gone.
            ignored = self.cache.get_ignored_records(delete_path)
            self.main_win.delete_file_by_path(
                delete_path, permanent=permanent, keep_ignored=True)
            if os.path.exists(delete_path):
                QMessageBox.warning(
                    self, i18nc("@title:window", "Error"),
                    i18nc("@info", "Error trying to delete file:\n%1", delete_path))
                return

            # Only unmark once the file is really gone.
            removed = [(index, d) for index, d in enumerate(self.duplicates)
                       if d.path1 == delete_path or d.path2 == delete_path]
            for _index, p in removed:
                self.cache.mark_as_pending(p.path1, p.path2, False)
            effective_permanent = permanent if permanent is not None \
                else not APP_CONFIG.get("default_delete_to_trash", True)
            self._push_undo("trash", removed, path=delete_path,
                            permanent=bool(effective_permanent),
                            ignored=ignored)

            # Remove all pairs containing this path because it no longer exists
            self.duplicates = [d for d in self.duplicates
                               if d.path1 != delete_path and d.path2 != delete_path]
        else:
            # Skip, or "Remove from ignored" in review mode. Keep Both has
            # its own path (_ignore_pairs).
            if not skip:
                self.cache.mark_as_pending(
                    current_pair.path1, current_pair.path2, False)
            # Note: if it's "Skip", we do NOT remove it from pending DB, so it stays
            # there for next time.
            if 0 <= original_index < len(self.duplicates):
                self.duplicates.pop(original_index)
                self._push_undo("skip" if skip else "unignore",
                                [(original_index, current_pair)])

        # Repopulate list widget to ensure all indices are correct and counter is
        # updated
        self._reselect_after_change(current_row)

    def _reselect_after_change(self, current_row):
        """
        Repopulates the duplicates list and restores the selection position.

        Args:
            current_row (int): The row that was selected before the change.
        """
        self._populate_list()
        self._select_visible_row(current_row)

    def _show_empty_state(self):
        """Clears the comparison when the list shows no pair."""
        self.current_dup_pair = None
        for pane_widget in (self.left_pane_widget, self.right_pane_widget):
            pane_widget.pane.controller.update_list([], 0)
            pane_widget.pane.controller.load_image()
            for label in (pane_widget.size_lbl, pane_widget.res_lbl,
                          pane_widget.filename_lbl, pane_widget.dir_lbl):
                label.setText("")
                label.setToolTip("")
        self._dirty["side"] = True
        self._dirty["overlay"] = True
        self._refresh_active_view()
        self._update_action_buttons()
        self._update_keep_group_button()

    def _update_action_buttons(self):
        """Enables the pair actions only while a pair is selected.

        Skip and Keep Both stay enabled because they also undo (the Skip
        menu, Shift+click on Keep Both); without a pair they do nothing else.
        """
        has_pair = self._current_index() is not None
        for button in (self.btn_del_left, self.btn_del_right,
                       self.btn_overwrite):
            button.setEnabled(has_pair)
        self.btn_link_panes.setEnabled(
            has_pair and self._can_link and self.main_tabs.currentIndex() == 0)
