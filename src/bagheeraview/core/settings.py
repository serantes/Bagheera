"""
Settings Module for Bagheera Image Viewer.

This module provides the main configuration dialog for the application,
allowing users to customize various aspects of its behavior, such as scanner
settings, face detection options, and thumbnail appearance.

Classes:
    ModelDownloader: A QThread worker for downloading the MediaPipe model file.
    SettingsDialog: The main QDialog that presents all configurable options
                    in a tabbed interface.
"""
import os
import logging
import re
import time

from PySide6.QtCore import Qt, QThread, Signal, QTimer, QRegularExpression
from PySide6.QtGui import QColor, QIcon, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox,
    QProgressDialog, QPushButton, QSpinBox, QTabWidget, QVBoxLayout,
    QWidget, QSlider, QFileDialog, QListWidget, QListView, QAbstractItemView,
    QListWidgetItem, QProgressBar, QPlainTextEdit
)
from bagheerainfo.core.tagrenames import last_tag_rename, tag_renames

from .constants import (
    APP_CONFIG, AVAILABLE_FACE_ENGINES, DEFAULT_FACE_BOX_COLOR,
    DEFAULT_PET_BOX_COLOR, DEFAULT_OBJECT_BOX_COLOR, DEFAULT_LANDMARK_BOX_COLOR,
    rename_session_value,
    FACES_MENU_MAX_ITEMS_DEFAULT, MEDIAPIPE_FACE_MODEL_PATH, MEDIAPIPE_FACE_MODEL_URL,
    MEDIAPIPE_FACE_MODEL_SHA256,
    AVAILABLE_PET_ENGINES, DEFAULT_BODY_BOX_COLOR,
    MEDIAPIPE_OBJECT_MODEL_PATH, MEDIAPIPE_OBJECT_MODEL_URL, MEDIAPIPE_OBJECT_MODEL_SHA256,
    HAVE_BAGHEERASEARCH_LIB, IMAGE_EXTENSIONS,
    SCANNER_SETTINGS_DEFAULTS, SEARCH_CMD, TAGS_MENU_MAX_ITEMS_DEFAULT,
    THUMBNAILS_FILENAME_LINES_DEFAULT, THUMBNAILS_FOLDER_NAME_LINES_DEFAULT,
    THUMBNAILS_REFRESH_INTERVAL_DEFAULT, THUMBNAILS_BG_COLOR_DEFAULT,
    THUMBNAILS_FILENAME_COLOR_DEFAULT, THUMBNAILS_TAGS_COLOR_DEFAULT,
    THUMBNAILS_RATING_COLOR_DEFAULT, THUMBNAILS_TOOLTIP_BG_COLOR_DEFAULT,
    THUMBNAILS_TOOLTIP_FG_COLOR_DEFAULT, THUMBNAILS_FILENAME_FONT_SIZE_DEFAULT,
    THUMBNAILS_TAGS_LINES_DEFAULT, THUMBNAILS_TAGS_FONT_SIZE_DEFAULT,
    VIEWER_AUTO_RESIZE_WINDOW_DEFAULT, VIEWER_WHEEL_SPEED_DEFAULT,
    find_duplicate_region_root, normalize_root_tags, REGION_ROOT_TAG_KEYS,
    follow_saved_tag_renames, rename_tag_values,
    REGION_THUMBNAIL_MARGIN_DEFAULT, REGION_THUMBNAIL_MARGIN_MAX,
    save_app_config,
    HAVE_DUPLICATE_RESNET_LIBS, HAVE_IMAGEHASH,
    HAVE_FAISS_LIBS,
    DUPLICATE_CACHE_PATH
)
from .i18n import i18nc
from .utils import stop_thread
from .imagelibrary import (
    FULL_LIBRARY, LIBRARY_SCOPE_KEY, VISIBLE_TAGS_INHERIT, VISIBLE_TAGS_MERGE,
    VISIBLE_TAGS_OVERRIDE, active_scope, iter_library_images_background,
    normalize_scope, scope_names, scope_settings, set_active_scope,
    set_scopes)
from .modeldownload import (
    ModelOperationCancelled, download_model, model_is_valid_cancellable)

logger = logging.getLogger(__name__)


class DuplicateFileCounter(QThread):
    """Thread to count the library images without freezing the UI.

    The images are listed as every library feature does (see imagelibrary),
    with the lists and hidden options being edited in the dialog.
    """
    count_updated = Signal(int)
    count_failed = Signal(str)
    finished = Signal(int)

    # Shortest time between two count updates, in seconds.
    _UPDATE_INTERVAL = 0.2

    def __init__(self, whitelist, blacklist, extensions,
                 scan_hidden_dirs=False, scan_hidden_files=False):
        super().__init__()
        self.whitelist = whitelist
        self.blacklist = blacklist
        self.extensions = extensions
        self.scan_hidden_dirs = scan_hidden_dirs
        self.scan_hidden_files = scan_hidden_files
        self._abort = False

    def request_stop(self):
        self._abort = True

    def stop(self):
        stop_thread(self)

    def run(self):
        count = 0
        last_update = time.monotonic()
        settings = (self.whitelist, self.blacklist, self.scan_hidden_dirs,
                    self.scan_hidden_files)
        # The background walk lets stop() return at once, even while a
        # folder of a slow mount is being listed.
        try:
            for _path in iter_library_images_background(
                    settings, lambda: self._abort, self.extensions):
                count += 1
                now = time.monotonic()
                if now - last_update >= self._UPDATE_INTERVAL:
                    last_update = now
                    self.count_updated.emit(count)
        except Exception as error:
            if not self._abort:
                self.count_failed.emit(str(error))
                self.finished.emit(count)
            return
        if not self._abort:
            self.count_updated.emit(count)
        self.finished.emit(count)


class PathListWidget(QListWidget):
    """A QListWidget that accepts folder drops from external file explorers."""
    def __init__(self, add_callback, parent=None):
        super().__init__(parent)
        self.add_callback = add_callback
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path and os.path.isdir(path):
                self.add_callback(self, path)
        event.acceptProposedAction()


class ModelDownloader(QThread):
    """A thread to download the MediaPipe model file without freezing the UI."""
    download_complete = Signal(bool, str)  # success (bool), message (str)

    def __init__(self, url, dest_path, expected_sha256, parent=None):
        super().__init__(parent)
        self.url = url
        self.dest_path = dest_path
        self.expected_sha256 = expected_sha256
        self._abort = False

    def stop(self):
        """Requests the download to stop; the partial file is removed."""
        self._abort = True

    def run(self):
        try:
            download_model(self.url, self.dest_path, self.expected_sha256,
                           lambda: self._abort)
            if not self._abort:
                self.download_complete.emit(True, "")
        except Exception as e:
            if not self._abort:
                self.download_complete.emit(False, str(e))


class ModelStatusChecker(QThread):
    """Validates the MediaPipe models without blocking the dialog.

    The first validation of a model reads and hashes the whole file, which
    can take long on slow storage.
    """
    status_ready = Signal(object, object)  # face valid, pet valid (or None)

    def __init__(self, face_model, pet_model):
        """Args are ``(path, sha256)`` tuples, or None to skip a model."""
        super().__init__()
        self.face_model = face_model
        self.pet_model = pet_model
        self._abort = False

    def request_stop(self):
        self._abort = True

    def _check(self, model):
        if model is None:
            return None
        path, expected_sha256 = model
        try:
            return model_is_valid_cancellable(
                path, expected_sha256, lambda: self._abort)
        except ModelOperationCancelled:
            raise
        except Exception:
            logger.exception("Could not check MediaPipe model %s", path)
            return False

    def run(self):
        try:
            face = self._check(self.face_model)
            pet = self._check(self.pet_model)
        except ModelOperationCancelled:
            return
        if not self._abort:
            self.status_ready.emit(face, pet)


class SettingsDialog(QDialog):
    """A dialog to configure application settings."""

    def __init__(self, parent=None):
        """Initializes the settings dialog window.

        This sets up the tabbed interface and all the individual configuration
        widgets for scanner, faces, thumbnails, and viewer settings.

        Args:
            parent (QWidget, optional): The parent widget. Defaults to None.
        """

        super().__init__(parent)
        self.setWindowTitle(i18nc("@title:window", "Settings"))
        self.setMinimumHeight(820)
        self.setMinimumWidth(670)
        self.scan_max_level_min = 0
        self.scan_max_level_max = 10

        self.current_face_color = DEFAULT_FACE_BOX_COLOR
        self.current_pet_color = DEFAULT_PET_BOX_COLOR
        self.current_body_color = DEFAULT_BODY_BOX_COLOR
        self.current_object_color = DEFAULT_OBJECT_BOX_COLOR
        self.current_landmark_color = DEFAULT_LANDMARK_BOX_COLOR
        self.current_thumbs_bg_color = THUMBNAILS_BG_COLOR_DEFAULT
        self.current_thumbs_filename_color = THUMBNAILS_FILENAME_COLOR_DEFAULT
        self.current_thumbs_tags_color = THUMBNAILS_TAGS_COLOR_DEFAULT
        self.current_thumbs_rating_color = THUMBNAILS_RATING_COLOR_DEFAULT
        self.current_thumbs_tooltip_bg_color = THUMBNAILS_TOOLTIP_BG_COLOR_DEFAULT
        self.current_thumbs_tooltip_fg_color = THUMBNAILS_TOOLTIP_FG_COLOR_DEFAULT
        self.downloader_thread = None
        self.counter_thread = None
        self.model_checker = None

        self._initial_duplicate_threshold = None
        self._last_confirmed_duplicate_threshold = None
        self._is_slider_down = False
        self._is_updating_threshold = False
        self._clear_search_cache_on_save = False
        self._initial_duplicate_ai_enabled = None
        self._initial_duplicate_ai_threshold = None

        layout = QVBoxLayout(self)

        tabs = QTabWidget()
        layout.addWidget(tabs)

        # --- Create all tabs and layouts first ---
        thumbs_tab = QWidget()
        thumbs_layout = QVBoxLayout(thumbs_tab)

        viewer_tab = QWidget()
        viewer_layout = QVBoxLayout(viewer_tab)

        quick_tags_tab = QWidget()
        quick_tags_layout = QVBoxLayout(quick_tags_tab)

        tags_tab = QWidget()
        tags_layout = QVBoxLayout(tags_tab)
        tags_layout.setContentsMargins(0, 0, 0, 0)

        scanner_tab = QWidget()
        scanner_layout = QVBoxLayout(scanner_tab)

        duplicates_tab = QWidget()
        duplicates_layout = QVBoxLayout(duplicates_tab)

        # --- Thumbnails Tab ---

        thumbs_refresh_layout = QHBoxLayout()
        self.thumbs_refresh_spin = QSpinBox()
        self.thumbs_refresh_spin.setRange(50, 1000)
        self.thumbs_refresh_spin.setSingleStep(10)
        self.thumbs_refresh_spin.setSuffix(" ms")
        thumbs_refresh_label = QLabel(i18nc("@label", "Thumbs refresh interval (ms):"))
        thumbs_refresh_layout.addWidget(thumbs_refresh_label)
        thumbs_refresh_layout.addWidget(self.thumbs_refresh_spin)
        thumbs_refresh_label.setToolTip(i18nc(
            "@info:tooltip",
            "Delay in milliseconds before refreshing thumbnails after resizing."))
        self.thumbs_refresh_spin.setToolTip(i18nc(
            "@info:tooltip",
            "Delay in milliseconds before refreshing thumbnails after resizing."))
        thumbs_layout.addLayout(thumbs_refresh_layout)

        thumbs_bg_color_layout = QHBoxLayout()
        thumbs_bg_color_label = QLabel(i18nc("@label", "Thumbnails background color:"))
        self.thumbs_bg_color_btn = QPushButton()
        self.thumbs_bg_color_btn.clicked.connect(self.choose_thumbs_bg_color)
        thumbs_bg_color_layout.addWidget(thumbs_bg_color_label)
        thumbs_bg_color_layout.addWidget(self.thumbs_bg_color_btn)
        thumbs_bg_color_label.setToolTip(i18nc("@info:tooltip", "Background color of the thumbnail grid view."))
        self.thumbs_bg_color_btn.setToolTip(i18nc("@info:tooltip", "Background color of the thumbnail grid view."))
        thumbs_layout.addLayout(thumbs_bg_color_layout)

        thumbs_filename_color_layout = QHBoxLayout()
        thumbs_filename_color_label = QLabel(
            i18nc("@label", "Thumbnails filename color:"))
        self.thumbs_filename_color_btn = QPushButton()
        self.thumbs_filename_color_btn.clicked.connect(
            self.choose_thumbs_filename_color)
        thumbs_filename_color_layout.addWidget(thumbs_filename_color_label)
        thumbs_filename_color_layout.addWidget(self.thumbs_filename_color_btn)
        thumbs_filename_color_label.setToolTip(
            i18nc("@info:tooltip", "Font color for filenames in thumbnails."))
        self.thumbs_filename_color_btn.setToolTip(
            i18nc("@info:tooltip", "Font color for filenames in thumbnails."))
        thumbs_layout.addLayout(thumbs_filename_color_layout)

        thumbs_tags_color_layout = QHBoxLayout()
        thumbs_tags_color_label = QLabel(i18nc("@label", "Thumbnails tags color:"))
        self.thumbs_tags_color_btn = QPushButton()
        self.thumbs_tags_color_btn.clicked.connect(self.choose_thumbs_tags_color)
        thumbs_tags_color_layout.addWidget(thumbs_tags_color_label)
        thumbs_tags_color_layout.addWidget(self.thumbs_tags_color_btn)
        thumbs_tags_color_label.setToolTip(i18nc("@info:tooltip", "Font color for tags in thumbnails."))
        self.thumbs_tags_color_btn.setToolTip(
            i18nc("@info:tooltip", "Font color for tags in thumbnails."))
        thumbs_layout.addLayout(thumbs_tags_color_layout)

        thumbs_rating_color_layout = QHBoxLayout()
        thumbs_rating_color_label = QLabel(i18nc("@label", "Thumbnails rating color:"))
        self.thumbs_rating_color_btn = QPushButton()
        self.thumbs_rating_color_btn.clicked.connect(self.choose_thumbs_rating_color)
        thumbs_rating_color_layout.addWidget(thumbs_rating_color_label)
        thumbs_rating_color_layout.addWidget(self.thumbs_rating_color_btn)
        thumbs_rating_color_label.setToolTip(
            i18nc("@info:tooltip", "Color for rating stars in thumbnails."))
        self.thumbs_rating_color_btn.setToolTip(
            i18nc("@info:tooltip", "Color for rating stars in thumbnails."))
        thumbs_layout.addLayout(thumbs_rating_color_layout)

        filename_font_size_layout = QHBoxLayout()
        self.filename_font_size_spin = QSpinBox()
        self.filename_font_size_spin.setRange(6, 16)
        self.filename_font_size_spin.setSuffix(" pt")
        filename_font_label = QLabel(i18nc("@label", "Thumbnails filename font size:"))
        filename_font_size_layout.addWidget(filename_font_label)
        filename_font_size_layout.addWidget(self.filename_font_size_spin)
        filename_font_label.setToolTip(
            i18nc("@info:tooltip", "Font size for filenames in thumbnails."))
        self.filename_font_size_spin.setToolTip(
            i18nc("@info:tooltip", "Font size for filenames in thumbnails."))
        thumbs_layout.addLayout(filename_font_size_layout)

        tags_font_size_layout = QHBoxLayout()
        self.tags_font_size_spin = QSpinBox()
        self.tags_font_size_spin.setRange(6, 16)
        self.tags_font_size_spin.setSuffix(" pt")
        tags_font_label = QLabel(i18nc("@label", "Thumbnails tags font size:"))
        tags_font_size_layout.addWidget(tags_font_label)
        tags_font_size_layout.addWidget(self.tags_font_size_spin)
        tags_font_label.setToolTip(i18nc("@info:tooltip", "Font size for tags in thumbnails."))
        self.tags_font_size_spin.setToolTip(
            i18nc("@info:tooltip", "Font size for tags in thumbnails."))
        thumbs_layout.addLayout(tags_font_size_layout)

        # --- Thumbs Tooltip Background Color ---
        thumbs_tooltip_bg_color_layout = QHBoxLayout()
        thumbs_tooltip_bg_color_label = QLabel(
            i18nc("@label", "Tooltip background color:"))
        self.thumbs_tooltip_bg_color_btn = QPushButton()
        self.thumbs_tooltip_bg_color_btn.clicked.connect(
            self.choose_thumbs_tooltip_bg_color)
        thumbs_tooltip_bg_color_layout.addWidget(thumbs_tooltip_bg_color_label)
        thumbs_tooltip_bg_color_layout.addWidget(self.thumbs_tooltip_bg_color_btn)
        thumbs_tooltip_bg_color_label.setToolTip(
            i18nc("@info:tooltip", "Background color for tooltips on thumbnails."))
        self.thumbs_tooltip_bg_color_btn.setToolTip(
            i18nc("@info:tooltip", "Background color for tooltips on thumbnails."))
        thumbs_layout.addLayout(thumbs_tooltip_bg_color_layout)

        # --- Thumbs Tooltip Foreground Color ---
        thumbs_tooltip_fg_color_layout = QHBoxLayout()
        thumbs_tooltip_fg_color_label = QLabel(
            i18nc("@label", "Tooltip text color:"))
        self.thumbs_tooltip_fg_color_btn = QPushButton()
        self.thumbs_tooltip_fg_color_btn.clicked.connect(
            self.choose_thumbs_tooltip_fg_color)
        thumbs_tooltip_fg_color_layout.addWidget(thumbs_tooltip_fg_color_label)
        thumbs_tooltip_fg_color_layout.addWidget(self.thumbs_tooltip_fg_color_btn)
        thumbs_tooltip_fg_color_label.setToolTip(
            i18nc("@info:tooltip", "Text color for tooltips on thumbnails."))
        self.thumbs_tooltip_fg_color_btn.setToolTip(
            i18nc("@info:tooltip", "Text color for tooltips on thumbnails."))
        thumbs_layout.addLayout(thumbs_tooltip_fg_color_layout)

        show_filename_layout = QHBoxLayout()
        self.show_filename_check = QCheckBox(
            i18nc("@option:check", "Show filename"))
        self.show_filename_check.setToolTip(
            i18nc("@info:tooltip", "Show or hide the filename under the thumbnail."))
        show_filename_layout.addWidget(self.show_filename_check)
        thumbs_layout.addLayout(show_filename_layout)

        filename_lines_layout = QHBoxLayout()
        self.filename_lines_spin = QSpinBox()
        self.filename_lines_spin.setRange(1, 3)
        filename_lines_label = QLabel(i18nc("@label", "Filename lines:"))
        filename_lines_layout.addWidget(filename_lines_label)
        filename_lines_layout.addWidget(self.filename_lines_spin)
        filename_lines_label.setToolTip(i18nc("@info:tooltip", "Number of lines for the filename text under the thumbnail."))
        self.filename_lines_spin.setToolTip(
            i18nc("@info:tooltip", "Number of lines for the filename text under the thumbnail."))
        thumbs_layout.addLayout(filename_lines_layout)

        folder_name_lines_layout = QHBoxLayout()
        self.folder_name_lines_spin = QSpinBox()
        self.folder_name_lines_spin.setRange(1, 3)
        folder_name_lines_label = QLabel(
            i18nc("@label", "Folder name lines:"))
        folder_name_lines_layout.addWidget(folder_name_lines_label)
        folder_name_lines_layout.addWidget(self.folder_name_lines_spin)
        folder_name_lines_label.setToolTip(
            i18nc("@info:tooltip", "Number of lines for the folder name under the folder thumbnails."))
        self.folder_name_lines_spin.setToolTip(
            i18nc("@info:tooltip", "Number of lines for the folder name under the folder thumbnails."))
        thumbs_layout.addLayout(folder_name_lines_layout)

        show_rating_layout = QHBoxLayout()
        self.show_rating_check = QCheckBox(i18nc("@option:check", "Show rating"))
        self.show_rating_check.setToolTip(i18nc("@info:tooltip", "Show or hide the rating stars under the thumbnail."))
        show_rating_layout.addWidget(self.show_rating_check)
        thumbs_layout.addLayout(show_rating_layout)

        show_tags_layout = QHBoxLayout()
        self.show_tags_check = QCheckBox(i18nc("@option:check", "Show tags"))
        self.show_tags_check.setToolTip(i18nc("@info:tooltip", "Show or hide the tags under the thumbnail."))
        show_tags_layout.addWidget(self.show_tags_check)
        thumbs_layout.addLayout(show_tags_layout)

        tags_lines_layout = QHBoxLayout()
        self.tags_lines_spin = QSpinBox()
        self.tags_lines_spin.setRange(1, 4)
        tags_lines_label = QLabel(i18nc("@label", "Tag lines:"))
        tags_lines_layout.addWidget(tags_lines_label)
        tags_lines_layout.addWidget(self.tags_lines_spin)
        tags_lines_label.setToolTip(i18nc("@info:tooltip", "Number of lines for the tags text under the thumbnail."))
        self.tags_lines_spin.setToolTip(i18nc("@info:tooltip", "Number of lines for the tags text under the thumbnail."))
        thumbs_layout.addLayout(tags_lines_layout)

        show_timeline_layout = QHBoxLayout()
        self.show_timeline_check = QCheckBox(
            i18nc("@option:check", "Show grouping timeline"))
        self.show_timeline_check.setToolTip(
            i18nc("@info:tooltip", "Show or hide the thumbnail grouping timeline."))
        show_timeline_layout.addWidget(self.show_timeline_check)
        thumbs_layout.addLayout(show_timeline_layout)

        thumbs_layout.addStretch()

        # --- Scanner Tab ---
        scan_max_level_layout = QHBoxLayout()
        scan_max_level_label = QLabel(i18nc("@label", "Scan Max Level:"))
        self.scan_max_level_spin = QSpinBox()
        self.scan_max_level_spin.setRange(self.scan_max_level_min,
                                          self.scan_max_level_max)
        scan_max_level_layout.addWidget(scan_max_level_label)
        scan_max_level_layout.addWidget(self.scan_max_level_spin)
        scan_max_level_label.setToolTip(i18nc("@info:tooltip", "Maximum directory depth to scan recursively."))
        self.scan_max_level_spin.setToolTip(i18nc("@info:tooltip", "Maximum directory depth to scan recursively."))
        scanner_layout.addLayout(scan_max_level_layout)

        # --- Search Engine ---
        search_engine_layout = QHBoxLayout()
        search_engine_label = QLabel(i18nc("@label", "File search engine:"))
        self.search_engine_combo = QComboBox()
        self.search_engine_combo.addItem("Bagheera", "Bagheera")
        if SEARCH_CMD:
            self.search_engine_combo.addItem("Baloo", "Baloo")

        search_engine_layout.addWidget(search_engine_label)
        search_engine_layout.addWidget(self.search_engine_combo)
        search_engine_label.setToolTip(i18nc(
            "@info:tooltip",
            "Engine to use for finding files. 'Bagheera' uses BagheeraSearch library. 'Baloo' uses 'baloosearch' command."))
        self.search_engine_combo.setToolTip(
            i18nc(
                "@info:tooltip",
                "Engine to use for finding files. 'Bagheera' uses BagheeraSearch library. 'Baloo' uses 'baloosearch' command."))
        scanner_layout.addLayout(search_engine_layout)

        scan_batch_size_layout = QHBoxLayout()
        scan_batch_size_label = QLabel(i18nc("@label", "Scan Batch Size:"))
        self.scan_batch_size_spin = QSpinBox()
        self.scan_batch_size_spin.setRange(16, 128)
        scan_batch_size_layout.addWidget(scan_batch_size_label)
        scan_batch_size_layout.addWidget(self.scan_batch_size_spin)
        scan_batch_size_label.setToolTip(i18nc("@info:tooltip", "Number of images to load in each batch."))
        self.scan_batch_size_spin.setToolTip(i18nc("@info:tooltip", "Number of images to load in each batch."))
        scanner_layout.addLayout(scan_batch_size_layout)

        # Threads
        threads_layout = QHBoxLayout()
        threads_label = QLabel(i18nc("@label", "Generation threads:"))
        self.threads_spin = QSpinBox()
        self.threads_spin.setRange(1, 32)
        threads_layout.addWidget(threads_label)
        threads_layout.addWidget(self.threads_spin)
        threads_label.setToolTip(i18nc("@info:tooltip", "Maximum number of simultaneous threads to generate thumbnails."))
        self.threads_spin.setToolTip(i18nc("@info:tooltip", "Maximum number of simultaneous threads to generate thumbnails."))
        scanner_layout.addLayout(threads_layout)

        # --- Show Hidden Directories ---
        scan_hidden_dirs_layout = QHBoxLayout()
        scan_hidden_dirs_label = QLabel(i18nc("@label", "Scan hidden directories"))
        self.scan_hidden_dirs_checkbox = QCheckBox()
        self.scan_hidden_dirs_checkbox.setText("")
        scan_hidden_dirs_layout.addWidget(scan_hidden_dirs_label)
        scan_hidden_dirs_layout.addStretch()
        scan_hidden_dirs_layout.addWidget(self.scan_hidden_dirs_checkbox)
        scan_hidden_dirs_label.setToolTip(i18nc(
            "@info:tooltip",
            "If enabled, directories whose name starts with '.' will be entered and shown during scanning."))
        self.scan_hidden_dirs_checkbox.setToolTip(
            i18nc(
                "@info:tooltip",
                "If enabled, directories whose name starts with '.' will be entered and shown during scanning."))
        scanner_layout.addLayout(scan_hidden_dirs_layout)

        # --- Show Hidden Files ---
        scan_hidden_files_layout = QHBoxLayout()
        scan_hidden_files_label = QLabel(i18nc("@label", "Scan hidden files"))
        self.scan_hidden_files_checkbox = QCheckBox()
        self.scan_hidden_files_checkbox.setText("")
        scan_hidden_files_layout.addWidget(scan_hidden_files_label)
        scan_hidden_files_layout.addStretch()
        scan_hidden_files_layout.addWidget(self.scan_hidden_files_checkbox)
        scan_hidden_files_label.setToolTip(i18nc(
            "@info:tooltip",
            "If enabled, files whose name starts with '.' will be included in the scan results."))
        self.scan_hidden_files_checkbox.setToolTip(
            i18nc("@info:tooltip", "If enabled, files whose name starts with '.' will be included in the scan results."))
        scanner_layout.addLayout(scan_hidden_files_layout)

        scanner_layout.addStretch()

        # --- Duplicates Tab ---
        if not HAVE_IMAGEHASH:
            warning_lbl = QLabel(i18nc(
                "@label",
                "The 'imagehash' library is required for duplicate detection but was not found. This feature is disabled."))
            warning_lbl.setStyleSheet("color: #e74c3c; font-weight: bold;")
            warning_lbl.setWordWrap(True)
            duplicates_layout.addWidget(warning_lbl)

        method_layout = QHBoxLayout()
        method_label = QLabel(i18nc("@label", "Method:"))
        self.duplicate_method_combo = QComboBox()
        self.duplicate_method_combo.addItem(
            i18nc("@item:inlistbox", "Histogram + Hashing"), "histogram_hashing")
        self.duplicate_method_combo.addItem(i18nc("@item:inlistbox", "ResNet (AI Based)"), "resnet")

        self.duplicate_method_combo.setEnabled(HAVE_IMAGEHASH)

        if not HAVE_DUPLICATE_RESNET_LIBS:
            resnet_idx = self.duplicate_method_combo.findData("resnet")
            if resnet_idx != -1:
                item = self.duplicate_method_combo.model().item(resnet_idx)
                if item:
                    item.setEnabled(False)

        method_layout.addWidget(method_label)
        method_layout.addWidget(self.duplicate_method_combo)
        method_label.setToolTip(i18nc("@info:tooltip", "Select the method for duplicate detection."))
        self.duplicate_method_combo.setToolTip(
            i18nc("@info:tooltip", "Select the method for duplicate detection."))
        duplicates_layout.addLayout(method_layout)

        threshold_layout = QHBoxLayout()
        threshold_label = QLabel(i18nc("@label", "Duplicates Similarity Threshold:"))
        self.duplicate_threshold_slider = QSlider(Qt.Horizontal)
        self.duplicate_threshold_slider.setRange(50, 100)
        self.duplicate_threshold_value_label = QLabel("0%")

        self.duplicate_threshold_slider.setEnabled(HAVE_IMAGEHASH)
        self.duplicate_threshold_value_label.setFixedWidth(40)

        threshold_layout.addWidget(threshold_label)
        threshold_layout.addWidget(self.duplicate_threshold_slider)
        threshold_layout.addWidget(self.duplicate_threshold_value_label)

        threshold_label.setToolTip(i18nc(
            "@info:tooltip",
            "Set the duplicates similarity threshold (50-100%). Higher values mean images must be more similar to be "
            "considered duplicates."))
        self.duplicate_threshold_slider.setToolTip(
            i18nc(
                "@info:tooltip",
                "Set the duplicates similarity threshold (50-100%). Higher values mean images must be more similar to be "
                "considered duplicates."))

        self.duplicate_threshold_slider.sliderPressed.connect(
            self._on_duplicate_threshold_pressed)
        self.duplicate_threshold_slider.sliderReleased.connect(
            self._on_duplicate_threshold_released)
        self.duplicate_threshold_slider.valueChanged.connect(
            self._on_duplicate_threshold_value_changed)

        threshold_similar_layout = QHBoxLayout()
        threshold_similar_label = QLabel(i18nc("@label", "Similarity Threshold:"))
        self.similar_threshold_slider = QSlider(Qt.Horizontal)
        self.similar_threshold_slider.setRange(40, 100)
        self.similar_threshold_value_label = QLabel("0%")

        self.similar_threshold_slider.setEnabled(HAVE_IMAGEHASH)
        self.similar_threshold_value_label.setFixedWidth(40)

        threshold_similar_layout.addWidget(threshold_similar_label)
        threshold_similar_layout.addWidget(self.similar_threshold_slider)
        threshold_similar_layout.addWidget(self.similar_threshold_value_label)

        threshold_similar_label.setToolTip(i18nc(
            "@info:tooltip",
            "Set the similarity threshold (40-100%). Higher values mean images must be more similar to be considered similar "
            "images."))
        self.similar_threshold_slider.setToolTip(
            i18nc(
                "@info:tooltip",
                "Set the similarity threshold (40-100%). Higher values mean images must be more similar to be considered "
                "similar images."))

        self.similar_threshold_slider.valueChanged.connect(
            lambda v: self.similar_threshold_value_label.setText(f"{v}%"))

        duplicates_layout.addLayout(threshold_layout)

        # --- AI similarity (FAISS/MediaPipe) for duplicate detection ---
        ai_enabled_layout = QHBoxLayout()
        ai_enabled_label = QLabel(i18nc("@label", "Use AI similarity (FAISS/MediaPipe) for duplicate detection"))
        self.duplicate_ai_enabled_check = QCheckBox()
        self.duplicate_ai_enabled_check.setText("")
        ai_enabled_layout.addWidget(ai_enabled_label)
        ai_enabled_layout.addStretch()
        ai_enabled_layout.addWidget(self.duplicate_ai_enabled_check)
        duplicates_layout.addLayout(ai_enabled_layout)

        ai_threshold_layout = QHBoxLayout()
        ai_threshold_label = QLabel(i18nc("@label", "AI similarity threshold:"))
        self.duplicate_ai_threshold_slider = QSlider(Qt.Horizontal)
        self.duplicate_ai_threshold_slider.setRange(70, 100)
        self.duplicate_ai_threshold_value_label = QLabel("0%")
        self.duplicate_ai_threshold_value_label.setFixedWidth(40)
        ai_threshold_layout.addWidget(ai_threshold_label)
        ai_threshold_layout.addWidget(self.duplicate_ai_threshold_slider)
        ai_threshold_layout.addWidget(self.duplicate_ai_threshold_value_label)
        ai_threshold_label.setToolTip(
            i18nc(
                "@info:tooltip",
                "Set the AI similarity threshold (70-100%) used by duplicate detection. Higher values report fewer, more "
                "confident similar images. This value is independent of the hash threshold."))
        self.duplicate_ai_threshold_slider.setToolTip(
            i18nc(
                "@info:tooltip",
                "Set the AI similarity threshold (70-100%) used by duplicate detection. Higher values report fewer, more "
                "confident similar images. This value is independent of the hash threshold."))
        self.duplicate_ai_threshold_slider.valueChanged.connect(
            lambda v: self.duplicate_ai_threshold_value_label.setText(f"{v}%"))
        self.duplicate_ai_threshold_slider.valueChanged.connect(
            self._on_duplicate_ai_threshold_changed)
        self.duplicate_ai_enabled_check.toggled.connect(
            self._on_duplicate_ai_enabled_changed)
        duplicates_layout.addLayout(ai_threshold_layout)

        if not HAVE_FAISS_LIBS:
            ai_enabled_label.setToolTip(i18nc(
                "@info:tooltip",
                "The 'faiss' and 'mediapipe' libraries are required for AI similarity detection but were not found. This "
                "feature is disabled."))
            ai_threshold_label.setToolTip(
                i18nc(
                    "@info:tooltip",
                    "The 'faiss' and 'mediapipe' libraries are required for AI similarity detection but were not found. This "
                    "feature is disabled."))
            self.duplicate_ai_enabled_check.setEnabled(False)
            self.duplicate_ai_threshold_slider.setEnabled(False)


        self.default_delete_to_trash_checkbox = QCheckBox(
            i18nc("@option:check", "Delete key sends to trash by default"))
        self.default_delete_to_trash_checkbox.setToolTip(
            i18nc(
                "@info:tooltip",
                "If checked, pressing the Delete key will move files to trash. If unchecked, it will permanently delete them."))
        duplicates_layout.addWidget(self.default_delete_to_trash_checkbox)

        self.duplicate_confirm_delete_checkbox = QCheckBox(
            i18nc("@option:check", "Confirm before deleting duplicates"))
        self.duplicate_confirm_delete_checkbox.setToolTip(
            i18nc("@info:tooltip", "Show a confirmation dialog before moving a duplicate image to the trash."))
        duplicates_layout.addWidget(self.duplicate_confirm_delete_checkbox)

        self.duplicate_transitive_ignore_checkbox = QCheckBox(
            i18nc("@option:check", "Deduce ignored pairs"))
        self.duplicate_transitive_ignore_checkbox.setToolTip(
            i18nc(
                "@info:tooltip",
                "When A-B and B-C are kept, also ignore A-C unless it is more similar than them or an exact duplicate."))
        duplicates_layout.addWidget(self.duplicate_transitive_ignore_checkbox)

        duplicates_layout.addLayout(threshold_similar_layout)

        duplicates_layout.addStretch()

        # --- Quick Tags Tab ---
        mru_tags_layout = QHBoxLayout()
        self.mru_tags_spin = QSpinBox()
        self.mru_tags_spin.setRange(5, 100)
        mru_label = QLabel(i18nc("@label", "Max MRU tags:"))
        mru_tags_layout.addWidget(mru_label)
        mru_tags_layout.addWidget(self.mru_tags_spin)
        mru_label.setToolTip(i18nc("@info:tooltip", "Maximum number of recently used tags to remember."))
        self.mru_tags_spin.setToolTip(i18nc("@info:tooltip", "Maximum number of recently used tags to remember."))
        quick_tags_layout.addLayout(mru_tags_layout)

        self.plain_tags_checkbox = QCheckBox(
            i18nc("@option:check", "Plain tags"))
        self.plain_tags_checkbox.setToolTip(
            i18nc(
                "@info:tooltip",
                "If checked, the quick tags menu lists each tag by its full name. If unchecked, the tags not assigned "
                "to the image are grouped in submenus by their hierarchy."))
        quick_tags_layout.addWidget(self.plain_tags_checkbox)

        self.quick_tags_list = QListWidget()
        self.quick_tags_list.setViewMode(QListView.IconMode)
        self.quick_tags_list.setResizeMode(QListView.Adjust)
        self.quick_tags_list.setMovement(QListView.Static)
        self.quick_tags_list.setFlow(QListView.LeftToRight)
        self.quick_tags_list.setWrapping(True)
        self.quick_tags_list.setSpacing(5)
        self.quick_tags_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.quick_tags_list.setStyleSheet("""
            QListWidget::item {
                background-color: #333;
                border-radius: 4px;
                padding: 5px;
                margin: 2px;
            }
            QListWidget::item:selected {
                background-color: #3498db;
            }
        """)
        quick_tags_layout.addWidget(self.quick_tags_list)

        qt_btns_layout = QHBoxLayout()
        self.add_qt_btn = QPushButton(i18nc("@action:button", "Create"))
        self.add_qt_btn.setIcon(QIcon.fromTheme("list-add"))
        self.add_qt_btn.clicked.connect(self.add_quick_tag)
        self.remove_qt_btn = QPushButton(i18nc("@action:button", "Delete"))
        self.remove_qt_btn.setIcon(QIcon.fromTheme("list-remove"))
        self.remove_qt_btn.clicked.connect(self.remove_quick_tag)
        qt_btns_layout.addWidget(self.add_qt_btn)
        qt_btns_layout.addWidget(self.remove_qt_btn)
        qt_btns_layout.addStretch()
        quick_tags_layout.addLayout(qt_btns_layout)

        tags_layout.addWidget(quick_tags_tab)

        regions_tab = QWidget()
        regions_layout = QVBoxLayout(regions_tab)
        regions_layout.setContentsMargins(0, 0, 0, 0)

        self.regions_sub_tabs = QTabWidget()
        regions_layout.addWidget(self.regions_sub_tabs)

        # --- Face Sub-tab ---
        face_sub_tab = QWidget()
        face_sub_layout = QVBoxLayout(face_sub_tab)

        # Person Tags
        person_tags_layout = QHBoxLayout()
        person_tags_label = QLabel(i18nc("@label", "Person tags:"))
        self.person_tags_edit = QLineEdit()
        self.person_tags_edit.setPlaceholderText(
            i18nc("@info:placeholder", "tag1, tag2"))
        self.person_tags_edit.setValidator(self._root_tags_validator())
        self.person_tags_edit.setClearButtonEnabled(True)
        person_tags_layout.addWidget(person_tags_label)
        person_tags_layout.addWidget(self.person_tags_edit)
        person_tags_label.setToolTip(i18nc(
            "@info:tooltip",
            "Root tags for people, separated by commas. Top-level tags only, without '/'."))
        self.person_tags_edit.setToolTip(i18nc(
            "@info:tooltip",
            "Root tags for people, separated by commas. Top-level tags only, without '/'."))
        face_sub_layout.addLayout(person_tags_layout)

        if AVAILABLE_FACE_ENGINES:
            face_engine_layout = QHBoxLayout()
            face_engine_label = QLabel(i18nc("@label", "Face Detection Engine:"))
            self.face_engine_combo = QComboBox()
            self.face_engine_combo.addItems(AVAILABLE_FACE_ENGINES)

            self.download_model_btn = QPushButton(
                i18nc("@action:button", "Download Model"))
            self.download_model_btn.setIcon(QIcon.fromTheme("download"))
            self.download_model_btn.setToolTip(
                i18nc("@info:tooltip", "Download the required model file for MediaPipe face detection."))
            self.download_model_btn.clicked.connect(self.start_model_download)

            face_engine_layout.addWidget(face_engine_label)
            face_engine_layout.addWidget(self.face_engine_combo, 1)
            face_engine_layout.addWidget(self.download_model_btn)

            face_engine_label.setToolTip(i18nc("@info:tooltip", "Library used for face detection (MediaPipe recommended)."))
            self.face_engine_combo.setToolTip(i18nc(
                "@info:tooltip",
                "Library used for face detection (MediaPipe recommended)."))
            face_sub_layout.addLayout(face_engine_layout)
        else:
            self.face_engine_combo = None
            self.download_model_btn = None

        face_color_layout = QHBoxLayout()
        face_color_label = QLabel(i18nc("@label", "Face box color:"))
        self.face_color_btn = QPushButton()
        self.face_color_btn.clicked.connect(self.choose_face_color)
        face_color_layout.addWidget(face_color_label)
        face_color_layout.addWidget(self.face_color_btn)
        face_color_label.setToolTip(i18nc("@info:tooltip", "Color of the bounding box drawn around detected faces."))
        self.face_color_btn.setToolTip(i18nc("@info:tooltip", "Color of the bounding box drawn around detected faces."))
        face_sub_layout.addLayout(face_color_layout)

        face_history_layout = QHBoxLayout()
        self.face_history_spin = QSpinBox()
        self.face_history_spin.setRange(5, 100)
        face_hist_label = QLabel(i18nc("@label", "Max face history:"))
        face_history_layout.addWidget(face_hist_label)
        face_history_layout.addWidget(self.face_history_spin)
        face_hist_label.setToolTip(i18nc("@info:tooltip", "Maximum number of recently used face names to remember."))
        self.face_history_spin.setToolTip(i18nc("@info:tooltip", "Maximum number of recently used face names to remember."))
        face_sub_layout.addLayout(face_history_layout)

        self.person_recognition_enable_check = QCheckBox(
            i18nc("@option:check", "Enable person recognition"))
        face_sub_layout.addWidget(self.person_recognition_enable_check)

        unrecognized_tag_layout = QHBoxLayout()
        unrecognized_tag_label = QLabel(i18nc("@label", "Unrecognized person tag:"))
        self.unrecognized_person_tag_edit = QLineEdit()
        self.unrecognized_person_tag_edit.setPlaceholderText(
            i18nc("@info:placeholder", "tag1, tag2, tag3/subtag"))
        self.unrecognized_person_tag_edit.setClearButtonEnabled(True)
        unrecognized_tag_layout.addWidget(unrecognized_tag_label)
        unrecognized_tag_layout.addWidget(self.unrecognized_person_tag_edit)
        face_sub_layout.addLayout(unrecognized_tag_layout)

        unrecognized_action_layout = QHBoxLayout()
        unrecognized_action_label = QLabel(
            i18nc("@label", "Unrecognized person action:"))
        self.unrecognized_person_action_combo = QComboBox()
        self.unrecognized_person_action_combo.addItem(
            i18nc("@item:inlistbox", "Ask for name"), "ask")
        self.unrecognized_person_action_combo.addItem(
            i18nc("@item:inlistbox", "Assign unrecognized tag"), "assign_tag")
        unrecognized_action_layout.addWidget(unrecognized_action_label)
        unrecognized_action_layout.addWidget(self.unrecognized_person_action_combo, 1)
        face_sub_layout.addLayout(unrecognized_action_layout)

        self.face_use_last_name_check = QCheckBox(i18nc("@option:check", "Use last name by default"))
        self.face_use_last_name_check.setToolTip(i18nc(
            "@info:tooltip",
            "Automatically fill the assignment window with the last used name."))
        face_sub_layout.addWidget(self.face_use_last_name_check)

        face_sub_layout.addStretch()
        self.regions_sub_tabs.addTab(face_sub_tab, i18nc("@title:tab", "Face"))

        # --- Pet Sub-tab ---
        pet_sub_tab = QWidget()
        pet_sub_layout = QVBoxLayout(pet_sub_tab)

        pet_tags_layout = QHBoxLayout()
        pet_tags_label = QLabel(i18nc("@label", "Pet tags:"))
        self.pet_tags_edit = QLineEdit()
        self.pet_tags_edit.setPlaceholderText(
            i18nc("@info:placeholder", "tag1, tag2"))
        self.pet_tags_edit.setValidator(self._root_tags_validator())
        self.pet_tags_edit.setClearButtonEnabled(True)
        pet_tags_layout.addWidget(pet_tags_label)
        pet_tags_layout.addWidget(self.pet_tags_edit)
        pet_tags_label.setToolTip(i18nc(
            "@info:tooltip",
            "Root tags for pets, separated by commas. Top-level tags only, without '/'."))
        self.pet_tags_edit.setToolTip(i18nc(
            "@info:tooltip",
            "Root tags for pets, separated by commas. Top-level tags only, without '/'."))
        pet_sub_layout.addLayout(pet_tags_layout)

        pet_engine_layout = QHBoxLayout()
        pet_engine_label = QLabel(i18nc("@label", "Pet Detection Engine:"))
        self.pet_engine_combo = QComboBox()
        self.pet_engine_combo.addItems(AVAILABLE_PET_ENGINES)

        self.download_pet_model_btn = QPushButton(
            i18nc("@action:button", "Download Model"))
        self.download_pet_model_btn.setIcon(QIcon.fromTheme("download"))
        self.download_pet_model_btn.setToolTip(
            i18nc("@info:tooltip", "Download the required model file for MediaPipe face detection."))
        self.download_pet_model_btn.clicked.connect(self.start_pet_model_download)

        pet_engine_layout.addWidget(pet_engine_label)
        pet_engine_layout.addWidget(self.pet_engine_combo, 1)
        pet_engine_layout.addWidget(self.download_pet_model_btn)
        pet_engine_label.setToolTip(i18nc("@info:tooltip", "Library used for pet detection."))
        self.pet_engine_combo.setToolTip(i18nc("@info:tooltip", "Library used for pet detection."))
        pet_sub_layout.addLayout(pet_engine_layout)

        pet_color_layout = QHBoxLayout()
        pet_color_label = QLabel(i18nc("@label", "Pet box color:"))
        self.pet_color_btn = QPushButton()
        self.pet_color_btn.clicked.connect(self.choose_pet_color)
        pet_color_layout.addWidget(pet_color_label)
        pet_color_layout.addWidget(self.pet_color_btn)
        pet_color_label.setToolTip(i18nc("@info:tooltip", "Color of the bounding box drawn around detected pets."))
        self.pet_color_btn.setToolTip(i18nc("@info:tooltip", "Color of the bounding box drawn around detected pets."))
        pet_sub_layout.addLayout(pet_color_layout)

        pet_history_layout = QHBoxLayout()
        self.pet_history_spin = QSpinBox()
        self.pet_history_spin.setRange(5, 100)
        pet_hist_label = QLabel(i18nc("@label", "Max pet history:"))
        pet_history_layout.addWidget(pet_hist_label)
        pet_history_layout.addWidget(self.pet_history_spin)
        pet_hist_label.setToolTip(i18nc("@info:tooltip", "Maximum number of recently used pet names to remember."))
        self.pet_history_spin.setToolTip(i18nc("@info:tooltip", "Maximum number of recently used pet names to remember."))
        pet_sub_layout.addLayout(pet_history_layout)

        self.pet_use_last_name_check = QCheckBox(i18nc("@option:check", "Use last name by default"))
        self.pet_use_last_name_check.setToolTip(i18nc(
            "@info:tooltip",
            "Automatically fill the assignment window with the last used name."))
        pet_sub_layout.addWidget(self.pet_use_last_name_check)
        pet_sub_layout.addStretch()
        self.regions_sub_tabs.addTab(pet_sub_tab, i18nc("@title:tab", "Pet"))

        # --- Body Sub-tab ---
        body_sub_tab = QWidget()
        body_sub_layout = QVBoxLayout(body_sub_tab)

        body_tags_layout = QHBoxLayout()
        body_tags_label = QLabel(i18nc("@label", "Body tags:"))
        self.body_tags_edit = QLineEdit()
        self.body_tags_edit.setPlaceholderText(
            i18nc("@info:placeholder", "tag1, tag2"))
        self.body_tags_edit.setValidator(self._root_tags_validator())
        self.body_tags_edit.setClearButtonEnabled(True)
        body_tags_layout.addWidget(body_tags_label)
        body_tags_layout.addWidget(self.body_tags_edit)
        body_tags_label.setToolTip(i18nc(
            "@info:tooltip",
            "Root tags for bodies, separated by commas. Top-level tags only, without '/'."))
        self.body_tags_edit.setToolTip(i18nc(
            "@info:tooltip",
            "Root tags for bodies, separated by commas. Top-level tags only, without '/'."))
        body_sub_layout.addLayout(body_tags_layout)

        # body_engine_layout = QHBoxLayout()
        # body_engine_label = QLabel(i18nc("@label", "Body Detection Engine:"))
        # self.body_engine_combo = QComboBox()
        # self.body_engine_combo.addItems(AVAILABLE_BODY_ENGINES)
        # body_engine_layout.addWidget(body_engine_label)
        # body_engine_layout.addWidget(self.body_engine_combo, 1)
        # body_engine_label.setToolTip(i18nc("@info:tooltip", "Library used for body detection."))
        # self.body_engine_combo.setToolTip(i18nc("@info:tooltip", "Library used for body detection."))
        # faces_layout.addLayout(body_engine_layout)

        body_color_layout = QHBoxLayout()
        body_color_label = QLabel(i18nc("@label", "Body box color:"))
        self.body_color_btn = QPushButton()
        self.body_color_btn.clicked.connect(self.choose_body_color)
        body_color_layout.addWidget(body_color_label)
        body_color_layout.addWidget(self.body_color_btn)
        body_color_label.setToolTip(i18nc("@info:tooltip", "Color of the bounding box drawn around detected bodies."))
        self.body_color_btn.setToolTip(i18nc("@info:tooltip", "Color of the bounding box drawn around detected bodies."))
        body_sub_layout.addLayout(body_color_layout)

        body_history_layout = QHBoxLayout()
        self.body_history_spin = QSpinBox()
        self.body_history_spin.setRange(5, 100)
        body_hist_label = QLabel(i18nc("@label", "Max body history:"))
        body_history_layout.addWidget(body_hist_label)
        body_history_layout.addWidget(self.body_history_spin)
        body_hist_label.setToolTip(i18nc("@info:tooltip", "Maximum number of recently used body names to remember."))
        self.body_history_spin.setToolTip(i18nc("@info:tooltip", "Maximum number of recently used body names to remember."))
        body_sub_layout.addLayout(body_history_layout)

        self.body_use_last_name_check = QCheckBox(i18nc("@option:check", "Use last name by default"))
        self.body_use_last_name_check.setToolTip(i18nc(
            "@info:tooltip",
            "Automatically fill the assignment window with the last used name."))
        body_sub_layout.addWidget(self.body_use_last_name_check)
        body_sub_layout.addStretch()
        self.regions_sub_tabs.addTab(body_sub_tab, i18nc("@title:tab", "Body"))

        # --- Object Sub-tab ---
        object_sub_tab = QWidget()
        object_sub_layout = QVBoxLayout(object_sub_tab)

        object_tags_layout = QHBoxLayout()
        object_tags_label = QLabel(i18nc("@label", "Object tags:"))
        self.object_tags_edit = QLineEdit()
        self.object_tags_edit.setPlaceholderText(
            i18nc("@info:placeholder", "tag1, tag2"))
        self.object_tags_edit.setValidator(self._root_tags_validator())
        self.object_tags_edit.setClearButtonEnabled(True)
        object_tags_layout.addWidget(object_tags_label)
        object_tags_layout.addWidget(self.object_tags_edit)
        object_tags_label.setToolTip(i18nc(
            "@info:tooltip",
            "Root tags for objects, separated by commas. Top-level tags only, without '/'."))
        self.object_tags_edit.setToolTip(i18nc(
            "@info:tooltip",
            "Root tags for objects, separated by commas. Top-level tags only, without '/'."))
        object_sub_layout.addLayout(object_tags_layout)

        # object_engine_layout = QHBoxLayout()
        # object_engine_label = QLabel(i18nc("@label", "Object Detection Engine:"))
        # self.object_engine_combo = QComboBox()
        # object_engine_layout.addWidget(object_engine_label)
        # object_engine_layout.addWidget(self.object_engine_combo, 1)
        # object_engine_label.setToolTip(i18nc("@info:tooltip", "Library used for object detection."))
        # self.object_engine_combo.setToolTip(i18nc("@info:tooltip", "Library used for object detection."))
        # faces_layout.addLayout(object_engine_layout)

        object_color_layout = QHBoxLayout()
        object_color_label = QLabel(i18nc("@label", "Object box color:"))
        self.object_color_btn = QPushButton()
        self.object_color_btn.clicked.connect(self.choose_object_color)
        object_color_layout.addWidget(object_color_label)
        object_color_layout.addWidget(self.object_color_btn)
        object_color_label.setToolTip(i18nc("@info:tooltip", "Color of the bounding box drawn around objects."))
        self.object_color_btn.setToolTip(i18nc("@info:tooltip", "Color of the bounding box drawn around objects."))
        object_sub_layout.addLayout(object_color_layout)

        object_history_layout = QHBoxLayout()
        self.object_history_spin = QSpinBox()
        self.object_history_spin.setRange(5, 100)
        object_hist_label = QLabel(i18nc("@label", "Max object history:"))
        object_history_layout.addWidget(object_hist_label)
        object_history_layout.addWidget(self.object_history_spin)
        object_hist_label.setToolTip(i18nc("@info:tooltip", "Maximum number of recently used object names to remember."))
        self.object_history_spin.setToolTip(i18nc("@info:tooltip", "Maximum number of recently used object names to remember."))
        object_sub_layout.addLayout(object_history_layout)

        self.object_use_last_name_check = QCheckBox(
            i18nc("@option:check", "Use last name by default"))
        self.object_use_last_name_check.setToolTip(
            i18nc("@info:tooltip", "Automatically fill the assignment window with the last used name."))
        object_sub_layout.addWidget(self.object_use_last_name_check)
        object_sub_layout.addStretch()
        self.regions_sub_tabs.addTab(object_sub_tab, i18nc("@title:tab", "Object"))

        # --- Landmark Sub-tab ---
        landmark_sub_tab = QWidget()
        landmark_sub_layout = QVBoxLayout(landmark_sub_tab)

        landmark_tags_layout = QHBoxLayout()
        landmark_tags_label = QLabel(i18nc("@label", "Landmark tags:"))
        self.landmark_tags_edit = QLineEdit()
        self.landmark_tags_edit.setPlaceholderText(
            i18nc("@info:placeholder", "tag1, tag2"))
        self.landmark_tags_edit.setValidator(self._root_tags_validator())
        self.landmark_tags_edit.setClearButtonEnabled(True)
        landmark_tags_layout.addWidget(landmark_tags_label)
        landmark_tags_layout.addWidget(self.landmark_tags_edit)
        landmark_tags_label.setToolTip(i18nc(
            "@info:tooltip",
            "Root tags for landmarks, separated by commas. Top-level tags only, without '/'."))
        self.landmark_tags_edit.setToolTip(i18nc(
            "@info:tooltip",
            "Root tags for landmarks, separated by commas. Top-level tags only, without '/'."))
        landmark_sub_layout.addLayout(landmark_tags_layout)

        # landmark_engine_layout = QHBoxLayout()
        # landmark_engine_label = QLabel(i18nc("@label", "Landmark Detection Engine:"))
        # self.landmark_engine_combo = QComboBox()
        # landmark_engine_layout.addWidget(landmark_engine_label)
        # landmark_engine_layout.addWidget(self.landmark_engine_combo, 1)
        # landmark_engine_label.setToolTip(i18nc("@info:tooltip", "Library used for landmark detection."))
        # self.landmark_engine_combo.setToolTip(i18nc("@info:tooltip", "Library used for landmark detection."))
        # faces_layout.addLayout(landmark_engine_layout)

        landmark_color_layout = QHBoxLayout()
        landmark_color_label = QLabel(i18nc("@label", "Landmark box color:"))
        self.landmark_color_btn = QPushButton()
        self.landmark_color_btn.clicked.connect(self.choose_landmark_color)
        landmark_color_layout.addWidget(landmark_color_label)
        landmark_color_layout.addWidget(self.landmark_color_btn)
        landmark_color_label.setToolTip(i18nc("@info:tooltip", "Color of the bounding box drawn around landmarks."))
        self.landmark_color_btn.setToolTip(i18nc("@info:tooltip", "Color of the bounding box drawn around landmarks."))
        landmark_sub_layout.addLayout(landmark_color_layout)

        landmark_history_layout = QHBoxLayout()
        self.landmark_history_spin = QSpinBox()
        self.landmark_history_spin.setRange(5, 100)
        landmark_hist_label = QLabel(i18nc("@label", "Max landmark history:"))
        landmark_history_layout.addWidget(landmark_hist_label)
        landmark_history_layout.addWidget(self.landmark_history_spin)
        landmark_hist_label.setToolTip(i18nc("@info:tooltip", "Maximum number of recently used landmark names to remember."))
        self.landmark_history_spin.setToolTip(i18nc(
            "@info:tooltip",
            "Maximum number of recently used landmark names to remember."))
        landmark_sub_layout.addLayout(landmark_history_layout)

        self.landmark_use_last_name_check = QCheckBox(
            i18nc("@option:check", "Use last name by default"))
        self.landmark_use_last_name_check.setToolTip(
            i18nc("@info:tooltip", "Automatically fill the assignment window with the last used name."))
        landmark_sub_layout.addWidget(self.landmark_use_last_name_check)
        landmark_sub_layout.addStretch()
        self.regions_sub_tabs.addTab(landmark_sub_tab, i18nc("@title:tab", "Landmark"))

        # --- General Areas Settings ---
        interface_sub_tab = QWidget()
        interface_sub_layout = QVBoxLayout(interface_sub_tab)
        self.regions_reset_to_face_check = QCheckBox(i18nc("@option:check", "Reset to 'Face' after selection"))
        self.regions_reset_to_face_check.setToolTip(i18nc(
            "@info:tooltip",
            "Automatically switch back to 'Face' mode after adding a different region type (Pet, Body, etc.)."))
        interface_sub_layout.addWidget(self.regions_reset_to_face_check)

        region_margin_layout = QHBoxLayout()
        region_margin_label = QLabel(i18nc("@label:spinbox", "Region thumbnail margin:"))
        self.region_margin_spin = QSpinBox()
        self.region_margin_spin.setRange(0, REGION_THUMBNAIL_MARGIN_MAX)
        self.region_margin_spin.setSuffix(" %")
        region_margin_tooltip = i18nc(
            "@info:tooltip",
            "Space added around each region in the thumbnails of the Regions tab, as a percentage of the region size. "
            "Changing it creates the region thumbnails again.")
        region_margin_label.setToolTip(region_margin_tooltip)
        self.region_margin_spin.setToolTip(region_margin_tooltip)
        region_margin_layout.addWidget(region_margin_label)
        region_margin_layout.addWidget(self.region_margin_spin)
        region_margin_layout.addStretch()
        interface_sub_layout.addLayout(region_margin_layout)
        interface_sub_layout.addStretch()
        self.regions_sub_tabs.addTab(interface_sub_tab, i18nc("@title:tab", "Interface"))

        # --- Viewer Tab ---
        viewer_wheel_layout = QHBoxLayout()
        viewer_wheel_label = QLabel(i18nc("@label", "Viewer mouse wheel speed:"))
        self.viewer_wheel_spin = QSpinBox()
        self.viewer_wheel_spin.setRange(1, 10)
        viewer_wheel_layout.addWidget(viewer_wheel_label)
        viewer_wheel_layout.addWidget(self.viewer_wheel_spin)
        viewer_wheel_label.setToolTip(i18nc(
            "@info:tooltip",
            "Adjusts how fast scrolling the mouse wheel changes images in the viewer."))
        self.viewer_wheel_spin.setToolTip(i18nc(
            "@info:tooltip",
            "Adjusts how fast scrolling the mouse wheel changes images in the viewer."))
        viewer_layout.addLayout(viewer_wheel_layout)

        viewer_auto_resize_layout = QHBoxLayout()
        self.viewer_auto_resize_check = QCheckBox(
            i18nc("@option:check", "Auto resize window on zoom"))
        self.viewer_auto_resize_check.setToolTip(
            i18nc("@info:tooltip", "Automatically resize the window when zooming or changing images, fitting to the content."))
        viewer_auto_resize_layout.addWidget(self.viewer_auto_resize_check)
        viewer_layout.addLayout(viewer_auto_resize_layout)

        filmstrip_pos_layout = QHBoxLayout()
        filmstrip_pos_label = QLabel(i18nc("@label", "Filmstrip Position"))
        self.filmstrip_pos_combo = QComboBox()
        self.filmstrip_pos_combo.addItems([
            i18nc("@item:inlistbox", "Bottom"),
            i18nc("@item:inlistbox", "Left"),
            i18nc("@item:inlistbox", "Top"),
            i18nc("@item:inlistbox", "Right")
        ])
        filmstrip_pos_layout.addWidget(filmstrip_pos_label)
        filmstrip_pos_layout.addWidget(self.filmstrip_pos_combo)
        filmstrip_pos_label.setToolTip(i18nc(
            "@info:tooltip",
            "The new filmstrip position will be applied to newly opened viewers."))
        self.filmstrip_pos_combo.setToolTip(i18nc(
            "@info:tooltip",
            "The new filmstrip position will be applied to newly opened viewers."))
        viewer_layout.addLayout(filmstrip_pos_layout)
        viewer_layout.addStretch()

        # Add tabs in the new order
        tabs.addTab(thumbs_tab, i18nc("@title:tab", "Thumbnails"))
        tabs.addTab(viewer_tab, i18nc("@title:tab", "Image Viewer"))
        tabs.addTab(tags_tab, i18nc("@title:tab", "Quick tags"))
        tabs.addTab(regions_tab, i18nc("@title:tab", "Regions"))
        tabs.addTab(scanner_tab, i18nc("@title:tab", "Scanner"))
        self.library_tab = self._build_library_tab()
        tabs.addTab(self.library_tab, i18nc("@title:tab", "Library"))
        tabs.addTab(duplicates_tab, i18nc("@title:tab", "Duplicates"))
        self.settings_tabs = tabs

        # --- Button Box ---
        button_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

        # Load current settings
        self.load_settings()

    def _create_path_list_ui(self, label_text, tooltip):
        """Return a folder list with its add and remove buttons."""
        container = QWidget()
        v_layout = QVBoxLayout(container)
        v_layout.setContentsMargins(0, 0, 0, 0)
        v_layout.addWidget(QLabel(label_text))
        h_layout = QHBoxLayout()
        lst = PathListWidget(self._add_path_to_list)
        lst.setToolTip(tooltip)
        lst.setMinimumHeight(100)
        h_layout.addWidget(lst)
        btn_vbox = QVBoxLayout()
        add_btn = QPushButton()
        add_btn.setIcon(QIcon.fromTheme("list-add"))
        add_btn.setFixedWidth(30)
        rem_btn = QPushButton()
        rem_btn.setIcon(QIcon.fromTheme("list-remove"))
        rem_btn.setFixedWidth(30)
        btn_vbox.addWidget(add_btn)
        btn_vbox.addWidget(rem_btn)
        btn_vbox.addStretch()
        h_layout.addLayout(btn_vbox)
        v_layout.addLayout(h_layout)
        return container, lst, add_btn, rem_btn

    def _build_library_tab(self):
        """Build the Library tab: the scopes, their folders and visible tags.

        The settings shown belong to the scope selected at the top, which
        becomes the active one when the dialog is accepted.
        """
        library_tab = QWidget()
        library_layout = QVBoxLayout(library_tab)

        description = QLabel(i18nc(
            "@label",
            "The library is the set of folders used by duplicate detection, "
            "region scans, the region browser and similar image searches. A "
            "scope limits it to a part of your images and can show other tags "
            "in the tag editor; the selected scope becomes the active one."))
        description.setWordWrap(True)
        library_layout.addWidget(description)

        scope_layout = QHBoxLayout()
        scope_label = QLabel(i18nc("@label:listbox", "Library scope:"))
        self.library_scope_combo = QComboBox()
        self.library_scope_combo.setSizeAdjustPolicy(
            QComboBox.AdjustToContents)
        scope_add = QPushButton()
        scope_add.setIcon(QIcon.fromTheme("list-add"))
        scope_add.setToolTip(i18nc("@info:tooltip", "New library scope"))
        self.library_scope_rename_btn = QPushButton()
        self.library_scope_rename_btn.setIcon(QIcon.fromTheme("edit-rename"))
        self.library_scope_rename_btn.setToolTip(
            i18nc("@info:tooltip", "Rename library scope"))
        self.library_scope_remove_btn = QPushButton()
        self.library_scope_remove_btn.setIcon(QIcon.fromTheme("list-remove"))
        self.library_scope_remove_btn.setToolTip(
            i18nc("@info:tooltip", "Delete library scope"))
        for button in (scope_add, self.library_scope_rename_btn,
                       self.library_scope_remove_btn):
            button.setFixedWidth(30)
        scope_layout.addWidget(scope_label)
        scope_layout.addWidget(self.library_scope_combo)
        scope_layout.addWidget(scope_add)
        scope_layout.addWidget(self.library_scope_rename_btn)
        scope_layout.addWidget(self.library_scope_remove_btn)
        scope_layout.addStretch()
        library_layout.addLayout(scope_layout)
        self._scopes = {}
        # Original name of each renamed scope -> its current name.
        self._scope_renames = {}
        self._editing_scope = FULL_LIBRARY
        self._visible_tags_mode = None
        self.library_scope_combo.currentIndexChanged.connect(
            self._on_library_scope_changed)
        scope_add.clicked.connect(self.add_library_scope)
        self.library_scope_rename_btn.clicked.connect(
            self.rename_library_scope)
        self.library_scope_remove_btn.clicked.connect(
            self.remove_library_scope)

        self.library_sub_tabs = QTabWidget()
        library_layout.addWidget(self.library_sub_tabs)

        # --- Folders ---
        folders_page = QWidget()
        folders_layout = QVBoxLayout(folders_page)
        wl_cont, self.library_whitelist_list, wl_add, wl_rem = \
            self._create_path_list_ui(
                i18nc("@label", "Whitelist (folders to include):"),
                i18nc("@info:tooltip", "Folders that form the library."))
        wl_add.clicked.connect(self.add_whitelist_path)
        wl_rem.clicked.connect(self.remove_whitelist_path)
        folders_layout.addWidget(wl_cont)

        bl_cont, self.library_blacklist_list, bl_add, bl_rem = \
            self._create_path_list_ui(
                i18nc("@label", "Blacklist (folders to exclude):"),
                i18nc("@info:tooltip",
                      "Folders inside the whitelist that are left out of the "
                      "library. The closest folder decides."))
        bl_add.clicked.connect(self.add_blacklist_path)
        bl_rem.clicked.connect(self.remove_blacklist_path)
        folders_layout.addWidget(bl_cont)

        count_layout = QHBoxLayout()
        self.duplicate_scan_count_label = QLabel()
        self.duplicate_scan_count_label.setStyleSheet(
            "color: #3498db; font-weight: bold;")
        self.duplicate_scan_progress = QProgressBar()
        self.duplicate_scan_progress.setRange(0, 0)  # Indeterminate mode
        self.duplicate_scan_progress.setFixedHeight(10)
        self.duplicate_scan_progress.setFixedWidth(100)
        self.duplicate_scan_progress.hide()
        count_layout.addWidget(self.duplicate_scan_count_label)
        count_layout.addWidget(self.duplicate_scan_progress)
        count_layout.addStretch()
        folders_layout.addLayout(count_layout)
        self.library_sub_tabs.addTab(
            folders_page, i18nc("@title:tab", "Folders"))

        # Debounced count of the library images.
        self.count_update_timer = QTimer(self)
        self.count_update_timer.setSingleShot(True)
        self.count_update_timer.setInterval(500)
        self.count_update_timer.timeout.connect(self.update_duplicate_scan_count)
        for list_widget in (self.library_whitelist_list,
                            self.library_blacklist_list):
            list_widget.model().rowsInserted.connect(
                lambda *args: self.count_update_timer.start())
            list_widget.model().rowsRemoved.connect(
                lambda *args: self.count_update_timer.start())
        self.scan_hidden_dirs_checkbox.toggled.connect(
            lambda checked: self.count_update_timer.start())
        self.scan_hidden_files_checkbox.toggled.connect(
            lambda checked: self.count_update_timer.start())

        # --- Visible tags ---
        self.visible_tags_page = QWidget()
        visible_tags_layout = QVBoxLayout(self.visible_tags_page)
        visible_tags_description = QLabel(
            i18nc(
                "@label",
                "Use one regular expression per line. Whitelist matches are required when configured; blacklist matches "
                "always exclude. Matching is done against the full hierarchical tag path. Hiding a parent also hides its "
                "descendants. Used Tags are never filtered."))
        visible_tags_description.setWordWrap(True)
        visible_tags_layout.addWidget(visible_tags_description)

        self.visible_tags_mode_widget = QWidget()
        mode_layout = QHBoxLayout(self.visible_tags_mode_widget)
        mode_layout.setContentsMargins(0, 0, 0, 0)
        mode_label = QLabel(i18nc("@label:listbox", "Visible tags:"))
        self.visible_tags_mode_combo = QComboBox()
        self.visible_tags_mode_combo.addItem(
            i18nc("@item:inlistbox visible tags mode",
                  "Use those of the full library"), VISIBLE_TAGS_INHERIT)
        self.visible_tags_mode_combo.addItem(
            i18nc("@item:inlistbox visible tags mode",
                  "Add these to those of the full library"), VISIBLE_TAGS_MERGE)
        self.visible_tags_mode_combo.addItem(
            i18nc("@item:inlistbox visible tags mode",
                  "Use only these"), VISIBLE_TAGS_OVERRIDE)
        mode_tooltip = i18nc(
            "@info:tooltip",
            "How this scope decides the tags shown: with the filters of the "
            "full library, with them plus its own, or only with its own.")
        mode_label.setToolTip(mode_tooltip)
        self.visible_tags_mode_combo.setToolTip(mode_tooltip)
        self.visible_tags_mode_combo.currentIndexChanged.connect(
            self._on_visible_tags_mode_changed)
        mode_layout.addWidget(mode_label)
        mode_layout.addWidget(self.visible_tags_mode_combo)
        mode_layout.addStretch()
        visible_tags_layout.addWidget(self.visible_tags_mode_widget)

        visible_tags_controls = QHBoxLayout()
        whitelist_layout = QVBoxLayout()
        whitelist_label = QLabel(
            i18nc("@label", "Whitelist (include matches):"))
        self.visible_tags_whitelist_edit = QPlainTextEdit()
        self.visible_tags_whitelist_edit.setToolTip(
            i18nc("@info:tooltip", "Leave empty to include all tags. Enter one regular expression per line."))
        whitelist_layout.addWidget(whitelist_label)
        whitelist_layout.addWidget(self.visible_tags_whitelist_edit)
        visible_tags_controls.addLayout(whitelist_layout)

        blacklist_layout = QVBoxLayout()
        blacklist_label = QLabel(
            i18nc("@label", "Blacklist (exclude matches):"))
        self.visible_tags_blacklist_edit = QPlainTextEdit()
        self.visible_tags_blacklist_edit.setToolTip(
            i18nc("@info:tooltip", "Leave empty to exclude no tags. Enter one regular expression per line."))
        blacklist_layout.addWidget(blacklist_label)
        blacklist_layout.addWidget(self.visible_tags_blacklist_edit)
        visible_tags_controls.addLayout(blacklist_layout)
        visible_tags_layout.addLayout(visible_tags_controls)
        self.library_sub_tabs.addTab(
            self.visible_tags_page, i18nc("@title:tab", "Visible tags"))
        return library_tab

    def load_settings(self):
        """Loads settings from the application configuration."""
        # Example:
        # theme = APP_CONFIG.get("theme", "System")
        # self.theme_combo.setCurrentText(theme)

        # The number of the last tag rename that the tags shown have.
        self._last_tag_rename = last_tag_rename(APP_CONFIG)
        scan_max_level = APP_CONFIG.get(
            "scan_max_level", SCANNER_SETTINGS_DEFAULTS["scan_max_level"])
        scan_batch_size = APP_CONFIG.get(
            "scan_batch_size", SCANNER_SETTINGS_DEFAULTS["scan_batch_size"])
        scan_threads = APP_CONFIG.get(
            "generation_threads",
            SCANNER_SETTINGS_DEFAULTS.get("generation_threads", 4))
        search_engine = APP_CONFIG.get(
            "search_engine", SCANNER_SETTINGS_DEFAULTS.get("search_engine", "Native"))
        person_tags = APP_CONFIG.get(
            "person_tags", SCANNER_SETTINGS_DEFAULTS["person_tags"])
        pet_tags = APP_CONFIG.get("pet_tags", "")
        body_tags = APP_CONFIG.get("body_tags", "")
        object_tags = APP_CONFIG.get("object_tags", "")
        landmark_tags = APP_CONFIG.get("landmark_tags", "")

        face_detection_engine = APP_CONFIG.get("face_detection_engine")
        pet_detection_engine = APP_CONFIG.get("pet_detection_engine")
        body_detection_engine = APP_CONFIG.get("body_detection_engine")
        object_detection_engine = APP_CONFIG.get("object_detection_engine")
        landmark_detection_engine = APP_CONFIG.get("landmark_detection_engine")

        face_color = APP_CONFIG.get("face_box_color", DEFAULT_FACE_BOX_COLOR)
        pet_color = APP_CONFIG.get("pet_box_color", DEFAULT_PET_BOX_COLOR)
        body_color = APP_CONFIG.get("body_box_color", DEFAULT_BODY_BOX_COLOR)
        object_color = APP_CONFIG.get("object_box_color", DEFAULT_OBJECT_BOX_COLOR)
        landmark_color = APP_CONFIG.get("landmark_box_color",
                                        DEFAULT_LANDMARK_BOX_COLOR)

        mru_tags_count = APP_CONFIG.get(
            "tags_menu_max_items", TAGS_MENU_MAX_ITEMS_DEFAULT)
        face_history_count = APP_CONFIG.get(
            "faces_menu_max_items", FACES_MENU_MAX_ITEMS_DEFAULT)
        pet_history_count = APP_CONFIG.get(
            "pets_menu_max_items", FACES_MENU_MAX_ITEMS_DEFAULT)
        body_history_count = APP_CONFIG.get(
            "body_menu_max_items", FACES_MENU_MAX_ITEMS_DEFAULT)
        object_history_count = APP_CONFIG.get(
            "object_menu_max_items", FACES_MENU_MAX_ITEMS_DEFAULT)
        landmark_history_count = APP_CONFIG.get(
            "landmark_menu_max_items", FACES_MENU_MAX_ITEMS_DEFAULT)

        face_use_last_name = APP_CONFIG.get("face_use_last_name", False)
        person_recognition_enabled = APP_CONFIG.get(
            "person_recognition_enabled",
            SCANNER_SETTINGS_DEFAULTS["person_recognition_enabled"])
        unrecognized_person_tag = APP_CONFIG.get(
            "unrecognized_person_tag",
            SCANNER_SETTINGS_DEFAULTS["unrecognized_person_tag"])
        unrecognized_person_action = APP_CONFIG.get(
            "unrecognized_person_action",
            SCANNER_SETTINGS_DEFAULTS["unrecognized_person_action"])
        pet_use_last_name = APP_CONFIG.get("pet_use_last_name", False)

        body_use_last_name = APP_CONFIG.get("body_use_last_name", False)
        object_use_last_name = APP_CONFIG.get("object_use_last_name", False)
        landmark_use_last_name = APP_CONFIG.get("landmark_use_last_name", False)
        regions_reset_to_face = APP_CONFIG.get("regions_reset_to_face", False)
        region_margin = APP_CONFIG.get("region_thumbnail_margin",
                                       REGION_THUMBNAIL_MARGIN_DEFAULT)

        thumbs_refresh_interval = APP_CONFIG.get(
            "thumbnails_refresh_interval", THUMBNAILS_REFRESH_INTERVAL_DEFAULT)
        thumbs_bg_color = APP_CONFIG.get(
            "thumbnails_bg_color", THUMBNAILS_BG_COLOR_DEFAULT)
        thumbs_filename_color = APP_CONFIG.get(
            "thumbnails_filename_color", THUMBNAILS_FILENAME_COLOR_DEFAULT)
        thumbs_tags_color = APP_CONFIG.get(
            "thumbnails_tags_color", THUMBNAILS_TAGS_COLOR_DEFAULT)
        thumbs_rating_color = APP_CONFIG.get("thumbnails_rating_color",
                                             THUMBNAILS_RATING_COLOR_DEFAULT)
        thumbs_tooltip_bg_color = APP_CONFIG.get("thumbnails_tooltip_bg_color",
                                                 THUMBNAILS_TOOLTIP_BG_COLOR_DEFAULT)
        thumbs_tooltip_fg_color = APP_CONFIG.get("thumbnails_tooltip_fg_color",
                                                 THUMBNAILS_TOOLTIP_FG_COLOR_DEFAULT)
        thumbs_filename_font_size = \
            APP_CONFIG.get("thumbnails_filename_font_size",
                           THUMBNAILS_FILENAME_FONT_SIZE_DEFAULT)
        thumbs_tags_font_size = APP_CONFIG.get("thumbnails_tags_font_size",
                                               THUMBNAILS_TAGS_FONT_SIZE_DEFAULT)
        viewer_wheel_speed = APP_CONFIG.get("viewer_wheel_speed",
                                            VIEWER_WHEEL_SPEED_DEFAULT)
        viewer_auto_resize = APP_CONFIG.get("viewer_auto_resize_window",
                                            VIEWER_AUTO_RESIZE_WINDOW_DEFAULT)
        thumbs_filename_lines = APP_CONFIG.get("thumbnails_filename_lines",
                                               THUMBNAILS_FILENAME_LINES_DEFAULT)
        thumbs_tags_lines = APP_CONFIG.get("thumbnails_tags_lines",
                                           THUMBNAILS_TAGS_LINES_DEFAULT)
        show_filename = APP_CONFIG.get("thumbnails_show_filename", True)
        show_rating = APP_CONFIG.get("thumbnails_show_rating", True)
        show_tags = APP_CONFIG.get("thumbnails_show_tags", True)
        show_timeline = APP_CONFIG.get("thumbnails_timeline_enabled", True)
        filmstrip_position = APP_CONFIG.get("filmstrip_position", "bottom")

        duplicate_method = APP_CONFIG.get("duplicate_method", "histogram_hashing")
        method_idx = self.duplicate_method_combo.findData(duplicate_method)
        if method_idx != -1:
            self.duplicate_method_combo.setCurrentIndex(method_idx)

        self._is_updating_threshold = True
        duplicate_threshold = APP_CONFIG.get(
            "duplicate_threshold", SCANNER_SETTINGS_DEFAULTS["duplicate_threshold"])
        self.duplicate_threshold_slider.setValue(duplicate_threshold)
        self.duplicate_threshold_value_label.setText(f"{duplicate_threshold}%")
        self._initial_duplicate_threshold = duplicate_threshold
        self._last_confirmed_duplicate_threshold = duplicate_threshold
        self._clear_search_cache_on_save = False
        self._is_updating_threshold = False

        similar_threshold = APP_CONFIG.get(
            "similar_threshold", SCANNER_SETTINGS_DEFAULTS["similar_threshold"])
        self.similar_threshold_slider.setValue(similar_threshold)
        self.similar_threshold_value_label.setText(f"{similar_threshold}%")

        duplicate_ai_enabled = APP_CONFIG.get(
            "duplicate_ai_enabled",
            SCANNER_SETTINGS_DEFAULTS["duplicate_ai_enabled"]) \
            and HAVE_FAISS_LIBS
        self.duplicate_ai_enabled_check.setChecked(duplicate_ai_enabled)
        duplicate_ai_threshold = APP_CONFIG.get(
            "duplicate_ai_threshold",
            SCANNER_SETTINGS_DEFAULTS["duplicate_ai_threshold"])
        self.duplicate_ai_threshold_slider.setValue(duplicate_ai_threshold)
        self.duplicate_ai_threshold_value_label.setText(
            f"{duplicate_ai_threshold}%")
        self._initial_duplicate_ai_enabled = duplicate_ai_enabled
        self._initial_duplicate_ai_threshold = duplicate_ai_threshold

        default_delete_to_trash = APP_CONFIG.get("default_delete_to_trash", True)
        self.default_delete_to_trash_checkbox.setChecked(default_delete_to_trash)

        duplicate_confirm_delete = APP_CONFIG.get("duplicate_confirm_delete", True)
        self.duplicate_confirm_delete_checkbox.setChecked(duplicate_confirm_delete)
        self.duplicate_transitive_ignore_checkbox.setChecked(
            APP_CONFIG.get("duplicate_transitive_ignore", True))

        self._scopes = {name: scope_settings(name)
                        for name in (FULL_LIBRARY, *scope_names())}
        self._scope_renames = {}
        self._editing_scope = active_scope()
        self._fill_library_scope_combo(self._editing_scope)
        self._show_scope(self._editing_scope)

        self.scan_max_level_spin.setValue(scan_max_level)
        self.scan_batch_size_spin.setValue(scan_batch_size)
        self.threads_spin.setValue(scan_threads)

        # Set search engine
        if HAVE_BAGHEERASEARCH_LIB:
            self.search_engine_combo.setEnabled(True)
            if search_engine != "Baloo":
                index = self.search_engine_combo.findData("Bagheera")
                if index != -1:
                    self.search_engine_combo.setCurrentIndex(index)
            else:
                index = self.search_engine_combo.findData("Baloo")
                if index != -1:
                    self.search_engine_combo.setCurrentIndex(index)
        else:
            self.search_engine_combo.setEnabled(False)
            if SEARCH_CMD:
                index = self.search_engine_combo.findData("Baloo")
                if index != -1:
                    self.search_engine_combo.setCurrentIndex(index)
            else:
                self.search_engine_combo.setCurrentIndex(-1)

        scan_hidden_dirs = APP_CONFIG.get(
            "scan_hidden_dirs", SCANNER_SETTINGS_DEFAULTS.get("scan_hidden_dirs", False))
        self.scan_hidden_dirs_checkbox.setChecked(scan_hidden_dirs)

        scan_hidden_files = APP_CONFIG.get(
            "scan_hidden_files", SCANNER_SETTINGS_DEFAULTS.get("scan_hidden_files", False))
        self.scan_hidden_files_checkbox.setChecked(scan_hidden_files)

        self.person_tags_edit.setText(normalize_root_tags(person_tags))
        self.pet_tags_edit.setText(normalize_root_tags(pet_tags))
        self.body_tags_edit.setText(normalize_root_tags(body_tags))
        self.object_tags_edit.setText(normalize_root_tags(object_tags))
        self.landmark_tags_edit.setText(normalize_root_tags(landmark_tags))

        self.set_button_color(face_color)
        self.set_pet_button_color(pet_color)
        self.set_body_button_color(body_color)
        self.set_object_button_color(object_color)
        self.set_landmark_button_color(landmark_color)

        if self.face_engine_combo and face_detection_engine in AVAILABLE_FACE_ENGINES:
            self.face_engine_combo.setCurrentText(face_detection_engine)

        if self.pet_engine_combo and pet_detection_engine in AVAILABLE_PET_ENGINES:
            self.pet_engine_combo.setCurrentText(pet_detection_engine)

        if body_detection_engine and hasattr(self, "body_detection_engine_combo"):
            self.body_engine_combo.setCurrentText(body_detection_engine)
        if object_detection_engine and hasattr(self, "object_engine_combo"):
            self.object_engine_combo.setCurrentText(object_detection_engine)
        if landmark_detection_engine and hasattr(self, "landmark_engine_combo"):
            self.landmark_engine_combo.setCurrentText(landmark_detection_engine)

        self.mru_tags_spin.setValue(mru_tags_count)
        self.plain_tags_checkbox.setChecked(
            bool(APP_CONFIG.get("plain_tags", True)))
        self.face_history_spin.setValue(face_history_count)
        self.pet_history_spin.setValue(pet_history_count)
        self.body_history_spin.setValue(body_history_count)
        self.object_history_spin.setValue(object_history_count)
        self.landmark_history_spin.setValue(landmark_history_count)

        self.face_use_last_name_check.setChecked(face_use_last_name)
        self.person_recognition_enable_check.setChecked(person_recognition_enabled)
        self.unrecognized_person_tag_edit.setText(unrecognized_person_tag)
        action_idx = self.unrecognized_person_action_combo.findData(unrecognized_person_action)
        if action_idx != -1:
            self.unrecognized_person_action_combo.setCurrentIndex(action_idx)

        self.pet_use_last_name_check.setChecked(pet_use_last_name)
        self.body_use_last_name_check.setChecked(body_use_last_name)
        self.object_use_last_name_check.setChecked(object_use_last_name)
        self.landmark_use_last_name_check.setChecked(landmark_use_last_name)
        self.regions_reset_to_face_check.setChecked(regions_reset_to_face)
        try:
            self.region_margin_spin.setValue(int(region_margin))
        except (TypeError, ValueError):
            self.region_margin_spin.setValue(REGION_THUMBNAIL_MARGIN_DEFAULT)

        self.thumbs_refresh_spin.setValue(thumbs_refresh_interval)
        self.set_thumbs_bg_button_color(thumbs_bg_color)
        self.set_thumbs_filename_button_color(thumbs_filename_color)
        self.set_thumbs_tags_button_color(thumbs_tags_color)
        self.set_thumbs_rating_button_color(thumbs_rating_color)
        self.set_thumbs_tooltip_bg_button_color(thumbs_tooltip_bg_color)
        self.set_thumbs_tooltip_fg_button_color(thumbs_tooltip_fg_color)
        self.filename_font_size_spin.setValue(thumbs_filename_font_size)
        self.tags_font_size_spin.setValue(thumbs_tags_font_size)
        self.viewer_wheel_spin.setValue(viewer_wheel_speed)
        self.viewer_auto_resize_check.setChecked(viewer_auto_resize)
        self.filename_lines_spin.setValue(thumbs_filename_lines)
        self.folder_name_lines_spin.setValue(APP_CONFIG.get(
            "thumbnails_folder_name_lines", THUMBNAILS_FOLDER_NAME_LINES_DEFAULT))
        self.tags_lines_spin.setValue(thumbs_tags_lines)
        self.show_filename_check.setChecked(show_filename)
        self.show_rating_check.setChecked(show_rating)
        self.show_tags_check.setChecked(show_tags)
        self.show_timeline_check.setChecked(show_timeline)

        self.scan_hidden_dirs_checkbox.setChecked(scan_hidden_dirs)
        self.scan_hidden_files_checkbox.setChecked(scan_hidden_files)

        pos_map = {
            'bottom': i18nc("@label", "Bottom"),
            'left': i18nc("@label", "Left"),
            'top': i18nc("@label", "Top"),
            'right': i18nc("@label", "Right")
        }
        self.filmstrip_pos_combo.setCurrentText(
            pos_map.get(filmstrip_position, i18nc("@label", "Bottom")))
        self.update_mediapipe_status()

        mru_tags = APP_CONFIG.get("mru_tags", [])
        self.quick_tags_list.clear()
        for tag in mru_tags:
            self.quick_tags_list.addItem(tag)
        self.update_duplicate_scan_count()

    def set_button_color(self, color_str):
        """Sets the background color of the button and stores the value."""
        self.face_color_btn.setStyleSheet(
            f"background-color: {color_str}; border: 1px solid gray;")
        self.current_face_color = color_str

    def choose_face_color(self):
        """Opens a color picker dialog."""
        color = QColorDialog.getColor(QColor(self.current_face_color), self)
        if color.isValid():
            self.set_button_color(color.name())

    def set_pet_button_color(self, color_str):
        """Sets the background color of the pet button and stores the value."""
        self.pet_color_btn.setStyleSheet(
            f"background-color: {color_str}; border: 1px solid gray;")
        self.current_pet_color = color_str

    def choose_pet_color(self):
        """Opens a color picker dialog for pet box."""
        color = QColorDialog.getColor(QColor(self.current_pet_color), self)
        if color.isValid():
            self.set_pet_button_color(color.name())

    def set_body_button_color(self, color_str):
        """Sets the background color of the body button and stores the value."""
        self.body_color_btn.setStyleSheet(
            f"background-color: {color_str}; border: 1px solid gray;")
        self.current_body_color = color_str

    def choose_body_color(self):
        """Opens a color picker dialog for body box."""
        color = QColorDialog.getColor(QColor(self.current_body_color), self)
        if color.isValid():
            self.set_body_button_color(color.name())

    def set_object_button_color(self, color_str):
        """Sets the background color of the object button."""
        self.object_color_btn.setStyleSheet(
            f"background-color: {color_str}; border: 1px solid gray;")
        self.current_object_color = color_str

    def choose_object_color(self):
        """Opens a color picker dialog for object box."""
        color = QColorDialog.getColor(QColor(self.current_object_color), self)
        if color.isValid():
            self.set_object_button_color(color.name())

    def set_landmark_button_color(self, color_str):
        """Sets the background color of the landmark button."""
        self.landmark_color_btn.setStyleSheet(
            f"background-color: {color_str}; border: 1px solid gray;")
        self.current_landmark_color = color_str

    def choose_landmark_color(self):
        """Opens a color picker dialog for landmark box."""
        color = QColorDialog.getColor(QColor(self.current_landmark_color), self)
        if color.isValid():
            self.set_landmark_button_color(color.name())

    def set_thumbs_bg_button_color(self, color_str):
        """Sets the background color of the button and stores the value."""
        self.thumbs_bg_color_btn.setStyleSheet(
            f"background-color: {color_str}; border: 1px solid gray;")
        self.current_thumbs_bg_color = color_str

    def choose_thumbs_bg_color(self):
        """Opens a color picker dialog."""
        color = QColorDialog.getColor(QColor(self.current_thumbs_bg_color), self)
        if color.isValid():
            self.set_thumbs_bg_button_color(color.name())

    def set_thumbs_filename_button_color(self, color_str):
        """Sets the background color of the button and stores the value."""
        self.thumbs_filename_color_btn.setStyleSheet(
            f"background-color: {color_str}; border: 1px solid gray;")
        self.current_thumbs_filename_color = color_str

    def choose_thumbs_filename_color(self):
        """Opens a color picker dialog."""
        color = QColorDialog.getColor(QColor(self.current_thumbs_filename_color), self)
        if color.isValid():
            self.set_thumbs_filename_button_color(color.name())

    def set_thumbs_tags_button_color(self, color_str):
        """Sets the background color of the button and stores the value."""
        self.thumbs_tags_color_btn.setStyleSheet(
            f"background-color: {color_str}; border: 1px solid gray;")
        self.current_thumbs_tags_color = color_str

    def choose_thumbs_tags_color(self):
        """Opens a color picker dialog."""
        color = QColorDialog.getColor(QColor(self.current_thumbs_tags_color), self)
        if color.isValid():
            self.set_thumbs_tags_button_color(color.name())

    def set_thumbs_rating_button_color(self, color_str):
        """Sets the background color of the button and stores the value."""
        self.thumbs_rating_color_btn.setStyleSheet(
            f"background-color: {color_str}; border: 1px solid gray;")
        self.current_thumbs_rating_color = color_str

    def choose_thumbs_rating_color(self):
        """Opens a color picker dialog."""
        color = QColorDialog.getColor(QColor(self.current_thumbs_rating_color), self)
        if color.isValid():
            self.set_thumbs_rating_button_color(color.name())

    def set_thumbs_tooltip_fg_button_color(self, color_str):
        """Sets the background color of the button and stores the value."""
        self.thumbs_tooltip_fg_color_btn.setStyleSheet(
            f"background-color: {color_str}; border: 1px solid gray;")
        self.current_thumbs_tooltip_fg_color = color_str

    def choose_thumbs_tooltip_fg_color(self):
        """Opens a color picker dialog."""
        color = QColorDialog.getColor(
            QColor(self.current_thumbs_tooltip_fg_color), self)
        if color.isValid():
            self.set_thumbs_tooltip_fg_button_color(color.name())

    def set_thumbs_tooltip_bg_button_color(self, color_str):
        """Sets the background color of the button and stores the value."""
        self.thumbs_tooltip_bg_color_btn.setStyleSheet(
            f"background-color: {color_str}; border: 1px solid gray;")
        self.current_thumbs_tooltip_bg_color = color_str

    def choose_thumbs_tooltip_bg_color(self):
        """Opens a color picker dialog."""
        color = QColorDialog.getColor(
            QColor(self.current_thumbs_tooltip_bg_color), self)
        if color.isValid():
            self.set_thumbs_tooltip_bg_button_color(color.name())

    def update_mediapipe_status(self):
        """Checks the MediaPipe model files and updates the UI accordingly.

        The models are validated in the background (see ModelStatusChecker);
        the engine choices and download buttons change when it finishes.
        """
        face_model = pet_model = None
        if self.face_engine_combo and "mediapipe" in AVAILABLE_FACE_ENGINES:
            face_model = (MEDIAPIPE_FACE_MODEL_PATH, MEDIAPIPE_FACE_MODEL_SHA256)
        elif self.download_model_btn:
            self.download_model_btn.hide()

        if not AVAILABLE_PET_ENGINES:
            self.pet_engine_combo.setEnabled(False)
            self.pet_tags_edit.setEnabled(False)
            self.pet_history_spin.setEnabled(False)
            self.pet_color_btn.setEnabled(False)
            if self.download_pet_model_btn:
                self.download_pet_model_btn.hide()
        elif "mediapipe" in AVAILABLE_PET_ENGINES:
            pet_model = (MEDIAPIPE_OBJECT_MODEL_PATH, MEDIAPIPE_OBJECT_MODEL_SHA256)
        elif self.download_pet_model_btn:
            self.download_pet_model_btn.hide()

        self._stop_model_checker()
        if face_model is None and pet_model is None:
            return
        checker = ModelStatusChecker(face_model, pet_model)
        checker.status_ready.connect(self._apply_mediapipe_status)
        checker.finished.connect(self._on_model_checker_finished)
        self.model_checker = checker
        checker.start()

    def _apply_mediapipe_status(self, face_valid, pet_valid):
        if self.sender() is not self.model_checker:
            return  # an earlier check
        if face_valid is not None:
            mediapipe_index = self.face_engine_combo.findText("mediapipe")
            if mediapipe_index != -1:
                item = self.face_engine_combo.model().item(mediapipe_index)
                if item:
                    item.setEnabled(face_valid)

            if self.download_model_btn:
                self.download_model_btn.setVisible(not face_valid)

            if self.face_engine_combo.currentText() == "mediapipe" and not face_valid:
                for i in range(self.face_engine_combo.count()):
                    if self.face_engine_combo.model().item(i).isEnabled():
                        self.face_engine_combo.setCurrentIndex(i)
                        break
        if pet_valid is not None and self.download_pet_model_btn:
            self.download_pet_model_btn.setVisible(not pet_valid)

    def _on_model_checker_finished(self):
        if self.sender() is self.model_checker:
            self.model_checker = None

    def _stop_model_checker(self):
        checker = self.model_checker
        self.model_checker = None
        if checker is not None and checker.isRunning():
            # Not waited for: a blocked validation is abandoned, and its
            # result is ignored (see _apply_mediapipe_status).
            stop_thread(checker, timeout_ms=0)

    def start_model_download(self):
        """Starts the background thread to download the MediaPipe model."""
        if self.downloader_thread and self.downloader_thread.isRunning():
            return
        self.downloader_thread = ModelDownloader(
            MEDIAPIPE_FACE_MODEL_URL, MEDIAPIPE_FACE_MODEL_PATH,
            MEDIAPIPE_FACE_MODEL_SHA256, self)
        self.downloader_thread.download_complete.connect(self.on_download_finished)
        self.downloader_thread.finished.connect(self._on_downloader_finished)

        self.progress_dialog = QProgressDialog(
            i18nc("@info", "Downloading MediaPipe face detection model..."), i18nc("@label", "Cancel"), 0, 0, self)
        self.progress_dialog.setWindowTitle(i18nc("@title:window", "Downloading Model"))
        self.progress_dialog.setWindowModality(Qt.WindowModal)
        self.progress_dialog.canceled.connect(self.downloader_thread.stop)
        self.progress_dialog.show()

        self.downloader_thread.start()

    def start_pet_model_download(self):
        """Starts the background thread to download the MediaPipe Object model."""
        if self.downloader_thread and self.downloader_thread.isRunning():
            return
        self.downloader_thread = ModelDownloader(
            MEDIAPIPE_OBJECT_MODEL_URL, MEDIAPIPE_OBJECT_MODEL_PATH,
            MEDIAPIPE_OBJECT_MODEL_SHA256, self)
        self.downloader_thread.download_complete.connect(self.on_download_finished)
        self.downloader_thread.finished.connect(self._on_downloader_finished)

        self.progress_dialog = QProgressDialog(
            i18nc("@info", "Downloading MediaPipe face detection model..."), i18nc("@label", "Cancel"), 0, 0, self)
        self.progress_dialog.setWindowTitle(i18nc("@title:window", "Downloading Model"))
        self.progress_dialog.setWindowModality(Qt.WindowModal)
        self.progress_dialog.canceled.connect(self.downloader_thread.stop)
        self.progress_dialog.show()

        self.downloader_thread.start()

    def _validate_region_root_tags(self):
        """Reject root tags assigned to more than one region type."""
        edits = {
            "person_tags": (self.person_tags_edit,
                            i18nc("@label", "Person tags:")),
            "pet_tags": (self.pet_tags_edit, i18nc("@label", "Pet tags:")),
            "body_tags": (self.body_tags_edit,
                          i18nc("@label", "Body tags:")),
            "object_tags": (self.object_tags_edit,
                            i18nc("@label", "Object tags:")),
            "landmark_tags": (self.landmark_tags_edit,
                              i18nc("@label", "Landmark tags:")),
        }
        duplicate = find_duplicate_region_root(
            {key: edit.text() for key, (edit, _label) in edits.items()})
        if duplicate is None:
            return True
        root, first_key, second_key = duplicate
        QMessageBox.warning(
            self,
            i18nc("@title:window", "Duplicated root tag"),
            i18nc(
                "@info",
                "The root tag '%1' is set in both %2 and %3. A root tag can only belong to one region type.",
                root,
                edits[first_key][1].rstrip(":"),
                edits[second_key][1].rstrip(":")))
        edits[second_key][0].setFocus()
        return False

    def _root_tags_validator(self):
        """Validator that rejects '/' so only root tags can be entered."""
        return QRegularExpressionValidator(QRegularExpression(r"[^/]*"), self)

    def accept(self):
        """Saves settings and closes the dialog."""
        if not self._validate_visible_tag_patterns():
            return

        if not self._validate_region_root_tags():
            return

        # Before the tags of the dialog replace those of the configuration.
        follow_saved_tag_renames(APP_CONFIG)
        APP_CONFIG["scan_max_level"] = self.scan_max_level_spin.value()
        APP_CONFIG["scan_hidden_dirs"] = self.scan_hidden_dirs_checkbox.isChecked()
        APP_CONFIG["scan_hidden_files"] = self.scan_hidden_files_checkbox.isChecked()
        APP_CONFIG["generation_threads"] = self.threads_spin.value()
        APP_CONFIG["scan_batch_size"] = self.scan_batch_size_spin.value()
        if HAVE_BAGHEERASEARCH_LIB:
            APP_CONFIG["search_engine"] = self.search_engine_combo.currentData()
        APP_CONFIG["person_tags"] = normalize_root_tags(
            self.person_tags_edit.text())
        APP_CONFIG["pet_tags"] = normalize_root_tags(
            self.pet_tags_edit.text())
        APP_CONFIG["body_tags"] = normalize_root_tags(
            self.body_tags_edit.text())
        APP_CONFIG["object_tags"] = normalize_root_tags(
            self.object_tags_edit.text())
        APP_CONFIG["landmark_tags"] = normalize_root_tags(
            self.landmark_tags_edit.text())
        APP_CONFIG["face_box_color"] = self.current_face_color
        APP_CONFIG["pet_box_color"] = self.current_pet_color
        APP_CONFIG["body_box_color"] = self.current_body_color
        APP_CONFIG["object_box_color"] = self.current_object_color
        APP_CONFIG["landmark_box_color"] = self.current_landmark_color
        APP_CONFIG["tags_menu_max_items"] = self.mru_tags_spin.value()
        APP_CONFIG["plain_tags"] = self.plain_tags_checkbox.isChecked()
        APP_CONFIG["faces_menu_max_items"] = self.face_history_spin.value()
        APP_CONFIG["pets_menu_max_items"] = self.pet_history_spin.value()
        APP_CONFIG["body_menu_max_items"] = self.body_history_spin.value()
        APP_CONFIG["object_menu_max_items"] = self.object_history_spin.value()
        APP_CONFIG["landmark_menu_max_items"] = self.landmark_history_spin.value()

        APP_CONFIG["thumbnails_refresh_interval"] = self.thumbs_refresh_spin.value()
        APP_CONFIG["face_use_last_name"] = self.face_use_last_name_check.isChecked()
        APP_CONFIG["person_recognition_enabled"] = \
            self.person_recognition_enable_check.isChecked()
        APP_CONFIG["unrecognized_person_tag"] = \
            self.unrecognized_person_tag_edit.text()
        APP_CONFIG["unrecognized_person_action"] = \
            self.unrecognized_person_action_combo.currentData()

        APP_CONFIG["pet_use_last_name"] = self.pet_use_last_name_check.isChecked()
        APP_CONFIG["body_use_last_name"] = self.body_use_last_name_check.isChecked()
        APP_CONFIG["object_use_last_name"] = self.object_use_last_name_check.isChecked()
        APP_CONFIG["landmark_use_last_name"] = self.landmark_use_last_name_check.isChecked()
        APP_CONFIG["regions_reset_to_face"] = self.regions_reset_to_face_check.isChecked()
        APP_CONFIG["region_thumbnail_margin"] = self.region_margin_spin.value()

        APP_CONFIG["thumbnails_bg_color"] = self.current_thumbs_bg_color
        APP_CONFIG["thumbnails_filename_color"] = self.current_thumbs_filename_color
        APP_CONFIG["thumbnails_tags_color"] = self.current_thumbs_tags_color
        APP_CONFIG["thumbnails_rating_color"] = self.current_thumbs_rating_color
        APP_CONFIG["thumbnails_tooltip_bg_color"] = \
            self.current_thumbs_tooltip_bg_color
        APP_CONFIG["thumbnails_tooltip_fg_color"] = \
            self.current_thumbs_tooltip_fg_color
        APP_CONFIG["thumbnails_filename_font_size"] = \
            self.filename_font_size_spin.value()
        APP_CONFIG["thumbnails_tags_font_size"] = self.tags_font_size_spin.value()

        APP_CONFIG["thumbnails_filename_lines"] = self.filename_lines_spin.value()
        APP_CONFIG["thumbnails_folder_name_lines"] = \
            self.folder_name_lines_spin.value()
        APP_CONFIG["thumbnails_tags_lines"] = self.tags_lines_spin.value()
        APP_CONFIG["thumbnails_show_filename"] = self.show_filename_check.isChecked()
        APP_CONFIG["thumbnails_show_rating"] = self.show_rating_check.isChecked()
        APP_CONFIG["thumbnails_show_tags"] = self.show_tags_check.isChecked()
        APP_CONFIG["thumbnails_timeline_enabled"] = \
            self.show_timeline_check.isChecked()
        APP_CONFIG["viewer_wheel_speed"] = self.viewer_wheel_spin.value()
        APP_CONFIG["duplicate_method"] = self.duplicate_method_combo.currentData()
        APP_CONFIG["duplicate_threshold"] = self.duplicate_threshold_slider.value()
        APP_CONFIG["similar_threshold"] = self.similar_threshold_slider.value()
        APP_CONFIG["duplicate_ai_enabled"] = \
            self.duplicate_ai_enabled_check.isChecked()
        APP_CONFIG["duplicate_ai_threshold"] = \
            self.duplicate_ai_threshold_slider.value()
        APP_CONFIG["default_delete_to_trash"] = \
            self.default_delete_to_trash_checkbox.isChecked()
        APP_CONFIG["duplicate_confirm_delete"] = \
            self.duplicate_confirm_delete_checkbox.isChecked()
        APP_CONFIG["duplicate_transitive_ignore"] = \
            self.duplicate_transitive_ignore_checkbox.isChecked()
        self._store_scope()
        set_scopes(self._scopes)
        for old, new in self._scope_renames.items():
            # A scope given with --library (or the saved one) was renamed.
            rename_session_value(LIBRARY_SCOPE_KEY, old, new)
        set_active_scope(self._editing_scope)

        qt_tags = [
            self.quick_tags_list.item(i).text()
            for i in range(self.quick_tags_list.count())
        ]
        APP_CONFIG["mru_tags"] = qt_tags

        APP_CONFIG["viewer_auto_resize_window"] = \
            self.viewer_auto_resize_check.isChecked()
        if self.face_engine_combo is not None:
            APP_CONFIG["face_detection_engine"] = \
                self.face_engine_combo.currentText()
        if self.pet_engine_combo.count() > 0:
            APP_CONFIG["pet_detection_engine"] = \
                self.pet_engine_combo.currentText()
        if hasattr(self, "object_engine_combo"):
            APP_CONFIG["body_detection_engine"] = self.body_engine_combo.currentText()
        if hasattr(self, "object_engine_combo"):
            APP_CONFIG["object_detection_engine"] = \
                self.object_engine_combo.currentText()
        if hasattr(self, "landmark_engine_combo"):
            APP_CONFIG["landmark_detection_engine"] = \
                self.landmark_engine_combo.currentText()

        pos_map_inv = {
            i18nc("@label", "Bottom"): 'bottom',
            i18nc("@label", "Left"): 'left',
            i18nc("@label", "Top"): 'top',
            i18nc("@label", "Right"): 'right'
        }
        selected_text = self.filmstrip_pos_combo.currentText()
        APP_CONFIG["filmstrip_position"] = pos_map_inv.get(selected_text, 'bottom')

        # The tags shown do not have the renames made in another application
        # while the dialog was open.
        shown_tags = {key: APP_CONFIG[key]
                      for key in (*REGION_ROOT_TAG_KEYS, "mru_tags")}
        for _number, old_tag, new_tag in tag_renames(
                APP_CONFIG, self._last_tag_rename):
            rename_tag_values(shown_tags, old_tag, new_tag)
        APP_CONFIG.update(shown_tags)

        save_app_config()

        if getattr(self, "_clear_search_cache_on_save", False):
            cleared = False
            parent = self.parent()
            if parent and hasattr(parent, "duplicate_cache") and parent.duplicate_cache:
                cleared = parent.duplicate_cache.clear_pending()
            if not cleared and os.path.exists(DUPLICATE_CACHE_PATH):
                try:
                    from .duplicatecache import DuplicateCache
                    cache = DuplicateCache()
                    try:
                        cache.clear_pending()
                    finally:
                        cache.lmdb_close()
                except Exception:  # noqa: BLE001 - the settings are saved
                    logger.warning("Could not clear the pending duplicates",
                                   exc_info=True)
        super().accept()

    def _on_duplicate_ai_enabled_changed(self, checked):
        """Remembers to clear the pending cache when AI detection toggles on."""
        if self._initial_duplicate_ai_enabled is not None \
                and checked != self._initial_duplicate_ai_enabled:
            self._clear_search_cache_on_save = True

    def _on_duplicate_ai_threshold_changed(self, value):
        """Remembers to clear pending cache when the AI threshold changes."""
        if self._initial_duplicate_ai_threshold is not None \
                and value != self._initial_duplicate_ai_threshold:
            self._clear_search_cache_on_save = True

    def _on_duplicate_threshold_pressed(self):
        """Track slider mouse press."""
        self._is_slider_down = True

    def _on_duplicate_threshold_released(self):
        """Track slider mouse release and check for threshold change."""
        self._is_slider_down = False
        self._check_duplicate_threshold_change()

    def _on_duplicate_threshold_value_changed(self, value):
        """Update label and handle non-drag value changes."""
        self.duplicate_threshold_value_label.setText(f"{value}%")
        if not self._is_slider_down and not getattr(self, "_is_updating_threshold", False):
            self._check_duplicate_threshold_change()

    def _check_duplicate_threshold_change(self):
        """Checks if duplicate threshold changed, asks for confirmation, and reverts if cancelled."""
        if getattr(self, "_is_updating_threshold", False):
            return
        current_val = self.duplicate_threshold_slider.value()
        if (self._last_confirmed_duplicate_threshold is not None and
                current_val != self._last_confirmed_duplicate_threshold):
            confirm = QMessageBox(self)
            confirm.setIcon(QMessageBox.Warning)
            confirm.setWindowTitle(i18nc("@title:window", "Confirm Similarity Threshold Change"))
            confirm.setText(i18nc(
                "@info",
                "Changing the duplicates similarity threshold will delete existing search caches when configuration is "
                "saved.\n"
                "\n"
                "Do you want to continue?"))
            confirm.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            confirm.setDefaultButton(QMessageBox.No)

            if confirm.exec() == QMessageBox.Yes:
                self._last_confirmed_duplicate_threshold = current_val
                if current_val != self._initial_duplicate_threshold:
                    self._clear_search_cache_on_save = True
                else:
                    self._clear_search_cache_on_save = False
            else:
                self._is_updating_threshold = True
                self.duplicate_threshold_slider.setValue(
                    self._last_confirmed_duplicate_threshold)
                self.duplicate_threshold_value_label.setText(
                    f"{self._last_confirmed_duplicate_threshold}%")
                self._is_updating_threshold = False

    def on_download_finished(self, success, message):
        """Handles the result of the model download thread."""
        if self.sender() is not self.downloader_thread:
            return
        self.progress_dialog.close()

        if success:
            QMessageBox.information(
                self, i18nc("@title:window", "Download Complete"),
                i18nc("@info", "The MediaPipe model has been downloaded successfully."))
        else:
            QMessageBox.critical(self, i18nc("@title:window", "Download Error"),
                                 i18nc("@info", "Failed to download the MediaPipe model: %1", message))
        self.update_mediapipe_status()

    def _on_downloader_finished(self):
        if self.sender() is self.downloader_thread:
            self.downloader_thread = None

    def _stop_downloader_thread(self):
        worker = self.downloader_thread
        self.downloader_thread = None
        if worker and worker.isRunning():
            # The download itself is abandoned when stopped (see
            # modeldownload.download_model).
            stop_thread(worker, request_stop=worker.stop)

    def _stop_counter_thread(self):
        if self.counter_thread and self.counter_thread.isRunning():
            try:
                self.counter_thread.count_updated.disconnect()
                self.counter_thread.count_failed.disconnect()
                self.counter_thread.finished.disconnect()
            except Exception:
                pass
            stop_thread(self.counter_thread)
            self.counter_thread = None

    def done(self, r):
        self._stop_downloader_thread()
        self._stop_counter_thread()
        self._stop_model_checker()
        super().done(r)

    def closeEvent(self, event):
        self._stop_downloader_thread()
        self._stop_counter_thread()
        self._stop_model_checker()
        super().closeEvent(event)

    def add_quick_tag(self):
        """Opens a text input dialog to add a new quick tag."""
        tag, ok = QInputDialog.getText(
            self, i18nc("@title:window", "New Tag"), i18nc("@label:textbox", "Enter tag name (use / for hierarchy):"))
        if ok and tag.strip():
            t = tag.strip()
            # Avoid duplicates
            found = False
            for i in range(self.quick_tags_list.count()):
                if self.quick_tags_list.item(i).text() == t:
                    found = True
                    break
            if not found:
                self.quick_tags_list.addItem(t)

    def remove_quick_tag(self):
        """Removes the selected quick tags."""
        for item in self.quick_tags_list.selectedItems():
            self.quick_tags_list.takeItem(self.quick_tags_list.row(item))

    def _add_path_to_list(self, list_widget, path):
        """Adds a path to a QListWidget with existence validation."""
        path = os.path.abspath(os.path.expanduser(path.strip()))
        if not path:
            return

        to_remove = []
        for i in range(list_widget.count()):
            existing_p = list_widget.item(i).text()
            if existing_p == path:
                return

            # If a parent folder already exists, do not add this subfolder.
            if path.startswith(existing_p + os.sep):
                return

            # If the new path is a parent of an existing one, mark it for removal.
            if existing_p.startswith(path + os.sep):
                to_remove.append(i)

        # Remove unnecessary subfolders (reverse order to not alter indices).
        for i in sorted(to_remove, reverse=True):
            list_widget.takeItem(i)

        item = QListWidgetItem(path)
        if not os.path.isdir(path):
            item.setForeground(QColor("red"))
            item.setToolTip(
                i18nc("@info:tooltip", "Warning: Path not found or is not a directory: %1", path))
        list_widget.addItem(item)

    @staticmethod
    def _list_paths(list_widget):
        return [list_widget.item(i).text() for i in range(list_widget.count())]

    def _store_scope(self):
        """Keep the settings shown for the scope being edited."""
        scope = self._scopes.setdefault(self._editing_scope, {})
        scope["whitelist"] = self._list_paths(self.library_whitelist_list)
        scope["blacklist"] = self._list_paths(self.library_blacklist_list)
        if self._visible_tags_editable():
            # Read-only edits show the full library's filters instead.
            self._store_visible_tags(scope)
        if self._editing_scope != FULL_LIBRARY:
            scope["visible_tags_mode"] = \
                self.visible_tags_mode_combo.currentData()

    def _store_visible_tags(self, scope):
        scope["visible_tags_whitelist"] = \
            self.visible_tags_whitelist_edit.toPlainText().splitlines()
        scope["visible_tags_blacklist"] = \
            self.visible_tags_blacklist_edit.toPlainText().splitlines()

    def _show_scope(self, name):
        """Show the settings of a scope and edit them from now on."""
        self._editing_scope = name
        scope = self._scopes.get(name) or normalize_scope(
            {}, named=name != FULL_LIBRARY)
        for list_widget, key in ((self.library_whitelist_list, "whitelist"),
                                 (self.library_blacklist_list, "blacklist")):
            list_widget.clear()
            for path in scope.get(key, []):
                self._add_path_to_list(list_widget, path)
        is_scope = name != FULL_LIBRARY
        mode = scope.get("visible_tags_mode", VISIBLE_TAGS_INHERIT)
        combo = self.visible_tags_mode_combo
        combo.blockSignals(True)
        combo.setCurrentIndex(max(0, combo.findData(mode)))
        combo.blockSignals(False)
        self._visible_tags_mode = mode if is_scope else None
        self.visible_tags_mode_widget.setVisible(is_scope)
        self._show_visible_tags()
        self.library_scope_rename_btn.setEnabled(is_scope)
        self.library_scope_remove_btn.setEnabled(is_scope)
        self.count_update_timer.start()

    def _visible_tags_editable(self):
        """Whether the visible tag edits hold the filters of the scope shown.

        A scope that uses the full library's filters shows them read-only.
        """
        return self._editing_scope == FULL_LIBRARY or \
            self._visible_tags_mode != VISIBLE_TAGS_INHERIT

    def _show_visible_tags(self):
        editable = self._visible_tags_editable()
        source = self._scopes.get(
            self._editing_scope if editable else FULL_LIBRARY) or {}
        for edit, key in ((self.visible_tags_whitelist_edit,
                           "visible_tags_whitelist"),
                          (self.visible_tags_blacklist_edit,
                           "visible_tags_blacklist")):
            edit.setPlainText("\n".join(source.get(key, [])))
            edit.setReadOnly(not editable)
            edit.setEnabled(editable)

    def _on_visible_tags_mode_changed(self, _index):
        scope = self._scopes.setdefault(self._editing_scope, {})
        if self._visible_tags_editable():
            self._store_visible_tags(scope)
        self._visible_tags_mode = self.visible_tags_mode_combo.currentData()
        scope["visible_tags_mode"] = self._visible_tags_mode
        self._show_visible_tags()

    def _fill_library_scope_combo(self, selected):
        combo = self.library_scope_combo
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(i18nc("@item:inlistbox library scope", "Full library"),
                      FULL_LIBRARY)
        names = sorted((name for name in self._scopes
                        if name != FULL_LIBRARY),
                       key=lambda name: (name.casefold(), name))
        for name in names:
            combo.addItem(name, name)
        combo.setCurrentIndex(max(0, combo.findData(selected)))
        combo.blockSignals(False)

    def _select_library_scope(self, name):
        """Show a scope, keeping the edits of the one shown."""
        self._store_scope()
        self._fill_library_scope_combo(name)
        self._show_scope(name)

    def _on_library_scope_changed(self, index):
        name = self.library_scope_combo.itemData(index)
        if name is None or name == self._editing_scope:
            return
        self._store_scope()
        self._show_scope(name)

    def _validate_visible_tag_patterns(self):
        """Check the regular expressions of every scope.

        Shows the first invalid one and returns False when there is one.
        """
        self._store_scope()
        names = [FULL_LIBRARY] + sorted(
            name for name in self._scopes if name != FULL_LIBRARY)
        edits = (("visible_tags_whitelist", self.visible_tags_whitelist_edit),
                 ("visible_tags_blacklist", self.visible_tags_blacklist_edit))
        for name in names:
            scope = self._scopes[name]
            if name != FULL_LIBRARY and \
                    scope.get("visible_tags_mode") == VISIBLE_TAGS_INHERIT:
                continue  # Its own filters are not used.
            for key, edit in edits:
                for pattern in scope.get(key, []):
                    pattern = pattern.strip()
                    if not pattern:
                        continue
                    try:
                        re.compile(pattern)
                    except re.error as error:
                        self._select_library_scope(name)
                        self.settings_tabs.setCurrentWidget(self.library_tab)
                        self.library_sub_tabs.setCurrentWidget(
                            self.visible_tags_page)
                        QMessageBox.warning(
                            self,
                            i18nc("@title:window", "Invalid regular expression"),
                            i18nc("@info", "Invalid regular expression '%1':\n%2",
                                  pattern, error))
                        edit.setFocus()
                        return False
        return True

    def _ask_library_scope_name(self, title, current=""):
        """Ask for a new scope name; return it, or None when cancelled."""
        while True:
            name, ok = QInputDialog.getText(
                self, title, i18nc("@label:textbox", "Name:"),
                QLineEdit.Normal, current)
            name = name.strip() if ok else ""
            if not name or name == current:
                return None
            if name not in self._scopes:
                return name
            QMessageBox.warning(
                self, title,
                i18nc("@info", "A library scope named \"%1\" already exists.",
                      name))
            current = name

    def add_library_scope(self):
        """Create a scope starting with the folders shown.

        A scope created from the full library uses its visible tags; one
        created from another scope copies all its settings.
        """
        name = self._ask_library_scope_name(
            i18nc("@title:window", "New Library Scope"))
        if name is None:
            return
        self._store_scope()
        source = self._scopes[self._editing_scope]
        if self._editing_scope == FULL_LIBRARY:
            source = {"whitelist": source["whitelist"],
                      "blacklist": source["blacklist"]}
        self._scopes[name] = normalize_scope(source)
        self._fill_library_scope_combo(name)
        self._show_scope(name)

    def rename_library_scope(self):
        old = self._editing_scope
        if old == FULL_LIBRARY:
            return
        name = self._ask_library_scope_name(
            i18nc("@title:window", "Rename Library Scope"), old)
        if name is None:
            return
        self._store_scope()
        self._scopes[name] = self._scopes.pop(old)
        original = next((first for first, current in
                         self._scope_renames.items() if current == old), old)
        self._scope_renames[original] = name
        self._editing_scope = name
        self._fill_library_scope_combo(name)

    def remove_library_scope(self):
        name = self._editing_scope
        if name == FULL_LIBRARY:
            return
        answer = QMessageBox.question(
            self, i18nc("@title:window", "Delete Library Scope"),
            i18nc("@info", "Delete the library scope \"%1\"? Its folders "
                  "are not changed.", name))
        if answer != QMessageBox.Yes:
            return
        del self._scopes[name]
        self._fill_library_scope_combo(FULL_LIBRARY)
        self._show_scope(FULL_LIBRARY)

    def add_whitelist_path(self):
        """Opens a directory dialog to add a folder to the whitelist."""
        dir_path = QFileDialog.getExistingDirectory(self, i18nc("@title:window", "Select"))
        if dir_path:
            self._add_path_to_list(self.library_whitelist_list, dir_path)

    def remove_whitelist_path(self):
        """Removes the selected folders from the whitelist list."""
        for item in self.library_whitelist_list.selectedItems():
            self.library_whitelist_list.takeItem(
                self.library_whitelist_list.row(item))

    def add_blacklist_path(self):
        """Opens a directory dialog to add a folder to the blacklist."""
        dir_path = QFileDialog.getExistingDirectory(self, i18nc("@title:window", "Select"))
        if dir_path:
            self._add_path_to_list(self.library_blacklist_list, dir_path)

    def remove_blacklist_path(self):
        """Removes the selected folders from the blacklist list."""
        for item in self.library_blacklist_list.selectedItems():
            self.library_blacklist_list.takeItem(
                self.library_blacklist_list.row(item))

    def update_duplicate_scan_count(self):
        """Count the images of the folders shown in the Library tab."""
        self._stop_counter_thread()

        whitelist_paths = [self.library_whitelist_list.item(i).text()
                           for i in range(self.library_whitelist_list.count())]
        blacklist_paths = [self.library_blacklist_list.item(i).text()
                           for i in range(self.library_blacklist_list.count())]

        whitelist = [os.path.abspath(os.path.expanduser(p.strip()))
                     for p in whitelist_paths if p.strip()]
        blacklist = {os.path.abspath(os.path.expanduser(p.strip()))
                     for p in blacklist_paths if p.strip()}

        if not whitelist:
            self.duplicate_scan_count_label.setText(
                i18nc("@label", "Images in the library: %1", 0))
            self.duplicate_scan_progress.hide()
            return

        self.duplicate_scan_progress.show()
        self.counter_thread = DuplicateFileCounter(
            whitelist, blacklist, IMAGE_EXTENSIONS,
            self.scan_hidden_dirs_checkbox.isChecked(),
            self.scan_hidden_files_checkbox.isChecked())
        self.counter_thread.count_updated.connect(self._on_counter_updated)
        self.counter_thread.count_failed.connect(self._on_counter_failed)
        self.counter_thread.finished.connect(self._on_counter_finished)
        self.counter_thread.start()

    def _on_counter_updated(self, c):
        try:
            self.duplicate_scan_count_label.setText(
                i18nc("@label", "Images in the library: %1", c))
        except RuntimeError:
            pass

    def _on_counter_finished(self):
        try:
            self.duplicate_scan_progress.hide()
        except RuntimeError:
            pass

    def _on_counter_failed(self, error):
        self.duplicate_scan_count_label.setText(
            i18nc("@info:status", "Library scan failed: %1", error))
