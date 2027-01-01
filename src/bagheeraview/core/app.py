#!/usr/bin/env python3
"""
Bagheera Image Viewer - Main Application.

This is the main entry point for the Bagheera Image Viewer application. It
initializes the main window, handles application-wide shortcuts, manages the
thumbnail grid, and coordinates background scanning, caching, and image
viewing.

The application uses a model-view-delegate pattern for the thumbnail grid to
efficiently handle very large collections of images.

Classes:
    AppShortcutController: Application-wide keyboard shortcut manager.
    MainWindow: The main application window containing the thumbnail grid and
    docks.
"""

import sys
import os
import subprocess
import json
import glob
import logging
import math
import shutil
import tempfile
import time
import shiboken6
import uuid
from bisect import bisect_left
from datetime import datetime
from collections import deque, defaultdict
from concurrent.futures import ThreadPoolExecutor
from itertools import groupby

from PIL import Image
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QVBoxLayout, QHBoxLayout,
    QLineEdit, QTextEdit, QPushButton, QFileDialog, QComboBox, QSlider,
    QMessageBox, QSizePolicy, QMenu, QInputDialog, QTableWidget,
    QTableWidgetItem, QHeaderView, QTabWidget, QProgressDialog, QDockWidget,
    QAbstractItemView, QRadioButton, QButtonGroup, QListView, QTreeView,
    QStyledItemDelegate, QStyle, QDialog, QKeySequenceEdit, QDialogButtonBox,
    QPlainTextEdit, QCheckBox, QGroupBox, QScrollArea, QGridLayout,
    QStyleOptionButton, QToolTip, QStackedWidget
)
from PySide6.QtGui import (
    QDesktopServices, QFont, QFontMetrics, QIcon, QTransform, QImageReader, QImageIOHandler,
    QPalette, QStandardItemModel, QStandardItem, QColor, QPixmap, QPixmapCache,
    QPainter, QKeySequence, QShortcut, QAction, QActionGroup, QImage, QImageWriter
)
from PySide6.QtCore import (
    Qt, QPoint, QUrl, QObject, QEvent, QTimer, QByteArray, QRunnable, Signal,
    QItemSelection, QSortFilterProxyModel, QItemSelectionModel, QRect, QSize,
    QThread, QPersistentModelIndex, QModelIndex, QSignalBlocker, QMimeDatabase
)
from PySide6.QtDBus import QDBusConnection, QDBusMessage, QDBus

from pathlib import Path

from .constants import (
    APP_CONFIG, CACHE_PATH, CONFIG_PATH, DEFAULT_DIALOG_SHORTCUTS,
    DEFAULT_GLOBAL_SHORTCUTS, DEFAULT_LANGUAGE, DEFAULT_VIEWER_SHORTCUTS,
    DIALOG_ACTIONS, GLOBAL_ACTIONS,
    HISTORY_PATH, ICON_THEME, ICON_THEME_FALLBACK, SCANNER_GENERATE_SIZES,
    IMAGE_MIME_TYPES, IMAGE_EXTENSIONS, RAW_IMAGE_EXTENSIONS, LAYOUTS_DIR, BOOKMARKS_PATH,
    PROG_ID, PROG_NAME, PROG_VERSION, PROG_ORGANIZATION_NAME,
    PROG_ORGANIZATION_DOMAIN, RATING_XATTR_NAME, PIXMAP_CACHE_LIMIT_KB,
    SCANNER_SETTINGS_DEFAULTS, SUPPORTED_LANGUAGES, VIEWER_ACTIONS,
    shortcut_action_text, shortcut_category_text,
    TAGS_MENU_MAX_ITEMS_DEFAULT, THUMBNAILS_BG_COLOR_DEFAULT,
    THUMBNAILS_DEFAULT_SIZE, THUMBNAILS_FILENAME_COLOR_DEFAULT,
    THUMBNAILS_TOOLTIP_BG_COLOR_DEFAULT, HAVE_IMAGEHASH, HAVE_FAISS_LIBS,
    DUPLICATE_AI_THRESHOLD_DEFAULT,
    FACES_MENU_MAX_ITEMS_DEFAULT, THUMBNAILS_TOOLTIP_FG_COLOR_DEFAULT,
    THUMBNAILS_FILENAME_LINES_DEFAULT, THUMBNAILS_FILENAME_FONT_SIZE_DEFAULT,
    THUMBNAILS_FOLDER_NAME_LINES_DEFAULT,
    THUMBNAILS_TAGS_LINES_DEFAULT, THUMBNAILS_TAGS_COLOR_DEFAULT,
    THUMBNAILS_RATING_COLOR_DEFAULT, THUMBNAILS_TAGS_FONT_SIZE_DEFAULT,
    THUMBNAILS_REFRESH_INTERVAL_DEFAULT, THUMBNAIL_SIZES,
    save_app_config, set_session_value, clear_session_value,
    PATH_ROLE, MTIME_ROLE, TAGS_ROLE, RATING_ROLE,
    ITEM_TYPE_ROLE, DIR_ROLE, INODE_ROLE, DEVICE_ROLE, IMAGE_DATA_ROLE,
    GROUP_NAME_ROLE, GPS_STATUS_ROLE, NAME_SORT_ROLE, DATE_SORT_ROLE,
    deepest_region_tags, get_region_roots
)
from bagheerainfo.core.files import replace_file
from bagheerainfo.core.tagrenames import last_tag_rename
from bagheerainfo.gui.help import IMAGE_VIEWER, show_about, show_manual
from bagheerainfo.gui.querycompleter import QueryCompleter
from bagheerasearch.core.savedsearches import SearchRenamer
from .i18n import current_language, i18nc, i18ncp
from .kwin_layout_backend import KWinLayoutBackend
from .settings import SettingsDialog
if HAVE_IMAGEHASH:
    from .duplicatecache import (
        DuplicateCache, DuplicateDetector, HashesMaintenance, IgnoredPairsLoader)
    from .duplicatedialog import DuplicateManagerDialog
    from .comparedialog import ImageCompareDialog
else:
    DuplicateCache = None
    DuplicateDetector = None
    HashesMaintenance = None
    IgnoredPairsLoader = None
from .imagescanner import (CacheBusyError, CacheCleaner, ImageScanner, ThumbnailCache,
                           ThumbnailGenerator, ThreadPoolManager,
                           _apply_exif_orientation, folder_image_path,
                           generate_thumbnail, is_scanned, show_hidden_folders,
                           uses_bagheera_engine)
from .deletedfiles import DeletedFilesCleaner, find_names_left
from .embeddingcache import is_encodable
from .filerewrites import (
    FileRewrite, FileState, file_digest, ignored_pairs_of, keep_ignored_pairs)
from .mounts import remember_mount_points
from .imageviewer import ImageViewer
from .imagecontroller import read_image
from .batchregions import BatchRegionsDialog
from .personrecognition import (
    relocate_face_sources, remove_face_sources, stored_person_recognition_db)
from .recognitionmaintenance import (
    ReferenceFaceChecker, confirm_reference_faces_deletion)
from .regionbrowser import RegionBrowser
from .regionutils import region_type_for_tag, shown_region, transform_region
from .regioncrops import region_thumbnail_margin
from .exportdialog import ExportMetadataDialog
from .propertiesdialog import PropertiesDialog
from .geomapwidget import GeoMapWidget
from .widgets import (
    CircularProgressBar, MiddleElidedLabel,
    TagEditWidget, LayoutsWidget, LayoutSelectionDialog, HistoryWidget,
    RatingWidget, CommentWidget, BookmarksWidget, TagSelectorDialog,
    QUICK_TAGS_RECENT_COUNT, add_quick_tag_tree, menu_label, plain_quick_tags,
    NumberKeyMenu, quick_tag_sort_key, set_number_key, with_mnemonic_hint,
    follow_tag_renames, read_available_baloo_tags, renamed_history, run_bookmark,
    tag_group_mode, tag_group_mode_root, view_mode_index
)
from .metadatamanager import (
    HAVE_EXIV2, MetadataManager, XattrManager, change_file_tags, describe_turned_pixels,
    load_common_metadata, open_metadata, save_metadata
)
from .xmpmanager import XmpManager, notify_regions_saved
from .filesystemwatcher import FileSystemWatcher
from .viewerswatcher import ViewersWatcher
from . import trash
from .trash import restore_from_trash
from .section_scrubber import SectionScrubber, build_sections
from ..paths import extract_dir_options
from .imagelibrary import (
    FULL_LIBRARY, LIBRARY_SCOPE_KEY, active_scope, find_scope,
    library_settings, scope_names, set_active_scope)
from .utils import (
    SHUTDOWN_WAIT_MS, application_exit, cancel_deferred_starts,
    linger, lingering_threads, request_forced_exit, run_when_few_lingering,
    wait_for_thread)

logger = logging.getLogger(__name__)

# Files trashed by a single `gio trash` process (keeps argv short).
_TRASH_CHUNK_SIZE = 200

# Rows in the model from which the images found by a scan are added in fewer
# and larger insertions (see MainWindow._process_model_update_queue).
MODEL_UPDATE_MANY_ROWS = 500


def month_names():
    """Return the translated month names, starting with January."""
    return (
        i18nc("@item:intext month name", "January"),
        i18nc("@item:intext month name", "February"),
        i18nc("@item:intext month name", "March"),
        i18nc("@item:intext month name", "April"),
        i18nc("@item:intext month name", "May"),
        i18nc("@item:intext month name", "June"),
        i18nc("@item:intext month name", "July"),
        i18nc("@item:intext month name", "August"),
        i18nc("@item:intext month name", "September"),
        i18nc("@item:intext month name", "October"),
        i18nc("@item:intext month name", "November"),
        i18nc("@item:intext month name", "December"),
    )


def _parse_resolution_value(value):
    """Parse a '<width>x<height>' string into a (width, height) tuple.

    Raises:
        ValueError: If the value is not a positive integer pair.
    """
    parts = value.strip().upper().split("X")
    if len(parts) != 2:
        raise ValueError(i18nc("@info:shell",
                               "expected <width>x<height>, got %1", repr(value)))
    try:
        width, height = int(parts[0]), int(parts[1])
    except ValueError:
        raise ValueError(i18nc("@info:shell",
                               "dimensions must be integers, got %1",
                               repr(value)))
    if width <= 0 or height <= 0:
        raise ValueError(i18nc("@info:shell",
                               "dimensions must be positive, got %1x%2",
                               width, height))
    return width, height


def _extract_resolution(args):
    """Extract and validate the '--resolution <value>' flag from CLI args.

    Returns (remaining_args, resolution); resolution is (width, height) or
    None when the flag is absent. Exits with a clear error if malformed.
    """
    remaining, resolution = [], None
    i = 0
    while i < len(args):
        if args[i] == "--resolution":
            if i + 1 >= len(args):
                print(i18nc("@info:shell",
                            "Error: --resolution requires a value "
                            "(e.g. --resolution 1920x1080)"), file=sys.stderr)
                sys.exit(2)
            try:
                resolution = _parse_resolution_value(args[i + 1])
            except ValueError as exc:
                print(i18nc("@info:shell", "Error: invalid --resolution: %1",
                            exc), file=sys.stderr)
                sys.exit(2)
            print(i18nc("@info:shell", "Setting resolution to %1x%2",
                        *resolution))
            i += 2
        else:
            remaining.append(args[i])
            i += 1
    return remaining, resolution


def _extract_library(args):
    """Extract the '--library <name>' flag from CLI args.

    Accepts '--library NAME' and '--library=NAME'; an empty name is the
    full library and the last flag wins. Returns (remaining_args, name),
    with name None when the flag is absent. Exits with a clear error when
    the value is missing.
    """
    remaining, name = [], None
    i = 0
    while i < len(args):
        option, sep, value = args[i].partition("=")
        if option != "--library":
            remaining.append(args[i])
            i += 1
            continue
        if not sep:
            if i + 1 >= len(args):
                print(i18nc("@info:shell",
                            "Error: --library requires a library scope name"),
                      file=sys.stderr)
                sys.exit(2)
            value = args[i + 1]
            i += 1
        name = value
        i += 1
    return remaining, name


def _apply_library_option(name):
    """Make the scope given with --library the active one for this session.

    The configuration keeps the scope it had: the option only applies to
    this run. Exits with the available names when the scope is unknown.
    """
    if name is None:
        return
    scope = find_scope(name)
    if scope is None:
        names = ", ".join(scope_names()) or i18nc(
            "@info:shell no library scopes", "none")
        print(i18nc("@info:shell",
                    "Error: unknown library scope \"%1\". Available scopes: %2",
                    name, names), file=sys.stderr)
        sys.exit(2)
    set_session_value(LIBRARY_SCOPE_KEY, scope)


def _initial_file_path(args):
    """Resolve a direct file argument, including local file-manager URLs."""
    path = " ".join(args).strip()
    if path.startswith(("file:///", "file://localhost/")):
        path = QUrl(path).toLocalFile()
    elif path.startswith("file://"):
        path = path[6:]
    elif path.startswith("file:/"):
        path = QUrl(path).toLocalFile()
    if not path:
        return None
    full_path = os.path.abspath(os.path.expanduser(path))
    return full_path if os.path.isfile(full_path) else None


def _term_path(term):
    """Return the local path of a folder or file term, or None for others."""
    if term.startswith(("search:/", "layout:/")):
        return None
    path = term[6:] if term.startswith("file:/") else term
    return os.path.abspath(os.path.expanduser(path))


def _is_folder_term(term):
    """Whether a term browses an existing folder or a file inside one."""
    path = _term_path(term)
    return bool(path) and os.path.exists(path)


def _navigation_term(term):
    """Return the term that navigation records: a file's directory."""
    path = _term_path(term)
    if path and os.path.isfile(path):
        return f"file:/{os.path.dirname(path)}"
    return term


def _layout_viewer_exists(viewer_data):
    """Return whether the image of a layout viewer is still on disk."""
    path = viewer_data.get("path") if isinstance(viewer_data, dict) else None
    return bool(path) and os.path.exists(path)


def _layout_path_from_term(term):
    """Return the layout file path represented by a ``layout:/`` term."""
    filename = os.path.join(LAYOUTS_DIR, term[8:])
    if os.path.splitext(filename)[1] != ".layout":
        filename += ".layout"
    return filename


_TREE_KEEPS_MODIFIERS = (
    Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)


def _is_bare_key(key, modifiers):
    """Return whether a shortcut is a bare key that a tree or table uses itself.

    Trees and tables search their rows as the user types and move with Home,
    End, the page keys and Delete, so those keys (with or without Shift)
    belong to them. Function keys and combinations with Ctrl, Alt or Meta do
    not.
    """
    modifier_value = int(getattr(modifiers, "value", modifiers))
    if modifier_value & int(_TREE_KEEPS_MODIFIERS.value):
        return False
    key = int(getattr(key, "value", key))
    return not int(Qt.Key_F1.value) <= key <= int(Qt.Key_F35.value)


def _tree_view_owns_key(focus_widget, key, modifiers):
    """Return whether a focused tree or table should get a key, not a shortcut."""
    return isinstance(focus_widget, (QTreeView, QTableWidget)) \
        and _is_bare_key(key, modifiers)


def _is_visible_viewer(viewer):
    """Checks visibility only after confirming the Qt object is still alive."""
    return (isinstance(viewer, ImageViewer)
            and shiboken6.isValid(viewer)
            and viewer.isVisible())


def _find_item_data_index(window, path):
    """Index of `path` in window.found_items_data, or None. O(1) amortized.

    The path -> index map is never trusted blindly: a hit is checked
    against the list and a mismatch rebuilds the map, so the many places
    that reassign, sort or filter found_items_data need no bookkeeping.
    Only changing the path of an entry in place needs it (propagate_rename
    updates the map).

    A path missing from a map built for this same list, with the same
    length, is not in the list: it is answered without rebuilding (the
    region browser looks up many library files that are not in the current
    set, and each rebuild costs a pass over the whole list). The map keeps
    a reference to its list, so a new list is never taken for the old one.
    """
    data = window.found_items_data
    cache = getattr(window, "_found_items_index", None)
    if cache is None:
        cache = window._found_items_index = {}
    index = cache.get(path)
    if index is not None and index < len(data) and data[index][0] == path:
        return index
    built_for = getattr(window, "_found_items_index_source", None)
    if index is None and built_for is not None and built_for[0] is data \
            and built_for[1] == len(data):
        return None
    # Stale entry, or a map of another list: rebuild.
    rebuilt = {}
    for i in range(len(data) - 1, -1, -1):  # first occurrence wins
        rebuilt[data[i][0]] = i
    window._found_items_index = rebuilt
    window._found_items_index_source = (data, len(data))
    return rebuilt.get(path)


class _RowRef:
    """The model row of a thumbnail, followed through row changes.

    It replaces a QPersistentModelIndex per thumbnail in
    _path_to_model_index: Qt updates every persistent index on each row
    insertion and removal, so moving 2,000 rows among 20,000 took about six
    seconds. The item knows its own row (Qt finds it again from its last
    known position), and it is invalid once its row is removed. Taking the
    row out and inserting it again keeps the reference valid.
    """
    __slots__ = ("item",)

    def __init__(self, item):
        self.item = item

    def isValid(self):
        """Return whether the item is still a row of a model."""
        item = self.item
        return item is not None and shiboken6.isValid(item) and \
            item.model() is not None

    def row(self):
        """Return the current row, or -1 when the item is gone."""
        return self.item.row() if self.isValid() else -1

    def index(self):
        """Return the current QModelIndex (invalid when the item is gone)."""
        return self.item.index() if self.isValid() else QModelIndex()


def _model_index(ref):
    """Return the source model index of a _path_to_model_index value.

    Tests may store QPersistentModelIndex values in their stand-ins.
    """
    if ref is None:
        return QModelIndex()
    if isinstance(ref, QPersistentModelIndex):
        return QModelIndex(ref)
    return ref.index()


# Navigation rows ("..", then the subfolders) come before the images in both
# sort orders. File names never contain NUL, so a name key starting with it
# sorts before every file name; QString compares UTF-16 code units, and
# U+FFFF is the largest one. Folder dates are moved far beyond any file's.
_NAVIGATION_NAME_FIRST = "\x00"
_NAVIGATION_NAME_LAST = "￿￿"
_NAVIGATION_DATE_OFFSET = 1e15


def _set_sort_keys(item, name, mtime):
    """Store the keys the flat view sorts a thumbnail row by.

    The proxy compares them in C++ (see NAME_SORT_ROLE): a lessThan written
    in Python took 2.7 s to sort 10,000 rows, on every filter change too.

    Args:
        item (QStandardItem): The thumbnail row.
        name (str): The file name shown.
        mtime (float | None): The modification time; None sorts as 0.
    """
    item.setData(name.lower(), NAME_SORT_ROLE)
    item.setData(float(mtime or 0), DATE_SORT_ROLE)


def _set_navigation_sort_keys(item, item_type, name, mtime, descending):
    """Store sort keys that keep a navigation row before the images.

    The parent folder comes first, then the subfolders, sorted among
    themselves by name or date in the order of the view.

    Args:
        item (QStandardItem): The navigation row.
        item_type (str): "parent_directory" or "directory".
        name (str): The folder name.
        mtime (float | None): The folder's modification time.
        descending (bool): Whether the view sorts in descending order.
    """
    parent = item_type == "parent_directory"
    date = float(mtime or 0)
    if descending:
        name_key = _NAVIGATION_NAME_LAST + ("￿" if parent else name.lower())
        date_key = math.inf if parent else date + _NAVIGATION_DATE_OFFSET
    else:
        name_key = _NAVIGATION_NAME_FIRST + ("" if parent else "\x01" + name.lower())
        date_key = -math.inf if parent else date - _NAVIGATION_DATE_OFFSET
    item.setData(name_key, NAME_SORT_ROLE)
    item.setData(date_key, DATE_SORT_ROLE)


def _sort_descending(window):
    """Return whether the view sorts in descending order.

    Test stand-ins without a sort selector sort in ascending order.
    """
    combo = getattr(window, "sort_combo", None)
    mode = combo.currentData() if combo is not None else None
    return isinstance(mode, str) and mode.endswith("_desc")


def _sibling_folder(folder, step, by_date=False, descending=False):
    """Return the folder next to another one in their parent folder.

    The folders follow the order in which the view of the parent shows them.

    Args:
        folder (str): The path of the current folder.
        step (int): 1 for the next folder, -1 for the previous one.
        by_date (bool): Whether the view sorts by date instead of by name.
        descending (bool): Whether the view sorts in descending order.

    Returns:
        str: The path found, or the current folder if there is none.
    """
    folder = os.path.abspath(folder)
    parent, current = os.path.split(folder)
    include_hidden = show_hidden_folders()
    names = {current}
    try:
        with os.scandir(parent) as entries:
            names.update(
                entry.name for entry in entries
                if (include_hidden or not entry.name.startswith("."))
                and is_encodable(entry.name) and entry.is_dir())
    except OSError as exc:
        logger.warning("Could not list the folders of %s: %s", parent, exc)
        return folder

    def sort_key(name):
        if not by_date:
            return name.lower(), name
        try:
            return os.stat(os.path.join(parent, name)).st_mtime, name
        except OSError:
            return 0, name

    names = sorted(names, key=sort_key, reverse=descending)
    position = names.index(current) + step
    if 0 <= position < len(names):
        return os.path.join(parent, names[position])
    return folder


def _notify_region_browser(window, method, *args):
    """Call a RegionBrowser method if the window has a region browser.

    Several tests drive MainWindow methods with lightweight stand-ins that
    have no region browser.
    """
    browser = getattr(window, "region_browser", None)
    if browser is not None:
        return getattr(browser, method)(*args)
    return None


def _reread_metadata(cache, path):
    """Read the tags and the rating that a file has now.

    Both are also kept in the metadata cache. They must come from the file:
    the entry is as new as the file, so a value that the caller knew from
    before would come back each time the folder is opened.

    Args:
        cache (ThumbnailCache): The cache of the window.
        path (str): The file.

    Returns:
        The result of load_common_metadata, or None if the file is not there.
    """
    try:
        # Before reading: if the file changes meanwhile the entry is not used.
        info = os.stat(path)
    except OSError:
        return None
    data = load_common_metadata(path)
    cache.set_metadata(info.st_dev, info.st_ino, info.st_ctime,
                       data.tags, data.rating, path)
    return data


def _thumbnail_tooltip(path, tags):
    """Return the tooltip of a thumbnail: its name, path and tags."""
    text = f"{os.path.basename(path)}\n{path}"
    if tags:
        names = ', '.join(tag.split('/')[-1] for tag in tags)
        text += f"\n{i18nc("@title:tab", "Tags")}: {names}"
    return text


def _show_item_metadata(window, item, path, tags, rating):
    """Show the tags and the rating of a file in its thumbnail.

    The data kept out of the model (the images found and the tags of the
    filters) follow them.
    """
    item.setData(tags, TAGS_ROLE)
    item.setData(rating, RATING_ROLE)
    item.setToolTip(_thumbnail_tooltip(path, tags))
    # Also tells the region browser when the tags changed.
    window._update_internal_data(path, tags=tags, rating=rating)
    window.proxy_model.add_to_cache(path, tags)
    index = item.index()
    window.thumbnail_model.dataChanged.emit(
        index, index, [TAGS_ROLE, RATING_ROLE])


def _viewers_showing(window, paths):
    """Return the open viewers that show one of some files in any pane."""
    viewers = []
    for viewer in list(getattr(window, "viewers", ())):
        try:
            if isinstance(viewer, ImageViewer) and any(
                    pane.controller.get_current_path() in paths
                    for pane in viewer.panes):
                viewers.append(viewer)
        except RuntimeError:  # Its window was deleted.
            continue
    return viewers


def _forget_in_viewers(paths):
    """Take the images that no longer exist out of the open viewers."""
    for viewer in QApplication.topLevelWidgets():
        try:
            # Those being closed are not visible.
            if isinstance(viewer, ImageViewer) and viewer.isVisible():
                viewer.forget_images(paths)
        except RuntimeError:  # Its window was deleted.
            continue


def _refresh_viewers_metadata(window, paths):
    """Show in the open viewers the tags and the ratings changed elsewhere.

    A viewer keeps the ones its image had when it was loaded: they are in its
    status bar and give their names to the regions.
    """
    paths = set(paths)
    for viewer in _viewers_showing(window, paths):
        for pane in viewer.panes:
            if pane.controller.get_current_path() in paths:
                pane.refresh_metadata()


def _reload_viewers_image(window, paths):
    """Show again in the open viewers the images changed on disk."""
    paths = set(paths)
    for viewer in _viewers_showing(window, paths):
        for path in {pane.controller.get_current_path()
                     for pane in viewer.panes} & paths:
            viewer.reload_changed_image(path)


def _forget_when_closed(window, viewer):
    """Take a viewer out of the list of its window when it is destroyed.

    The signal gives a QObject of its own, which is not the viewer of the
    list: it took the place of the viewer when the latter was the default
    value of an argument, and the viewers closed were never forgotten.

    Args:
        window (MainWindow): The window with the list of ``viewers``.
        viewer (ImageViewer): The viewer just added to it.
    """
    viewers = window.viewers

    def forget(_destroyed=None):
        if viewer in viewers:
            viewers.remove(viewer)

    viewer.destroyed.connect(forget)


# What is added to the modification time of an image when it is turned. Other
# programs (digiKam, rsync, the thumbnails of the desktop) only look at the date
# and the size of a file to know whether it has changed, and a new orientation
# does not change the size. Two seconds are the step of the dates in FAT.
TURNED_MTIME_STEP_NS = 2_000_000_000


def _transform_selected_image(window, transform, orientations):
    """Rotate or flip the file of the selected image and show the result.

    The file keeps its permissions and attributes, and its date but for two
    seconds (see TURNED_MTIME_STEP_NS).

    Args:
        window (MainWindow): The window.
        transform (QTransform): What to do with the image shown.
        orientations (dict | None): New EXIF orientation for each current
            one, with which a JPEG image changes without encoding it again.
    """
    path = window.get_current_selected_path()
    if not path:
        return

    if not window._can_modify_image(path):
        QMessageBox.warning(
            window, i18nc("@title:window", "Warning"), i18nc(
                "@info",
                "This image cannot be safely rotated or flipped. The file has not been modified:\n"
                "%1",
                path))
        return

    try:
        window._modify_image_safely(path, transform, orientations)
    except Exception as e:
        QMessageBox.warning(window, i18nc("@title:window", "Warning"),
                            i18nc(
                                "@info",
                                "Could not safely modify the image. The original file has not been modified:\n"
                                "%1",
                                e))
        return

    # Invalidate all cached thumbnails for this path. They will be regenerated
    # on demand.
    window.cache.invalidate_path(path)
    smallest_size = min(SCANNER_GENERATE_SIZES) \
        if SCANNER_GENERATE_SIZES else THUMBNAIL_SIZES[0]
    try:
        full_img = read_image(path)
        if not full_img.isNull():
            # Regenerate the smallest thumbnail for immediate UI update
            info = os.stat(path)
            thumb_img = full_img.scaled(smallest_size, smallest_size,
                                        Qt.KeepAspectRatio, Qt.SmoothTransformation)
            window.cache.set_thumbnail(path, thumb_img, info.st_mtime, smallest_size,
                                       inode=info.st_ino, device_id=info.st_dev)

            # Update model item
            p_idx = window._path_to_model_index.get(path)
            if p_idx is not None and p_idx.isValid():
                item = window.thumbnail_model.itemFromIndex(_model_index(p_idx))
                item.setIcon(QIcon(QPixmap.fromImage(thumb_img)))
                item.setData(info.st_mtime, MTIME_ROLE)
                _set_sort_keys(item, item.text(), info.st_mtime)
                item.setData(info.st_ino, INODE_ROLE)
                item.setData(info.st_dev, DEVICE_ROLE)
                window._update_internal_data(
                    path, qi=thumb_img, mtime=info.st_mtime,
                    inode=info.st_ino, dev=info.st_dev)
    except Exception:
        logger.exception("Could not update the thumbnail of %s", path)
    # A larger one, if that is the size shown, is made in the background.
    shown_size = getattr(window, "current_thumb_size", 0)
    if shown_size and window._get_tier_for_size(shown_size) != smallest_size:
        window._queue_thumbnail_refresh(path)

    _notify_region_browser(window, "notify_file_modified", path)
    _reload_viewers_image(window, [path])


def _request_thread_stop(thread):
    """Ask a scanner to stop without waiting for it, when it can.

    Stand-ins used by the tests may only have stop().
    """
    request_stop = getattr(thread, "request_stop", None)
    if request_stop is not None:
        request_stop()
    else:
        thread.stop()


def _show_loaded_message(window, message):
    """Tell in the status bar that the images are loaded.

    The files and folders left out are told too (see
    ImageScanner.unshown_paths).

    Args:
        window (MainWindow): The main window.
        message (str): The message.
    """
    scanner = getattr(window, "scanner", None)
    unshown = len(getattr(scanner, "unshown_paths", ()))
    if unshown:
        message = message.rstrip(".") + ". " + i18ncp(
            "@info:status",
            "%1 file or folder is not shown: its name is not UTF-8",
            "%1 files or folders are not shown: their names are not UTF-8",
            unshown)
    window.status_lbl.setText(message)


def _is_in_view(window, path):
    """Return whether loading the folders of the view again shows an image.

    Args:
        window (MainWindow): The main window.
        path (str): The absolute path of the image.
    """
    folders = getattr(window, "_scanned_folders", None)
    # The stand-ins used by the tests may not have any.
    return folders is None or is_scanned(path, folders, window._scanned_levels)


def _is_app_change(window, path, new_path=None):
    """Return whether an event may come from a change of the application.

    Another program may have changed the file too, so that it is looked at
    when the events are no longer ignored (see _check_ignored_events).

    Args:
        window (MainWindow): The main window.
        path (str): The file of the event.
        new_path (str | None): The new path of a file that was moved.
    """
    if path not in window._paths_being_modified_by_app:
        return False
    moves = getattr(window, "_ignored_fs_events", {}).setdefault(path, [])
    if new_path is not None:
        moves.append(new_path)
    return True


def _check_ignored_events(window, path):
    """Show what other programs did to a file while its events were ignored.

    Args:
        window (MainWindow): The main window.
        path (str): The file, whose events are handled again.
    """
    moves = getattr(window, "_ignored_fs_events", {}).pop(path, None)
    if moves is None or getattr(window, "_is_shutting_down", False):
        return
    item = _get_item_data(window, path)
    try:
        info = os.stat(path)
    except OSError:
        if item is not None and moves:
            window.on_fs_file_moved(path, moves.pop())
        elif item is not None:
            window.on_fs_file_deleted(path)
    else:
        if item is None:
            window.on_fs_file_created(path)
        else:
            data = load_common_metadata(path)
            if item[2:7] != (info.st_mtime, data.tags, data.rating,
                             info.st_ino, info.st_dev):
                window.on_fs_file_modified(path)
    for new_path in moves:
        if new_path not in window._known_paths:
            window.on_fs_file_created(new_path)


def _queue_moved_file(window, old_path, new_path):
    """Remember a moved file for the reference faces and the duplicate cache.

    Chained moves (A to B, then B to C) are merged into one (A to C). See
    _flush_moved_files.
    """
    moves = getattr(window, "_pending_moves", None)
    if moves is None:
        moves = window._pending_moves = {}
    for source, target in moves.items():
        if target == old_path:
            moves[source] = new_path
            return
    moves[old_path] = new_path


def _flush_moved_files(window):
    """Update the reference faces and duplicate cache of the moved files.

    Both find the records of a file by reading their whole database, so the
    moves are applied together: an external bulk rename sends one event per
    file, and one database pass per file kept the interface busy.
    """
    moves = getattr(window, "_pending_moves", None)
    if not moves:
        return
    window._pending_moves = {}
    relocate_face_sources(moves)
    duplicate_cache = getattr(window, "duplicate_cache", None)
    if duplicate_cache:
        try:
            duplicate_cache.rename_entries(moves)
        except Exception:
            logger.exception("Could not move the duplicate cache entries")


def _file_identities(window, paths):
    """Return the identity the thumbnail list keeps of some files.

    Args:
        window (MainWindow): The main window.
        paths (Iterable[str]): The files, which may be deleted already.

    Returns:
        dict[str, tuple | None]: Path to ``(st_dev, st_ino)``, or None when
        the file is not in the list.
    """
    identities = dict.fromkeys(paths)
    for item in window.found_items_data:
        if item[0] in identities and len(item) > 6:
            identities[item[0]] = (item[6], item[5])
    return identities


def _find_names_left(window, paths):
    """Find the files that remain after deleting some paths.

    See deletedfiles.find_names_left.

    Args:
        window (MainWindow): The main window.
        paths (Iterable[str]): The paths, which are not deleted yet.

    Returns:
        dict[str, str | None]: The paths whose file has another name, to that
        name, or None when it is not known.
    """
    return find_names_left(
        map(os.path.abspath, paths),
        ((item[0], item[6], item[5])
         for item in getattr(window, "found_items_data", ())
         if len(item) > 6))


def _forget_duplicate_data(cache, files, names_left):
    """Remove what the duplicate detection stored about some deleted files.

    The pairs of a file that has another name go on with that name. When it
    is not known, its ignored pairs wait for the detection that finds it.

    Args:
        cache (DuplicateCache): The duplicate cache.
        files (dict[str, tuple | None]): The deleted paths, with the identity
            of their files (see _file_identities).
        names_left (Mapping[str, str | None]): See _find_names_left.
    """
    moved = {path: name for path, name in names_left.items()
             if name and path in files}
    if moved:
        cache.rename_entries(moved)
    waiting = {path: files[path] for path, name in names_left.items()
               if not name and path in files}
    if waiting:
        cache.forget_files(waiting, keep_ignored=True)
    cache.forget_files({path: identity for path, identity in files.items()
                        if path not in names_left})


def _clean_deleted_files(window, deleted=(), external=None):
    """Remove in the background the data kept about deleted files.

    One thread runs at a time: the files that arrive meanwhile wait for it
    to finish. See DeletedFilesCleaner.

    Args:
        window (MainWindow): The main window.
        deleted (Iterable[str]): Files deleted by the application.
        external (Mapping[str, tuple | None] | None): Files deleted by other
            programs, with their identity.
    """
    window._deleted_to_clean.update(deleted)
    window._external_to_clean.update(external or {})
    if window.deleted_files_cleaner is not None or \
            getattr(window, "_is_shutting_down", False) or \
            not (window._deleted_to_clean or window._external_to_clean):
        return
    cleaner = DeletedFilesCleaner(
        window.cache, window.duplicate_cache, window._deleted_to_clean,
        window._external_to_clean)
    window._deleted_to_clean = set()
    window._external_to_clean = {}
    window.deleted_files_cleaner = cleaner
    cleaner.finished.connect(window._on_deleted_files_cleaner_finished)
    cleaner.start()


def _release_finished_thread(window, name):
    """Forget the background thread of an attribute, as one has ended.

    The end of a thread is told a moment later, when another one may have
    taken its place. That one is left alone: destroying a thread that is
    running aborts the application.

    Args:
        window (MainWindow): The main window.
        name (str): The attribute that holds the thread.
    """
    thread = getattr(window, name, None)
    if thread is None or thread.isRunning():
        return
    setattr(window, name, None)
    thread.deleteLater()


def _get_item_data(window, path):
    """The found_items_data tuple for `path`, or None."""
    index = _find_item_data_index(window, path)
    return None if index is None else window.found_items_data[index]


# View mode combo values that group by region tags, mapped to the setting
# holding the root tags of that region type.
VIEW_MODE_TAG_KEYS = {
    "tags_person": "person_tags",
    "tags_pet": "pet_tags",
    "tags_body": "body_tags",
    "tags_object": "object_tags",
    "tags_landmark": "landmark_tags",
}
# Most timestamps remembered by MainWindow._get_group_info (one per distinct
# second); the memo starts again when it grows beyond this.
_DATE_GROUP_MEMO_MAX = 200000
# Separator between the tags of a combination group name.
TAG_GROUP_SEPARATOR = " + "
# Sort key of the unclassified group: sorts after any tag combination.
TAG_GROUP_UNCLASSIFIED_KEY = "\uffff"


class ShortcutHelpDialog(QDialog):
    """A dialog to display, filter, and edit keyboard shortcuts."""
    def __init__(self, global_shortcuts, viewer_shortcuts, dialog_shortcuts,
                 main_win):
        super().__init__(main_win)
        self.global_shortcuts = global_shortcuts
        self.viewer_shortcuts = viewer_shortcuts
        self.dialog_shortcuts = dialog_shortcuts
        self.main_win = main_win

        self.setWindowTitle(i18nc("@title:window", "Keyboard Shortcuts"))
        self.resize(500, 450)

        layout = QVBoxLayout(self)

        # Search bar
        self.search_bar = QLineEdit()
        self.search_bar.setPlaceholderText(i18nc("@info:placeholder", "Search shortcuts..."))
        self.search_bar.textChanged.connect(self.filter_table)
        layout.addWidget(self.search_bar)

        # Table
        self.table = QTableWidget()
        self.table.setColumnCount(2)
        self.table.setHorizontalHeaderLabels([i18nc("@title:column", "Action"),
                                              i18nc("@title:column", "Shortcut")])
        self.table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.doubleClicked.connect(self.edit_shortcut)
        layout.addWidget(self.table)

        self.populate_table()

        # Close button
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        close_btn = QPushButton(i18nc("@action:button", "Close"))
        close_btn.clicked.connect(self.accept)
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)

    def populate_table(self):
        """Fills the table with the current shortcuts."""
        self.table.setRowCount(0)
        shortcuts_list = []

        def get_int_modifiers(mods):
            try:
                return int(mods)
            except TypeError:
                return mods.value

        # Global Shortcuts
        for (key, mods), val in self.global_shortcuts.items():
            # val is (action, ignore, desc, category); desc and category are
            # stored in English and translated here.
            desc = shortcut_action_text(GLOBAL_ACTIONS, val[0], val[2])
            category = shortcut_category_text(val[3] if len(val) > 3 else "Global")
            seq = QKeySequence(get_int_modifiers(mods) | key)
            shortcut_str = seq.toString(QKeySequence.NativeText)
            shortcuts_list.append(
                {'cat': category, 'desc': desc, 'sc': shortcut_str,
                 'key': (key, mods), 'src': self.global_shortcuts})

        # Viewer Shortcuts
        for (key, mods), (action, desc) in self.viewer_shortcuts.items():
            seq = QKeySequence(get_int_modifiers(mods) | key)
            shortcut_str = seq.toString(QKeySequence.NativeText)
            shortcuts_list.append(
                {'cat': shortcut_category_text("Viewer"),
                 'desc': shortcut_action_text(VIEWER_ACTIONS, action, desc), 'sc': shortcut_str,
                 'key': (key, mods), 'src': self.viewer_shortcuts})

        # Dialog Shortcuts (duplicate/similar manager dialogs)
        for action, (key, mods) in self.dialog_shortcuts.items():
            if action not in DIALOG_ACTIONS:
                continue
            desc = shortcut_action_text(DIALOG_ACTIONS, action)
            category = shortcut_category_text(DIALOG_ACTIONS[action][1])
            seq = QKeySequence(get_int_modifiers(mods) | key)
            shortcut_str = seq.toString(QKeySequence.NativeText)
            shortcuts_list.append(
                {'cat': category, 'desc': desc, 'sc': shortcut_str,
                 'key': action, 'src': self.dialog_shortcuts})

        # Sort by Category then Description
        shortcuts_list.sort(key=lambda x: (x['cat'], x['desc']))

        current_cat = None
        for item in shortcuts_list:
            if item['cat'] != current_cat:
                current_cat = item['cat']
                # Add header row
                row = self.table.rowCount()
                self.table.insertRow(row)
                header_item = QTableWidgetItem(current_cat)
                header_item.setFlags(Qt.ItemIsEnabled)
                header_item.setBackground(QColor(60, 60, 60))
                header_item.setForeground(Qt.white)
                font = header_item.font()
                font.setBold(True)
                header_item.setFont(font)
                header_item.setData(Qt.UserRole, "header")
                self.table.setItem(row, 0, header_item)
                self.table.setSpan(row, 0, 1, 2)

            row = self.table.rowCount()
            self.table.insertRow(row)

            item_desc = QTableWidgetItem(item['desc'])
            item_desc.setData(Qt.UserRole, (item['key'], item['src']))
            item_sc = QTableWidgetItem(item['sc'])
            item_sc.setData(Qt.UserRole, (item['key'], item['src']))

            self.table.setItem(row, 0, item_desc)
            self.table.setItem(row, 1, item_sc)

    def filter_table(self, text):
        """Hides or shows table rows based on the search text."""
        text = text.lower()
        current_header_row = -1
        category_has_visible_items = False

        for row in range(self.table.rowCount()):
            action_item = self.table.item(row, 0)
            if not action_item:
                continue

            if action_item.data(Qt.UserRole) == "header":
                # Process previous header visibility
                if current_header_row != -1:
                    self.table.setRowHidden(current_header_row,
                                            not category_has_visible_items)

                current_header_row = row
                category_has_visible_items = False
                self.table.setRowHidden(row, False)  # Show tentatively
            else:
                shortcut_item = self.table.item(row, 1)
                if action_item and shortcut_item:
                    action_text = action_item.text().lower()
                    shortcut_text = shortcut_item.text().lower()
                    match = text in action_text or text in shortcut_text
                    self.table.setRowHidden(row, not match)
                    if match:
                        category_has_visible_items = True

        # Handle last header
        if current_header_row != -1:
            self.table.setRowHidden(current_header_row,
                                    not category_has_visible_items)

    def edit_shortcut(self, index):
        """Handles the double-click event to allow shortcut customization."""
        if not index.isValid():
            return

        row = index.row()
        data = self.table.item(row, 0).data(Qt.UserRole)
        if not data or data == "header":
            return
        original_key_combo, source_dict = data

        current_sc_str = self.table.item(row, 1).text()
        current_sequence = QKeySequence.fromString(
            current_sc_str, QKeySequence.NativeText)

        dialog = QDialog(self)
        dialog.setWindowTitle(i18nc("@title:window", "Change Shortcut"))
        layout = QVBoxLayout(dialog)
        layout.addWidget(
            QLabel(i18nc("@label", "Enter new shortcut for '%1'", self.table.item(row, 0).text())))
        key_edit = QKeySequenceEdit(current_sequence)
        layout.addWidget(key_edit)
        button_box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        button_box.accepted.connect(dialog.accept)
        button_box.rejected.connect(dialog.reject)
        layout.addWidget(button_box)

        if dialog.exec() == QDialog.Accepted:
            new_sequence = key_edit.keySequence()
            if new_sequence.isEmpty() or new_sequence.count() == 0:
                return

            new_key_combo = new_sequence[0]
            new_key = new_key_combo.key()
            new_mods = new_key_combo.keyboardModifiers()
            new_key_tuple = (int(new_key), new_mods)

            # Check for conflicts globally
            conflict_desc = self.main_win.shortcut_controller.check_conflict(
                new_key, new_mods)

            is_same = (new_key_tuple == original_key_combo)

            if source_dict is self.dialog_shortcuts:
                # Dialog shortcuts are scoped to their own dialog category, so
                # conflicts are only checked within the same category.
                category = DIALOG_ACTIONS.get(original_key_combo, ("", ""))[1]
                conflict_desc = self._dialog_conflict(
                    original_key_combo, new_key_tuple, category)
                if conflict_desc and not is_same:
                    QMessageBox.warning(self, i18nc("@title:window", "Shortcut Conflict"),
                                        i18nc(
                                            "@info",
                                            "The shortcut '%1' is already assigned to '%2'.",
                                            new_sequence.toString(
                                                QKeySequence.NativeText),
                                            conflict_desc))
                    return
            elif conflict_desc and not is_same:
                QMessageBox.warning(self, i18nc("@title:window", "Shortcut Conflict"),
                                    i18nc(
                                        "@info",
                                        "The shortcut '%1' is already assigned to '%2'.",
                                        new_sequence.toString(
                                            QKeySequence.NativeText),
                                        conflict_desc))
                return

            if source_dict is self.dialog_shortcuts:
                # Dialog shortcuts are keyed by action instead of key tuple.
                source_dict[original_key_combo] = new_key_tuple
            else:
                shortcut_data = source_dict.pop(original_key_combo)
                source_dict[new_key_tuple] = shortcut_data

            self.table.item(row, 1).setText(
                new_sequence.toString(QKeySequence.NativeText))
            new_data = (original_key_combo, source_dict) \
                if source_dict is self.dialog_shortcuts \
                else (new_key_tuple, source_dict)
            self.table.item(row, 0).setData(Qt.UserRole, new_data)
            self.table.item(row, 1).setData(Qt.UserRole, new_data)

            return True

        return False

    def _dialog_conflict(self, action, key_combo, category):
        """Returns the description of a dialog action that already uses the
        given key combination within the same category.

        Args:
            action (str): The action being edited (excluded from the search).
            key_combo (tuple): The ``(key, modifiers)`` tuple being assigned.
            category (str): The dialog category to restrict the search to.

        Returns:
            str: The description of the conflicting action or ``None``.
        """
        for other_action, (key, mods) in self.dialog_shortcuts.items():
            if other_action == action:
                continue
            if DIALOG_ACTIONS.get(other_action, ("", ""))[1] != category:
                continue
            other_combo = self._normalized_key_combo((key, mods))
            if self._normalized_key_combo(key_combo) == other_combo:
                return shortcut_action_text(DIALOG_ACTIONS, other_action)
        return None

    def _normalized_key_combo(self, key_combo):
        """Normalizes a ``(key, modifiers)`` tuple to plain integers.

        PySide6 stores single enum flags (``Qt.KeyboardModifier``) as floats
        for some values, which makes ``int()`` fail. This helper consistently
        exposes the numeric values regardless of the input types.

        Args:
            key_combo (tuple): A ``(key, modifiers)`` tuple.

        Returns:
            tuple: The same combination as ``(int, int)``.
        """
        try:
            key = int(key_combo[0])
        except TypeError:
            key = key_combo[0].value
        try:
            mods = int(key_combo[1])
        except TypeError:
            mods = key_combo[1].value
        return (key, mods)


class AppShortcutController(QObject):
    """
    Application-wide keyboard shortcut manager.

    Native Qt shortcuts avoid inspecting every event sent to QtWebEngine's
    internal objects, which can crash PySide/Shiboken on some platforms.
    """
    def __init__(self, main_win):
        """Initializes the shortcut controller.

        Args:
            main_win (MainWindow): A reference to the main application window.
        """
        super().__init__(main_win)
        self.main_win = main_win
        self._actions = self._get_actions()
        self._shortcuts = {}
        self._bookmark_shortcuts = {}
        self._native_shortcuts = []
        # Native shortcuts on bare keys, paused while a tree view has focus.
        self._bare_native_shortcuts = []
        self.action_to_shortcut = {}
        self._register_shortcuts()

        # Overwrite with loaded config if available
        if hasattr(self.main_win, 'loaded_global_shortcuts') \
           and self.main_win.loaded_global_shortcuts:
            user_shortcuts = {}
            for key_combo, val_list in self.main_win.loaded_global_shortcuts:
                if len(val_list) == 4:
                    k, m = key_combo
                    user_shortcuts[(k, Qt.KeyboardModifiers(m))] = tuple(val_list)

            user_actions = {v[0] for v in user_shortcuts.values()}
            user_keys = set(user_shortcuts.keys())

            # Start with user config
            final_shortcuts = user_shortcuts.copy()

            # Add defaults for actions or keys not present in user config
            for key, val in self._shortcuts.items():
                action_name = val[0]
                if action_name not in user_actions and key not in user_keys:
                    final_shortcuts[key] = val

            self._shortcuts = final_shortcuts
            self.action_to_shortcut = {v[0]: k for k, v in self._shortcuts.items()}
        app = QApplication.instance()
        if app is not None:
            app.focusChanged.connect(self._update_shortcut_enabled_state)
        self.refresh_bookmark_shortcuts()

    def refresh_bookmark_shortcuts(self):
        """Loads dynamic shortcuts assigned to bookmarked queries."""
        self._bookmark_shortcuts.clear()
        if os.path.exists(BOOKMARKS_PATH):
            try:
                with open(BOOKMARKS_PATH, 'r', encoding='utf-8') as f:
                    bookmarks = json.load(f)
                    for bookmark in bookmarks:
                        sc_str = bookmark.get('shortcut', '')
                        if sc_str:
                            seq = QKeySequence(sc_str)
                            if not seq.isEmpty():
                                self._bookmark_shortcuts[
                                    (int(seq[0].key()),
                                     Qt.KeyboardModifiers(
                                         seq[0].keyboardModifiers()))
                                ] = bookmark
            except (json.JSONDecodeError, OSError):
                pass
        self._refresh_native_shortcuts()

    def check_conflict(self, key, mods):
        """Checks if a shortcut is already assigned and returns its
        description."""
        key_tuple = (int(key), mods)

        # Global
        if key_tuple in self._shortcuts:
            action, _ignore, desc = self._shortcuts[key_tuple][:3]
            return shortcut_action_text(GLOBAL_ACTIONS, action, desc)

        # Viewer
        if key_tuple in self.main_win.viewer_shortcuts:
            action, desc = self.main_win.viewer_shortcuts[key_tuple]
            return shortcut_action_text(VIEWER_ACTIONS, action, desc)

        # Bookmarks
        if key_tuple in self._bookmark_shortcuts:
            return f"{i18nc("@title:tab", "Bookmarks")}: {
                self._bookmark_shortcuts[key_tuple].get('query', '')}"

        return None

    def _get_actions(self):
        """Returns a dictionary mapping action strings to callable
        functions."""
        return {
            "quit_app": self._quit_app,
            "toggle_visibility": self._toggle_visibility,
            "close_all_viewers": self._close_viewers,
            "load_more_images": self.main_win.load_more_images,
            "load_all_images": self.main_win.load_all_images,
            "save_layout": self.main_win.save_layout,
            "load_layout": self.main_win.load_layout_dialog,
            "open_folder": self.main_win.open_current_folder,
            "move_to_trash": lambda: self._delete_images(None),
            "delete_permanently": lambda: self._delete_images(True),
            "rename_image": self._rename_image,
            "hard_refresh_content": self.main_win.hard_refresh_content,
            "refresh_content": self.main_win.refresh_content,
            "first_image": lambda: self._handle_home_end(Qt.Key_Home),
            "last_image": lambda: self._handle_home_end(Qt.Key_End),
            "prev_page": lambda: self._handle_page_nav(Qt.Key_PageUp),
            "next_page": lambda: self._handle_page_nav(Qt.Key_PageDown),
            "go_up_folder": lambda: self._if_parent_folder_shown(
                self.main_win.open_parent_folder),
            "previous_folder": lambda: self._if_parent_folder_shown(
                lambda: self.main_win.open_sibling_folder(-1)),
            "next_folder": lambda: self._if_parent_folder_shown(
                lambda: self.main_win.open_sibling_folder(1)),
            "zoom_in": lambda: self._handle_zoom(Qt.Key_Plus),
            "toggle_faces": self._toggle_faces,
            "zoom_out": lambda: self._handle_zoom(Qt.Key_Minus),
            "select_all": lambda: self._region_view_or(
                "select_all", self.main_win.select_all_thumbnails),
            "select_none": lambda: self._region_view_or(
                "select_none", self.main_win.select_none_thumbnails),
            "invert_selection": lambda: self._region_view_or(
                "invert_selection", self.main_win.invert_selection_thumbnails),
            "show_tags_tab": lambda: self.main_win.open_sidebar_tab(
                self.main_win.tag_edit_widget),
            "show_info_tab": lambda: self.main_win.open_sidebar_tab(
                self.main_win.info_widget),
            "show_filter_tab": lambda: self.main_win.open_sidebar_tab(
                self.main_win.filter_widget),
            "show_bookmarks_tab": lambda: self.main_win.open_sidebar_tab(
                self.main_win.bookmarks_tab),
            "show_history_tab": lambda: self.main_win.open_sidebar_tab(
                self.main_win.history_tab),
            "show_layouts_tab": lambda: self.main_win.open_sidebar_tab(
                getattr(self.main_win, "layouts_tab", None)),
            "show_maps_tab": lambda: self.main_win.open_sidebar_tab(
                self.main_win.maps_tab),
            "show_regions_tab": lambda: self.main_win.open_sidebar_tab(
                getattr(self.main_win, "regions_tab", None)),
        }

    def _register_shortcuts(self):
        """Registers all application shortcuts from constants."""
        self.action_to_shortcut.clear()
        for action, (key, mods, ignore) in DEFAULT_GLOBAL_SHORTCUTS.items():
            if action in GLOBAL_ACTIONS:
                desc, category = GLOBAL_ACTIONS[action]
                key_combo = (int(key), Qt.KeyboardModifiers(mods))
                self._shortcuts[key_combo] = (action, ignore, desc, category)
                self.action_to_shortcut[action] = key_combo

    def _refresh_native_shortcuts(self):
        """Rebuilds native Qt shortcuts from global and bookmark mappings."""
        for shortcut in self._native_shortcuts:
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        self._native_shortcuts.clear()
        self._bare_native_shortcuts.clear()

        key_combinations = set(self._shortcuts) | set(self._bookmark_shortcuts)
        for key, modifiers in key_combinations:
            modifier_value = int(getattr(modifiers, "value", modifiers))
            sequence = QKeySequence(int(key) | modifier_value)
            shortcut = QShortcut(sequence, self.main_win)
            shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
            shortcut.activated.connect(
                lambda key=key, modifiers=modifiers:
                self._activate_shortcut(key, modifiers))
            self._native_shortcuts.append(shortcut)
            if _is_bare_key(key, modifiers):
                self._bare_native_shortcuts.append(shortcut)

        self._update_shortcut_enabled_state()

    def _update_shortcut_enabled_state(self, *_focus_change):
        """Disables shortcuts while typing or in dialogs that own shortcuts."""
        focus_widget = QApplication.focusWidget()
        is_typing = isinstance(focus_widget, (QComboBox, QLineEdit, QTextEdit,
                                              QInputDialog, QPlainTextEdit))
        active_window = QApplication.activeWindow()
        handles_own_shortcuts = (
            active_window is not None and
            getattr(active_window, "handles_own_shortcuts", False))
        enabled = not is_typing and not handles_own_shortcuts
        in_tree = isinstance(focus_widget, (QTreeView, QTableWidget))
        bare = getattr(self, "_bare_native_shortcuts", ())
        for shortcut in self._native_shortcuts:
            shortcut.setEnabled(
                enabled and not (in_tree and shortcut in bare))

    def _activate_shortcut(self, key, mods):
        """Dispatches a native shortcut using the existing mapping priority."""
        focus_widget = QApplication.focusWidget()
        if isinstance(focus_widget, (QComboBox, QLineEdit, QTextEdit,
                                     QInputDialog, QPlainTextEdit)):
            return
        if _tree_view_owns_key(focus_widget, key, mods):
            return

        active_window = QApplication.activeWindow()
        if active_window is not None and \
           getattr(active_window, "handles_own_shortcuts", False):
            return

        if (key, mods) in self._bookmark_shortcuts:
            run_bookmark(self.main_win, self._bookmark_shortcuts[(key, mods)])
            return

        shortcut = self._shortcuts.get((key, mods))
        if shortcut is None:
            return
        action_name, ignore_if_typing, _, _ = shortcut
        if ignore_if_typing and isinstance(
                focus_widget, (QComboBox, QLineEdit, QTextEdit, QInputDialog)):
            return
        if action_name in self._actions:
            self._actions[action_name]()

    def activate_from_viewer(self, key, modifiers):
        """Dispatches a configured global shortcut when a viewer has focus."""
        key_combo = (int(key), Qt.KeyboardModifiers(modifiers))
        if (key_combo not in self._shortcuts and
                key_combo not in self._bookmark_shortcuts):
            return False
        self._activate_shortcut(*key_combo)
        return True

    def show_help(self):
        """Displays a dialog listing all registered shortcuts."""
        dialog = ShortcutHelpDialog(self._shortcuts,
                                    self.main_win.viewer_shortcuts,
                                    self.main_win.dialog_shortcuts,
                                    self.main_win)
        dialog.exec()
        self.main_win.refresh_shortcuts()

    def refresh_shortcuts(self):
        """Rebuild the key lookup and native shortcuts after configuration."""
        self.action_to_shortcut = {
            value[0]: key for key, value in self._shortcuts.items()
        }
        self._refresh_native_shortcuts()

    # --- Action Handlers ---

    def _active_viewer(self):
        return next((w for w in QApplication.topLevelWidgets()
                     if isinstance(w, ImageViewer) and w.isActiveWindow()),
                    None)

    def _region_view_has_keys(self):
        """Return whether keys go to the region view of the main window."""
        is_active = getattr(self.main_win, "is_region_view_active", None)
        if not callable(is_active) or is_active() is not True:
            return False
        return self._active_viewer() is None

    def _region_view_or(self, region_action, fallback):
        """Run a region browser action when it has the keys, else fallback."""
        if self._region_view_has_keys():
            getattr(self.main_win.region_browser, region_action)()
        else:
            fallback()

    def _unless_region_view(self, action):
        """Run a file action unless the region view has the keys.

        File actions work on the image selection, which is hidden while
        regions are shown.
        """
        if self._region_view_has_keys():
            self.main_win.status_lbl.setText(i18nc(
                "@info:status", "This action is not available in the region view."))
            return
        action()

    def _delete_images(self, permanent):
        """Delete the image of the active viewer, else the selected ones.

        The selection of the main window can be another image than the one
        shown by the viewer, or several. Keys pressed in any other window,
        such as an information card, delete nothing.
        """
        viewer = self._active_viewer()
        if viewer is not None:
            path = viewer.controller.get_current_path()
            if path:
                self.main_win.delete_current_image(
                    permanent=permanent, paths=[path])
            return
        active_window = QApplication.activeWindow()
        if active_window is not None and active_window is not self.main_win:
            return
        self._unless_region_view(
            lambda: self.main_win.delete_current_image(permanent=permanent))

    def _quit_app(self):
        self.main_win.perform_shutdown()
        QApplication.quit()

    def _toggle_visibility(self):
        self.main_win.toggle_visibility()

    def _close_viewers(self):
        if not self.main_win.isVisible():
            self.main_win.toggle_visibility()
        self.main_win.close_all_viewers()

    def _rename_image(self):
        active_viewer = next((w for w in QApplication.topLevelWidgets()
                              if isinstance(w, ImageViewer)
                              and w.isActiveWindow()), None)
        if active_viewer:
            active_viewer.rename_current_image()
        elif self._region_view_has_keys():
            # F2 renames the current region in the region view.
            self.main_win.region_browser.rename_selected()
        elif self.main_win.thumbnail_view.selectedIndexes():
            self.main_win.rename_selected_images()

    def _if_parent_folder_shown(self, action):
        """Run a folder action only while the parent folder is shown."""
        if (self._active_viewer() is None
                and self.main_win.is_parent_folder_shown()):
            action()

    def _handle_home_end(self, key):
        active_viewer = next((w for w in QApplication.topLevelWidgets()
                              if isinstance(w, ImageViewer)
                              and w.isActiveWindow()), None)
        if active_viewer:
            if key == Qt.Key_Home:
                active_viewer.controller.first()
            else:
                active_viewer.controller.last()
            active_viewer.load_and_fit_image()

        is_region_view = getattr(self.main_win, "is_region_view_active", None)
        if callable(is_region_view) and is_region_view() is True:
            if active_viewer is None:
                self.main_win.region_browser.go_home_end(key)
            return

        if self.main_win.proxy_model.rowCount() > 0:
            if key == Qt.Key_End \
               and self.main_win._scanner_last_index < \
               self.main_win._scanner_total_files:
                self.main_win.scanner.load_images(
                    self.main_win._scanner_last_index,
                    self.main_win._scanner_total_files -
                    self.main_win._scanner_last_index)

            # Find the first/last actual thumbnail, skipping headers
            model = self.main_win.proxy_model
            count = model.rowCount()
            target_row = -1

            if key == Qt.Key_Home:
                for row in range(count):
                    idx = model.index(row, 0)
                    if model.data(idx, ITEM_TYPE_ROLE) == 'thumbnail':
                        target_row = row
                        break
            else:  # End
                for row in range(count - 1, -1, -1):
                    idx = model.index(row, 0)
                    if model.data(idx, ITEM_TYPE_ROLE) == 'thumbnail':
                        target_row = row
                        break

            if target_row >= 0:
                target_idx = model.index(target_row, 0)
                self.main_win.set_selection(target_idx)

    def _handle_page_nav(self, key):
        active_viewer = next((w for w in QApplication.topLevelWidgets()
                              if isinstance(w, ImageViewer)
                              and w.isActiveWindow()), None)
        if active_viewer:
            if key == Qt.Key_PageDown:
                active_viewer.next_image()
            else:
                active_viewer.prev_image()
        elif self._region_view_has_keys():
            self.main_win.region_browser.page_nav(key)
        elif self.main_win.isVisible():
            self.main_win.handle_page_nav(key)

    def _toggle_faces(self):
        if self.main_win.isVisible():
            self.main_win.toggle_faces()

    def _handle_zoom(self, key):
        active_viewer = next((w for w in QApplication.topLevelWidgets()
                              if isinstance(w, ImageViewer)
                              and w.isActiveWindow()), None)
        if active_viewer:
            if key == Qt.Key_Plus:
                active_viewer.controller.zoom_factor *= 1.1
                active_viewer.update_view(True)
            elif key == Qt.Key_Minus:
                active_viewer.controller.zoom_factor *= 0.9
                active_viewer.update_view(True)
        else:
            if self.main_win.isVisible() \
               and not any(isinstance(w, ImageViewer)
               and w.isActiveWindow() for w in QApplication.topLevelWidgets()):
                size = self.main_win.slider.value()
                if key == Qt.Key_Plus:
                    size += 16
                else:
                    size -= 16
                self.main_win.slider.setValue(size)


class GpsLookupSignals(QObject):
    """Signals of GpsLookupWorker.

    Signals:
        finished(str, float, int, bool, bool): Path, mtime and version of
            the request, whether the file has GPS coordinates, and whether
            it still had that mtime after they were read.
    """
    finished = Signal(str, float, int, bool, bool)


class GpsLookupWorker(QRunnable):
    def __init__(self, path, mtime, version):
        super().__init__()
        self.path = path
        self.mtime = mtime
        self.version = version
        self.signals = GpsLookupSignals()

    def run(self):
        has_gps = MetadataManager.read_gps(self.path) is not None
        # Checked here rather than when the result arrives: a stat in the
        # GUI thread blocks on a slow or disconnected mount.
        try:
            current = os.path.getmtime(self.path) == self.mtime
        except OSError:
            current = False
        self.signals.finished.emit(
            self.path, self.mtime, self.version, has_gps, current)


class FolderImageSignals(QObject):
    """Signals of FolderImageWorker.

    Signals:
        finished(str, float, int, object): Folder, mtime and size of the
            request, and the QImage of the folder, or None if it has none.
    """
    finished = Signal(str, float, int, object)


class FolderImageWorker(QRunnable):
    """Reads the image that the .directory file of a folder gives it."""

    def __init__(self, path, mtime, size):
        super().__init__()
        self.path = path
        self.mtime = mtime
        self.size = size
        self.signals = FolderImageSignals()

    def run(self):
        image = None
        try:
            image_path = folder_image_path(self.path)
            if image_path:
                image = generate_thumbnail(image_path, self.size)
        except Exception:
            logger.exception("Could not read the image of %s", self.path)
        self.signals.finished.emit(self.path, self.mtime, self.size, image)


class ThumbnailListView(QListView):
    """Keeps thumbnail selections when opening a group header context menu."""

    def selectionCommand(self, index, event=None):
        if event is not None and \
           event.type() == QEvent.MouseButtonPress and \
           event.button() == Qt.RightButton and index.isValid() and \
           index.data(ITEM_TYPE_ROLE) == "header":
            return QItemSelectionModel.NoUpdate
        return super().selectionCommand(index, event)


class ThumbnailDelegate(QStyledItemDelegate):
    """Draws each thumbnail in the virtualized view.

    This delegate is responsible for painting each item in the QListView,
    including the image, filename, rating, and tags. This is much more
    performant than creating a separate widget for each thumbnail.
    """
    HEADER_HEIGHT = 25
    HEADER_BUTTON_SIZE = 20
    HEADER_BUTTON_GAP = 2
    HEADER_BUTTON_MARGIN = 4

    def __init__(self, parent=None):
        super().__init__(parent)
        self.main_win = parent
        self.gps_icon = QIcon.fromTheme(
            "mark-location", QIcon.fromTheme("map-marker"))
        self.placeholder_icon = QIcon.fromTheme(
            "image-x-generic", self.main_win.style().standardIcon(QStyle.SP_FileIcon))
        # Theme lookups are not free: resolve the directory icons once.
        self._directory_icons = {}
        # Last result for each folder: its mtime and the QPixmapCache key of
        # its image, or None if it has no image.
        self._folder_images = {}
        self._folder_images_pending = set()
        self._folder_images_revision = 0
        # (config key, font, QSize) of the last computed thumbnail size hint.
        self._size_hint_cache = (None, None, None)

    def paint(self, painter, option, index):
        painter.save()
        # restore() even if painting fails: an unbalanced save() corrupts
        # the state of the view's painter for every item painted after it.
        try:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)

            item_type = index.data(ITEM_TYPE_ROLE)

            if item_type == 'header':
                self.paint_header(painter, option, index)
            elif item_type in ("directory", "parent_directory"):
                self.paint_directory(painter, option, index, item_type)
            else:
                self.paint_thumbnail(painter, option, index)
        finally:
            painter.restore()

    def _directory_icon(self, item_type):
        """Return the theme icon of a directory or of the parent one."""
        icon = self._directory_icons.get(item_type)
        if icon is None:
            icon_name = "go-up" if item_type == "parent_directory" else "folder"
            fallback = QStyle.SP_ArrowUp if item_type == "parent_directory" \
                else QStyle.SP_DirIcon
            icon = QIcon.fromTheme(
                icon_name, self.main_win.style().standardIcon(fallback))
            self._directory_icons[item_type] = icon
        return icon

    def clear_folder_images(self):
        """Forget the images of the folders, to read them again."""
        # The keys of every size change; the cache drops the old images.
        self._folder_images_revision += 1
        self._folder_images.clear()

    def _folder_image_key(self, path, mtime, size):
        """Return the QPixmapCache key of the image of a folder."""
        return f"folder_{self._folder_images_revision}_{path}_{mtime}_{size}"

    def _folder_pixmap(self, path, mtime):
        """Return the image of a folder, or None to draw the folder icon.

        The image is read in the background. Meanwhile, the previous one is
        returned, if there is one.
        """
        mtime = float(mtime or 0)
        size = getattr(self.main_win, "_current_thumb_tier", 0) \
            or self.main_win.current_thumb_size
        key = self._folder_image_key(path, mtime, size)
        pixmap = QPixmapCache.find(key)
        if pixmap and not pixmap.isNull():
            return pixmap
        known_mtime, known_key = self._folder_images.get(path, (None, None))
        if known_mtime == mtime and known_key is None:
            return None
        request = (path, mtime, size)
        if request not in self._folder_images_pending:
            self._folder_images_pending.add(request)
            worker = FolderImageWorker(path, mtime, size)
            worker.signals.finished.connect(self._on_folder_image_read)
            self.main_win.thread_pool_manager.get_pool().start(worker)
        return QPixmapCache.find(known_key) if known_key else None

    def _on_folder_image_read(self, path, mtime, size, image):
        """Show the image of a folder read by a FolderImageWorker."""
        self._folder_images_pending.discard((path, mtime, size))
        key = None
        if image is not None and not image.isNull():
            key = self._folder_image_key(path, mtime, size)
            if not QPixmapCache.insert(key, QPixmap.fromImage(image)):
                key = None
        had_image = self._folder_images.get(path, (None, None))[1]
        self._folder_images[path] = (mtime, key)
        if key or had_image:
            self.main_win.thumbnail_view.viewport().update()

    def paint_directory(self, painter, option, index, item_type):
        """Draw a navigable directory with its own image or the folder icon."""
        rect = option.rect
        if option.state & QStyle.State_Selected:
            painter.fillRect(rect, option.palette.highlight())
            text_color = option.palette.highlightedText().color()
        else:
            text_color = option.palette.text().color()

        size = self.main_win.current_thumb_size
        icon_rect = QRect(rect.x(), rect.y() + 5, rect.width(), size)
        pixmap = None
        if item_type == "directory":
            pixmap = self._folder_pixmap(
                index.data(PATH_ROLE), index.data(MTIME_ROLE))
        if pixmap and not pixmap.isNull():
            pixmap_rect = QRect(QPoint(0, 0), pixmap.size().scaled(
                icon_rect.size(), Qt.KeepAspectRatio))
            pixmap_rect.moveCenter(icon_rect.center())
            painter.drawPixmap(pixmap_rect, pixmap)
        else:
            self._directory_icon(item_type).paint(painter, QRect(
                icon_rect.center().x() - size // 2,
                icon_rect.center().y() - size // 2, size, size))

        if APP_CONFIG.get("thumbnails_show_filename", True):
            painter.setPen(text_color)
            font = painter.font()
            font.setPointSize(APP_CONFIG.get(
                "thumbnails_filename_font_size",
                THUMBNAILS_FILENAME_FONT_SIZE_DEFAULT))
            painter.setFont(font)
            fm = painter.fontMetrics()
            num_lines = APP_CONFIG.get("thumbnails_folder_name_lines",
                                       THUMBNAILS_FOLDER_NAME_LINES_DEFAULT)
            text_top = rect.y() + self.main_win.current_thumb_size + 8
            text_rect = QRect(
                rect.x() + 2, text_top, rect.width() - 4,
                min(fm.height() * num_lines, rect.bottom() - text_top + 1))
            # Elide to fit the configured lines, then wrap like filenames.
            name = (index.data(Qt.DisplayRole) or "").replace("\n", " ")
            painter.drawText(
                text_rect, Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap,
                fm.elidedText(name, Qt.ElideRight,
                              text_rect.width() * num_lines))

    def paint_header(self, painter, option, index):
        """Draws a group header item."""
        group_name = index.data(GROUP_NAME_ROLE)
        is_collapsed = group_name in self.main_win.proxy_model.collapsed_groups
        is_active = (
            group_name in self.main_win._selected_group_names or
            self.main_win.thumbnail_view.selectionModel().isSelected(index)
        )
        background = option.palette.highlight() if is_active \
            else option.palette.alternateBase()

        # Background band
        painter.fillRect(option.rect, background)

        # Separator line
        text_color = option.palette.highlightedText().color() if is_active \
            else option.palette.text().color()
        sep_color = text_color
        sep_color.setAlpha(80)
        painter.setPen(sep_color)
        line_y = option.rect.center().y()
        painter.drawLine(option.rect.left(), line_y, option.rect.right(), line_y)

        # Keep the navigation controls in a fixed position at the left of the
        # header, with the collapse control immediately after them.
        buttons = self.header_button_rects(option.rect)
        previous_enabled = self.main_win._group_header_neighbor_row(
            index.row(), -1) is not None
        next_enabled = self.main_win._group_header_neighbor_row(
            index.row(), 1) is not None
        self._paint_header_button(
            painter, buttons["previous"], QStyle.SP_ArrowLeft, previous_enabled)
        self._paint_header_button(
            painter, buttons["next"], QStyle.SP_ArrowRight, next_enabled)
        self._paint_header_button(
            painter, buttons["collapse"],
            QStyle.SP_ArrowRight if is_collapsed else QStyle.SP_ArrowDown, True)

        # Draw the group label after the controls so it cannot overlap them.
        folder_name = index.data(DIR_ROLE) or i18nc("@label", "Unknown")
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        fm = painter.fontMetrics()
        text_rect = QRect(
            buttons["collapse"].right() + self.HEADER_BUTTON_GAP + 1,
            option.rect.top(),
            option.rect.right() - buttons["collapse"].right() -
            self.HEADER_BUTTON_GAP,
            option.rect.height())
        text_w = min(fm.horizontalAdvance(folder_name) + 20, text_rect.width())
        text_bg_rect = QRect(text_rect.center().x() - text_w // 2,
                             option.rect.top(), text_w, option.rect.height())
        painter.fillRect(text_bg_rect, background)
        painter.setPen(text_color)
        painter.drawText(text_rect, Qt.AlignCenter, folder_name)

    @classmethod
    def header_button_rects(cls, rect):
        """Return the previous, next, and collapse control rectangles."""
        y = rect.top() + (rect.height() - cls.HEADER_BUTTON_SIZE) // 2
        x = rect.left() + cls.HEADER_BUTTON_MARGIN
        step = cls.HEADER_BUTTON_SIZE + cls.HEADER_BUTTON_GAP
        return {
            "previous": QRect(x, y, cls.HEADER_BUTTON_SIZE,
                              cls.HEADER_BUTTON_SIZE),
            "next": QRect(x + step, y, cls.HEADER_BUTTON_SIZE,
                          cls.HEADER_BUTTON_SIZE),
            "collapse": QRect(x + 2 * step, y, cls.HEADER_BUTTON_SIZE,
                              cls.HEADER_BUTTON_SIZE),
        }

    @classmethod
    def header_button_at(cls, rect, position):
        """Return the header control under a viewport position, if any."""
        for name, button_rect in cls.header_button_rects(rect).items():
            if button_rect.contains(position):
                return name
        return None

    def helpEvent(self, event, view, option, index):
        if index.data(ITEM_TYPE_ROLE) == "header":
            tooltips = {
                "previous": i18nc("@label", "Previous group"),
                "next": i18nc("@label", "Next group"),
                "collapse": i18nc("@label", "Collapse/Expand Group"),
            }
            control = self.header_button_at(option.rect, event.pos())
            if control:
                QToolTip.showText(event.globalPos(), tooltips[control], view)
                return True
        return super().helpEvent(event, view, option, index)

    def _paint_header_button(self, painter, rect, standard_icon, enabled):
        option = QStyleOptionButton()
        option.rect = rect
        option.icon = self.main_win.style().standardIcon(standard_icon)
        option.iconSize = QSize(12, 12)
        option.state = QStyle.State_Raised
        if enabled:
            option.state |= QStyle.State_Enabled
        self.main_win.thumbnail_view.style().drawControl(
            QStyle.CE_PushButton, option, painter, self.main_win.thumbnail_view)

    def _thumbnail_pixmap(self, index, thumb_size):
        """Return the pixmap painted for a thumbnail item."""
        # Ask the cache for the tier the main window generates for this size
        # (MainWindow._get_tier_for_size), not for the raw slider value: the
        # cache maps sizes to tiers differently (e.g. 160 px -> 256 there,
        # 128 here) and would keep queueing LMDB loads of a tier that is
        # never generated.
        requested_size = getattr(self.main_win, "_current_thumb_tier", 0) \
            or thumb_size
        path = index.data(PATH_ROLE)
        mtime = index.data(MTIME_ROLE)

        # Optimization: Use QPixmapCache to avoid expensive QImage->QPixmap
        # conversion on every paint event.
        actual_tier = self.main_win.cache.get_available_tier(
            path, requested_size, mtime)
        # Use int representation of mtime for a stable cache key
        mtime_key = int(mtime * 1000) if mtime else 0
        cache_key = f"thumb_{path}_{mtime_key}_{thumb_size}_{actual_tier}"
        source_pixmap = QPixmapCache.find(cache_key)

        if not source_pixmap or source_pixmap.isNull():
            # Not in UI cache, try to get from main thumbnail cache (Memory/LMDB)
            inode = index.data(INODE_ROLE)
            device_id = index.data(DEVICE_ROLE)
            res = self.main_win.cache.get_thumbnail(
                path, requested_size=requested_size, curr_mtime=mtime,
                inode=inode, device_id=device_id, async_load=True)

            if res.image and not res.image.isNull():
                source_pixmap = QPixmap.fromImage(res.image)
                # Use the tier actually returned for the key to avoid redundant conversions
                tier_key = f"thumb_{path}_{mtime_key}_{thumb_size}_{res.tier}"
                QPixmapCache.insert(tier_key, source_pixmap)
            else:
                # Fallback: Check a separate cache key for the placeholder to avoid
                # blocking the high-res update while still preventing repetitive
                # conversions.
                fallback_key = f"fb_{path}_{mtime}"
                source_pixmap = QPixmapCache.find(fallback_key)

                if not source_pixmap or source_pixmap.isNull():
                    # Fallback to IMAGE_DATA_ROLE (low res scan thumbnail)
                    img_fallback = index.data(IMAGE_DATA_ROLE)
                    if img_fallback and hasattr(img_fallback, 'isNull') \
                       and not img_fallback.isNull():
                        source_pixmap = QPixmap.fromImage(img_fallback)
                        QPixmapCache.insert(fallback_key, source_pixmap)
                    else:
                        # Fallback to the icon stored in the model
                        icon = index.data(Qt.DecorationRole)
                        if icon and not icon.isNull():
                            source_pixmap = icon.pixmap(thumb_size, thumb_size)
                            # Icons are usually internally cached by Qt, minimal
                            # overhead
                        else:
                            source_pixmap = self.placeholder_icon.pixmap(
                                thumb_size, thumb_size)
        return source_pixmap

    def _thumbnail_texts(self, index):
        """Return the primary text (file name) and secondary text (tags)."""
        tags = index.data(TAGS_ROLE) or []
        return (index.data(Qt.DisplayRole) or "",
                ", ".join(t.split('/')[-1] for t in tags))

    def _paint_thumbnail_badges(self, painter, index, pixmap_rect, img_bbox,
                                source_pixmap):
        """Draw the badges over a thumbnail (the GPS marker)."""
        path = index.data(PATH_ROLE)
        mtime = index.data(MTIME_ROLE)
        gps_status = index.data(GPS_STATUS_ROLE)
        if gps_status is None:
            self.main_win.request_gps_status(path, mtime)
        elif gps_status:
            icon_anchor = pixmap_rect if not source_pixmap.isNull() else img_bbox
            badge_rect = QRect(
                icon_anchor.right() - 23, icon_anchor.top() + 3, 20, 20)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(0, 0, 0, 145))
            painter.drawEllipse(badge_rect)
            self.gps_icon.paint(
                painter, badge_rect.adjusted(2, 2, -2, -2),
                Qt.AlignCenter)

    def paint_thumbnail(self, painter, option, index):
        """Draws a thumbnail item with image, text, rating, and tags."""
        thumb_size = self.main_win.current_thumb_size
        source_pixmap = self._thumbnail_pixmap(index, thumb_size)
        filename, tags_text = self._thumbnail_texts(index)
        rating = index.data(RATING_ROLE) or 0

        # --- Rectangles and Styles ---
        full_rect = QRect(option.rect)
        if option.state & QStyle.State_Selected:
            painter.fillRect(full_rect, option.palette.highlight())
            pen_color = option.palette.highlightedText().color()
        else:
            pen_color = option.palette.text().color()
        # --- Draw Components ---
        # 1. Thumbnail Pixmap
        img_bbox = QRect(full_rect.x(), full_rect.y() + 5,
                         full_rect.width(), thumb_size)

        # Calculate destination rect maintaining aspect ratio
        pic_size = source_pixmap.size()
        pic_size.scale(img_bbox.size(), Qt.KeepAspectRatio)

        pixmap_rect = QRect(QPoint(0, 0), pic_size)
        pixmap_rect.moveCenter(img_bbox.center())
        painter.drawPixmap(pixmap_rect, source_pixmap)

        self._paint_thumbnail_badges(painter, index, pixmap_rect, img_bbox,
                                     source_pixmap)

        # Start drawing text below the thumbnail
        text_y = full_rect.y() + thumb_size + 8

        # 2. Filename
        if APP_CONFIG.get("thumbnails_show_filename", True):
            font = painter.font()  # Get a copy
            filename_font_size = APP_CONFIG.get("thumbnails_filename_font_size",
                                                THUMBNAILS_FILENAME_FONT_SIZE_DEFAULT)
            font.setPointSize(filename_font_size)
            painter.setFont(font)

            fm = painter.fontMetrics()
            line_height = fm.height()
            num_lines = APP_CONFIG.get("thumbnails_filename_lines",
                                       THUMBNAILS_FILENAME_LINES_DEFAULT)
            rect_height = line_height * num_lines

            text_rect = QRect(full_rect.x() + 4, text_y,
                              full_rect.width() - 8, rect_height)

            if option.state & QStyle.State_Selected:
                painter.setPen(pen_color)
            else:
                filename_color_str = APP_CONFIG.get("thumbnails_filename_color",
                                                    THUMBNAILS_FILENAME_COLOR_DEFAULT)
                painter.setPen(QColor(filename_color_str))

            # Elide text to fit approximately in the given number of lines, then wrap.
            elided_text = fm.elidedText(filename.replace('\n', ' '), Qt.ElideRight,
                                        text_rect.width() * num_lines)

            flags = Qt.AlignCenter | Qt.TextWordWrap
            painter.drawText(text_rect, flags, elided_text)
            text_y += rect_height

        # 3. Rating (stars)
        if APP_CONFIG.get("thumbnails_show_rating", True):
            font = option.font  # Reset font to avoid compounding size changes
            font.setBold(False)
            # Keep rating size relative but consistent
            font.setPointSize(font.pointSize() - 1)
            painter.setFont(font)
            num_stars = (rating + 1) // 2
            stars_text = '★' * num_stars + '☆' * (5 - num_stars)
            rating_rect = QRect(full_rect.x(), text_y,
                                full_rect.width(), 15)

            rating_color_str = APP_CONFIG.get("thumbnails_rating_color",
                                              THUMBNAILS_RATING_COLOR_DEFAULT)
            painter.setPen(QColor(rating_color_str))
            painter.drawText(rating_rect, Qt.AlignCenter, stars_text)
            text_y += 15

        # 4. Tags
        if APP_CONFIG.get("thumbnails_show_tags", True):
            font = painter.font()  # Reset font again
            tags_font_size = APP_CONFIG.get("thumbnails_tags_font_size",
                                            THUMBNAILS_TAGS_FONT_SIZE_DEFAULT)
            font.setPointSize(tags_font_size)
            painter.setFont(font)

            fm = painter.fontMetrics()
            line_height = fm.height()
            num_lines = APP_CONFIG.get("thumbnails_tags_lines",
                                       THUMBNAILS_TAGS_LINES_DEFAULT)
            rect_height = line_height * num_lines

            if option.state & QStyle.State_Selected:
                painter.setPen(pen_color)
            else:
                tags_color_str = APP_CONFIG.get("thumbnails_tags_color",
                                                THUMBNAILS_TAGS_COLOR_DEFAULT)
                painter.setPen(QColor(tags_color_str))

            tags_rect = QRect(full_rect.x() + 4, text_y,
                              full_rect.width() - 8, rect_height)
            elided_tags = fm.elidedText(tags_text, Qt.ElideRight,
                                        tags_rect.width() * num_lines)
            painter.drawText(tags_rect, Qt.AlignCenter | Qt.TextWordWrap, elided_tags)

    def sizeHint(self, option, index):
        """Provides the size hint for each item, including all elements."""
        # Check for the special 'header' type only if we have a valid index
        if index and index.isValid():
            item_type = index.data(ITEM_TYPE_ROLE)
            if item_type == 'header':
                # To ensure the header item occupies a full row in the flow layout
                # of the IconMode view, we set its width to the viewport's width
                # minus a small margin. This prevents other items from trying to
                # flow next to it.
                return QSize(self.main_win.thumbnail_view.viewport().width() - 5,
                             self.HEADER_HEIGHT)

        # Grouped views have no uniform item sizes, so the view asks for the
        # hint of every item on each layout: reuse the last result while the
        # settings and font it depends on are unchanged (QFontMetrics is
        # comparatively expensive).
        key = (
            self.main_win.current_thumb_size,
            APP_CONFIG.get("thumbnails_show_filename", True),
            APP_CONFIG.get("thumbnails_filename_font_size",
                           THUMBNAILS_FILENAME_FONT_SIZE_DEFAULT),
            APP_CONFIG.get("thumbnails_filename_lines",
                           THUMBNAILS_FILENAME_LINES_DEFAULT),
            APP_CONFIG.get("thumbnails_show_rating", True),
            APP_CONFIG.get("thumbnails_show_tags", True),
            APP_CONFIG.get("thumbnails_tags_font_size",
                           THUMBNAILS_TAGS_FONT_SIZE_DEFAULT),
            APP_CONFIG.get("thumbnails_tags_lines",
                           THUMBNAILS_TAGS_LINES_DEFAULT),
        )
        font = self.main_win.font()
        cached_key, cached_font, cached_size = self._size_hint_cache
        if cached_size is None or key != cached_key or font != cached_font:
            cached_size = self._thumbnail_size_hint()
            self._size_hint_cache = (key, font, cached_size)
        return QSize(cached_size)

    def _thumbnail_size_hint(self):
        """Compute the size of a thumbnail item from the current settings."""
        thumb_size = self.main_win.current_thumb_size
        # Height: thumb + top padding
        height = thumb_size + 8

        # Use a temporary font to get font metrics for accurate height calculation
        font = QFont(self.main_win.font())

        if APP_CONFIG.get("thumbnails_show_filename", True):
            font.setPointSize(APP_CONFIG.get(
                "thumbnails_filename_font_size", THUMBNAILS_FILENAME_FONT_SIZE_DEFAULT))
            fm = QFontMetrics(font)
            num_lines = APP_CONFIG.get(
                "thumbnails_filename_lines", THUMBNAILS_FILENAME_LINES_DEFAULT)
            height += fm.height() * num_lines

        if APP_CONFIG.get("thumbnails_show_rating", True):
            height += 15  # rating rect height

        if APP_CONFIG.get("thumbnails_show_tags", True):
            font.setPointSize(APP_CONFIG.get(
                "thumbnails_tags_font_size", THUMBNAILS_TAGS_FONT_SIZE_DEFAULT))
            fm = QFontMetrics(font)
            num_lines = APP_CONFIG.get(
                "thumbnails_tags_lines", THUMBNAILS_TAGS_LINES_DEFAULT)
            height += fm.height() * num_lines

        height += 5  # bottom padding
        width = thumb_size + 10
        return QSize(width, height)


class RegionThumbnailDelegate(ThumbnailDelegate):
    """Draws the region thumbnails of the region browser.

    Region thumbnails come from the region thumbnail cache instead of the
    image thumbnail cache; the primary text is the region name and the
    secondary text the image file name. Group headers are plain bands.
    """

    def __init__(self, main_win, view):
        """Initialize the delegate.

        Args:
            main_win (MainWindow): The main window.
            view (QListView): The region list view.
        """
        super().__init__(main_win)
        self.view = view
        # Size of the region thumbnails for the current layout (see
        # refresh_size).
        self._region_size = None

    def refresh_size(self):
        """Compute the size of the region thumbnails again.

        The region view calls it when it starts laying out its rows, so the
        size of each row is not worked out again (see sizeHint).
        """
        self._region_size = super().sizeHint(None, None)
        return self._region_size

    def _thumbnail_pixmap(self, index, thumb_size):
        """Return the region thumbnail scaled to the current size."""
        row = index.model().row_at(index.row())
        if row is None or row.region is None:
            return self.placeholder_icon.pixmap(thumb_size, thumb_size)
        mtime_key = int(row.mtime * 1000) if row.mtime else 0
        cache_key = f"rcrop_{row.key}_{mtime_key}_{thumb_size}"
        pixmap = QPixmapCache.find(cache_key)
        if pixmap and not pixmap.isNull():
            return pixmap
        image = self.main_win.region_browser.crop_cache.get(
            row.key, row.path, row.mtime, row.region)
        if image is None or image.isNull():
            return self.placeholder_icon.pixmap(thumb_size, thumb_size)
        if image.width() > thumb_size or image.height() > thumb_size:
            image = image.scaled(thumb_size, thumb_size, Qt.KeepAspectRatio,
                                 Qt.SmoothTransformation)
        pixmap = QPixmap.fromImage(image)
        QPixmapCache.insert(cache_key, pixmap)
        return pixmap

    def _thumbnail_texts(self, index):
        """Return the region name and the image file name."""
        return (index.data(Qt.DisplayRole) or "",
                os.path.basename(index.data(PATH_ROLE) or ""))

    def _paint_thumbnail_badges(self, painter, index, pixmap_rect, img_bbox,
                                source_pixmap):
        """Region thumbnails have no badges."""

    def paint_header(self, painter, option, index):
        """Draw a group header: a band with the tag and its region count."""
        painter.fillRect(option.rect, option.palette.alternateBase())
        text_color = option.palette.text().color()
        separator = QColor(text_color)
        separator.setAlpha(80)
        painter.setPen(separator)
        line_y = option.rect.center().y()
        painter.drawLine(option.rect.left(), line_y, option.rect.right(), line_y)
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        label = index.data(DIR_ROLE) or ""
        fm = painter.fontMetrics()
        text_w = min(fm.horizontalAdvance(label) + 20, option.rect.width())
        text_rect = QRect(option.rect.center().x() - text_w // 2,
                          option.rect.top(), text_w, option.rect.height())
        painter.fillRect(text_rect, option.palette.alternateBase())
        painter.setPen(text_color)
        painter.drawText(text_rect, Qt.AlignCenter,
                         fm.elidedText(label, Qt.ElideMiddle, text_w))

    def sizeHint(self, option, index):
        """Headers span the whole width of the region view.

        Grouped views ask for the size of every row on each layout (tens of
        thousands of calls): read the row kind straight from the region
        model, and return the region size computed when the layout started
        (see refresh_size). Without an index, the size is computed again.
        """
        if index is None or not index.isValid():
            return self.refresh_size()
        row_at = getattr(index.model(), "row_at", None)
        row = row_at(index.row()) if row_at is not None else None
        kind = row.kind if row is not None else index.data(ITEM_TYPE_ROLE)
        if kind == 'header':
            return QSize(self.view.viewport().width() - 5, self.HEADER_HEIGHT)
        return self._region_size or self.refresh_size()

    def helpEvent(self, event, view, option, index):
        """Show the default tooltips (no header controls)."""
        return QStyledItemDelegate.helpEvent(self, event, view, option, index)


class ThumbnailSortFilterProxyModel(QSortFilterProxyModel):
    """Proxy model to manage filtering and sorting of thumbnails.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.main_win = parent
        self._data_cache = {}
        self._tag_to_paths_index = defaultdict(set)
        self._all_paths = set()
        self.include_tags = set()
        self.exclude_tags = set()
        self.name_filter = ""
        self.excluded_extensions = set()
        self.match_mode = "AND"
        self._name_to_paths_index = defaultdict(set)
        self._name_matching_paths = set()
        self._name_filter_active = False
        self._last_name_criteria = None
        self.group_by_folder = False
        self.group_by_day = False
        self.group_by_week = False
        self.group_by_month = False
        self.group_by_year = False
        self.group_by_rating = False
        # Region tag setting key (e.g. "person_tags") or "tag:<tag>" mode
        # when grouping by tags, and the effective root tags of that mode.
        self.group_by_tags = None
        self.group_tag_roots = ()
        self.collapsed_groups = set()

        # Optimization: Pre-calculate tag filter results
        self._tag_matching_paths = set()
        self._tag_filter_active = False
        self._last_tag_criteria = None  # (frozenset(inc), frozenset(exc), mode)

    def is_grouped(self):
        """Return whether any grouping mode is active."""
        return bool(self.group_by_folder or self.group_by_day or
                    self.group_by_week or self.group_by_month or
                    self.group_by_year or self.group_by_rating or
                    self.group_by_tags)

    def _tokenize(self, text):
        """Splits text into words for indexing."""
        if not text:
            return []
        # Replace common separators with spaces
        for char in ' ._-()[]{}#@&!+=\\/:;,\'\"':
            text = text.replace(char, ' ')
        return [t for t in text.lower().split() if t]

    def _matches_name_tokens(self, name_lower, search_text):
        """Helper for incremental updates: checks if a name matches search tokens."""
        search_tokens = self._tokenize(search_text)
        if not search_tokens:
            return True
        for s_token in search_tokens:
            if s_token not in name_lower:
                return False
        return True

    def prepare_filter(self):
        """Updates the filter matching set if criteria have changed."""
        if not self.main_win:
            self._data_cache = {}
            return

        # Optimization: Pre-calculate which paths match the current tag criteria.
        current_criteria = (frozenset(self.include_tags),
                            frozenset(self.exclude_tags),
                            self.match_mode)

        if current_criteria != self._last_tag_criteria:
            # Criteria changed: Full re-evaluation required.
            self._last_tag_criteria = current_criteria
            self._tag_filter_active = bool(self.include_tags or self.exclude_tags)

            if not self._tag_filter_active:
                self._tag_matching_paths.clear()
                return

            # Optimized Inverted Index lookup using native set operations
            if self.include_tags:
                tag_sets = [self._tag_to_paths_index[t] for t in self.include_tags]
                if self.match_mode == "AND":
                    self._tag_matching_paths = set.intersection(*tag_sets)
                else:  # OR mode
                    self._tag_matching_paths = set.union(*tag_sets)
            else:
                # Exclusion only mode: start with everything
                self._tag_matching_paths = self._all_paths.copy()

            if self.exclude_tags:
                exclude_sets = [self._tag_to_paths_index[t] for t in self.exclude_tags]
                self._tag_matching_paths -= set.union(*exclude_sets)

        # Name filter optimization via word-based Inverted Index
        if self.name_filter != self._last_name_criteria:
            self._last_name_criteria = self.name_filter
            search_tokens = self._tokenize(self.name_filter)
            self._name_filter_active = bool(search_tokens)

            if self._name_filter_active:
                results = []
                for s_token in search_tokens:
                    token_paths = set()
                    # Search over unique words in index instead of scanning all files
                    for word, path_set in self._name_to_paths_index.items():
                        if s_token in word:
                            token_paths.update(path_set)

                    if not token_paths:
                        results = []
                        break
                    results.append(token_paths)

                if results:
                    self._name_matching_paths = set.intersection(*results)
                else:
                    self._name_matching_paths = set()
            else:
                self._name_matching_paths.clear()

    def _matches_tags(self, tags):
        """Internal helper to check if a set of tags matches current criteria."""
        show = False
        if not self.include_tags:
            show = True
        elif self.match_mode == "AND":
            show = self.include_tags.issubset(tags)
        else:  # OR mode
            show = not self.include_tags.isdisjoint(tags)

        if show and self.exclude_tags:
            if not self.exclude_tags.isdisjoint(tags):
                show = False
        return show

    def clear_cache(self):
        """Clears the internal filter data cache."""
        self._data_cache = {}
        self._tag_to_paths_index.clear()
        self._name_to_paths_index.clear()
        self._all_paths.clear()
        self._tag_matching_paths.clear()
        self._name_matching_paths.clear()
        self._last_tag_criteria = None
        self._last_name_criteria = None

    def add_to_cache(self, path, tags):
        """Adds a single item to the filter cache incrementally."""
        self._all_paths.add(path)
        name_lower = os.path.basename(path).lower()
        new_t_set = set(tags) if tags else set()

        # Update Inverted Index (handles updates correctly for existing items)
        if path in self._data_cache:
            old_t_set, _ = self._data_cache[path]
            for t in old_t_set - new_t_set:
                self._tag_to_paths_index[t].discard(path)
            for t in new_t_set - old_t_set:
                self._tag_to_paths_index[t].add(path)
        else:
            for t in new_t_set:
                self._tag_to_paths_index[t].add(path)

            # Index name tokens only on new items
            tokens = self._tokenize(name_lower)
            for token in tokens:
                self._name_to_paths_index[token].add(path)

        self._data_cache[path] = (new_t_set, name_lower)

        # Incremental update of matching paths avoids full cache scan in prepare_filter
        if self._tag_filter_active:
            if self._matches_tags(new_t_set):
                self._tag_matching_paths.add(path)
            else:
                self._tag_matching_paths.discard(path)

        if self._name_filter_active:
            if self._matches_name_tokens(name_lower, self.name_filter):
                self._name_matching_paths.add(path)
            else:
                self._name_matching_paths.discard(path)

    def remove_from_cache(self, path):
        """Removes an item from the cache and tracking sets."""
        self._all_paths.discard(path)
        if path in self._data_cache:
            tags, name_lower = self._data_cache.pop(path)
            for t in tags:
                self._tag_to_paths_index[t].discard(path)
            for token in self._tokenize(name_lower):
                self._name_to_paths_index[token].discard(path)

        self._tag_matching_paths.discard(path)
        self._name_matching_paths.discard(path)

    def get_visible_paths(self):
        """
        Returns the image paths currently shown in the thumbnail grid.

        The proxy row order is the display order, so the returned list follows
        the same ordering. Headers inserted by the grouping views are skipped;
        only the thumbnail entries (whose path is exposed through PATH_ROLE)
        are collected.

        Returns:
            list: Absolute paths of the visible thumbnails, in display order.
        """
        paths = []
        for row in range(self.rowCount()):
            index = self.index(row, 0)
            if index.isValid() and index.data(ITEM_TYPE_ROLE) == 'thumbnail':
                path = index.data(PATH_ROLE)
                if path:
                    paths.append(path)
        return paths

    def filterAcceptsRow(self, source_row, source_parent):
        """Determines if a row should be visible based on current filters."""
        index = self.sourceModel().index(source_row, 0, source_parent)
        item_type = index.data(ITEM_TYPE_ROLE)
        if item_type in ("directory", "parent_directory"):
            return not self.is_grouped()

        path = index.data(PATH_ROLE)

        if not path:
            if item_type == 'header':
                return self.is_grouped()
            return False

        if self.excluded_extensions and \
                os.path.splitext(path)[1].lower() in self.excluded_extensions:
            return False

        # 1. Optimization: Check tags first using pre-calculated set (O(1) lookup)
        if self._tag_filter_active and path not in self._tag_matching_paths:
            return False

        if self._name_filter_active and path not in self._name_matching_paths:
            return False

        # Filter collapsed groups. Groups can only be collapsed in a grouped
        # view, and with none collapsed no row can be hidden by its group:
        # skip computing the group of every row on each filter pass.
        if self.main_win and self.collapsed_groups:
            mtime = index.data(MTIME_ROLE)
            rating = index.data(RATING_ROLE)
            _, group_name = self.main_win._get_group_info(
                path, mtime, rating, index.data(TAGS_ROLE))
            if group_name in self.collapsed_groups:
                return False

        # Filter by filename, with the cached lowercase name
        if self.name_filter:
            cached_data = self._data_cache.get(path)
            name_lower = cached_data[1] if cached_data \
                else os.path.basename(path).lower()
            if self.name_filter not in name_lower:
                return False

        return True

    # No lessThan: the flat view sorts by NAME_SORT_ROLE or DATE_SORT_ROLE,
    # which Qt compares itself (see _set_sort_keys).


class _ReverseSearchThread(QThread):
    """Sends an image to the reverse-search engines in the background."""
    urls_ready = Signal(dict, dict)
    failed = Signal(str)

    def __init__(self, image_path, engines, parent=None):
        super().__init__(parent)
        self._image_path = image_path
        self._engines = engines

    def run(self):
        try:
            from .reverse_image_search import get_search_urls
            urls, errors = get_search_urls(
                self._image_path, engines=self._engines)
            self.urls_ready.emit(urls, errors)
        except Exception as error:  # noqa: BLE001 - report to the GUI
            self.failed.emit(str(error))


class MainWindow(QMainWindow):
    """
    The main application window, which serves as the central hub for browsing
    and managing images, including duplicate detection.

    It features a virtualized thumbnail grid for performance, a dockable sidebar
    for metadata editing and filtering, and manages the lifecycle of background
    scanners and individual image viewer windows.
    """

    def __init__(self, cache, args, thread_pool_manager, duplicate_cache, resolution=None,
                 initial_image=None):
        """Initializes the MainWindow.

        Args:
            cache (ThumbnailCache): The shared thumbnail cache instance.
            args (list): Command-line arguments passed to the application.
            thread_pool_manager (ThreadPoolManager): The shared thread pool manager.
            duplicate_cache (DuplicateCache): The shared duplicate cache instance.
            initial_image: Optional (path, future) for the first decoded image.
        """
        super().__init__()
        self.cache = cache
        self.duplicate_cache = duplicate_cache
        self._initial_image = initial_image
        try:
            # For the drives unmounted before any cleanup.
            remember_mount_points()
        except (OSError, ValueError, IndexError) as exc:
            logger.warning("Cannot record the mount points: %s", exc)
        self.setWindowTitle(f"{PROG_NAME} v{PROG_VERSION}")
        self.set_app_icon()

        self.viewer_shortcuts = {}
        self.dialog_shortcuts = {}
        self.thread_pool_manager = thread_pool_manager
        self.full_history = []
        self.history = []
        self._navigation_history = []
        self._navigation_index = -1
        # View state (grouping, sort order and filters) of each navigation
        # entry, saved when leaving the entry and restored when returning.
        self._navigation_states = []
        self._leaving_navigation_state = None
        # Filters restored by navigation whose tag rows or extension
        # checkboxes do not exist yet; they apply until those are created.
        self._pending_include_tags = set()
        self._pending_exclude_tags = set()
        self._pending_excluded_extensions = set()
        self.current_thumb_size = THUMBNAILS_DEFAULT_SIZE
        self.face_names_history = []
        self.pet_names_history = []
        self.body_names_history = []
        self.object_names_history = []
        self.landmark_names_history = []
        self.last_tag_rename = 0
        # Tags created or used in this session; Baloo may not list them yet.
        self.session_tags = set()
        self.mru_tags = deque(maxlen=APP_CONFIG.get(
            "tags_menu_max_items", TAGS_MENU_MAX_ITEMS_DEFAULT))
        self.scanner = None
        self._scan_generation = 0
        self._directory_navigation_root = None
        self._directory_navigation_paths = []
        self._directory_navigation_source_root = None
        self.thumbnail_generator = None
        self._thumbnail_generation = 0
        self.show_viewer_status_bar = True
        self.show_filmstrip = False
        self.filmstrip_position = 'bottom'  # bottom, left, top, right
        self.show_faces = False
        self.batch_regions_dialog = None
        self.export_metadata_dialog = None
        self.is_cleaning = False
        self._scan_all = False
        self._suppress_updates = False
        self._is_loading_all = False
        self._force_thumbnail_refresh = False
        self.found_items_data = []
        # Lazily (re)built path -> index map, see _find_item_data_index
        self._found_items_index = {}
        # External deletions, batched (see on_fs_file_deleted)
        self._pending_fs_deletes = set()
        self._fs_delete_timer = QTimer(self)
        self._fs_delete_timer.setSingleShot(True)
        self._fs_delete_timer.setInterval(150)
        self._fs_delete_timer.timeout.connect(self._process_pending_fs_deletes)
        self._rename_rebuild_timer = QTimer(self)
        self._rename_rebuild_timer.setSingleShot(True)
        self._rename_rebuild_timer.setInterval(100)
        self._rename_rebuild_timer.timeout.connect(
            lambda: self.rebuild_view(full_reset=False))
        # Deleted files waiting for _clean_deleted_files.
        self.deleted_files_cleaner = None
        self._deleted_to_clean = set()
        self._external_to_clean = {}
        # Moved files waiting for _flush_moved_files (external renames).
        self._pending_moves = {}
        self._rename_rebuild_timer.timeout.connect(
            lambda: _flush_moved_files(self))
        self._pending_fs_modified = set()
        self._pending_fs_attributes = set()
        self._fs_modified_timer = QTimer(self)
        self._fs_modified_timer.setSingleShot(True)
        self._fs_modified_timer.setInterval(150)
        self._fs_modified_timer.timeout.connect(self._process_pending_fs_modified)

        self._high_res_mode_active = False
        self._is_loading = False
        self._map_startup_ready = False
        self._scanner_last_index = 0
        self._scanner_total_files = 0
        self._current_thumb_tier = 0
        self._open_with_cache = {}  # Cache for mime_type -> list of app info
        self._app_info_cache = {}  # Cache for desktop_file_id
        self._group_info_cache = {}
        # (roots, tags) -> deepest region tags, for tag grouping modes
        self._tag_group_cache = {}
        self._group_header_rows_cache = None
        self._selected_group_names = set()
        self._visible_paths_cache = None  # Cache for visible image paths
        self._path_to_model_index = {}
        self._paths_being_modified_by_app = set()  # For ignoring FS events
        # The files whose events were ignored: path -> its new paths, if any.
        self._ignored_fs_events = {}
        self._app_modified_path_timers = {}
        # What the last scan reads (see _is_in_view).
        self._scanned_folders = []
        self._scanned_levels = 0
        self._gps_status_cache = {}
        self._gps_status_versions = defaultdict(int)
        self._gps_status_pending = set()

        # Keep references to open viewers to manage their lifecycle
        self.viewers = []

        # --- UI Setup ---
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        self.loaded_global_shortcuts = None
        # Top bar with search and actions
        top = QHBoxLayout()
        self.btn_search_previous = QPushButton()
        self.btn_search_next = QPushButton()
        self.btn_search_refresh = QPushButton()
        for button, icon, fallback, tooltip, callback in (
                (self.btn_search_previous, "go-previous", QStyle.SP_ArrowBack,
                 i18nc("@label", "Previous search"), lambda: self._navigate_search(-1)),
                (self.btn_search_next, "go-next", QStyle.SP_ArrowForward,
                 i18nc("@label", "Next search"), lambda: self._navigate_search(1)),
                (self.btn_search_refresh, "view-refresh", QStyle.SP_BrowserReload,
                 i18nc("@label", "Refresh current search"), self.refresh_content)):
            button.setIcon(QIcon.fromTheme(icon, self.style().standardIcon(fallback)))
            button.setToolTip(tooltip)
            button.setAccessibleName(tooltip)
            button.setFocusPolicy(Qt.NoFocus)
            button.clicked.connect(callback)
            top.addWidget(button)
        self._update_search_navigation_buttons()
        self.search_input = QComboBox()
        self.search_input.setEditable(True)
        self.search_input.setInsertPolicy(QComboBox.NoInsert)
        self.search_input.lineEdit().returnPressed.connect(self.on_search_triggered)
        self.search_input.lineEdit().setClearButtonEnabled(True)
        self.search_completer = QueryCompleter(
            self.search_input, clauses=True, engine=uses_bagheera_engine)
        self.search_input.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        top.addWidget(self.search_input, 1)  # Make search input expandable

        for t, f in [(i18nc("@label", "Search"),
                     self.on_search_triggered),
                     (i18nc("@label", "Select"), self.select_directory)]:
            btn = QPushButton(t)
            btn.clicked.connect(f)
            btn.setFocusPolicy(Qt.NoFocus)
            top.addWidget(btn)

        self.menu_btn = QPushButton()
        self.menu_btn.setIcon(QIcon.fromTheme("application-menu"))
        self.menu_btn.setFocusPolicy(Qt.NoFocus)
        self.menu_btn.clicked.connect(self.show_main_menu)
        self.menu_btn.setFixedHeight(self.search_input.height())
        top.addWidget(self.menu_btn)
        layout.addLayout(top)

        # --- Central Area (Virtualized Thumbnail View) ---
        thumbnail_area = QWidget()
        thumbnail_area_layout = QHBoxLayout(thumbnail_area)
        thumbnail_area_layout.setContentsMargins(0, 0, 0, 0)
        thumbnail_area_layout.setSpacing(4)

        self.thumbnail_view = ThumbnailListView()
        self.thumbnail_view.setViewMode(QListView.IconMode)
        self.thumbnail_view.setResizeMode(QListView.Adjust)
        self.thumbnail_view.setMovement(QListView.Static)
        self.thumbnail_view.setUniformItemSizes(True)
        self.thumbnail_view.setSpacing(5)
        self.thumbnail_view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.thumbnail_view.setContextMenuPolicy(Qt.CustomContextMenu)
        bg_color = APP_CONFIG.get("thumbnails_bg_color", THUMBNAILS_BG_COLOR_DEFAULT)
        self.thumbnail_view.setStyleSheet(f"background-color: {bg_color};")
        self.thumbnail_view.customContextMenuRequested.connect(self.show_context_menu)
        self.thumbnail_view.doubleClicked.connect(self.on_view_double_clicked)

        self._set_thumbnail_model(True)

        self.thumbnail_scrubber = SectionScrubber(self.thumbnail_view)
        self.thumbnail_scrubber.hide()
        thumbnail_area_layout.addWidget(self.thumbnail_view, 1)
        thumbnail_area_layout.addWidget(self.thumbnail_scrubber)

        # The region browser shows region thumbnails in its own page, so the
        # image thumbnail view keeps its state while regions are shown.
        self.region_browser = RegionBrowser(
            self, cache,
            thread_pool_manager.get_pool() if thread_pool_manager else None,
            self)
        self.region_browser.selection_changed.connect(
            self._update_selection_widgets)
        self.region_delegate = RegionThumbnailDelegate(
            self, self.region_browser.view)
        self.region_browser.view.setItemDelegate(self.region_delegate)
        self.central_stack = QStackedWidget()
        self.central_stack.addWidget(thumbnail_area)
        self.central_stack.addWidget(self.region_browser.page)
        self._thumbnail_area = thumbnail_area
        layout.addWidget(self.central_stack, 1)

        # Bottom bar with status and controls
        bot = QHBoxLayout()

        self.btn_load_all = QPushButton()
        self.btn_load_all.setFixedSize(24, 24)
        self.btn_load_all.setFocusPolicy(Qt.NoFocus)
        self.btn_load_all.clicked.connect(self.load_all_images)
        self.update_load_all_button_state()
        self.btn_load_all.hide()
        bot.addWidget(self.btn_load_all)

        self.btn_load_more = QPushButton()
        self.btn_load_more.setFixedSize(24, 24)
        self.btn_load_more.setFocusPolicy(Qt.NoFocus)
        self.btn_load_more.setToolTip(i18nc(
            "@info:tooltip", "Load %1 images more (Ctrl+D)",
            APP_CONFIG.get("scan_batch_size", 64)))
        self.btn_load_more.clicked.connect(self.load_more_images)
        self.btn_load_more.hide()
        bot.addWidget(self.btn_load_more)

        self.btn_cancel_duplicates = QPushButton()
        self.btn_cancel_duplicates.setIcon(QIcon.fromTheme("process-stop"))
        self.btn_cancel_duplicates.setFixedSize(22, 22)
        self.btn_cancel_duplicates.setToolTip(i18nc("@info:tooltip", "Cancel"))
        self.btn_cancel_duplicates.setFocusPolicy(Qt.NoFocus)
        self.btn_cancel_duplicates.hide()
        self.btn_cancel_duplicates.clicked.connect(self.cancel_duplicate_detection)
        bot.addWidget(self.btn_cancel_duplicates)

        self.progress_bar = CircularProgressBar(self)
        self.progress_bar.hide()
        bot.addWidget(self.progress_bar)

        self.status_counter_lbl = QLabel("")
        self.status_counter_lbl.hide()
        bot.addWidget(self.status_counter_lbl)

        self.status_lbl = MiddleElidedLabel(i18nc("@label", "Ready"))
        bot.addWidget(self.status_lbl, 1)

        self.fs_watcher_status_lbl = QLabel()
        self.fs_watcher_status_lbl.setToolTip(i18nc("@info:tooltip", "File System Watcher (monitoring active directories)"))
        self.fs_watcher_status_lbl.hide()
        bot.addWidget(self.fs_watcher_status_lbl)

        # Timer to hide progress bar with delay
        self.hide_progress_timer = QTimer(self)
        self.hide_progress_timer.setSingleShot(True)
        self.hide_progress_timer.timeout.connect(self.progress_bar.hide)

        self.filtered_count_lbl = QLabel(i18nc("@label", "Filtered: 0"))
        bot.addWidget(self.filtered_count_lbl)

        self.view_mode_combo = QComboBox()
        for text, value in [
                (i18nc("@item:inlistbox", "Flat"), "flat"),
                (i18nc("@item:inlistbox", "Separate by Folder"), "folder"),
                (i18nc("@item:inlistbox", "Separate by Day"), "day"),
                (i18nc("@item:inlistbox", "Separate by Week"), "week"),
                (i18nc("@item:inlistbox", "Separate by Month"), "month"),
                (i18nc("@item:inlistbox", "Separate by Year"), "year"),
                (i18nc("@item:inlistbox", "Separate by Rating"), "rating"),
                (i18nc("@item:inlistbox", "Separate by Person"), "tags_person"),
                (i18nc("@item:inlistbox", "Separate by Pet"), "tags_pet"),
                (i18nc("@item:inlistbox", "Separate by Body"), "tags_body"),
                (i18nc("@item:inlistbox", "Separate by Object"), "tags_object"),
                (i18nc("@item:inlistbox", "Separate by Landmark"), "tags_landmark")]:
            self.view_mode_combo.addItem(text, value)
        self.view_mode_combo.setFocusPolicy(Qt.NoFocus)
        self.view_mode_combo.currentIndexChanged.connect(self.on_view_mode_changed)
        bot.addWidget(self.view_mode_combo)

        self.sort_combo = QComboBox()
        for text, value in [
                (i18nc("@item:inlistbox", "Name ↑"), "name_asc"),
                (i18nc("@item:inlistbox", "Name ↓"), "name_desc"),
                (i18nc("@item:inlistbox", "Date ↑"), "date_asc"),
                (i18nc("@item:inlistbox", "Date ↓"), "date_desc")]:
            self.sort_combo.addItem(text, value)
        self.sort_combo.setFocusPolicy(Qt.NoFocus)
        self.sort_combo.currentIndexChanged.connect(self.on_sort_changed)
        bot.addWidget(self.sort_combo)

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(64, 512)
        self.slider.setSingleStep(8)
        self.slider.setPageStep(8)
        self.slider.setValue(THUMBNAILS_DEFAULT_SIZE)
        self.slider.setMaximumWidth(100)
        self.slider.setMinimumWidth(75)
        self.slider.setFocusPolicy(Qt.NoFocus)
        self.slider.valueChanged.connect(self.on_slider_changed)
        bot.addWidget(self.slider)

        self.size_label = QLabel(f"{self.current_thumb_size}px")
        self.size_label.setFixedWidth(50)
        bot.addWidget(self.size_label)

        layout.addLayout(bot)

        # --- Main Dock ---
        self.main_dock = QDockWidget("", self)
        self.main_dock.setObjectName("MainDock")
        self.main_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)

        self.sidebar_tabs = QTabWidget()
        self.metadata_tabs = QTabWidget()
        self.browse_tabs = QTabWidget()
        self._sidebar_content = {}
        self._sidebar_ready = False
        self.browse_tabs.currentChanged.connect(self.on_browse_tab_changed)

        self.tag_edit_widget = QWidget()
        self.metadata_tabs.addTab(self.tag_edit_widget, i18nc("@title:tab", "Tags"))
        self.metadata_tabs.currentChanged.connect(self.on_metadata_tab_changed)

        self.info_widget = QWidget()
        self.metadata_tabs.addTab(self.info_widget, i18nc("@title:tab", "Information"))

        # Timer for debouncing filter text input to prevent UI freezing
        self.filter_input_timer = QTimer(self)
        self.filter_input_timer.setSingleShot(True)
        self.filter_input_timer.setInterval(300)
        self.filter_input_timer.timeout.connect(self.apply_filters)

        # Timer for debouncing tag list updates in the filter tab for performance
        self.filter_refresh_timer = QTimer(self)
        self.filter_refresh_timer.setSingleShot(True)
        self.filter_refresh_timer.setInterval(1500)
        self.filter_refresh_timer.timeout.connect(self.update_tag_list)

        # Tab 3: Filter by Tags and Name
        self.filter_widget = QWidget()
        self._extension_checkboxes = {}
        self.browse_tabs.addTab(self.filter_widget, i18nc("@title:tab", "Filter"))

        # Tab 2: Bookmarks
        self.bookmarks_tab = QWidget()
        self.browse_tabs.addTab(self.bookmarks_tab, i18nc("@title:tab", "Bookmarks"))

        # Tab 3: Layouts
        platform_name = QApplication.platformName()
        self.is_xcb = platform_name == "xcb"
        self.is_wayland = platform_name.startswith("wayland")
        self._layout_window_role = "bagheera-main"
        if self.is_wayland:
            self.setWindowRole(self._layout_window_role)
        self.kwin_layout_backend = (
            KWinLayoutBackend() if self.is_wayland else None)
        if self.is_xcb or self.is_wayland:
            self.layouts_tab = QWidget()

        # Tab 3 of Browse
        self.history_tab = QWidget()
        self.browse_tabs.addTab(self.history_tab, i18nc("@title:tab", "History"))

        # Tab 4 of Browse: regions by type and tag
        self.regions_tab = QWidget()
        self.browse_tabs.addTab(self.regions_tab, i18nc("@title:tab", "Regions"))

        # Tabs are grouped into Metadata and Browse, followed by Layouts and Maps.
        self.sidebar_tabs.addTab(self.metadata_tabs, i18nc("@title:tab", "Metadata"))
        self.sidebar_tabs.addTab(self.browse_tabs, i18nc("@title:tab", "Browse"))
        if hasattr(self, "layouts_tab"):
            self.sidebar_tabs.addTab(self.layouts_tab, i18nc("@title:tab", "Layouts"))

        # Tab 4: Map / Geolocation
        self.maps_tab = QWidget()
        self.sidebar_tabs.addTab(self.maps_tab, i18nc("@title:tab", "Maps"))
        self.sidebar_tabs.currentChanged.connect(self.on_sidebar_tab_changed)

        self.main_dock.setWidget(self.sidebar_tabs)
        self.main_dock.visibilityChanged.connect(
            self._on_main_dock_visibility_changed)
        self.addDockWidget(Qt.RightDockWidgetArea, self.main_dock)

        self.main_dock.hide()

        # Timer for debouncing UI refreshes to keep it smooth on resize
        self.thumbnails_refresh_timer = QTimer(self)
        self.thumbnails_refresh_timer.setSingleShot(True)
        refresh_interval = APP_CONFIG.get("thumbnails_refresh_interval",
                                          THUMBNAILS_REFRESH_INTERVAL_DEFAULT)
        self.thumbnails_refresh_timer.setInterval(refresh_interval)
        self.thumbnails_refresh_timer.timeout.connect(
            self.thumbnail_view.updateGeometries)

        # Queue and timer for incremental model updates (prevents UI freeze
        # on fast scan)
        self._model_update_queue = deque()
        # Path pending to be located in the thumbnail grid after a scan
        # (used by the "Open location with BagheeraView" action).
        self._pending_locate_path = None
        self._model_update_timer = QTimer(self)
        self._model_update_timer.setInterval(30)  # ~30 FPS updates
        self._model_update_timer.timeout.connect(self._process_model_update_queue)

        # Data collection and model rebuilding logic
        self._known_paths = set()
        self.cache.thumbnail_loaded.connect(self.on_thumbnail_loaded)
        self.rebuild_timer = QTimer(self)
        self.rebuild_timer.setSingleShot(True)
        self.rebuild_timer.setInterval(150)  # Rebuild view periodically during scan
        self.rebuild_timer.timeout.connect(self.rebuild_view)

        # Timer to resume scanning after user interaction stops
        self.duplicate_detector = None  # Worker for duplicate detection
        self.resume_scan_timer = QTimer(self)
        self.resume_scan_timer.setSingleShot(True)
        self.resume_scan_timer.setInterval(400)
        self.resume_scan_timer.timeout.connect(self._resume_scanning)
        self._thumbnail_priority_timer = QTimer(self)
        self._thumbnail_priority_timer.setSingleShot(True)
        self._thumbnail_priority_timer.setInterval(30)
        self._thumbnail_priority_timer.timeout.connect(
            self._prioritize_visible_thumbnails)

        # # Timer for debouncing tag list updates in the filter tab for performance
        # self.filter_refresh_timer = QTimer(self)
        # self.filter_refresh_timer.setSingleShot(True)
        # self.filter_refresh_timer.setInterval(1500)
        # self.filter_refresh_timer.timeout.connect(self.update_tag_list)

        # Monitor viewport resize to recalculate item layout (for headers)
        self._thumbnail_viewport = self.thumbnail_view.viewport()
        self.thumbnail_view.installEventFilter(self)
        self._thumbnail_viewport.installEventFilter(self)
        self.thumbnail_view.verticalScrollBar().valueChanged.connect(
            self._on_scroll_interaction)

        # Initialize FileSystemWatcher
        self.fs_watcher = FileSystemWatcher()
        # The images that only the viewers show. It hears of each change
        # before the window, to know which images the latter had.
        self.viewers_watcher = ViewersWatcher(self)
        self.fs_watcher.file_created.connect(self.on_fs_file_created)
        self.fs_watcher.file_deleted.connect(self.on_fs_file_deleted)
        self.fs_watcher.file_modified.connect(self.on_fs_file_modified)
        self.fs_watcher.file_attributes_changed.connect(
            self.on_fs_file_attributes_changed)
        self.fs_watcher.directory_modified.connect(self.on_fs_directory_modified)
        self.fs_watcher.file_moved.connect(self.on_fs_file_moved)
        self.fs_watcher.directory_moved.connect(self.on_fs_directory_moved)
        self.fs_watcher.monitoring_status_changed.connect(
            self.on_fs_watcher_status_changed)
        self.fs_watcher.monitoring_error.connect(
            lambda message: self.status_lbl.setText(message))

        # Set up callback for metadata managers
        from .metadatamanager import set_app_modified_callback
        set_app_modified_callback(self._mark_path_as_app_modified)

        # Batching for file creation events
        self._fs_created_queue = set()
        self._fs_created_timer = QTimer(self)
        self._fs_created_timer.setSingleShot(True)
        self._fs_created_timer.setInterval(1000)  # 1 second debounce
        self._fs_created_timer.timeout.connect(self._process_fs_created_batch)

        # Debounce timer for full refreshes on directory modifications
        self._fs_dir_refresh_timer = QTimer(self)
        self._fs_dir_refresh_timer.setSingleShot(True)
        self._fs_dir_refresh_timer.setInterval(2500)  # 2.5 seconds debounce
        self._fs_dir_refresh_timer.timeout.connect(self.refresh_content)

        # Initial configuration loading
        self.load_config()
        QApplication.instance().applicationStateChanged.connect(
            self._on_application_state_changed)
        # A CLI --resolution flag takes precedence over restored geometry.
        if resolution is not None:
            self.resize(resolution[0], resolution[1])
        self.load_full_history()

        # Initialize the shortcut controller (after config is loaded)
        self.shortcut_controller = AppShortcutController(self)
        self._setup_thumbnail_rating_shortcuts()

        self._apply_global_stylesheet()
        # Set the initial thumbnail generation tier based on the loaded config size
        self._current_thumb_tier = self._get_tier_for_size(self.current_thumb_size)
        # SCANNER_GENERATE_SIZES = [self._current_thumb_tier]

        self._sidebar_ready = True

        # Handle initial arguments passed from the command line
        should_hide = False
        if args:
            path = " ".join(args).strip()
            # Fix `file:/` URLs from file managers
            if path.startswith("file:/"):
                path = path[6:]

            if (path.startswith("layout:/")
                    and not os.path.isfile(_layout_path_from_term(path))):
                QMessageBox.critical(
                    self,
                    i18nc("@title:window", "%1: Error", PROG_NAME),
                    i18nc("@info", "Failed to load layout file:\n\"%1\"", path[8:]))
                args = []

        if args:
            path = " ".join(args).strip()
            if path.startswith("file:/"):
                path = path[6:]
            initial_file = _initial_file_path(args)
            if initial_file or path.startswith("layout:/"):
                # If a single file or a layout is passed, hide the main window
                should_hide = True

            if initial_file:
                self._set_direct_viewer_defaults()
            self.handle_initial_args(args)
        elif self.history:
            # If no args, load the last used path or search from history
            last_term = self.history[0]
            # Check if the last item was a single file to decide on visibility
            if last_term.startswith("file:/") or last_term.startswith("/"):
                p = last_term[6:] if last_term.startswith("file:/") else last_term
                if os.path.isfile(os.path.abspath(os.path.expanduser(p))):
                    should_hide = True
                    self._scan_all = False
                    self._set_direct_viewer_defaults()

            # Reopening the last search keeps the grouping saved with it.
            self.process_term(last_term, flat_for_folder=False)

        if should_hide:
            self.hide()
        else:
            self.show()
            self.setFocus()
        self._map_startup_ready = True

    def _set_direct_viewer_defaults(self):
        """Select information, flat view and ascending names for a direct launch."""
        self.metadata_tabs.setCurrentWidget(self.info_widget)
        self.sidebar_tabs.setCurrentWidget(self.metadata_tabs)
        self.view_mode_combo.setCurrentIndex(self.view_mode_combo.findData("flat"))
        self.sort_combo.setCurrentIndex(self.sort_combo.findData("name_asc"))

    def _ensure_sidebar_tab(self, tab):
        """Create a sidebar tab's controls when they are first needed."""
        if tab in self._sidebar_content:
            return self._sidebar_content[tab]

        if tab is self.tag_edit_widget:
            content = TagEditWidget(self)
            content.tags_updated.connect(self.on_tags_edited)
        elif tab is self.info_widget:
            content = QWidget()
            layout = QVBoxLayout(content)
            self.rating_widget = RatingWidget()
            self.rating_widget.rating_updated.connect(self.on_rating_edited)
            layout.addWidget(self.rating_widget)
            self.comment_widget = CommentWidget()
            layout.addWidget(self.comment_widget)
        elif tab is self.filter_widget:
            content = self._create_filter_tab()
        elif tab is self.bookmarks_tab:
            content = BookmarksWidget(self)
            content.bookmarks_changed.connect(
                self.shortcut_controller.refresh_bookmark_shortcuts)
        elif tab is self.history_tab:
            content = HistoryWidget(self)
        elif tab is self.regions_tab:
            content = self.region_browser.create_tree_widget()
        elif tab is getattr(self, "layouts_tab", None):
            content = LayoutsWidget(self)
        elif tab is self.maps_tab:
            content = GeoMapWidget(self)
            content.selection_requested.connect(self.select_by_paths)
            content.geolocation_changed.connect(self.invalidate_geolocation_status)
        else:
            raise ValueError("Unknown sidebar tab")

        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(content)
        self._sidebar_content[tab] = content
        return content

    def _create_filter_tab(self):
        content = QWidget()
        filter_layout = QVBoxLayout(content)

        self.filter_name_input = QLineEdit()
        self.filter_name_input.setPlaceholderText(i18nc("@info:placeholder", "Filter by filename..."))
        self.filter_name_input.textChanged.connect(self.filter_input_timer.start)
        self.filter_name_input.setClearButtonEnabled(True)
        filter_layout.addWidget(self.filter_name_input)

        self.extension_filter_group = QGroupBox(i18nc("@title:group", "Show files by extension"))
        self.extension_filter_group.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.extension_filter_group.hide()
        extension_group_layout = QVBoxLayout(self.extension_filter_group)
        self.extension_filter_scroll = QScrollArea()
        self.extension_filter_scroll.setWidgetResizable(True)
        self.extension_filter_scroll.setFrameShape(QScrollArea.NoFrame)
        self.extension_filter_widget = QWidget()
        self.extension_filter_layout = QGridLayout(self.extension_filter_widget)
        self.extension_filter_layout.setContentsMargins(0, 0, 0, 0)
        self.extension_filter_layout.setSpacing(0)
        self.extension_filter_scroll.setWidget(self.extension_filter_widget)
        extension_group_layout.addWidget(self.extension_filter_scroll)
        filter_layout.addWidget(self.extension_filter_group)

        self.tag_search_input = QLineEdit()
        self.tag_search_input.setPlaceholderText(i18nc("@info:placeholder", "Search tags..."))
        self.tag_search_input.textChanged.connect(self.filter_tags_list)
        self.tag_search_input.setClearButtonEnabled(True)
        filter_layout.addWidget(self.tag_search_input)

        mode_layout = QHBoxLayout()
        self.filter_mode_group = QButtonGroup(self)
        rb_and = QRadioButton(i18nc("@option:radio", "AND"))
        rb_or = QRadioButton(i18nc("@option:radio", "OR"))
        rb_and.setChecked(True)
        self.filter_mode_group.addButton(rb_and)
        self.filter_mode_group.addButton(rb_or)
        mode_layout.addWidget(rb_and)
        mode_layout.addWidget(rb_or)

        btn_invert = QPushButton(i18nc("@action:button", "Invert"))
        btn_invert.setFixedWidth(60)
        btn_invert.clicked.connect(self.invert_tag_selection)
        mode_layout.addWidget(btn_invert)
        filter_layout.addLayout(mode_layout)
        self.filter_mode_group.buttonClicked.connect(self.apply_filters)

        btn_clear = QPushButton(i18nc("@action:button", "Clear"))
        btn_clear.setFixedWidth(60)
        btn_clear.clicked.connect(self.clear_filters)
        mode_layout.addWidget(btn_clear)

        self.tags_list = QTableWidget()
        self.tags_list.setColumnCount(2)
        self.tags_list.setHorizontalHeaderLabels(
            [i18nc("@title:column", "Tag"), i18nc("@title:column", "NOT")])
        self.tags_list.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tags_list.horizontalHeader().setSectionResizeMode(1, QHeaderView.Fixed)
        self.tags_list.setColumnWidth(1, 40)
        self.tags_list.verticalHeader().setVisible(False)
        self.tags_list.setSelectionMode(QAbstractItemView.NoSelection)
        self.tags_list.itemChanged.connect(self.on_tag_changed)
        self.tags_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tags_list.customContextMenuRequested.connect(
            self._show_tags_list_context_menu)
        filter_layout.addWidget(self.tags_list)

        self.filter_stats_lbl = QLabel()
        self.filter_stats_lbl.setAlignment(Qt.AlignCenter)
        self.filter_stats_lbl.setStyleSheet("color: gray; font-style: italic;")
        filter_layout.addWidget(self.filter_stats_lbl)
        return content

    def _set_thumbnail_model(self, from_init: bool = False):
        self.thumbnail_view.setModel(None)

        if not from_init:
            self._old_proxy_model = self.proxy_model
            self._old_thumbnail_model = self.thumbnail_model
            self._old_delegate = self.delegate
            self._old_proxy_model.deleteLater()
            self._old_proxy_model.clear_cache()
            self._old_thumbnail_model.deleteLater()
            self._old_delegate.deleteLater()

        self.thumbnail_model = QStandardItemModel(self)
        self._navigation_row_count = 0  # directory rows in thumbnail_model
        self.proxy_model = ThumbnailSortFilterProxyModel(self)
        self.proxy_model.setSourceModel(self.thumbnail_model)
        self.proxy_model.setDynamicSortFilter(False)  # Manual invalidation
        for signal in (
                self.proxy_model.rowsInserted, self.proxy_model.rowsRemoved,
                self.proxy_model.rowsMoved, self.proxy_model.modelReset,
                self.proxy_model.layoutChanged):
            signal.connect(
                lambda *_args: self._invalidate_group_header_rows())
            signal.connect(self._schedule_thumbnail_priority)

        self.thumbnail_view.setModel(self.proxy_model)
        self.thumbnail_view.selectionModel().selectionChanged.connect(
            self.on_selection_changed)

        self.delegate = ThumbnailDelegate(self)
        self.thumbnail_view.setItemDelegate(self.delegate)
        for signal in (
                self.proxy_model.rowsInserted, self.proxy_model.rowsRemoved,
                self.proxy_model.rowsMoved, self.proxy_model.modelReset,
                self.proxy_model.layoutChanged, self.proxy_model.dataChanged):
            signal.connect(self._schedule_section_scrubber_update)

    def _process_model_update_queue(self):
        """Processes a chunk of the pending model updates."""
        if not self._model_update_queue:
            self._model_update_timer.stop()
            return

        # Process a chunk of items per tick to maintain responsiveness. Every
        # insertion lays out the whole view again: once there is more than a
        # few screens of images, make fewer and larger insertions.
        many = self.thumbnail_model.rowCount() >= MODEL_UPDATE_MANY_ROWS
        self._model_update_timer.setInterval(250 if many else 30)
        chunk = [self._model_update_queue.popleft() for _ in range(
            min(1000 if many else 100, len(self._model_update_queue)))]

        if chunk:
            self._incremental_add_to_model(chunk)

        # Stop if empty, otherwise it continues on next tick
        if not self._model_update_queue:
            self._model_update_timer.stop()
            # Ensure filter stats are updated at the end
            self.apply_filters()
            # Retry locating a path requested by the location dialogs.
            self._maybe_locate_pending_path()

    def _apply_global_stylesheet(self):
        """Applies application-wide stylesheets from config."""
        tooltip_bg = APP_CONFIG.get("thumbnails_tooltip_bg_color",
                                    THUMBNAILS_TOOLTIP_BG_COLOR_DEFAULT)
        tooltip_fg = APP_CONFIG.get(
            "thumbnails_tooltip_fg_color", THUMBNAILS_TOOLTIP_FG_COLOR_DEFAULT)

        # Using QPalette is often more robust for platform-themed widgets like tooltips,
        # as it's more likely to be respected by the style engine (e.g., KDE Breeze)
        # than a stylesheet alone.
        palette = QApplication.palette()
        palette.setColor(QPalette.ToolTipBase, QColor(tooltip_bg))
        palette.setColor(QPalette.ToolTipText, QColor(tooltip_fg))
        QApplication.setPalette(palette)

        qss = f"""
            QToolTip {{
                background-color: {tooltip_bg};
                color: {tooltip_fg};
                border: 1px solid #555;
                padding: 4px;
            }}
        """
        QApplication.instance().setStyleSheet(qss)

    def _on_scroll_interaction(self, value):
        """Pauses scanning during scroll to keep UI fluid."""
        self._schedule_thumbnail_priority()
        if self.scanner and self.scanner.isRunning():
            self.thread_pool_manager.set_user_active(True)
            self.scanner.set_paused(True)
            self.resume_scan_timer.start()

    def _resume_scanning(self):
        """Resumes scanning after interaction pause."""
        if self.scanner:
            self.thread_pool_manager.set_user_active(False)
            self.scanner.set_paused(False)

    def _viewport_thumbnail_paths(self):
        """Return thumbnail paths intersecting the actual viewport.

        The view lays its rows out in order (IconMode with a static
        movement, in the flat and the grouped views), so the visible rows
        are consecutive: only the first one is searched with indexAt, whose
        cost grows with the number of rows, and the following ones are
        walked until one starts below the viewport. Sampling the viewport
        every 32 px took about 1,300 indexAt calls, 1.9 s with 10,000 rows.
        """
        view = self.thumbnail_view
        viewport = view.viewport()
        width, height = viewport.width(), viewport.height()
        if not viewport.isVisible() or width <= 0 or height <= 0:
            return []
        model = view.model()
        if model is None:
            return []
        area = viewport.rect()

        # The first point that hits a row, line by line from the top: the
        # top edge may fall in the spacing between rows.
        first = QModelIndex()
        for y in list(range(0, height, 16)) + [height - 1]:
            for x in list(range(0, width, 32)) + [width - 1]:
                first = view.indexAt(QPoint(x, y))
                if first.isValid():
                    break
            if first.isValid():
                break
        if not first.isValid():
            return []

        # Rows of the same line to its left that the points missed.
        start = first.row()
        while start > 0 and \
                view.visualRect(model.index(start - 1, 0)).intersects(area):
            start -= 1

        paths = []
        for row in range(start, model.rowCount()):
            index = model.index(row, 0)
            rect = view.visualRect(index)
            if rect.top() > area.bottom():
                break
            if rect.intersects(area) and \
                    index.data(ITEM_TYPE_ROLE) == "thumbnail":
                path = index.data(PATH_ROLE)
                if path:
                    paths.append(path)
        return paths

    def _prioritize_visible_thumbnails(self):
        generator = self.thumbnail_generator
        if generator and generator.isRunning():
            generator.prioritize(self._priority_thumbnail_paths())
        self._preload_nearby_thumbnails()

    def _preload_nearby_thumbnails(self):
        """Load the thumbnails of the pages next to the visible one."""
        visible = self._viewport_thumbnail_paths()
        rows = []
        for path in (visible[0], visible[-1]) if visible else ():
            ref = self._path_to_model_index.get(path)
            if ref is not None and ref.isValid():
                rows.append(
                    self.proxy_model.mapFromSource(_model_index(ref)).row())
        if len(rows) < 2 or min(rows) < 0:
            return
        page = rows[1] - rows[0] + 1
        items = []
        for row in (*range(rows[1] + 1, min(rows[1] + 1 + page,
                                            self.proxy_model.rowCount())),
                    *range(rows[0] - 1, max(-1, rows[0] - 1 - page), -1)):
            index = self.proxy_model.index(row, 0)
            inode = index.data(INODE_ROLE)
            if index.data(ITEM_TYPE_ROLE) == "thumbnail" and inode:
                items.append((index.data(PATH_ROLE), self._current_thumb_tier,
                              index.data(MTIME_ROLE), inode,
                              index.data(DEVICE_ROLE)))
        self.cache.preload(items)

    def _priority_thumbnail_paths(self):
        paths = []
        for viewer in self.viewers:
            if viewer.isVisible():
                paths.extend(viewer.visible_filmstrip_paths())
        paths.extend(self._viewport_thumbnail_paths())
        return list(dict.fromkeys(paths))

    def _schedule_thumbnail_priority(self, *_args):
        timer = getattr(self, "_thumbnail_priority_timer", None)
        if timer is not None:
            timer.start()

    # --- Layout Management ---
    def save_layout(self, target_path=None):
        """Saves the current window and viewer layout to a JSON file."""
        if not (self.is_xcb or self.is_wayland):
            return

        # Ensure the layouts directory exists
        os.makedirs(LAYOUTS_DIR, exist_ok=True)

        filename = None
        name = ""

        if target_path:
            filename = target_path
            name = os.path.basename(filename).replace(".layout", "")

            # Confirm overwrite if the file already exists
            confirm = QMessageBox(self)
            confirm.setIcon(QMessageBox.Warning)
            confirm.setWindowTitle(i18nc("@title:window", "Layout already exists"))
            confirm.setText(i18nc("@info", "Do you want to overwrite layout \"%1\"?", name))
            confirm.setInformativeText(i18nc("@label", "This action CANNOT be undone."))
            confirm.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            confirm.setDefaultButton(QMessageBox.No)
            if confirm.exec() != QMessageBox.Yes:
                return
        else:
            # Offer existing names for overwrite, but start with no selection.
            existing_names = sorted(
                (os.path.splitext(os.path.basename(path))[0]
                 for path in glob.glob(os.path.join(LAYOUTS_DIR, "*.layout"))),
                key=str.casefold)
            items = [""] + existing_names
            while True:
                name, ok = QInputDialog.getItem(
                    self, i18nc("@title:window", "Save Layout"), i18nc("@label:listbox", "Enter name for layout:"),
                    items, 0, True)
                if not ok:
                    return
                name = name.strip()
                if not name:
                    QMessageBox.warning(
                        self, i18nc("@title:window", "Error"), i18nc("@info", "A layout name is required."))
                    continue

                filename = os.path.join(LAYOUTS_DIR, f"{name}.layout")
                if os.path.exists(filename):
                    confirm = QMessageBox(self)
                    confirm.setIcon(QMessageBox.Warning)
                    confirm.setWindowTitle(i18nc("@title:window", "Layout already exists"))
                    confirm.setText(i18nc("@info", "Do you want to overwrite layout \"%1\"?", name))
                    confirm.setInformativeText(i18nc("@label", "This action CANNOT be undone."))
                    confirm.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
                    confirm.setDefaultButton(QMessageBox.No)
                    if confirm.exec() == QMessageBox.Yes:
                        break
                else:
                    break

        # Main window data to be saved
        # layout_data = {
        #     "main_window": {
        #         "visible": self.isVisible(),
        #         "geometry": {
        #             "x": self.x(), "y": self.y(),
        #             "w": self.width(), "h": self.height()
        #         },
        #         "search_text": self.search_input.currentText(),
        #         "selected_path": self.get_current_selected_path()
        #     },
        #     "viewers": []
        # }
        layout_data = {
            "created_at": time.time(),
            "main_window": {
                "visible": self.isVisible(),
                "search_text": self.search_input.currentText(),
                "geometry": {
                    "x": self.x(), "y": self.y(),
                    "w": self.width(), "h": self.height()
                },
                "window_state": self.saveState().toBase64().data().decode(),
                "selected_path": self.get_current_selected_path()
            },
            "viewers": []
        }
        if self.is_wayland:
            layout_data["main_window"]["layout_role"] = (
                self._layout_window_role)
        if os.path.exists(filename):
            try:
                with open(filename, "r", encoding="utf-8") as file_obj:
                    previous_data = json.load(file_obj)
                layout_data["created_at"] = float(
                    previous_data.get("created_at", os.path.getmtime(filename)))
                if "last_used_at" in previous_data:
                    layout_data["last_used_at"] = float(
                        previous_data["last_used_at"])
            except (OSError, ValueError, TypeError, AttributeError):
                layout_data["created_at"] = os.path.getmtime(filename)

        # Data from open viewers
        # We filter to ensure the widget is still alive and visible
        active_viewers = [v for v in self.viewers if _is_visible_viewer(v)]

        for v in active_viewers:
            viewer_state = v.get_state()
            if self.is_wayland:
                role = getattr(v, "_layout_window_role", None)
                if not role:
                    role = f"bagheera-viewer-{uuid.uuid4().hex}"
                    v._layout_window_role = role
                    v.setWindowRole(role)
                viewer_state["layout_role"] = role
            layout_data["viewers"].append(viewer_state)

        if self.is_wayland:
            capture_targets = [
                {
                    "role": layout_data["main_window"]["layout_role"],
                    "title": self.windowTitle(),
                }
            ] if layout_data["main_window"]["visible"] else []
            capture_targets.extend(
                {
                    "role": viewer_data["layout_role"],
                    "title": viewer.windowTitle(),
                }
                for viewer, viewer_data in zip(
                    active_viewers, layout_data["viewers"]))
            try:
                geometries = self.kwin_layout_backend.capture_geometries(
                    capture_targets, os.getpid())
                missing_roles = [
                    target["role"] for target in capture_targets
                    if target["role"] not in geometries]
                if missing_roles:
                    raise RuntimeError(
                        "KWin did not report all Bagheera windows: "
                        + ", ".join(missing_roles))
            except RuntimeError as error:
                QMessageBox.warning(
                    self, i18nc("@title:window", "Error"),
                    i18nc("@info", "Could not read window positions through KWin: %1", error))
                return

            if layout_data["main_window"]["visible"]:
                main_role = layout_data["main_window"]["layout_role"]
                layout_data["main_window"]["geometry"] = geometries[main_role]
            for viewer in layout_data["viewers"]:
                viewer["geometry"] = geometries[viewer["layout_role"]]

        try:
            with replace_file(filename) as f:
                json.dump(layout_data, f, indent=4)
            self.status_lbl.setText(i18nc("@info:status", "Layout '%1' saved.", name))
            layouts = self._sidebar_content.get(getattr(self, "layouts_tab", None))
            if layouts is not None:
                layouts.refresh_list()
        except Exception as e:
            QMessageBox.critical(
                self, i18nc("@title:window", "Error"), i18nc("@info", "Could not save layout: %1", e))

    def load_layout_dialog(self):
        """Shows a dialog to select and load a layout."""
        if not (self.is_xcb or self.is_wayland):
            return

        if not os.path.exists(LAYOUTS_DIR):
            QMessageBox.information(self, i18nc("@title:window", "Info"), i18nc("@info", "No saved layouts found."))
            return

        files = glob.glob(os.path.join(LAYOUTS_DIR, "*.layout"))
        if not files:
            QMessageBox.information(self, i18nc("@title:window", "Info"), i18nc("@info", "No saved layouts found."))
            return

        dialog = LayoutSelectionDialog(files, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            path = dialog.selected_path()
            if path:
                self.restore_layout(path)

    def close_all_viewers(self):
        """Closes all currently open image viewer windows gracefully."""
        for v in list(self.viewers):
            try:
                v.close()
            except Exception:
                pass
        self.viewers.clear()

    def restore_layout(self, filepath):
        """Restores the complete application state from a layout file."""
        try:
            with open(filepath, 'r') as f:
                data = json.load(f)
        except Exception as e:
            QMessageBox.critical(self, i18nc("@title:window", "Error"),
                                 i18nc("@info", "Failed to load layout file: %1", e))
            return
        if not isinstance(data, dict):
            QMessageBox.critical(
                self, i18nc("@title:window", "Error"),
                i18nc("@info", "Failed to load layout file:\n\"%1\"", filepath))
            return

        data.setdefault("created_at", os.path.getmtime(filepath))
        data["last_used_at"] = time.time()
        try:
            with replace_file(filepath) as file_obj:
                json.dump(data, file_obj, indent=4)
        except (OSError, TypeError, ValueError) as e:
            QMessageBox.warning(
                self, i18nc("@title:window", "Error"),
                i18nc("@info", "Could not update layout usage date: %1", e))

        # Check every image of the layout before touching the open windows.
        viewers_data = data.get("viewers", [])
        missing_paths = [
            str(v_data.get("path") or "") for v_data in viewers_data
            if not _layout_viewer_exists(v_data)]
        if viewers_data and len(missing_paths) == len(viewers_data):
            # No image is left: show the thumbnails with the last search.
            QTimer.singleShot(
                0, lambda missing=missing_paths:
                self._open_last_search_after_layout(missing))
            return
        if missing_paths:
            QTimer.singleShot(
                0, lambda missing=missing_paths:
                self._warn_missing_layout_files(missing))

        mw_data = data.get("main_window", {})
        if self.is_wayland:
            mw_data["layout_role"] = self._layout_window_role

        # Ensure main window is visible before restoring
        if not self.isVisible():
            self.show()

        # Clear any currently open viewers
        self.close_all_viewers()

        # Restore main window state
        # Restore main window geometry and state (including docks)
        # if "geometry" in mw_data:
        #     g = mw_data["geometry"]
        #     self.setGeometry(g["x"], g["y"], g["w"], g["h"])

        selected_path = mw_data.get("selected_path")
        select_paths = [selected_path] if selected_path else None

        if "window_state" in mw_data:
            self.restoreState(
                QByteArray.fromBase64(mw_data["window_state"].encode()))

        # Restore viewers
        wayland_windows = []

        if self.is_wayland and mw_data.get("visible", True):
            geometry = mw_data.get("geometry")
            if geometry:
                wayland_windows.append({
                    "title": self.windowTitle(),
                    "role": self._layout_window_role,
                    "x": geometry["x"],
                    "y": geometry["y"],
                    "w": geometry["w"],
                    "h": geometry["h"],
                })

        # Gather all unique paths from the viewers to scan
        paths = []
        for v_data in viewers_data:
            path = v_data.get("path")
            if path and path not in paths:
                paths.append(path)

        # Set scan mode and search text
        self._scan_all = True
        search_text = mw_data.get("search_text", "")

        # Restore main window visibility
        if mw_data.get("visible", True):
            self.show()
            self.activateWindow()
        else:
            self.hide()

        # Create and restore each viewer
        # 4. Restore Viewers
        for v_data in viewers_data:
            path = v_data.get("path")
            if _layout_viewer_exists(v_data):
                if self.is_wayland:
                    v_data["layout_role"] = v_data.get("layout_role") or (
                        f"bagheera-viewer-{uuid.uuid4().hex}")
                # Create viewer with a temporary list containing only its image.
                # The full list will be synced later after the scan completes.
                viewer = ImageViewer(self.cache, [path], 0, initial_tags=None,
                                     initial_rating=0, parent=self,
                                     restore_config=v_data, persistent=True)
                # Apply saved geometry
                v_geo = v_data.get("geometry")
                if v_geo and not self.is_wayland:
                    viewer.setGeometry(v_geo["x"], v_geo["y"], v_geo["w"], v_geo["h"])
                elif v_geo and self.is_wayland:
                    viewer.update_title()
                    wayland_windows.append({
                        "title": viewer.windowTitle(),
                        "role": viewer._layout_window_role,
                        "x": v_geo["x"],
                        "y": v_geo["y"],
                        "w": v_geo["w"],
                        "h": v_geo["h"],
                    })

                self._setup_viewer_sync(viewer)
                self.viewers.append(viewer)
                _forget_when_closed(self, viewer)
                viewer.show()

        if wayland_windows:
            QTimer.singleShot(
                500, lambda targets=wayland_windows:
                self._apply_kwin_layout(targets))

        self.status_lbl.setText(i18nc("@label", "Layout restored."))

        # 5. Start scanning all parent directories of the images in the layout
        unique_dirs = list({str(Path(p).parent) for p in paths})
        for d in unique_dirs:
            if d not in paths:
                paths.append(d)

        self.start_scan([p.strip() for p in paths if p.strip()
                         and os.path.exists(os.path.expanduser(p.strip()))],
                        select_paths=select_paths)

        if search_text:
            self.search_input.setEditText(search_text)

    def _warn_missing_layout_files(self, missing_paths):
        """Lists the layout images that were not found."""
        QMessageBox.warning(
            self, i18nc("@title:window", "Layout"),
            i18ncp("@info",
                   "This file of the layout was not found:\n%2",
                   "These %1 files of the layout were not found:\n%2",
                   len(missing_paths), "\n".join(missing_paths)))

    def _open_last_search_after_layout(self, missing_paths):
        """Shows the thumbnails with the last search that is not a layout.

        The missing images are listed afterwards, so the warning stays
        above the thumbnails window.
        """
        self.show()
        self.activateWindow()
        last_term = next(
            (term for term in self.history
             if not term.startswith("layout:/")), None)
        if last_term:
            self.process_term(last_term, flat_for_folder=False)
        else:
            self.progress_bar.hide()
            self.status_lbl.setText(i18nc("@label", "Ready"))
        self._warn_missing_layout_files(missing_paths)

    def _apply_kwin_layout(self, windows):
        """Applies the restored window geometries through KWin on Wayland."""
        try:
            self.kwin_layout_backend.apply_layout(windows, os.getpid())
        except RuntimeError as error:
            QMessageBox.warning(
                self, i18nc("@title:window", "Error"),
                i18nc("@info", "Could not restore window positions through KWin: %1", error))

    # --- UI and Menu Logic ---
    def _add_shortcut_menu_action(self, menu, icon, text, action_name, slot):
        """Add a menu entry that shows the shortcut of its action."""
        shortcut = self.shortcut_controller.action_to_shortcut.get(action_name)
        if shortcut:
            key, modifiers = shortcut
            modifier_value = int(getattr(modifiers, "value", modifiers))
            sequence = QKeySequence(int(key) | modifier_value)
            text = f"{text}\t{sequence.toString(QKeySequence.NativeText)}"
        action = menu.addAction(QIcon.fromTheme(icon), text)
        action.triggered.connect(
            lambda _checked=False: slot())
        return action

    def _add_sidebar_menu_action(self, menu, icon, text, action_name, widget):
        return self._add_shortcut_menu_action(
            menu, icon, text, action_name,
            lambda: self.open_sidebar_tab(widget))

    def show_main_menu(self):
        """Displays the main application menu."""
        menu = QMenu(self)

        self._add_sidebar_menu_action(
            menu, "document-properties", i18nc("@action:inmenu", "Show Tags"),
            "show_tags_tab", self.tag_edit_widget)
        self._add_sidebar_menu_action(
            menu, "dialog-information", i18nc("@action:inmenu", "Show Information"),
            "show_info_tab", self.info_widget)
        self._add_sidebar_menu_action(
            menu, "view-filter", i18nc("@action:inmenu", "Show Filter"),
            "show_filter_tab", self.filter_widget)
        self._add_sidebar_menu_action(
            menu, "bookmarks", i18nc("@action:inmenu", "Show Bookmarks"),
            "show_bookmarks_tab", self.bookmarks_tab)
        self._add_sidebar_menu_action(
            menu, "view-history", i18nc("@action:inmenu", "Show History"),
            "show_history_tab", self.history_tab)
        if hasattr(self, "regions_tab"):
            self._add_sidebar_menu_action(
                menu, "edit-image-face-recognize",
                i18nc("@action:inmenu", "Show Regions"),
                "show_regions_tab", self.regions_tab)

        if hasattr(self, "layouts_tab"):
            self._add_sidebar_menu_action(
                menu, "view-grid", i18nc("@action:inmenu", "Show Layouts"),
                "show_layouts_tab", self.layouts_tab)

        self._add_sidebar_menu_action(
            menu, "map-symbolic", i18nc("@action:inmenu", "Show Maps"),
            "show_maps_tab", self.maps_tab)

        menu.addSeparator()

        # Cache management actions
        count, size = self.cache.get_cache_stats()
        size_mb = size / (1024 * 1024)

        disk_cache_size_mb = 0
        disk_cache_path = os.path.join(CACHE_PATH, "data.mdb")
        if os.path.exists(disk_cache_path):
            disk_cache_size_bytes = os.path.getsize(disk_cache_path)
            disk_cache_size_mb = disk_cache_size_bytes / (1024 * 1024)

        cache_menu = menu.addMenu(QIcon.fromTheme("drive-harddisk"), i18nc("@title:menu", "Cache"))

        cache_maintenance_action = cache_menu.addAction(QIcon.fromTheme("edit-clear-all"),
                                                        i18nc("@action:inmenu", "Cache Maintenance"))
        cache_maintenance_action.triggered.connect(self.cache_maintenance)

        # clean_cache_action = cache_menu.addAction(QIcon.fromTheme("edit-clear-all"),
        #                                           i18nc("@action:inmenu", "Clean up invalid cache entries"))
        # clean_cache_action.triggered.connect(self.clean_thumbnail_cache)

        # clean_metadata_action = cache_menu.addAction(
        #     QIcon.fromTheme("edit-clear"), i18nc("@action:inmenu", "Clean up stale metadata cache"))
        # clean_metadata_action.triggered.connect(self.clean_stale_metadata_cache)

        # clean_directory_action = cache_menu.addAction(
        #     QIcon.fromTheme("edit-clear"), i18nc("@action:inmenu", "Clean up stale directory cache"))
        # clean_directory_action.triggered.connect(self.clean_stale_directory_cache)

        cache_menu.addSeparator()

        clear_cache_action = cache_menu.addAction(
            QIcon.fromTheme("user-trash-full"),
            i18nc(
                "@action:inmenu",
                "Clear cache (%1 items, %2 MB, %3 MB on disk)",
                count,
                format(size_mb, ".1f"),
                format(disk_cache_size_mb, ".1f")))
        clear_cache_action.triggered.connect(self.clear_thumbnail_cache)

        menu.addSeparator()

        self._add_library_scope_menu(menu)

        duplicates_menu = menu.addMenu(
            QIcon.fromTheme("edit-find-replace"), i18nc("@title:menu", "Duplicates"))
        duplicates_menu.setEnabled(HAVE_IMAGEHASH)

        regions_menu = menu.addMenu(
            QIcon.fromTheme("edit-image-face-recognize"), i18nc("@title:menu", "Regions"))
        regions_action = regions_menu.addAction(i18nc("@action:inmenu", "Scan for persons && pets"))
        regions_action.triggered.connect(self.show_batch_regions)

        regions_menu.addSeparator()

        recognition_maintenance_action = regions_menu.addAction(
            QIcon.fromTheme("edit-clear-all"), i18nc("@action:inmenu", "Person recognition maintenance"))
        recognition_maintenance_action.triggered.connect(self.person_recognition_maintenance)

        detect_current_action = duplicates_menu.addAction(
            QIcon.fromTheme("document-duplicate"), i18nc("@action:inmenu", "Current search detection"))
        detect_current_action.triggered.connect(self.start_duplicate_detection)

        force_full_action = duplicates_menu.addAction(
            QIcon.fromTheme("document-duplicate"), i18nc("@action:inmenu", "Current search detection ignoring cache"))
        force_full_action.triggered.connect(
            lambda: self.start_duplicate_detection(force_full=True))

        detect_all_action = duplicates_menu.addAction(
            QIcon.fromTheme("search"), i18nc("@action:inmenu", "All files detection"))
        detect_all_action.triggered.connect(self.detect_all_duplicates)

        force_full_all_action = duplicates_menu.addAction(
            QIcon.fromTheme("search"), i18nc("@action:inmenu", "All files detection ignoring cache"))
        force_full_all_action.triggered.connect(
            lambda: self.detect_all_duplicates(force_full=True))

        duplicates_menu.addSeparator()

        review_ignored_action = duplicates_menu.addAction(
            QIcon.fromTheme("edit-image"), i18nc("@action:inmenu", "Review ignored pairs"))
        review_ignored_action.triggered.connect(self.review_ignored_duplicates)

        clear_exceptions_action = duplicates_menu.addAction(
            QIcon.fromTheme("user-trash-full"), i18nc("@action:inmenu", "Delete all ignored pairs"))
        clear_exceptions_action.triggered.connect(self.clear_ignored_duplicates)

        duplicates_menu.addSeparator()

        hashes_maintenance_action = duplicates_menu.addAction(
            QIcon.fromTheme("edit-clear-all"), i18nc("@action:inmenu", "Hashes maintenance"))
        hashes_maintenance_action.triggered.connect(self.hashes_maintenance)

        # clean_hashes_action = duplicates_menu.addAction(
        #     QIcon.fromTheme("edit-clear-all"), i18nc("@action:inmenu", "Clean up"))
        # clean_hashes_action.triggered.connect(self.clean_duplicate_hashes)

        # repair_index_action = duplicates_menu.addAction(
        #     QIcon.fromTheme("run-clean"), i18nc("@action:inmenu", "Repair index"))
        # repair_index_action.triggered.connect(self.repair_duplicate_index)

        duplicates_menu.addSeparator()

        if self.duplicate_cache:
            count, size_bytes = self.duplicate_cache.get_hash_stats()
            size_mb = size_bytes / (1024 * 1024)
            clear_hashes_action = duplicates_menu.addAction(
                QIcon.fromTheme("user-trash-full"),
                i18nc("@action:inmenu", "Clear hashes (%1 items, %2 MB on disk)", count, format(size_mb, ".1f")))
            clear_hashes_action.triggered.connect(self.clear_duplicate_hashes)

        menu.addSeparator()

        show_shortcuts_action = menu.addAction(QIcon.fromTheme("help-keys"),
                                               i18nc("@action:inmenu", "Configure Keyboard Shortcuts..."))
        show_shortcuts_action.triggered.connect(self.show_shortcuts_help)

        menu.addSeparator()

        # --- Language Menu ---
        language_menu = menu.addMenu(QIcon.fromTheme("preferences-desktop-locale"),
                                     i18nc("@title:menu", "Language"))
        # The entries go with the menu, which is made again each time.
        lang_group = QActionGroup(language_menu)
        lang_group.setExclusive(True)
        lang_group.triggered.connect(self._on_language_changed)

        for code, name in SUPPORTED_LANGUAGES.items():
            action = QAction(name, language_menu, checkable=True)
            action.setData(code)
            if code == APP_CONFIG.get("language", DEFAULT_LANGUAGE):
                action.setChecked(True)
            language_menu.addAction(action)
            lang_group.addAction(action)

        menu.addSeparator()

        settings_action = menu.addAction(QIcon.fromTheme("preferences-system"),
                                         i18nc("@action:inmenu", "Settings"))
        settings_action.triggered.connect(
            lambda _checked=False: self.show_settings_dialog())

        menu.addSeparator()

        handbook_action = menu.addAction(QIcon.fromTheme("help-contents"),
                                         i18nc("@action:inmenu", "Handbook"))
        handbook_action.triggered.connect(self.show_handbook)

        about_action = menu.addAction(QIcon.fromTheme("help-about"), i18nc("@action:inmenu", "About"))
        about_action.triggered.connect(self.show_about_dialog)

        menu.exec(self.menu_btn.mapToGlobal(QPoint(0, self.menu_btn.height())))
        menu.deleteLater()

    def _add_library_scope_menu(self, menu):
        """Add the submenu that chooses the active library scope."""
        scope_menu = menu.addMenu(QIcon.fromTheme("folder-pictures"),
                                  i18nc("@title:menu", "Library Scope"))
        group = QActionGroup(scope_menu)
        group.setExclusive(True)
        current = active_scope()
        entries = [(FULL_LIBRARY,
                    i18nc("@item:inmenu library scope", "Full library"))]
        entries += [(name, name.replace("&", "&&")) for name in scope_names()]
        for name, text in entries:
            action = scope_menu.addAction(text)
            action.setCheckable(True)
            action.setChecked(name == current)
            action.triggered.connect(
                lambda _checked=False, name=name: self.set_library_scope(name))
            group.addAction(action)
        scope_menu.addSeparator()
        edit_action = scope_menu.addAction(
            QIcon.fromTheme("configure"),
            i18nc("@action:inmenu", "Edit Library Scopes..."))
        edit_action.triggered.connect(
            lambda _checked=False: self.show_settings_dialog(library=True))

    def set_library_scope(self, name):
        """Make a library scope the active one and follow it.

        The work already running keeps the library it started with.
        """
        if name == active_scope():
            return
        set_active_scope(name)
        # A scope chosen here is saved, even over one given with --library.
        clear_session_value(LIBRARY_SCOPE_KEY)
        save_app_config()
        _notify_region_browser(self, "on_settings_changed")
        self._library_changed()
        label = name or i18nc("@item:inmenu library scope", "Full library")
        status_lbl = getattr(self, "status_lbl", None)
        if status_lbl is not None:
            status_lbl.setText(i18nc("@info:status", "Library scope: %1", label))

    def _library_changed(self):
        """Follow a change of the library or of the active scope.

        The library is listed again where it is shown, and the tag editor
        applies the visible tag filters of the active scope.
        """
        dialog = getattr(self, "batch_regions_dialog", None)
        if dialog is not None and dialog.isVisible():
            dialog.update_paths()
        sidebar = getattr(self, "_sidebar_content", None) or {}
        tag_editor = sidebar.get(getattr(self, "tag_edit_widget", None))
        if tag_editor is not None:
            tag_editor.refresh_visible_tag_filters()

    def show_batch_regions(self):
        if self.batch_regions_dialog is None:
            self.batch_regions_dialog = BatchRegionsDialog(self)
        elif not self.batch_regions_dialog.isVisible():
            self.batch_regions_dialog.update_paths()
        self.batch_regions_dialog.show()
        self.batch_regions_dialog.raise_()
        self.batch_regions_dialog.activateWindow()

    def show_metadata_export(self, paths):
        """Ask what to write in the metadata of some images."""
        if self.export_metadata_dialog is None:
            self.export_metadata_dialog = ExportMetadataDialog(paths, self)
        else:
            self.export_metadata_dialog.set_paths(paths)
        self.export_metadata_dialog.show()
        self.export_metadata_dialog.raise_()
        self.export_metadata_dialog.activateWindow()

    def detect_all_duplicates(self, force_full=False):
        """Detect the duplicates among the library images.

        The library is the whitelist minus the blacklist (see imagelibrary).
        The detection thread lists its images, since walking the library
        folders can take minutes on slow mounts.
        """
        settings = library_settings()
        if not settings[0]:
            QMessageBox.warning(
                self, i18nc("@title:window", "Warning"),
                i18nc("@info", "The library has no folders. Add them in Settings > Library."))
            return

        # By default, we use optimized (incremental) mode to avoid repeating
        # comparisons.
        self.start_duplicate_detection(force_full=force_full, library=settings)

    def _hashes_maintenance_running(self):
        """Return whether the hashes maintenance thread is running."""
        worker = getattr(self, "hashes_maintenance_worker", None)
        return worker is not None and worker.isRunning()

    def _warn_hashes_maintenance_running(self):
        """Tell the user that the hash cache is busy with its maintenance."""
        QMessageBox.information(
            self, i18nc("@title:window", "Duplicate Detection"),
            i18nc("@info", "Hashes maintenance is running. Try again when it finishes."))

    def hashes_maintenance(self):
        """Remove the duplicate data of deleted files and rebuild the index.

        Runs in the background (see HashesMaintenance): the files may be on
        slow mounts. The data of files in folders that are not available
        (e.g. an unmounted drive) are kept.
        """
        if not self.duplicate_cache:
            return
        if self._hashes_maintenance_running():
            self.status_lbl.setText(i18nc("@info:status", "Hashes maintenance is running."))
            return
        if self.duplicate_detector and self.duplicate_detector.isRunning():
            QMessageBox.information(self, i18nc("@title:window", "Duplicate Detection"),
                                    i18nc("@info", "Duplicate detection is already in progress."))
            return

        self.status_lbl.setText(i18nc("@info:status", "Checking hashes..."))
        ai_enabled = bool(APP_CONFIG.get("duplicate_ai_enabled", True)) and HAVE_FAISS_LIBS
        worker = HashesMaintenance(
            self.duplicate_cache,
            threshold=APP_CONFIG.get("duplicate_threshold", 90),
            ai_threshold=(APP_CONFIG.get(
                "duplicate_ai_threshold", DUPLICATE_AI_THRESHOLD_DEFAULT)
                          if ai_enabled else None))
        worker.progress.connect(self._on_hashes_maintenance_progress)
        worker.rescoring_progress.connect(self._on_hashes_maintenance_rescoring)
        worker.rebuilding_index.connect(self._on_hashes_maintenance_rebuilding)
        worker.maintenance_finished.connect(self._on_hashes_maintenance_finished)
        worker.ignored_cleanup_found.connect(self._on_ignored_cleanup_found)
        worker.maintenance_failed.connect(self._on_hashes_maintenance_failed)
        worker.finished.connect(self._on_hashes_maintenance_worker_finished)
        self.hashes_maintenance_worker = worker
        worker.start()

    def _on_hashes_maintenance_progress(self, done, total):
        """Show the progress of the hashes maintenance."""
        self.status_lbl.setText(i18nc("@info:status", "Checking hashes (%1/%2)...", done, total))

    def _on_hashes_maintenance_rescoring(self, done, total):
        """Show the progress of the pairs whose similarity is checked again."""
        self.status_lbl.setText(i18nc("@info:status", "Checking the similarity of pairs (%1/%2)...", done, total))

    def _on_hashes_maintenance_rebuilding(self):
        """Show that the duplicate index is being rebuilt."""
        self.status_lbl.setText(i18nc("@label", "Repairing duplicate index..."))

    def _on_hashes_maintenance_finished(self, removed, rescored=0):
        """Report the result of the hashes maintenance."""
        if getattr(self, "_is_shutting_down", False):
            return
        text = i18ncp(
            "@info:status", "Removed %1 stale entry.", "Removed %1 stale entries.", removed)
        if rescored:
            text += " " + i18ncp(
                "@info:status", "Changed the similarity of %1 pair.",
                "Changed the similarity of %1 pairs.", rescored)
        self.status_lbl.setText(text)

    def _on_ignored_cleanup_found(self, unneeded):
        """Ask whether to delete the ignored pairs that are no longer useful.

        Args:
            unneeded (dict): The pairs that would no longer be detected (see
                HashesMaintenance).
        """
        if getattr(self, "_is_shutting_down", False) or not self.duplicate_cache:
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle(i18nc("@title:window", "Duplicate Detection"))
        box.setText(i18ncp(
            "@info", "%1 ignored pair would no longer be detected as duplicate.",
            "%1 ignored pairs would no longer be detected as duplicates.", len(unneeded)))
        box.setInformativeText(" ".join((
            i18nc(
                "@info",
                "Their images are less similar than they seemed. They would be detected again with a lower "
                "similarity threshold."),
            i18nc("@info", "Deleting cannot be undone."))))
        delete_button = box.addButton(i18nc("@action:button", "Delete"),
                                      QMessageBox.DestructiveRole)
        keep_button = box.addButton(i18nc("@action:button", "Keep"),
                                    QMessageBox.RejectRole)
        box.setDefaultButton(keep_button)
        box.setEscapeButton(keep_button)
        box.exec()
        if box.clickedButton() is not delete_button or \
                getattr(self, "_is_shutting_down", False):
            return
        removed = self.duplicate_cache.remove_pairs(unneeded, ignored=True)
        self.status_lbl.setText(i18ncp(
            "@info:status", "Deleted %1 ignored pair.", "Deleted %1 ignored pairs.", removed))

    def _on_hashes_maintenance_failed(self, message):
        """Report that the hashes maintenance failed."""
        if getattr(self, "_is_shutting_down", False):
            return
        self.status_lbl.setText(i18nc("@label", "Ready"))
        QMessageBox.warning(
            self, i18nc("@title:window", "Duplicate Detection"),
            i18nc("@info", "Hashes maintenance failed: %1", message))

    def _on_hashes_maintenance_worker_finished(self):
        """Release the hashes maintenance thread once it has exited."""
        _release_finished_thread(self, "hashes_maintenance_worker")

    def clean_duplicate_hashes(self, notify_user: bool = True):
        if self.duplicate_cache:
            count = self.duplicate_cache.clean_stale_hashes()
            if notify_user:
                self.status_lbl.setText(i18ncp(
                    "@info:status", "Removed %1 stale hash entry.",
                    "Removed %1 stale hash entries.", count))
            return count
        return 0

    def repair_duplicate_index(self, notify_user: bool = True):
        """Regenerates the BK-Tree and reverse index."""
        if not self.duplicate_cache:
            return
        if self._hashes_maintenance_running():
            self._warn_hashes_maintenance_running()
            return

        if self.duplicate_detector and self.duplicate_detector.isRunning():
            QMessageBox.information(self, i18nc("@title:window", "Duplicate Detection"),
                                    i18nc("@info", "Duplicate detection is already in progress."))
            return

        if notify_user:
            self.status_lbl.setText(i18nc("@label", "Repairing duplicate index..."))
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.duplicate_cache.regenerate_bktree()
            if notify_user:
                self.status_lbl.setText(i18nc("@label", "Ready"))
        finally:
            QApplication.restoreOverrideCursor()

    def clear_ignored_duplicates(self):
        """Clears the ignored pairs database after user confirmation."""
        if not self.duplicate_cache:
            return

        confirm = QMessageBox(self)
        confirm.setIcon(QMessageBox.Question)
        confirm.setWindowTitle(i18nc("@title:window", "Confirm delete ignored pairs"))
        confirm.setText(i18nc(
            "@info",
            "Are you sure you want to clear all ignored duplicate pairs? They will be detected again in the next scan."))
        confirm.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        confirm.setDefaultButton(QMessageBox.No)

        if confirm.exec() == QMessageBox.Yes:
            self.duplicate_cache.clear_exceptions()
            self.status_lbl.setText(i18nc("@label", "Ready"))

    def clear_duplicate_hashes(self):
        """Delete the hashes, but not the ignored pairs, after confirmation."""
        if not self.duplicate_cache:
            return
        if self._hashes_maintenance_running():
            self._warn_hashes_maintenance_running()
            return
        if self.duplicate_detector and self.duplicate_detector.isRunning():
            QMessageBox.information(self, i18nc("@title:window", "Duplicate Detection"),
                                    i18nc("@info", "Duplicate detection is already in progress."))
            return

        confirm = QMessageBox(self)
        confirm.setIcon(QMessageBox.Warning)
        confirm.setWindowTitle(i18nc("@title:window", "Confirm Clear Hashes"))
        confirm.setText(i18nc("@info", "Are you sure you want to permanently delete the entire hash database?"))
        confirm.setInformativeText(i18nc(
            "@info",
            "This will remove all calculated image hashes and the pairs pending review. They will be recalculated as you "
            "detect duplicates, which may be slow. The ignored pairs are kept. This action cannot be undone."))
        confirm.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        confirm.setDefaultButton(QMessageBox.No)
        if confirm.exec() != QMessageBox.Yes:
            return

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            cleared = self.duplicate_cache.clear_hashes()
        finally:
            QApplication.restoreOverrideCursor()
        if not cleared:
            QMessageBox.warning(
                self, i18nc("@title:window", "Duplicate Detection"),
                i18nc("@info", "The hashes could not be deleted because the duplicate database cannot be used."))
            return
        self.status_lbl.setText(i18nc("@info:status", "Duplicate hash cache cleared."))

    def review_ignored_duplicates(self):
        """Show the ignored pairs, read in the background.

        Listing them validates every pair, which checks each file and reads
        the changed ones (see IgnoredPairsLoader).
        """
        if not self.duplicate_cache:
            return
        loader = getattr(self, "ignored_pairs_loader", None)
        self.status_lbl.setText(i18nc("@info:status", "Reading the ignored pairs..."))
        if loader is not None and loader.isRunning():
            return
        loader = IgnoredPairsLoader(self.duplicate_cache)
        loader.loaded.connect(self._show_ignored_duplicates)
        loader.failed.connect(self._on_ignored_pairs_failed)
        loader.finished.connect(self._on_ignored_pairs_loader_finished)
        self.ignored_pairs_loader = loader
        loader.start()

    def _on_ignored_pairs_failed(self, message):
        """Report that the ignored pairs could not be read."""
        if getattr(self, "_is_shutting_down", False):
            return
        self.status_lbl.setText(i18nc("@label", "Ready"))
        QMessageBox.warning(
            self, i18nc("@title:window", "Error"),
            i18nc("@info", "Duplicate detection cache error: %1", message))

    def _on_ignored_pairs_loader_finished(self):
        """Release the loader thread once it has exited."""
        _release_finished_thread(self, "ignored_pairs_loader")

    def _show_ignored_duplicates(self, ignored):
        """Open the duplicate manager on the ignored pairs."""
        if getattr(self, "_is_shutting_down", False):
            return
        self.status_lbl.setText(i18nc("@label", "Ready"))
        if not ignored:
            QMessageBox.information(
                self, i18nc("@title:window", "Duplicate Detection"), i18nc("@info", "No duplicates found."))
            return
        dialog = DuplicateManagerDialog(
            ignored, self.duplicate_cache, self, review_mode=True)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.show()

    def show_handbook(self):
        """Show the manual of the viewer in the current language."""
        show_manual(self, IMAGE_VIEWER, current_language(),
                    i18nc("@title:window", "%1 Handbook", PROG_NAME))

    def show_about_dialog(self):
        """Shows the 'About' dialog box."""
        show_about(self, PROG_NAME, PROG_VERSION, i18nc(
            "@info", "A not-so-simple image viewer and manager for KDE with Baloo support, "
            "part of the Bagheera Suite."))

    def show_shortcuts_help(self):
        if hasattr(self, 'shortcut_controller') and self.shortcut_controller:
            self.shortcut_controller.show_help()

    def show_settings_dialog(self, library=False):
        """Open the settings dialog and apply its changes when accepted.

        Args:
            library (bool): Open it on the Library tab.
        """
        old_region_margin = region_thumbnail_margin()
        dlg = SettingsDialog(self)
        if library:
            dlg.settings_tabs.setCurrentWidget(dlg.library_tab)
        accepted = dlg.exec()
        dlg.deleteLater()
        # Before taking the quick tags of the dialog, which has followed them.
        follow_tag_renames(self)
        if accepted:
            # Update settings that affect the main window immediately
            new_interval = APP_CONFIG.get("thumbnails_refresh_interval",
                                          THUMBNAILS_REFRESH_INTERVAL_DEFAULT)
            self.thumbnails_refresh_timer.setInterval(new_interval)

            new_max_tags = APP_CONFIG.get("tags_menu_max_items",
                                          TAGS_MENU_MAX_ITEMS_DEFAULT)
            # Recreate deque with updated content and configured max size
            self.mru_tags = deque(APP_CONFIG.get("mru_tags", []),
                                  maxlen=new_max_tags)
            tag_editor = self._sidebar_content.get(self.tag_edit_widget)
            if tag_editor is not None:
                tag_editor.refresh_visible_tag_filters()

            new_max_faces = APP_CONFIG.get("faces_menu_max_items",
                                           FACES_MENU_MAX_ITEMS_DEFAULT)
            if len(self.face_names_history) > new_max_faces:
                self.face_names_history = self.face_names_history[:new_max_faces]

            new_max_bodies = APP_CONFIG.get("body_menu_max_items",
                                            FACES_MENU_MAX_ITEMS_DEFAULT)
            if len(self.body_names_history) > new_max_bodies:
                self.body_names_history = self.body_names_history[:new_max_bodies]

            new_bg_color = APP_CONFIG.get("thumbnails_bg_color",
                                          THUMBNAILS_BG_COLOR_DEFAULT)
            self.thumbnail_view.setStyleSheet(f"background-color: {new_bg_color};")

            # Reload filmstrip position so it applies to new viewers
            self.filmstrip_position = APP_CONFIG.get("filmstrip_position", "bottom")

            # Trigger a repaint to apply other color changes like filename color
            self._apply_global_stylesheet()
            self.thread_pool_manager.update_default_thread_count()
            self.thumbnail_view.updateGeometries()
            self.thumbnail_view.viewport().update()
            if self.proxy_model.group_by_tags:
                # Region root tags may have changed: regroup from scratch.
                self._group_info_cache.clear()
                self._tag_group_cache.clear()
                self.proxy_model.collapsed_groups.clear()
                self.rebuild_view(full_reset=True)
            self._update_section_scrubber_visibility()

            # Region browser: background, crop margin and region root tags
            # (which decide how region names resolve to tags).
            _notify_region_browser(self, "on_background_changed")
            if region_thumbnail_margin() != old_region_margin:
                _notify_region_browser(self, "on_margin_changed")
            _notify_region_browser(self, "on_settings_changed")
            self._library_changed()

    def open_sidebar_tab(self, widget):
        """Show the dock and select a tab, including nested Metadata/Browse tabs."""
        if widget is None:
            return

        if self.metadata_tabs.indexOf(widget) >= 0:
            self.metadata_tabs.setCurrentWidget(widget)
            self.sidebar_tabs.setCurrentWidget(self.metadata_tabs)
        elif self.browse_tabs.indexOf(widget) >= 0:
            self.browse_tabs.setCurrentWidget(widget)
            self.sidebar_tabs.setCurrentWidget(self.browse_tabs)
        elif self.sidebar_tabs.indexOf(widget) >= 0:
            self.sidebar_tabs.setCurrentWidget(widget)
        self.main_dock.show()
        self.main_dock.raise_()

    def refresh_shortcuts(self):
        """Saves current shortcuts configuration and updates running viewers."""
        if hasattr(self, "shortcut_controller"):
            self.shortcut_controller.refresh_shortcuts()
        self.save_config()
        self._setup_thumbnail_rating_shortcuts()
        for viewer in list(self.viewers):
            try:
                if isinstance(viewer, ImageViewer) and viewer.isVisible():
                    viewer.refresh_shortcuts()
            except RuntimeError:
                continue

    def _setup_thumbnail_rating_shortcuts(self):
        """Map viewer-configured rating shortcuts for thumbnail key events."""
        self._thumbnail_rating_actions = {}
        for (key, modifiers), (action, _description) in \
                self.viewer_shortcuts.items():
            if action == "delete_rating":
                rating = None
            elif action.startswith("rating_"):
                try:
                    rating = int(action.removeprefix("rating_"))
                except ValueError:
                    continue
                if not 1 <= rating <= 10:
                    continue
            else:
                continue

            self._thumbnail_rating_actions[
                (int(key), Qt.KeyboardModifiers(modifiers))] = rating

    def set_selected_rating(self, rating):
        """Set or remove the rating on all selected thumbnails."""
        paths = self.get_selected_paths()
        if not paths:
            current = self.thumbnail_view.currentIndex()
            path = current.data(PATH_ROLE) if current.isValid() and \
                current.data(ITEM_TYPE_ROLE) == 'thumbnail' else None
            paths = [path] if path else []
        if not paths:
            return

        value = str(rating) if rating is not None else None
        failures = []
        for path in paths:
            try:
                XattrManager.set_attribute(path, RATING_XATTR_NAME, value)
            except IOError as exc:
                failures.append(f"{path}: {exc}")
            else:
                self.update_metadata_for_path(path, refresh=False)
        # One sidebar refresh and filter pass for the whole selection
        self._refresh_after_metadata_change()

        if failures:
            QMessageBox.critical(self, i18nc("@title:window", "Error"), "\n".join(failures))

    def cache_maintenance(self):
        """Remove the cache entries of deleted files and folders.

        The folder, metadata, thumbnail and region caches are cleaned in the
        background (see CacheCleaner): the files may be on slow mounts. The
        entries of files in folders that are not available (e.g. an
        unmounted drive) are kept.
        """
        self.clean_thumbnail_cache()

    def _cache_cleaner_running(self):
        """Return whether the cache maintenance thread is running."""
        cleaner = getattr(self, "cache_cleaner", None)
        return cleaner is not None and cleaner.isRunning()

    def clean_thumbnail_cache(self):
        """Starts a background thread to clean invalid entries from the cache."""
        if self._cache_cleaner_running():
            self.status_lbl.setText(i18nc("@info:status", "Cache maintenance is running."))
            return
        self.status_lbl.setText(i18nc("@label", "Cleaning cache..."))
        self.cache_cleaner = CacheCleaner(self.cache)
        self.cache_cleaner.progress.connect(self._on_cache_cleaner_progress)
        self.cache_cleaner.finished_clean.connect(self.on_cache_cleaned)
        self.cache_cleaner.clean_failed.connect(self._on_cache_clean_failed)
        self.cache_cleaner.finished.connect(self._on_cache_cleaner_finished)
        self.cache_cleaner.start()

    def _on_cache_cleaner_progress(self, done, total):
        """Show the progress of the cache maintenance."""
        self.status_lbl.setText(i18nc("@info:status", "Cleaning cache (%1/%2)...", done, total))

    def _on_cache_clean_failed(self, message):
        """Report that the cache maintenance failed."""
        if getattr(self, "_is_shutting_down", False):
            return
        self.status_lbl.setText(i18nc("@label", "Ready"))
        QMessageBox.warning(
            self, i18nc("@title:window", "Error"),
            i18nc("@info", "Cache maintenance failed: %1", message))

    def clean_stale_metadata_cache(self, rebuild_view: bool = True, notify_user: bool = True):
        """Starts a background thread to clean stale metadata entries."""
        self.status_lbl.setText(i18nc("@info:status", "Cleaning stale metadata..."))
        removed_count = self.cache.clean_stale_metadata()
        if notify_user:
            self.status_lbl.setText(i18ncp(
                "@info:status", "Removed %1 stale metadata entry.",
                "Removed %1 stale metadata entries.", removed_count))
        if rebuild_view:
            self.rebuild_view()
        return removed_count

    def clean_stale_directory_cache(self, rebuild_view: bool = True, notify_user: bool = True):
        """Starts a background thread to clean stale directory entries."""
        self.status_lbl.setText(i18nc("@info:status", "Cleaning stale folder cache..."))
        removed_count = self.cache.clean_stale_directories()
        if notify_user:
            self.status_lbl.setText(i18ncp(
                "@info:status", "Removed %1 stale folder cache entry.",
                "Removed %1 stale folder cache entries.", removed_count))
        if rebuild_view:
            self.rebuild_view()
        return removed_count

    def on_cache_cleaned(self, count):
        """Slot for when the cache cleaning is finished."""
        if getattr(self, "_is_shutting_down", False):
            return
        self.status_lbl.setText(i18nc("@label", "Cache cleaned. Removed %1 invalid entries.", count))
        if count:
            # Folder and metadata entries may be gone.
            self.rebuild_view()

    def _on_cache_cleaner_finished(self):
        """Clears the cleaner reference only when the thread has truly exited."""
        _release_finished_thread(self, "cache_cleaner")

    def person_recognition_maintenance(self):
        """Delete the reference faces whose image no longer exists.

        The images are checked by a background thread (they may be on slow
        mounts); the reference faces found are deleted only after the user
        confirms it.
        """
        checker = getattr(self, "recognition_checker", None)
        if checker is not None and checker.isRunning():
            self.status_lbl.setText(i18nc(
                "@info:status", "Person recognition maintenance is already running."))
            return
        rec_db = stored_person_recognition_db()
        if rec_db is None:
            self.status_lbl.setText(i18nc("@info:status", "There is no person recognition data."))
            return

        self.status_lbl.setText(i18nc("@info:status", "Checking person recognition data..."))
        checker = ReferenceFaceChecker(rec_db)
        checker.progress.connect(self._on_recognition_check_progress)
        checker.check_finished.connect(self._on_recognition_check_finished)
        checker.check_failed.connect(self._on_recognition_check_failed)
        checker.finished.connect(self._on_recognition_checker_finished)
        self.recognition_checker = checker
        checker.start()

    def _on_recognition_check_progress(self, done, total):
        """Show the progress of the person recognition maintenance."""
        self.status_lbl.setText(i18nc(
            "@info:status", "Checking person recognition data (%1/%2)...", done, total))

    def _on_recognition_check_finished(self, result):
        """Ask whether to delete the reference faces whose image is gone.

        Args:
            result (SourceCheck): The faces whose image is missing or in an
                unavailable folder.
        """
        if getattr(self, "_is_shutting_down", False):
            # Delivered while the shutdown waits for the threads.
            return
        if not result.missing and not result.unavailable:
            self.status_lbl.setText(i18nc("@info:status", "Person recognition data is up to date."))
            return
        faces = confirm_reference_faces_deletion(self, result)
        rec_db = stored_person_recognition_db() if faces else None
        if rec_db is None:
            self.status_lbl.setText(i18nc("@label", "Ready"))
            return
        removed = rec_db.remove_faces(faces)
        self.status_lbl.setText(i18ncp(
            "@info:status", "Deleted %1 reference face.", "Deleted %1 reference faces.", removed))

    def _on_recognition_check_failed(self, message):
        """Report that the person recognition maintenance could not run."""
        if getattr(self, "_is_shutting_down", False):
            return
        self.status_lbl.setText(i18nc("@label", "Ready"))
        QMessageBox.warning(
            self, i18nc("@title:window", "Person Recognition Maintenance"),
            i18nc("@info", "Could not check the person recognition data: %1", message))

    def _on_recognition_checker_finished(self):
        """Release the maintenance thread once it has exited."""
        _release_finished_thread(self, "recognition_checker")

    def load_more_images(self):
        """Requests the scanner to load the next batch of images."""
        batch_size = APP_CONFIG.get(
            "scan_batch_size", SCANNER_SETTINGS_DEFAULTS["scan_batch_size"])
        self.request_more_images(batch_size)

    def load_all_images(self):
        """Toggles the automatic loading of all remaining images."""
        if self._is_loading_all:
            # If already loading all, cancel it
            self._is_loading_all = False
            if self.scanner:
                self.scanner.set_auto_load(False)
            self.update_load_all_button_state()
        else:
            # Start loading all remaining images
            remaining = self._scanner_total_files - self._scanner_last_index
            if remaining > 0:
                self._is_loading_all = True
                if self.scanner:
                    self.scanner.set_auto_load(True)
                self.update_load_all_button_state()
                batch_size = APP_CONFIG.get(
                    "scan_batch_size", SCANNER_SETTINGS_DEFAULTS["scan_batch_size"])
                self.request_more_images(batch_size)

    def perform_shutdown(self):
        """Performs cleanup operations before the application closes."""
        if getattr(self, '_is_shutting_down', False):
            return
        self._is_shutting_down = True
        self.is_cleaning = True
        self._scan_generation += 1
        self._thumbnail_generation += 1
        cancel_deferred_starts()

        # Save configuration early if visible, as per user request.
        # This ensures persistence even if subsequent cleanup hangs.
        if self.isVisible():
            self.save_config()

        # Stop all pending UI timers to prevent background tasks from triggering
        self.hide_progress_timer.stop()
        self.filter_input_timer.stop()
        self.filter_refresh_timer.stop()
        self.thumbnails_refresh_timer.stop()
        self.rebuild_timer.stop()
        self._model_update_timer.stop()
        self.resume_scan_timer.stop()
        self._thumbnail_priority_timer.stop()
        if hasattr(self, "_section_scrubber_timer"):
            self._section_scrubber_timer.stop()
        if hasattr(self, "_rename_rebuild_timer"):
            self._rename_rebuild_timer.stop()
        _flush_moved_files(self)

        map_widget = getattr(self, "_sidebar_content", {}).get(
            getattr(self, "maps_tab", None))
        if map_widget is not None:
            map_widget.stop()

        # Close all viewers first to stop their preloader threads
        self.close_all_viewers()

        # Stop the region index loader and the region thumbnail jobs
        _notify_region_browser(self, "stop")
        batch_regions_dialog = getattr(self, "batch_regions_dialog", None)
        if batch_regions_dialog is not None:
            batch_regions_dialog.stop()
        export_metadata_dialog = getattr(self, "export_metadata_dialog", None)
        if export_metadata_dialog is not None:
            export_metadata_dialog.stop()

        # Close duplicate manager if open to stop its preloader threads
        if HAVE_IMAGEHASH:
            for widget in QApplication.topLevelWidgets():
                if isinstance(widget, DuplicateManagerDialog):
                    widget.close()

        self.fs_watcher.stop()
        self.viewers_watcher.stop()
        # 1. Stop all worker threads interacting with the cache

        # Signal all threads to stop first. The scanner is waited for below,
        # with the interface responsive (it may be listing a slow folder).
        if self.scanner:
            _request_thread_stop(self.scanner)
            self._retire_thread(self.scanner)
        if self.thumbnail_generator and self.thumbnail_generator.isRunning():
            self.thumbnail_generator.request_stop()
        if self.duplicate_detector and self.duplicate_detector.isRunning():
            self.duplicate_detector.request_stop()
        # The maintenance threads return within a fraction of a second, even
        # while a slow mount is being checked: the files are checked by
        # abandonable threads (see utils.call_abandonable).
        maintenance_threads = [
            thread for thread in (getattr(self, "recognition_checker", None),
                                  getattr(self, "cache_cleaner", None),
                                  getattr(self, "hashes_maintenance_worker", None),
                                  getattr(self, "ignored_pairs_loader", None),
                                  getattr(self, "deleted_files_cleaner", None))
            if thread is not None]
        for thread in maintenance_threads:
            thread.request_stop()

        # Create a list of threads to wait for
        threads_to_wait = [thread for thread in maintenance_threads
                           if thread.isRunning()]
        if self.scanner and self.scanner.isRunning():
            threads_to_wait.append(self.scanner)
        if self.thumbnail_generator and self.thumbnail_generator.isRunning():
            threads_to_wait.append(self.thumbnail_generator)
        if self.duplicate_detector and self.duplicate_detector.isRunning():
            threads_to_wait.append(self.duplicate_detector)
        threads_to_wait.extend(
            thread for thread in lingering_threads()
            if thread not in threads_to_wait)

        # Wait for them, with the interface responsive, for a bounded time:
        # a thread blocked in a call that cannot be interrupted (a file of
        # a lost network mount, a database) must not keep the application
        # open forever.
        deadline = time.monotonic() + SHUTDOWN_WAIT_MS / 1000

        def remaining_ms():
            return max(0, int((deadline - time.monotonic()) * 1000))

        pool = (self.thread_pool_manager.get_pool()
                if self.thread_pool_manager else None)
        if threads_to_wait or (pool is not None and pool.activeThreadCount()):
            self.status_lbl.setText(i18nc("@label", "Shutting down..."))
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                for thread in threads_to_wait:
                    wait_for_thread(thread, remaining_ms())

                # The QRunnables of the shared thread pool
                if pool is not None and pool.activeThreadCount() > 0:
                    progress = QProgressDialog(
                        i18nc("@label", "Shutting down..."), None, 0, 0, self)
                    progress.setWindowTitle(PROG_NAME)
                    progress.setWindowModality(Qt.ApplicationModal)
                    progress.setMinimumDuration(0)
                    progress.show()
                    while not pool.waitForDone(100) and remaining_ms():
                        if QApplication.instance():
                            QApplication.processEvents()
                    progress.close()
            finally:
                QApplication.restoreOverrideCursor()

        detector = self.duplicate_detector
        if detector is not None and not detector.isRunning():
            detector._discard_unsafe_scan_record()

        running = [thread for thread in threads_to_wait if thread.isRunning()]
        running.extend(thread for thread in lingering_threads()
                       if thread not in running)
        pool_busy = pool is not None and pool.activeThreadCount() > 0
        if running or pool_busy or not self.cache.lmdb_close(remaining_ms()):
            # Closing the databases or destroying a thread still using them
            # could crash: end the process instead once the event loop
            # returns. Committed LMDB and SQLite data is kept.
            names = [thread.objectName() or type(thread).__name__
                     for thread in running]
            if pool_busy:
                names.append("thread pool")
            logger.warning("Shutdown timed out waiting for: %s",
                           ", ".join(names) or "thumbnail cache threads")
            request_forced_exit()
            return

        if self.duplicate_cache:
            self.duplicate_cache.lmdb_close()

    def closeEvent(self, event):
        """Handles the main window close event to ensure graceful shutdown."""
        self.perform_shutdown()
        QApplication.quit()

    def on_view_double_clicked(self, proxy_index):
        """Handles double-clicking on a thumbnail to open the viewer."""
        item_type = self.proxy_model.data(proxy_index, ITEM_TYPE_ROLE)
        if item_type == 'thumbnail':
            self.open_viewer(proxy_index)
        elif item_type == 'directory':
            self.open_and_search_location(
                self.proxy_model.data(proxy_index, PATH_ROLE))
        elif item_type == 'parent_directory':
            self.open_and_search_location(
                self.proxy_model.data(proxy_index, PATH_ROLE))
        elif item_type == 'header':
            group_name = self.proxy_model.data(proxy_index, GROUP_NAME_ROLE)
            if group_name:
                self.toggle_group_collapse(group_name)

    def get_current_selected_path(self):
        """Returns the file path of the first selected item in the view."""
        for proxy_index in self.thumbnail_view.selectedIndexes():
            if self.proxy_model.data(proxy_index, ITEM_TYPE_ROLE) == 'thumbnail':
                return self.proxy_model.data(proxy_index, PATH_ROLE)
        return None

    def get_all_image_paths(self):
        """Returns a list of all image paths in the source model."""
        paths = []
        for row in range(self.thumbnail_model.rowCount()):
            item = self.thumbnail_model.item(row)
            if item and item.data(ITEM_TYPE_ROLE) == 'thumbnail':
                paths.append(item.data(PATH_ROLE))
        return paths

    def get_visible_image_paths(self, include_collapsed=False):
        """Return a list of all currently visible image paths from the proxy model.

        Args:
            include_collapsed (bool): Also return the paths hidden in
                collapsed groups (the result is then not cached).
        """
        if self._visible_paths_cache is not None and not include_collapsed:
            return self._visible_paths_cache

        # Optimization: Filter found_items_data in Python instead of iterating Qt model
        # rows which is slow due to overhead.
        paths = []
        name_filter = self.proxy_model.name_filter
        include_tags = self.proxy_model.include_tags
        exclude_tags = self.proxy_model.exclude_tags
        match_mode = self.proxy_model.match_mode
        collapsed_groups = set() if include_collapsed \
            else self.proxy_model.collapsed_groups

        is_grouped = self._is_grouped_view()

        excluded_extensions = self.proxy_model.excluded_extensions
        tag_filter_active = bool(include_tags or exclude_tags)

        for item in self.found_items_data:
            # item: (path, qi, mtime, tags, rating, inode, dev)
            path = item[0]

            if is_grouped and collapsed_groups:
                # Check collapsed groups
                _, group_name = self._get_group_info(
                    path, item[2], item[4], item[3])
                if group_name in collapsed_groups:
                    continue

            if name_filter and name_filter not in os.path.basename(path).lower():
                continue

            if excluded_extensions and \
                    os.path.splitext(path)[1].lower() in excluded_extensions:
                continue

            if not tag_filter_active:
                paths.append(path)
                continue

            tags = set(item[3]) if item[3] else set()
            show = False
            if not include_tags:
                show = True
            elif match_mode == "AND":
                show = include_tags.issubset(tags)
            else:  # OR mode
                show = not include_tags.isdisjoint(tags)

            if show and (not exclude_tags or exclude_tags.isdisjoint(tags)):
                paths.append(path)

        if not include_collapsed:
            self._visible_paths_cache = paths
        return paths

    def keyPressEvent(self, e):
        """Handles key presses for grid navigation."""
        # If in the search input, do not process grid navigation keys
        if self.search_input.lineEdit().hasFocus():
            return

        if MainWindow.is_region_view_active(self):
            # The region view handles its own keys; never move the hidden
            # image selection.
            if e.key() == Qt.Key_Escape:
                self.region_browser.leave()
            else:
                self.region_browser.view.setFocus()
            return

        if self.proxy_model.rowCount() == 0:
            return

        current_proxy_idx = self.thumbnail_view.currentIndex()
        if not current_proxy_idx.isValid():
            current_proxy_idx = self.proxy_model.index(0, 0)

        current_vis_row = current_proxy_idx.row()

        total_visible = self.proxy_model.rowCount()
        if total_visible == 0:
            return

        grid_size = self.thumbnail_view.gridSize()
        if grid_size.width() == 0:
            return
        cols = max(1, self.thumbnail_view.viewport().width() // grid_size.width())
        next_vis_row = current_vis_row

        # Calculate next position based on key press
        if e.key() == Qt.Key_Right:
            next_vis_row += 1
        elif e.key() == Qt.Key_Left:
            next_vis_row -= 1
        elif e.key() == Qt.Key_Down:
            next_vis_row += cols
        elif e.key() == Qt.Key_Up:
            next_vis_row -= cols
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter):
            if current_proxy_idx and current_proxy_idx.isValid():
                self.on_view_double_clicked(current_proxy_idx)
            return
        else:
            return

        # Clamp the next index within valid bounds
        if next_vis_row < 0:
            next_vis_row = 0
        if next_vis_row >= total_visible:
            # If at the end, try to load more images
            if self._scanner_last_index < self._scanner_total_files:
                self.request_more_images(1)
            next_vis_row = total_visible - 1

        target_proxy_index = self.proxy_model.index(next_vis_row, 0)
        if target_proxy_index.isValid():
            self.set_selection(target_proxy_index, modifiers=e.modifiers())

    def handle_page_nav(self, key):
        """Handles PageUp/PageDown navigation in the thumbnail grid."""
        if self.proxy_model.rowCount() == 0:
            return

        current_proxy_idx = self.thumbnail_view.currentIndex()
        if not current_proxy_idx.isValid():
            current_proxy_idx = self.proxy_model.index(0, 0)

        current_vis_row = current_proxy_idx.row()
        total_visible = self.proxy_model.rowCount()

        grid_size = self.thumbnail_view.gridSize()
        if grid_size.width() <= 0 or grid_size.height() <= 0:
            # Fallback to delegate size hint if grid size is not set
            grid_size = self.delegate.sizeHint(None, None)

        if grid_size.width() <= 0 or grid_size.height() <= 0:
            return

        # Calculate how many items fit in one page
        cols = max(1, self.thumbnail_view.viewport().width() // grid_size.width())
        rows_visible = max(1, self.thumbnail_view.viewport().height()
                           // grid_size.height())
        step = cols * rows_visible

        next_vis_idx = current_vis_row

        if key == Qt.Key_PageUp:
            next_vis_idx = max(0, current_vis_row - step)
        else:
            next_vis_idx = min(total_visible - 1, current_vis_row + step)
            # If we try to page down past the end, load more images
            if next_vis_idx == total_visible - 1 \
               and self._scanner_last_index < self._scanner_total_files:
                if current_vis_row + step >= total_visible:
                    self.request_more_images(step)

        target_proxy_index = self.proxy_model.index(next_vis_idx, 0)
        if target_proxy_index.isValid():
            self.set_selection(target_proxy_index,
                               modifiers=QApplication.keyboardModifiers())

    def set_selection(self, proxy_index, modifiers=Qt.NoModifier):
        """
        Sets the selection in the thumbnail view, handling multi-selection.

        Args:
            proxy_index (QModelIndex): The index in the proxy model to select.
            modifiers (Qt.KeyboardModifiers): Keyboard modifiers for selection mode.
        """
        if not proxy_index.isValid():
            return

        selection_model = self.thumbnail_view.selectionModel()
        selection_flags = QItemSelectionModel.NoUpdate

        # Determine selection flags based on keyboard modifiers
        if modifiers == Qt.NoModifier:
            selection_flags = QItemSelectionModel.ClearAndSelect
        elif modifiers & Qt.ControlModifier:
            selection_flags = QItemSelectionModel.Toggle
        elif modifiers & Qt.ShiftModifier:
            # QListView handles range selection automatically with this flag
            selection_flags = QItemSelectionModel.Select

        selection_model.select(proxy_index, selection_flags)
        self.thumbnail_view.setCurrentIndex(proxy_index)
        self.thumbnail_view.scrollTo(proxy_index, QAbstractItemView.EnsureVisible)

    def _proxy_index_of_path(self, path):
        """Return the current proxy index of a thumbnail, invalid if none."""
        return self.proxy_model.mapFromSource(
            _model_index(self._path_to_model_index.get(path)))

    def find_and_select_path(self, path_to_select):
        """Finds an item by its path in the model and selects it using a cache."""
        if not path_to_select:
            return False

        # Ensure path is normalized for reliable cache lookup
        path_to_select = os.path.abspath(os.path.expanduser(path_to_select))

        if path_to_select not in self._path_to_model_index:
            return False

        persistent_index = self._path_to_model_index[path_to_select]
        if not persistent_index.isValid():
            # The index might have become invalid (e.g., item removed)
            del self._path_to_model_index[path_to_select]
            return False

        source_index = _model_index(persistent_index)  # Convert back to QModelIndex
        proxy_index = self.proxy_model.mapFromSource(source_index)

        if proxy_index.isValid():
            # Optimization: skip if already selected and current to avoid
            # unnecessary signals and view updates.
            if self.thumbnail_view.currentIndex() == proxy_index and \
               self.thumbnail_view.selectionModel().isSelected(proxy_index):
                return True
            self.set_selection(proxy_index)
            return True

        return False

    def get_selected_paths(self):
        """Returns a list of all selected file paths."""
        paths = []
        seen = set()
        for idx in self.thumbnail_view.selectedIndexes():
            if self.proxy_model.data(idx, ITEM_TYPE_ROLE) != 'thumbnail':
                continue
            path = self.proxy_model.data(idx, PATH_ROLE)
            if path and path not in seen:
                paths.append(path)
                seen.add(path)
        return paths

    def restore_selection(self, paths):
        """Restores selection for a list of paths."""
        if not paths:
            return

        selection_model = self.thumbnail_view.selectionModel()
        selection = QItemSelection()
        first_valid_index = QModelIndex()

        for path in paths:
            if path in self._path_to_model_index:
                persistent_index = self._path_to_model_index[path]
                if persistent_index.isValid():
                    source_index = _model_index(persistent_index)
                    proxy_index = self.proxy_model.mapFromSource(source_index)
                    if proxy_index.isValid():
                        selection.select(proxy_index, proxy_index)
                        if not first_valid_index.isValid():
                            first_valid_index = proxy_index

        if not selection.isEmpty():
            selection_model.select(selection, QItemSelectionModel.ClearAndSelect)
            if first_valid_index.isValid():
                selection_model.setCurrentIndex(
                    first_valid_index, QItemSelectionModel.NoUpdate)
                self.thumbnail_view.scrollTo(
                    first_valid_index, QAbstractItemView.EnsureVisible)

    def locate_path_in_view(self, path_to_locate):
        """
        Opens the main window and positions the thumbnail grid on the given
        image.

        If the image is already present in the current view it is selected and
        scrolled into view without rescanning. Otherwise the parent folder is
        scanned and the selection is retried as soon as the model has been
        populated.

        Args:
            path_to_locate (str): Path of the image to locate in the grid.
        """
        path_to_locate = os.path.abspath(
            os.path.expanduser(path_to_locate))
        folder_path = os.path.dirname(path_to_locate)

        self.show()
        self.raise_()
        self.activateWindow()

        if self.find_and_select_path(path_to_locate):
            # Already loaded: make sure the thumbnail is visible even if it
            # was previously selected but scrolled out of view.
            persistent_index = self._path_to_model_index.get(path_to_locate)
            if persistent_index and persistent_index.isValid():
                proxy_index = self.proxy_model.mapFromSource(
                    _model_index(persistent_index))
                if proxy_index.isValid():
                    self.thumbnail_view.scrollTo(
                        proxy_index, QAbstractItemView.EnsureVisible)
            self._pending_locate_path = None
            return

        # The image is not in the current view yet: scan its folder and
        # select it once the scan finishes.
        self._pending_locate_path = path_to_locate
        self.start_scan([folder_path], select_paths=[path_to_locate])

    def _maybe_locate_pending_path(self):
        """
        Retries the pending image selection after the model has been updated.

        This is invoked after the incremental model queue is flushed and once
        a scan finishes. If the pending path is still not present in the model,
        the remaining scan results are requested so that the thumbnail can
        eventually be located.
        """
        if not self._pending_locate_path:
            return

        if self.find_and_select_path(self._pending_locate_path):
            self._pending_locate_path = None
            return

        # The path is not loaded yet: request any remaining files so that the
        # thumbnail eventually appears in the model.
        last_index = getattr(self, "_scanner_last_index", 0)
        total_files = getattr(self, "_scanner_total_files", 0)
        if self.scanner is not None and last_index < total_files:
            self.scanner.load_images(last_index, total_files - last_index)

    def toggle_visibility(self):
        """Toggles the visibility of the main window, opening a viewer if needed."""
        if self.isVisible():
            # Find first thumbnail to ensure there are images and to auto-select
            first_thumb_idx = None
            for row in range(self.proxy_model.rowCount()):
                idx = self.proxy_model.index(row, 0)
                if self.proxy_model.data(idx, ITEM_TYPE_ROLE) == 'thumbnail':
                    first_thumb_idx = idx
                    break

            if not first_thumb_idx:
                return

            if not self.thumbnail_view.selectedIndexes():
                self.set_selection(first_thumb_idx)

            # If hiding and no viewers are open, open one for the selected image
            open_viewers = [w for w in QApplication.topLevelWidgets()
                            if isinstance(w, ImageViewer) and w.isVisible()]

            selected_image = next(
                (idx for idx in self.thumbnail_view.selectedIndexes()
                 if self.proxy_model.data(idx, ITEM_TYPE_ROLE) == 'thumbnail'),
                None)
            if not open_viewers and selected_image:
                self.open_viewer(selected_image)
                self.hide()
            elif open_viewers:
                self.hide()
        else:
            self.show()
            self.raise_()
            self.activateWindow()
            self.setFocus()

    def delete_current_image(self, permanent=False, paths=None):
        """Deletes the selected image(s), either to trash or permanently.

        Args:
            permanent (bool | None): Delete permanently; None uses the
                'default_delete_to_trash' setting.
            paths (list[str] | None): The images to delete instead of the
                selected ones.
        """
        if paths is None:
            paths = self.get_selected_paths()

        if not paths:
            return

        # Determine actual permanent status based on setting if not explicitly passed
        _permanent = permanent if permanent is not None \
            else not APP_CONFIG.get("default_delete_to_trash", True)

        if _permanent:
            confirm = QMessageBox(self)
            confirm.setIcon(QMessageBox.Warning)
            if len(paths) == 1:
                confirm.setText(i18nc("@info", "Do you want to permanently delete this image?"))
                confirm.setInformativeText(
                    i18nc("@info", "File: %1\n\nThis action CANNOT be undone.", os.path.basename(paths[0])))
            else:
                confirm.setText(i18ncp(
                    "@info", "Do you want to permanently delete %1 image?",
                    "Do you want to permanently delete %1 images?", len(paths)))
                confirm.setInformativeText(
                    i18nc("@info", "This action CANNOT be undone."))
            confirm.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            confirm.setDefaultButton(QMessageBox.No)
            if confirm.exec() != QMessageBox.Yes:
                return

        self.thumbnail_view.setUpdatesEnabled(False)
        try:
            names_left = _find_names_left(self, paths)
            deleted, errors = self._delete_files(paths, _permanent)
            self._forget_paths(deleted, names_left)
        finally:
            self.thumbnail_view.setUpdatesEnabled(True)
            self.rebuild_view()
        if errors:
            QMessageBox.critical(
                self, i18nc("@title:window", "System Error"),
                i18nc("@info", "Error trying to delete file:\n%1", "\n".join(errors)))

    def _delete_files(self, paths, permanent):
        """Delete several files at once, permanently or to the trash.

        Trashing runs one `gio trash` process per chunk of files instead of
        one per file, which dominated the time of a bulk delete.

        Args:
            paths (list[str]): The files to delete.
            permanent (bool): Delete permanently instead of trashing.

        Returns:
            tuple[list[str], list[str]]: The paths no longer on disk, and the
            error messages for the others.
        """
        for path in paths:
            self._mark_path_as_app_modified(path)
        errors = []
        if permanent:
            for path in paths:
                try:
                    os.remove(path)
                except OSError as error:
                    errors.append(str(error))
        else:
            for start in range(0, len(paths), _TRASH_CHUNK_SIZE):
                chunk = paths[start:start + _TRASH_CHUNK_SIZE]
                result = subprocess.run(["gio", "trash", "--", *chunk],
                                        capture_output=True, text=True)
                if result.returncode != 0 and result.stderr.strip():
                    errors.append(result.stderr.strip())
        deleted = [path for path in paths if not os.path.exists(path)]
        if len(deleted) < len(paths) and not errors:
            errors.extend(f"gio trash failed for {path}"
                          for path in paths if os.path.exists(path))
        # Mark again: the deletion events may arrive after the first marks.
        for path in deleted:
            self._mark_path_as_app_modified(path)
        return deleted, errors

    def delete_file_by_path(self, path, permanent=None, keep_ignored=False):
        """
        Deletes a file and updates the application state.
        Logic extracted from delete_current_image for reuse.

        Args:
            path (str): The path to the file to delete.
            permanent (bool, optional): If True, deletes permanently. If False,
                                        sends to trash. If None, uses the
                                        'default_delete_to_trash' setting.
                                        Defaults to None.
            keep_ignored (bool): Keep the ignored pairs of a file sent to the
                                 trash, in case it is restored.
        """
        _permanent = permanent if permanent is not None \
            else not APP_CONFIG.get("default_delete_to_trash", True)
        try:
            names_left = _find_names_left(self, [path])
            self._mark_path_as_app_modified(path)
            if _permanent:
                os.remove(path)
            else:
                # Use 'gio trash' for moving to trash can on Linux
                result = subprocess.run(["gio", "trash", path],
                                        capture_output=True, text=True)
                if result.returncode != 0 or os.path.exists(path):
                    raise OSError(result.stderr.strip()
                                  or f"gio trash failed for {path}")
            self._mark_path_as_app_modified(path)
            if keep_ignored and not _permanent:
                # The file goes on in the trash, like one with another name.
                names_left.setdefault(os.path.abspath(path), None)
            self._forget_path(path, names_left)
        except Exception as e:
            QMessageBox.critical(
                self, i18nc("@title:window", "System Error"), i18nc("@info", "Error trying to delete file:\n%1", e))

    def restore_trashed_file(self, path):
        """
        Moves a file the application trashed back to its original path.

        The file is added to the thumbnails like a newly created one. The
        file system watcher may ignore its arrival because the path was just
        marked as modified by the application, so it is queued directly.

        Args:
            path (str): The original path of the trashed file.

        Raises:
            OSError: When the file cannot be restored (see
                trash.restore_from_trash).
        """
        path = os.path.abspath(path)
        self._mark_path_as_app_modified(path)
        restore_from_trash(path)
        self._fs_created_queue.add(path)
        self._fs_created_timer.start()

    def _forget_path(self, path, names_left=None):
        """
        Removes every internal reference to a path without touching the disk.

        Used when a file is deleted or replaced from within the application:
        the open viewers, thumbnail model, caches and tracking sets are all
        updated so no stale entry remains.

        Args:
            path (str): The path being removed from the application state.
            names_left (Mapping[str, str | None] | None): See _forget_paths.
        """
        self._forget_paths([path], names_left)

    def _forget_paths(self, paths, names_left=None):
        """
        Removes every internal reference to several paths at once.

        Same as _forget_path, but each structure is updated in one pass for
        the whole set: the found list is filtered once, every viewer is
        refreshed once, and the model rows are removed per contiguous run
        instead of one removeRow() (which shifts every persistent index) per
        file.

        Args:
            paths (Iterable[str]): The paths being removed.
            names_left (Mapping[str, str | None] | None): Those whose file
                has another name (see _find_names_left).
        """
        paths = {os.path.abspath(path) for path in paths}
        if not paths:
            return

        # Pending moves first: a renamed file may be the one deleted.
        _flush_moved_files(self)
        # The faces recognized from these images can no longer be checked.
        remove_face_sources(paths)

        _forget_in_viewers(paths)

        rows = []
        for path in paths:
            p_idx = self._path_to_model_index.pop(path, None)
            if p_idx is not None and p_idx.isValid():
                rows.append(p_idx.row())
        # Remove from the bottom up so the pending row numbers stay valid.
        rows.sort(reverse=True)
        position = 0
        while position < len(rows):
            end = position + 1
            while end < len(rows) and rows[end] == rows[end - 1] - 1:
                end += 1
            self.thumbnail_model.removeRows(rows[end - 1], end - position)
            position = end

        # The files are already gone, so their identities come from the
        # thumbnail list (the caches look the others up by path).
        identities = _file_identities(self, paths)
        self.cache.forget_files(identities)
        if self.duplicate_cache:
            _forget_duplicate_data(
                self.duplicate_cache, identities, names_left or {})
        _clean_deleted_files(self, deleted=paths)
        for path in paths:
            self._known_paths.discard(path)
            # Also drops the path from the tag and name filter indexes.
            self.proxy_model.remove_from_cache(path)
        # Remove from found_items_data to ensure consistency
        self.found_items_data = [x for x in self.found_items_data
                                 if x[0] not in paths]
        _notify_region_browser(self, "notify_forget", paths)
        # _group_info_cache is keyed by grouping criterion, not by path: the
        # groups of the remaining images are still valid.
        self._visible_paths_cache = None

    def _on_deleted_files_cleaner_finished(self):
        """Release the thread and go on with the files that were waiting."""
        cleaner = self.deleted_files_cleaner
        self.deleted_files_cleaner = None
        if cleaner is not None:
            cleaner.deleteLater()
        _clean_deleted_files(self)

    def resolve_overwrite_target(self, source, target):
        """
        Computes the final file path for an overwrite operation.

        When the extensions differ, the final path keeps the source extension
        so the file content always matches its name. The old target file is
        always trashed before the move.

        Args:
            source (str): Path of the selected image.
            target (str): Path of the image being replaced.

        Returns:
            str: The final path the source will be renamed/copied to.

        Raises:
            ValueError: When source and target are the same path.
            FileExistsError: When the resolved path already exists and it is
                not the target itself.
        """
        source = os.path.abspath(source)
        target = os.path.abspath(target)
        if source == target:
            raise ValueError("Source and target must be different paths")

        src_ext = os.path.splitext(source)[1].lower()
        dst_ext = os.path.splitext(target)[1].lower()
        if src_ext == dst_ext:
            return target

        target_stem = os.path.splitext(os.path.basename(target))[0]
        final = os.path.join(os.path.dirname(target), target_stem + src_ext)
        if os.path.exists(final):
            raise FileExistsError(f"{final} already exists")
        return final

    def overwrite_image_file(self, source, target):
        """
        Renames the source image onto the target, replacing it.

        The target is sent to the trash first so it can be recovered. If the
        direct rename is impossible (cross-device move or any OSError),
        the source is copied over the target instead. The application state is
        updated consistently with the mode used.

        Args:
            source (str): Path of the selected image.
            target (str): Path of the image being replaced.

        Returns:
            str: "renamed" when the source replaced the target, "copied" when
            the overwrite fell back to a copy.

        Raises:
            OSError: When both the rename and the copy fail.
        """
        source = os.path.abspath(source)
        target = os.path.abspath(target)
        final = self.resolve_overwrite_target(source, target)

        # The replaced file always goes to the trash first so it can be
        # recovered; this also forgets it from the application state.
        self.delete_file_by_path(target, permanent=False)
        if os.path.exists(target):
            raise OSError(f"Could not trash {target}")

        self._mark_path_as_app_modified(source)
        self._mark_path_as_app_modified(final)

        try:
            os.replace(source, final)
            mode = "renamed"
        except OSError:
            # Cross-device or permission fallback: copy overwriting the target.
            try:
                shutil.copy2(source, final)
            except OSError:
                raise
            mode = "copied"
            self._paths_being_modified_by_app.discard(final)
            self.cache.invalidate_path(final)
            if self.duplicate_cache:
                self.duplicate_cache.remove_hash_for_path(final)
            self.on_fs_file_modified(final)

        if mode == "renamed":
            self.propagate_rename(source, final)

        return mode

    def undo_overwrite(self, source, target, final, mode):
        """
        Reverts overwrite_image_file.

        A renamed image gets its old name back (a copy is removed instead,
        since the source was kept), and the replaced image comes back from
        the trash.

        Args:
            source (str): Path of the image that replaced the other.
            target (str): Path of the replaced image, now in the trash.
            final (str): Path the source was renamed or copied to.
            mode (str): "renamed" or "copied", as returned by
                overwrite_image_file.

        Raises:
            OSError: When a file cannot be moved back; nothing changes if the
                renamed image cannot get its name back.
        """
        source = os.path.abspath(source)
        target = os.path.abspath(target)
        final = os.path.abspath(final)
        if mode == "renamed":
            if os.path.lexists(source):
                raise FileExistsError(source)
            if trash.find_trashed(target) is None:
                raise FileNotFoundError(target)
            self._mark_path_as_app_modified(final)
            self._mark_path_as_app_modified(source)
            os.rename(final, source)
            self.propagate_rename(final, source)
        else:
            if not os.path.exists(source):
                raise FileNotFoundError(source)
            if trash.find_trashed(target) is None:
                raise FileNotFoundError(target)
            self._mark_path_as_app_modified(final)
            os.remove(final)
            self._forget_path(final)
        self.restore_trashed_file(target)

    def move_current_image(self):
        """Moves the selected image(s) to another directory."""
        paths = self.get_selected_paths()
        if not paths:
            return

        # Use the directory of the first image as start point for the dialog
        start_dir = os.path.dirname(paths[0])
        target_dir = QFileDialog.getExistingDirectory(
            self, i18nc("@title:window", "Move to..."), start_dir)

        if not target_dir:
            return

        moved_count = 0
        self.thumbnail_view.setUpdatesEnabled(False)
        try:
            for path in paths:
                new_path = os.path.join(target_dir, os.path.basename(path))
                replaces = os.path.exists(new_path)
                if replaces and os.path.samefile(path, new_path):
                    continue  # It is already there.
                if replaces:
                    reply = QMessageBox.question(
                        self, i18nc("@title:window", "Confirm Overwrite"),
                        i18nc("@info", "File already exists in destination:\n%1\n\nDo you want to overwrite it?", new_path),
                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                    if reply != QMessageBox.Yes:
                        continue
                names_left = \
                    _find_names_left(self, [new_path]) if replaces else {}

                self._mark_path_as_app_modified(path)
                self._mark_path_as_app_modified(new_path)

                try:
                    shutil.move(path, new_path)
                    moved_count += 1
                    if replaces:
                        self._forget_path(new_path, names_left)
                    if _is_in_view(self, new_path):
                        self.propagate_rename(path, new_path, defer=True)
                        continue
                    _queue_moved_file(self, path, new_path)
                    _notify_region_browser(
                        self, "notify_rename", path, new_path)

                    _forget_in_viewers([path])

                    # Remove from model using persistent index for efficiency
                    if path in self._path_to_model_index:
                        p_idx = self._path_to_model_index[path]
                        if p_idx.isValid():
                            self.thumbnail_model.removeRow(p_idx.row())
                        del self._path_to_model_index[path]

                    # Update internal data structures
                    self.found_items_data = [x for x in self.found_items_data
                                             if x[0] != path]
                    self._known_paths.discard(path)
                    self.proxy_model.remove_from_cache(path)
                    self._visible_paths_cache = None
                except Exception as e:
                    QMessageBox.critical(
                        self, i18nc("@title:window", "Error"), i18nc("@info", "Could not move file: %1", e))
                    break
        except Exception as e:
            QMessageBox.critical(self, i18nc("@title:window", "Error"), i18nc("@info", "Could not move file: %1", e))
        finally:
            _flush_moved_files(self)
            self.thumbnail_view.setUpdatesEnabled(True)
            self.rebuild_view()
            if moved_count > 0:
                self.status_lbl.setText(i18nc("@info:status", "Moved to %1", target_dir))

    def copy_current_image(self):
        """Copies the selected image(s) to another directory."""
        paths = self.get_selected_paths()
        if not paths:
            return

        start_dir = os.path.dirname(paths[0])
        target_dir = QFileDialog.getExistingDirectory(
            self, i18nc("@title:window", "Copy to..."), start_dir)

        if not target_dir:
            return

        copied_count = 0
        for path in paths:
            new_path = os.path.join(target_dir, os.path.basename(path))
            if os.path.exists(new_path):
                reply = QMessageBox.question(
                    self, i18nc("@title:window", "Confirm Overwrite"),
                    i18nc("@info", "File already exists in destination:\n%1\n\nDo you want to overwrite it?", new_path),
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if reply != QMessageBox.Yes:
                    continue

            try:
                shutil.copy2(path, new_path)
                copied_count += 1
            except Exception as e:
                QMessageBox.critical(
                    self, i18nc("@title:window", "Error"), i18nc("@info", "Could not copy file: %1", e))
                break

        if copied_count > 0:
            self.status_lbl.setText(i18nc("@info:status", "Copied to %1", target_dir))

    def _can_modify_image(self, path):
        """Only modify known, single-frame formats with a matching Qt writer."""
        formats = {
            ".jpg": ("JPEG", b"jpeg"), ".jpeg": ("JPEG", b"jpeg"),
            ".png": ("PNG", b"png"), ".bmp": ("BMP", b"bmp"),
            ".tif": ("TIFF", b"tiff"), ".tiff": ("TIFF", b"tiff"),
        }
        extension = os.path.splitext(path)[1].lower()
        if extension in RAW_IMAGE_EXTENSIONS or extension not in formats:
            return False
        expected_format, writer_format = formats[extension]
        if writer_format not in {bytes(fmt).lower()
                                 for fmt in QImageWriter.supportedImageFormats()}:
            return False
        if expected_format == "JPEG":
            if not shutil.which("exiftool"):
                return False
        else:
            try:
                import exiv2  # noqa: F401
            except ImportError:
                return False
        try:
            if os.stat(path).st_nlink != 1:
                return False
            with Image.open(path) as image:
                if image.format != expected_format or getattr(image, "n_frames", 1) != 1:
                    return False
                if expected_format != "JPEG" and image.mode not in (
                        "1", "L", "LA", "P", "RGB", "RGBA"):
                    return False
                if expected_format == "PNG":
                    with open(path, "rb") as file:
                        header = file.read(25)
                        if len(header) < 25 or header[24] > 8:
                            return False
                if expected_format == "TIFF":
                    bits = image.tag_v2.get(258, (1,))
                    bits = (bits,) if isinstance(bits, int) else bits
                    sample_format = image.tag_v2.get(339, (1,))
                    sample_format = ((sample_format,) if isinstance(sample_format, int)
                                     else sample_format)
                    if any(bit > 8 for bit in bits) or \
                            any(value != 1 for value in sample_format):
                        return False
                orientation = image.getexif().get(274)
                if orientation is not None and (
                        not isinstance(orientation, int) or orientation not in range(1, 9)):
                    return False
            with Image.open(path) as image:
                image.verify()
            reader = QImageReader(path)
            return reader.canRead()
        except (OSError, ValueError, TypeError, SyntaxError, RuntimeError,
                OverflowError, Image.DecompressionBombError):
            return False

    def _modify_image_safely(self, path, transform, orientation_map):
        """Prepare and validate the edit on a temporary copy before replacement."""
        source = os.path.realpath(path)
        original_stat = os.stat(source)
        if original_stat.st_nlink != 1 or not self._can_modify_image(path):
            raise OSError("The original file is not safe to modify")
        extension = os.path.splitext(path)[1].lower()
        fd, temporary = tempfile.mkstemp(
            prefix=".bagheera-edit-", suffix=extension, dir=os.path.dirname(source))
        os.close(fd)
        try:
            shutil.copy2(source, temporary)
            reader = QImageReader(temporary)
            reader.setAutoTransform(True)
            apply_orientation = None
            if extension == ".png" and \
                    reader.transformation() == QImageIOHandler.TransformationNone:
                with Image.open(temporary) as image:
                    apply_orientation = image.getexif().get(274)
            original = reader.read()
            if original.isNull():
                raise OSError(reader.errorString())
            with Image.open(temporary) as image:
                icc_profile = image.info.get("icc_profile")
            if apply_orientation is not None:
                original = _apply_exif_orientation(original, apply_orientation)
            components = (transform.m11(), transform.m12(),
                          transform.m21(), transform.m22())
            right_angle = all(abs(value - round(value)) < 1e-10
                              for value in components)
            transformed = original.transformed(
                transform, Qt.FastTransformation if right_angle
                else Qt.SmoothTransformation)
            if transformed.isNull():
                raise OSError("Image transformation failed")

            # The regions are relative to the image as it is shown. In the
            # file they depend on its orientation, so they are read before
            # changing it.
            regions = XmpManager.load_regions(temporary) if right_angle else []
            if apply_orientation is not None:
                regions = [shown_region(region, apply_orientation)
                           for region in regions]

            soft_edit = False
            if extension in (".jpg", ".jpeg"):
                if not orientation_map:
                    raise ValueError("JPEG rotation requires a multiple of 90 degrees")
                # Qt shows the image with the one of EXIF or, when it is missing,
                # with the one of its thumbnail, but never with the one of XMP.
                # With -f a missing one is written as "-".
                result = subprocess.run(
                    ["exiftool", "-IFD0:Orientation", "-IFD1:Orientation",
                     "-n", "-s3", "-f", temporary],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                    check=True)
                value, thumbnail_value = result.stdout.split()
                if value == "-":
                    value = thumbnail_value
                orientation = 1 if value == "-" else int(value)
                if orientation not in orientation_map:
                    raise ValueError(f"Invalid EXIF orientation: {value}")
                # Without a group, it also changes the one of XMP if there is one.
                changes = [f"-Orientation={orientation_map[orientation]}"]
                if thumbnail_value in map(str, orientation_map):
                    changes.append("-IFD1:Orientation="
                                   f"{orientation_map[int(thumbnail_value)]}")
                subprocess.run(
                    ["exiftool", "-P", *changes, "-n",
                     "-overwrite_original_in_place", temporary],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    text=True, check=True)
                soft_edit = True

            if not soft_edit:
                try:
                    import exiv2
                except ImportError as exc:
                    raise OSError("exiv2 is required to preserve image metadata") from exc

                metadata = open_metadata(temporary, exiv2, need_xmp=True)
                exif = metadata.exifData()
                iptc = metadata.iptcData()
                xmp = metadata.xmpData()
                if not transformed.save(temporary):
                    raise OSError("Image encoder could not save the modified image")

                if len(exif) or len(iptc) or len(xmp):
                    output = open_metadata(temporary, exiv2)
                    if len(exif):
                        output.setExifData(exif)
                    if len(iptc):
                        output.setIptcData(iptc)
                    if len(xmp):
                        output.setXmpData(xmp)
                    describe_turned_pixels(
                        output, transformed.width(), transformed.height())
                    save_metadata(output)

            if regions:
                regions = [transform_region(region, transform)
                           for region in regions]
                XmpManager.write_regions(temporary, regions)

            with Image.open(temporary) as image:
                if getattr(image, "n_frames", 1) != 1:
                    raise OSError("Modified image has multiple frames")
                if image.info.get("icc_profile") != icc_profile:
                    raise OSError("Image color profile could not be preserved")
            with Image.open(temporary) as image:
                image.verify()
            check = QImageReader(temporary)
            check.setAutoTransform(True)
            result = check.read()
            if result.isNull() or result.size() != transformed.size():
                raise OSError("Modified image could not be verified")
            if result != transformed:
                raise OSError("Modified image pixels could not be verified")
            if os.stat(temporary).st_uid != original_stat.st_uid or \
                    os.stat(temporary).st_gid != original_stat.st_gid:
                os.chown(temporary, original_stat.st_uid, original_stat.st_gid)
            shutil.copystat(source, temporary)
            os.utime(temporary, ns=(
                original_stat.st_atime_ns,
                original_stat.st_mtime_ns + TURNED_MTIME_STEP_NS))
            for name in os.listxattr(source):
                if os.getxattr(source, name) != os.getxattr(temporary, name):
                    raise OSError(f"File attribute could not be preserved: {name}")
            # It is still the same photo for the user who ignored its pairs.
            state = FileState.of(original_stat)
            pairs = ignored_pairs_of(path, state)
            digests = ([file_digest(source), file_digest(temporary)]
                       if pairs else [])
            current_stat = os.stat(source)
            if os.path.realpath(path) != source or current_stat.st_nlink != 1 or \
                    (current_stat.st_dev, current_stat.st_ino, current_stat.st_size,
                     current_stat.st_mtime_ns, current_stat.st_ctime_ns) != (
                     original_stat.st_dev, original_stat.st_ino, original_stat.st_size,
                     original_stat.st_mtime_ns, original_stat.st_ctime_ns):
                raise OSError("The original file changed during modification")
            self._mark_path_as_app_modified(path)
            os.replace(temporary, source)
            if pairs:
                keep_ignored_pairs(FileRewrite(
                    path, state, digests[0], FileState.of(os.stat(source)),
                    digests[1]), pairs)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        if regions:
            notify_regions_saved(path, regions)

    def rotate_current_image(self, degrees):
        """Rotates the selected image, attempting soft rotation via exiftool first."""
        norm_degrees = degrees % 360
        if norm_degrees == 0:
            return

        orientations = {
            90: {1: 6, 2: 7, 3: 8, 4: 5, 5: 2, 6: 3, 7: 4, 8: 1},
            180: {1: 3, 2: 4, 3: 1, 4: 2, 5: 7, 6: 8, 7: 5, 8: 6},
            270: {1: 8, 2: 5, 3: 6, 4: 7, 5: 4, 6: 1, 7: 2, 8: 3},
        }
        _transform_selected_image(self, QTransform().rotate(degrees),
                                  orientations.get(norm_degrees))

    def flip_current_image(self, horizontal: bool = True):
        """Flips the selected image horizontally or vertically, attempting soft flip via exiftool first."""
        orientations = (
            {1: 2, 2: 1, 3: 4, 4: 3, 5: 6, 6: 5, 7: 8, 8: 7}
            if horizontal else
            {1: 4, 2: 3, 3: 2, 4: 1, 5: 8, 6: 7, 7: 6, 8: 5})
        _transform_selected_image(
            self, QTransform().scale(-1 if horizontal else 1,
                                     1 if horizontal else -1), orientations)

    def start_scan(self, paths, sync_viewer=False, active_viewer=None,
                   select_paths=None, scan_max_level=None,
                   allow_directory_navigation=True):
        """
        Starts a new background scan for images.

        Args:
            paths (list): A list of file paths or directories to scan.
            sync_viewer (bool): If True, avoids clearing the grid.
            active_viewer (ImageViewer): A viewer to sync with the scan results.
            select_paths (list): A list of paths to select automatically.
            scan_max_level (Integer): Custom scan_max_level
        """
        if getattr(self, "_is_shutting_down", False):
            # The shutdown has already waited for the threads: destroying a
            # new one at exit, still running, would abort the process.
            return
        self.is_cleaning = True
        self._suppress_updates = True
        if self.scanner:
            # Not waited for: it may be listing a folder of a slow mount.
            # Its results are ignored (see scan_generation below).
            _request_thread_stop(self.scanner)
            self._retire_thread(self.scanner)
        if self.thumbnail_generator and self.thumbnail_generator.isRunning():
            # Not waited for: its results are ignored (see
            # _thumbnail_generation below) and it ends on its own.
            self.thumbnail_generator.stop(timeout_ms=0)
        self._scan_generation += 1
        scan_generation = self._scan_generation
        self._thumbnail_generation += 1

        # Reset state for the new scan
        self._is_loading_all = True
        self._scan_force_thumbnail_refresh = self._force_thumbnail_refresh
        self.delegate.clear_folder_images()
        self.update_load_all_button_state()

        # Clear the model if not syncing with an existing viewer
        if not sync_viewer:
            self._reset_extension_filter_list()
            self._set_thumbnail_model()
            self.found_items_data = []
            self._visible_paths_cache = None
            self._path_to_model_index.clear()
            self._known_paths.clear()
            self._group_info_cache.clear()
            self._date_group_memo = {}
            self._model_update_queue.clear()
            self._model_update_timer.stop()
            self.fs_watcher.clear_paths()

        # Stop any pending hide action from previous scan
        self.hide_progress_timer.stop()

        # Hide load buttons during scan
        self.btn_load_more.hide()
        self.btn_load_all.hide()
        self.progress_bar.setValue(0)
        self.progress_bar.setCustomColor(None)
        self.progress_bar.show()

        self.is_cleaning = False
        effective_scan_max_level = scan_max_level
        configured_scan_max_level = APP_CONFIG.get(
            "scan_max_level", SCANNER_SETTINGS_DEFAULTS["scan_max_level"])
        if effective_scan_max_level is None:
            effective_scan_max_level = configured_scan_max_level
        directory_root = None
        if allow_directory_navigation and not self._scan_all and \
           configured_scan_max_level == 0 and effective_scan_max_level == 0:
            for path in paths:
                local_path = path
                if local_path.startswith(("file://", "file:/")):
                    local_path = QUrl(local_path).toLocalFile() or \
                        local_path.split(":/", 1)[-1]
                local_path = os.path.abspath(os.path.expanduser(local_path))
                if os.path.isdir(local_path):
                    directory_root = local_path
                    break
                if os.path.isfile(local_path):
                    directory_root = os.path.dirname(local_path)
                    break

        navigation_root = directory_root if \
            self.view_mode_combo.currentIndex() == 0 else None
        self._directory_navigation_source_root = directory_root
        self._directory_navigation_root = navigation_root
        self._directory_navigation_paths = []
        self.scanner = ImageScanner(self.cache, paths, is_file_list=self._scan_all,
                                    thread_pool_manager=self.thread_pool_manager,
                                    viewers=self.viewers,  # Line 1071
                                    force_thumbnail_refresh=self._force_thumbnail_refresh,
                                    target_sizes=[],
                                    scan_max_level=scan_max_level,
                                    directory_navigation=(
                                        navigation_root is not None))
        if self._is_loading_all:
            self.scanner.set_auto_load(True)
        self._is_loading = True
        self._search_error = None
        search_failed = getattr(self.scanner, "search_failed", None)
        if search_failed is not None:
            search_failed.connect(
                lambda message: self._on_search_failed(message)
                if self._scan_generation == scan_generation else None)
        self.scanner.images_found.connect(
            lambda batch: self.collect_found_images(batch)
            if self._scan_generation == scan_generation else None)
        self.scanner.directories_found.connect(
            lambda root, dirs: self._on_directories_found(root, dirs)
            if self._scan_generation == scan_generation else None)

        # Add directories to file system watcher
        watch_recursively = configured_scan_max_level != 0
        if navigation_root is not None:
            # The events must have the paths that the scan gives.
            folders = [os.path.realpath(navigation_root)]
        else:
            folders = [os.path.abspath(os.path.expanduser(p)) for p in paths]
        self._scanned_folders = [p for p in folders if os.path.isdir(p)]
        self._scanned_levels = effective_scan_max_level
        for folder in self._scanned_folders:
            self.fs_watcher.add_path(folder, recursive=watch_recursively)
        self.viewers_watcher.schedule_update()

        self.scanner.progress_percent.connect(
            lambda value: self.update_progress_bar(value)
            if self._scan_generation == scan_generation else None)
        self.scanner.progress_msg.connect(
            lambda message: self.status_lbl.setText(message)
            if self._scan_generation == scan_generation else None)
        self.scanner.more_files_available.connect(
            lambda index, total: self.more_files_available(index, total)
            if self._scan_generation == scan_generation else None)
        self.scanner.finished_scan.connect(
            lambda n: self._on_scan_finished(n, select_paths)
            if self._scan_generation == scan_generation else None)
        self.scanner.start()
        self._scan_all = False
        self._force_thumbnail_refresh = False  # Reset the flag after starting scan

    def _on_directories_found(self, root, directories):
        """Store directory rows for the current Flat-mode navigation scan."""
        self._directory_navigation_root = root
        self._directory_navigation_paths = directories

    def _insert_navigation_items(self):
        """Add the parent and child directory rows to the source model."""
        if not hasattr(self, "thumbnail_model"):
            return
        for row in reversed(range(self.thumbnail_model.rowCount())):
            item = self.thumbnail_model.item(row)
            if item and item.data(ITEM_TYPE_ROLE) in (
                    "directory", "parent_directory"):
                self.thumbnail_model.removeRow(row)
        self._navigation_row_count = 0

        root = self._directory_navigation_root
        if not root:
            return

        # Created again on every rebuild_view, which a change of the sort
        # order triggers: their keys always follow the current order.
        descending = _sort_descending(self)
        root = os.path.abspath(root)
        parent = os.path.dirname(os.path.normpath(root))
        if parent != root:
            parent_item = QStandardItem("..")
            parent_item.setEditable(False)
            parent_item.setData("parent_directory", ITEM_TYPE_ROLE)
            parent_item.setData(parent, PATH_ROLE)
            parent_item.setData(os.path.basename(parent) or parent, DIR_ROLE)
            try:
                parent_item.setData(os.stat(parent).st_mtime, MTIME_ROLE)
            except OSError:
                parent_item.setData(0, MTIME_ROLE)
            _set_navigation_sort_keys(
                parent_item, "parent_directory", "..",
                parent_item.data(MTIME_ROLE), descending)
            parent_item.setToolTip(parent)
            self.thumbnail_model.appendRow(parent_item)
            self._navigation_row_count += 1

        for path in self._directory_navigation_paths:
            name = os.path.basename(path.rstrip(os.sep)) or path
            item = QStandardItem(name)
            item.setEditable(False)
            item.setData("directory", ITEM_TYPE_ROLE)
            item.setData(path, PATH_ROLE)
            item.setData(os.path.dirname(path), DIR_ROLE)
            try:
                item.setData(os.stat(path).st_mtime, MTIME_ROLE)
            except OSError:
                item.setData(0, MTIME_ROLE)
            _set_navigation_sort_keys(
                item, "directory", name, item.data(MTIME_ROLE), descending)
            item.setToolTip(path)
            self.thumbnail_model.appendRow(item)
            self._navigation_row_count += 1

    def _select_navigation_folder(self, paths):
        """Select the first subfolder row whose path is in paths.

        Nothing is done if there is a selection: the images of paths, or what
        the user selected during the scan.

        Args:
            paths (list): The paths to look for.
        """
        if self.thumbnail_view.selectionModel().hasSelection():
            return
        # The folders come before the images, and grouped views hide them.
        for row in range(self.proxy_model.rowCount()):
            index = self.proxy_model.index(row, 0)
            item_type = index.data(ITEM_TYPE_ROLE)
            if item_type == "directory":
                if index.data(PATH_ROLE) in paths:
                    self.set_selection(index)
                    return
            elif item_type != "parent_directory":
                return

    def _on_search_failed(self, message):
        """Show why a search could not be run (a syntax error, NOT in the
        part of the query sent to Baloo...). The scan still finishes, with
        no images; _on_scan_finished keeps the error in the status bar."""
        self._search_error = message
        box = QMessageBox(
            QMessageBox.Icon.Warning,
            i18nc("@title:window", "Search Error"),
            i18nc("@info", "The search could not be run:\n\n%1", message),
            QMessageBox.StandardButton.Ok, self)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        # Not blocking: the scan goes on to finish while it is shown.
        box.open()

    def _on_scan_finished(self, n, select_paths=None):
        """Slot for when the image scanner has finished."""
        self._suppress_updates = False
        self._is_loading = False
        self._scanner_last_index = n
        self._scanner_total_files = n

        self.btn_load_more.hide()
        self.btn_load_all.hide()

        search_error = getattr(self, "_search_error", None)
        # Turn green to indicate success (red after a search error) and hide
        # after 2 seconds
        self.progress_bar.setValue(100)
        self.progress_bar.setCustomColor(
            QColor("#e74c3c" if search_error else "#2ecc71"))
        self.hide_progress_timer.start(2000)

        if search_error:
            self.status_lbl.setText(
                i18nc("@info:status", "Search error: %1", search_error))
        else:
            _show_loaded_message(
                self, i18nc("@info:status", "Done: %1 images", n))
        self.setFocus()
        self._scan_all = False

        # Reset 'load all' state
        self._is_loading_all = False
        self.update_load_all_button_state()

        # Update dock widgets if visible
        if self.main_dock.isVisible():
            self.update_tag_list()
            if self.tag_edit_widget.isVisible():
                self.update_tag_edit_widget()
        self._prune_pending_filters()

        # Select a specific path if requested (e.g., after layout restore)
        if select_paths:
            self.restore_selection(select_paths)

        # Final rebuild to ensure all items are correctly placed
        if self.rebuild_timer.isActive():
            self.rebuild_timer.stop()
        self.rebuild_view()

        # The rebuild creates the folder rows again: select them after it.
        if select_paths:
            self._select_navigation_folder(select_paths)

        self.generate_missing_thumbnails(
            self._current_thumb_tier,
            force_thumbnail_refresh=self._scan_force_thumbnail_refresh)

        # Retry locating a path requested by the location dialogs.
        self._maybe_locate_pending_path()
        map_widget = self._sidebar_content.get(self.maps_tab)
        if map_widget is not None:
            map_widget.initialize_if_ready()

    def more_files_available(self, i, count):
        """Slot for when a batch of images has been loaded, with more available."""
        self._scanner_last_index = i
        self._scanner_total_files = count
        self._is_loading = False
        has_more = i < count
        self.btn_load_all.setVisible(has_more)
        if not self._is_loading_all:
            map_widget = self._sidebar_content.get(self.maps_tab)
            if map_widget is not None:
                map_widget.initialize_if_ready()

    def request_more_images(self, amount):
        """Requests the scanner to load a specific number of additional images."""
        if self._is_loading:
            return
        if self._scanner_last_index >= self._scanner_total_files:
            return
        self._is_loading = True
        self.scanner.load_images(self._scanner_last_index, amount)

    def _incremental_add_to_model(self, batch):
        """Appends new items directly to the model without full rebuild."""
        self._visible_paths_cache = None
        new_items = []
        for item in batch:
            path, qi, mtime, tags, rating, inode, dev = item
            new_item = self._create_thumbnail_item(
                path, qi, mtime, os.path.dirname(path),
                tags, rating, inode, dev)
            new_items.append(new_item)

        if new_items:
            # Disable updates briefly to prevent flickering during insertion
            self.thumbnail_view.setUpdatesEnabled(False)
            self._insert_model_rows(self.thumbnail_model.rowCount(), new_items)
            self.thumbnail_view.setUpdatesEnabled(True)

    def _insert_model_rows(self, row, items):
        """Insert items as consecutive rows of the thumbnail model at once.

        One insertion sends a single rowsInserted signal, so the proxy model
        filters the block in one pass instead of once per row. Thumbnail rows
        are registered in _path_to_model_index (see _RowRef).

        Args:
            row (int): Model row of the first item; past the end appends.
            items (list[QStandardItem]): The items to insert, in order.
        """
        if not items:
            return
        root = self.thumbnail_model.invisibleRootItem()
        if row >= self.thumbnail_model.rowCount():
            row = self.thumbnail_model.rowCount()
            root.appendRows(items)
        else:
            root.insertRows(row, items)
        for item in items:
            if item.data(ITEM_TYPE_ROLE) == 'thumbnail':
                self._path_to_model_index[item.data(PATH_ROLE)] = _RowRef(item)

    def collect_found_images(self, batch) -> None:
        """Collects a batch of found image data and triggers a view rebuild.

        This method adds new data to an internal list and then starts a timer
        to rebuild the view in a debounced manner, improving UI responsiveness
        during a scan.

        Args:
            batch (list): A list of tuples, where each tuple contains the data
                          for one found image (path, QImage, mtime, tags, rating).
        """
        # Add to the data collection, avoiding duplicates
        unique_batch = []
        is_first_batch = len(self.found_items_data) == 0

        for item in batch:
            path = item[0]
            if path not in self._known_paths:
                self._known_paths.add(path)
                # Store the QImage provided by the scanner for the initial model update.
                unique_batch.append(item)

                # Update proxy filter cache incrementally as data arrives
                self.proxy_model.add_to_cache(item[0], item[3])

        if unique_batch:
            self.found_items_data.extend(unique_batch)
            # The new paths are already known: a stale visible list would
            # make them look filtered out and move open viewers away from
            # their image (see update_viewers_filter).
            self._visible_paths_cache = None
            self._update_extension_filter_list(
                item[0] for item in unique_batch)

            if is_first_batch:
                self._suppress_updates = False

            # Adjust rebuild timer interval based on total items to ensure UI
            # responsiveness.
            # Processing large lists takes time, so we update less frequently as the
            # list grows.
            total_count = len(self.found_items_data)
            if total_count < 2000:
                self.rebuild_timer.setInterval(150)
            elif total_count < 10000:
                self.rebuild_timer.setInterval(500)
            else:
                self.rebuild_timer.setInterval(1000)

            # Optimization: If scanning and in Flat view, just append to model
            # This avoids O(N) rebuilds/sorting during load
            is_flat_view = (self.view_mode_combo.currentIndex() == 0)

            # For the very first batch, rebuild immediately to give instant feedback.
            if is_first_batch:
                self.rebuild_view()
                self.rebuild_timer.start()
            elif is_flat_view:
                # Buffer updates to avoid freezing the UI with thousands of signals
                self._model_update_queue.extend(unique_batch)
                if not self._model_update_timer.isActive():
                    self._model_update_timer.start()
            # For grouped views or subsequent batches, debounce to avoid freezing.
            elif not self.rebuild_timer.isActive():
                self.rebuild_timer.start()

    def _update_internal_data(self, path, qi=None, mtime=None, tags=None, rating=None,
                              inode=None, dev=None):
        """Updates the internal data list to match model changes."""
        i = _find_item_data_index(self, path)
        if i is not None:
            item_data = self.found_items_data[i]
            # tuple: (path, qi, mtime, tags, rating, inode, dev)
            # curr_qi = item_data[1]
            curr_mtime = item_data[2]
            curr_tags = item_data[3]
            curr_rating = item_data[4]
            # Preserve inode and dev if available (indices 5 and 6)
            curr_inode = item_data[5] if len(item_data) > 5 else None
            curr_dev = item_data[6] if len(item_data) > 6 else None

            new_qi = qi if qi is not None else item_data[1]  # Preserve existing qi if not explicitly provided
            new_mtime = mtime if mtime is not None else curr_mtime
            new_tags = tags if tags is not None else curr_tags
            new_rating = rating if rating is not None else curr_rating
            new_inode = inode if inode is not None else curr_inode
            new_dev = dev if dev is not None else curr_dev

            self.found_items_data[i] = (path, new_qi, new_mtime,
                                        new_tags, new_rating, new_inode, new_dev)
            if tags is not None and tags != curr_tags:
                # Regions store short names resolved against the file tags.
                _notify_region_browser(self, "notify_tags_changed", [path])

    @staticmethod
    def _is_model_item_needed(item, target_paths, target_headers):
        """Return whether a model row is still part of the rebuilt structure.

        Args:
            item (QStandardItem | None): The model item; None counts as needed
                so that callers never remove a row they cannot inspect.
            target_paths (set[str]): Paths of the thumbnails to keep.
            target_headers (set[str]): Group names of the headers to keep.
        """
        if item is None:
            return True
        if item.data(ITEM_TYPE_ROLE) == 'thumbnail':
            return item.data(PATH_ROLE) in target_paths
        return item.data(GROUP_NAME_ROLE) in target_headers

    def _match_item(self, target, item):
        """Checks if a data target matches a model item."""
        if item is None:
            return False

        # Check for Header match
        # target format: ('HEADER', (key, header_text, count))
        if isinstance(target, tuple) and len(target) == 2 and target[0] == 'HEADER':
            target_group_name = target[1][0]
            return (item.data(ITEM_TYPE_ROLE) == 'header' and
                    item.data(GROUP_NAME_ROLE) == target_group_name)

        # Check for Thumbnail match
        # target format: (path, qi, mtime, tags, rating, inode, dev)
        # Target tuple length is now 7
        if item.data(ITEM_TYPE_ROLE) == 'thumbnail' and len(target) >= 5:
            return item.data(PATH_ROLE) == target[0]

        return False

    def _get_group_info(self, path, mtime, rating, tags=None):
        """Calculates the grouping key and display name for a file with optimized
        caching."""
        # Determine resolution criteria for shared caching across all files in same
        # group
        if self.proxy_model.group_by_tags:
            crit = self._tag_group_criteria(tags)
            mode = 'T'
        elif self.proxy_model.group_by_folder:
            crit = os.path.dirname(path)
            mode = 'F'
        elif self.proxy_model.group_by_rating:
            crit = (rating + 1) // 2 if rating is not None else 0
            mode = 'R'
        else:
            if self.proxy_model.group_by_day:
                mode = 'D'
            elif self.proxy_model.group_by_week:
                mode = 'W'
            elif self.proxy_model.group_by_month:
                mode = 'M'
            elif self.proxy_model.group_by_year:
                mode = 'Y'
            else:
                return (None, None)
            # The filter asks for the group of every row on every pass while
            # groups are collapsed: remember the result of each timestamp
            # instead of converting the date again each time.
            stamp = int(mtime) if mtime else 0
            memo = getattr(self, "_date_group_memo", None)
            if memo is None or len(memo) > _DATE_GROUP_MEMO_MAX:
                memo = self._date_group_memo = {}
            res = memo.get((mode, stamp))
            if res is not None:
                return res
            # Date modes: use datetime object parts as hashable criteria
            dt = datetime.fromtimestamp(stamp)
            if mode == 'D':
                crit = (dt.year, dt.month, dt.day)
            elif mode == 'W':
                crit = (dt.isocalendar().year, int(dt.strftime("%G%V")))
            elif mode == 'M':
                crit = (dt.year, dt.month)
            else:
                crit = dt.year

        # Shared cache by criteria ensures expensive formatting happens only once per
        # group
        shared_key = (crit, mode)
        if shared_key in self._group_info_cache:
            res = self._group_info_cache[shared_key]
            if mode in 'DWMY':
                self._date_group_memo[(mode, stamp)] = res
            return res

        # Perform actual calculation
        if mode == 'F':
            res = (crit, crit)
        elif mode == 'T':
            res = self._tag_group_info(crit)
        elif mode == 'R':
            res = (str(crit), i18ncp("@label", "%1 Star", "%1 Stars", crit))
        else:
            if mode == 'D':
                sk = dn = dt.strftime("%Y-%m-%d")
            elif mode == 'W':
                sk = dt.strftime("%G-%V")
                dn = i18nc("@label", "%1 - Week %2", dt.strftime("%G"), dt.strftime("%V"))
            elif mode == 'M':
                sk = dt.strftime("%Y-%m")
                dn = f"{month_names()[dt.month - 1]} {dt.year}"
            else:  # Year
                sk = dn = dt.strftime("%Y")
            res = (sk, dn)
            self._date_group_memo[(mode, stamp)] = res

        self._group_info_cache[shared_key] = res
        return res

    def _tag_group_criteria(self, tags):
        """Return the deepest region tags of a file for the active tag mode."""
        roots = self.proxy_model.group_tag_roots
        key = (roots, tuple(tags) if tags else ())
        crit = self._tag_group_cache.get(key)
        if crit is None:
            crit = deepest_region_tags(key[1], roots)
            self._tag_group_cache[key] = crit
        return crit

    @staticmethod
    def _tag_group_info(crit):
        """Return the (sort key, display name) of a tag combination group.

        Combinations are ordered alphabetically, ignoring case, and the
        unclassified group always goes last.
        """
        if not crit:
            return (TAG_GROUP_UNCLASSIFIED_KEY,
                    i18nc("@label", "Unclassified"))
        sort_key = "\x00".join(f"{tag.casefold()}\x01{tag}" for tag in crit)
        return (sort_key, TAG_GROUP_SEPARATOR.join(crit))

    def _apply_group_mode(self, index):
        """Set the proxy grouping flags for a view mode combo index."""
        proxy = self.proxy_model
        proxy.group_by_folder = (index == 1)
        proxy.group_by_day = (index == 2)
        proxy.group_by_week = (index == 3)
        proxy.group_by_month = (index == 4)
        proxy.group_by_year = (index == 5)
        proxy.group_by_rating = (index == 6)
        mode = self.view_mode_combo.itemData(index)
        custom_root = tag_group_mode_root(mode)
        if custom_root is not None:
            # The chosen tag acts as the only root of a region type.
            proxy.group_by_tags = mode
            proxy.group_tag_roots = (custom_root,)
            return
        tag_key = VIEW_MODE_TAG_KEYS.get(mode)
        proxy.group_by_tags = tag_key
        proxy.group_tag_roots = (tuple(get_region_roots(tag_key))
                                 if tag_key else ())

    def _find_sorted_index_in_data(self, new_item_data):
        """Finds the correct index to insert an item to keep found_items_data sorted."""
        mode = self.sort_combo.currentData()
        rev = mode.endswith("_desc")
        sort_by_name = mode.startswith("name_")

        def get_key(item):
            # item structure: (path, qi, mtime, tags, rating, inode, dev)
            path, _, mtime, _, _, _, _ = item
            if sort_by_name:
                return os.path.basename(path).lower()
            return mtime if mtime is not None else 0

        target_key = get_key(new_item_data)

        # Binary search for the insertion point (O(log N))
        lo = 0
        hi = len(self.found_items_data)
        while lo < hi:
            mid = (lo + hi) // 2
            mid_key = get_key(self.found_items_data[mid])
            if not rev:
                if mid_key < target_key:
                    lo = mid + 1
                else:
                    hi = mid
            else:
                if mid_key > target_key:
                    lo = mid + 1
                else:
                    hi = mid
        return lo

    @staticmethod
    def _date_group_sort_key(item):
        """Sort date-grouped items by modification timestamp, then by name."""
        path, _, mtime, _, _, _, _ = item
        return (mtime if mtime is not None else 0,
                os.path.basename(path).lower())

    def _is_reverse_group_order(self):
        """Return whether grouped items should be ordered in reverse."""
        if self.proxy_model.group_by_folder or self.proxy_model.group_by_tags:
            return False

        is_date_grouped = (
            self.proxy_model.group_by_day or
            self.proxy_model.group_by_week or
            self.proxy_model.group_by_month or
            self.proxy_model.group_by_year
        )
        date_is_ascending = (
            self.sort_combo.currentText() == i18nc("@item:inlistbox", "Date ↑"))
        return not (is_date_grouped and date_is_ascending)

    def rebuild_view(self, full_reset=False):
        """
        Sorts all collected image data and rebuilds the source model, inserting
        headers for folder groups if required.
        """
        # On startup, the view mode is not always correctly applied visually
        # even if the combo box shows the correct value. This ensures the view's
        # layout properties (grid size, uniform items) are in sync with the
        # selected mode before any model rebuild.
        self._suppress_updates = True
        selected_paths = []
        try:
            index = self.view_mode_combo.currentIndex()

            self._model_update_queue.clear()
            self._model_update_timer.stop()

            # Update proxy model flags to ensure they match the UI state
            self._apply_group_mode(index)

            is_grouped = index > 0
            self.thumbnail_view.setUniformItemSizes(not is_grouped)
            if is_grouped:
                self.thumbnail_view.setGridSize(QSize())
            else:
                self.thumbnail_view.setGridSize(self.delegate.sizeHint(None, None))

            # Preserve selection
            selected_paths = self.get_selected_paths()

            mode = self.sort_combo.currentData()
            rev = mode.endswith("_desc")
            sort_by_name = mode.startswith("name_")

            # 2. Sort the collected data. Python's sort is stable, so we apply sorts
            # from least specific to most specific.

            # First, sort by the user's preference (name or date).
            def user_sort_key(data_tuple):
                path, _, mtime, _, _, _, _ = data_tuple
                if sort_by_name:
                    return os.path.basename(path).lower()
                # Handle None mtime safely for sort
                if (self.proxy_model.group_by_day or
                        self.proxy_model.group_by_week or
                        self.proxy_model.group_by_month or
                        self.proxy_model.group_by_year):
                    return self._date_group_sort_key(data_tuple)
                return mtime if mtime is not None else 0

            self.found_items_data.sort(key=user_sort_key, reverse=rev)
            self._visible_paths_cache = None

            # 3. Rebuild the model. Disable view updates for a massive performance
            # boost.
            self.thumbnail_view.setUpdatesEnabled(False)

            target_structure = []

            if not is_grouped:
                # OPTIMIZATION: In Flat View, rely on Proxy Model for sorting.
                # This avoids expensive O(N) source model reshuffling/syncing on the
                # main thread.

                sort_role = NAME_SORT_ROLE if sort_by_name else DATE_SORT_ROLE
                sort_order = Qt.DescendingOrder if rev else Qt.AscendingOrder
                self.proxy_model.setSortRole(sort_role)
                self.proxy_model.sort(0, sort_order)

                # Only rebuild source if requested or desynchronized (e.g. first batch)
                # If items were added incrementally, count matches and we skip rebuild.
                # Directory navigation rows live in the same model but are
                # not in found_items_data: leave them out of the comparison,
                # or every rebuild would recreate all the items.
                thumb_rows = self.thumbnail_model.rowCount() - \
                    getattr(self, "_navigation_row_count", 0)
                missing = len(self.found_items_data) - thumb_rows
                if not full_reset and thumb_rows > 0 and missing > 0:
                    # The images still to be added by the timer above.
                    new_data = [data for data in self.found_items_data
                                if data[0] not in self._path_to_model_index]
                    if len(new_data) == missing:
                        self._insert_model_rows(
                            self.thumbnail_model.rowCount(), [
                                self._create_thumbnail_item(
                                    p, q, m, os.path.dirname(p), t, r, ino, d)
                                for p, q, m, t, r, ino, d in new_data])
                        missing = 0
                if full_reset or missing:
                    # This would clear the model and reset it, but we want to preserve existing items if possible.
                    # self._set_thumbnail_model()
                    self.thumbnail_model.clear()
                    self._navigation_row_count = 0
                    self._path_to_model_index.clear()
                    # Fast append of all items, in a single insertion.
                    # item structure: (path, qi, mtime, tags, rating, inode, dev)
                    self._insert_model_rows(0, [
                        self._create_thumbnail_item(
                            p, q, m, os.path.dirname(p), t, r, ino, d)
                        for p, q, m, t, r, ino, d in self.found_items_data])

            else:
                # For Grouped View, we must ensure source model order matches
                # groups/headers
                self.proxy_model.sort(-1)  # Disable proxy sorting

                if full_reset:
                    # This would clear the model and reset it, but we want to preserve existing items if possible.
                    # self._set_thumbnail_model()
                    self.thumbnail_model.clear()
                    self._navigation_row_count = 0
                    self._path_to_model_index.clear()

                # 1. Decorate: Calculate group info once per item with local memoization
                decorated_data = []
                local_memo = {}
                # Cache grouping flags to avoid property lookups in loop
                g_folder = self.proxy_model.group_by_folder
                g_tags = self.proxy_model.group_by_tags

                for item in self.found_items_data:
                    # item structure: (path, qi, mtime, tags, rating, inode, dev)
                    path, _, mtime, tags, rating, _, _ = item

                    # Local cache key: path for folders, tags for tag groups,
                    # (int_mtime, rating) for others
                    if g_folder:
                        m_key = path
                    elif g_tags:
                        m_key = tuple(tags) if tags else ()
                    else:
                        m_key = (int(mtime) if mtime else 0, rating)

                    if m_key in local_memo:
                        stable_key, display_name = local_memo[m_key]
                    else:
                        stable_key, display_name = self._get_group_info(
                            path, mtime, rating, tags)
                        local_memo[m_key] = (stable_key, display_name)

                    # Use empty string for None keys to ensure sortability
                    sort_key = stable_key if stable_key is not None else ""
                    decorated_data.append((sort_key, display_name, item))

                # 2. Sort by group key (stable sort preserves previous user order)
                is_reverse_group = self._is_reverse_group_order()
                decorated_data.sort(key=lambda x: x[0], reverse=is_reverse_group)

                # Update master list to reflect the new group order
                self.found_items_data = [x[2] for x in decorated_data]
                self._visible_paths_cache = None

                # 3. Group and Insert
                for _, group_iter in groupby(decorated_data, key=lambda x: x[0]):
                    group_list = list(group_iter)
                    if not group_list:
                        continue

                    # Extract info from the first item in the group
                    _, display_name_group, _ = group_list[0]
                    count = len(group_list)

                    header_text = i18ncp(
                        "@label %2 is the group name", "%2 - %1 image",
                        "%2 - %1 images", count, display_name_group)

                    # ('HEADER', (key, header_text, count))
                    target_structure.append(
                        ('HEADER', (display_name_group, header_text, count)))

                    # Add items from the group
                    target_structure.extend([x[2] for x in group_list])

                # 4. Synchronize model with target_structure
                model_idx = 0
                target_idx = 0
                total_targets = len(target_structure)
                new_items_batch = []

                # Optimization: Pre-calculate sets for fast lookup of needed items
                target_paths_set = {t[0] for t in target_structure
                                    if isinstance(t, tuple) and len(t) >= 5}
                target_headers_set = {t[1][0] for t in target_structure
                                      if isinstance(t, tuple)
                                      and len(t) == 2 and t[0] == 'HEADER'}
                # Header rows of the model by group, built when a header is
                # first out of place: finding each one with a scan of the
                # rows below was quadratic with many groups (days of years).
                header_rows = None

                while target_idx < total_targets:
                    target = target_structure[target_idx]
                    current_item = self.thumbnail_model.item(model_idx)

                    if self._match_item(target, current_item):
                        # If it is a header, update the text in case the counter
                        # changed.
                        if isinstance(target, tuple) and target[0] == 'HEADER':
                            _, (_, header_text, _) = target
                            if current_item.data(DIR_ROLE) != header_text:
                                current_item.setData(header_text, DIR_ROLE)

                        model_idx += 1
                        target_idx += 1
                        continue

                    # 1. Identify and remove stale items (items in model but not in
                    # target structure)
                    if current_item and not self._is_model_item_needed(
                            current_item, target_paths_set, target_headers_set):
                        # Remove the whole run of consecutive stale rows with
                        # one removeRows(): removing row by row shifts every
                        # persistent index once per row.
                        stale_end = model_idx + 1
                        model_rows = self.thumbnail_model.rowCount()
                        while stale_end < model_rows and \
                                not self._is_model_item_needed(
                                    self.thumbnail_model.item(stale_end),
                                    target_paths_set, target_headers_set):
                            stale_end += 1
                        for row in range(model_idx, stale_end):
                            path = self.thumbnail_model.item(row).data(PATH_ROLE)
                            if path and path in self._path_to_model_index:
                                del self._path_to_model_index[path]
                        self.thumbnail_model.removeRows(
                            model_idx, stale_end - model_idx)
                        # Stay at same model_idx, check next model item against
                        # same target
                        continue

                    # 2. Try to MOVE target from later in the model (reordering
                    # optimization)
                    found_model_row = -1
                    if isinstance(target, tuple) and len(target) >= 5:  # Thumbnail
                        path = target[0]
                        p_idx = self._path_to_model_index.get(path)
                        if p_idx and p_idx.isValid() and p_idx.row() > model_idx:
                            found_model_row = p_idx.row()
                    elif isinstance(target, tuple) and target[0] == 'HEADER':
                        if header_rows is None:
                            header_rows = self._header_rows_by_group()
                        found_model_row = min(
                            (index.row() for index in
                             header_rows.get(target[1][0], ())
                             if index.isValid() and index.row() > model_idx),
                            default=-1)

                    if found_model_row != -1:
                        # Move existing row to current position.
                        self._move_thumbnail_model_row(found_model_row, model_idx)
                        if isinstance(target, tuple) and target[0] == 'HEADER':
                            _, (_, header_text, _) = target
                            moved_item = self.thumbnail_model.item(model_idx)
                            if moved_item and moved_item.data(DIR_ROLE) != header_text:
                                moved_item.setData(header_text, DIR_ROLE)

                        model_idx += 1
                        target_idx += 1
                        continue

                    # 3. Target is truly NEW - use batch insertion
                    else:
                        # Prepare new item
                        if isinstance(target, tuple) and len(target) == 2 \
                           and target[0] == 'HEADER':
                            _, (group_name, header_text, _) = target
                            new_item = QStandardItem()
                            new_item.setData('header', ITEM_TYPE_ROLE)
                            new_item.setData(header_text, DIR_ROLE)
                            new_item.setData(group_name, GROUP_NAME_ROLE)
                            new_item.setFlags(Qt.ItemIsEnabled)
                        else:
                            path, qi, mtime, tags, rating, inode, dev = target
                            new_item = self._create_thumbnail_item(
                                path, qi, mtime, os.path.dirname(path),
                                tags, rating, inode, dev)

                        # Detect continuous block of new items for batch insertion
                        new_items_batch = [new_item]
                        target_idx += 1

                        # Look ahead to see if next items are also new (not in current
                        # model)
                        # This optimization drastically reduces proxy model
                        # recalculations
                        while target_idx < total_targets:
                            next_target = target_structure[target_idx]

                            # Check if next_target matches current model position
                            # (re-sync)
                            if self._match_item(
                               next_target, self.thumbnail_model.item(model_idx)):
                                break

                            # Check if next_target is a MOVE (exists elsewhere)
                            if isinstance(next_target, tuple) and len(next_target) >= 5:
                                n_p_idx = self._path_to_model_index.get(next_target[0])
                                if n_p_idx and n_p_idx.isValid() \
                                   and n_p_idx.row() > model_idx:
                                    break
                            # (simplified lookahead: headers always break batch)

                            # If not matching, it's another new item to insert
                            if isinstance(next_target, tuple) \
                               and len(next_target) == 2 and next_target[0] == 'HEADER':
                                _, (h_group, h_text, _) = next_target
                                n_item = QStandardItem()
                                n_item.setData('header', ITEM_TYPE_ROLE)
                                n_item.setData(h_text, DIR_ROLE)
                                n_item.setData(h_group, GROUP_NAME_ROLE)
                                n_item.setFlags(Qt.ItemIsEnabled)
                                new_items_batch.append(n_item)
                            else:
                                p, q, m, t, r, ino, d = next_target
                                n_item = self._create_thumbnail_item(
                                    p, q, m, os.path.dirname(p), t, r, ino, d)
                                new_items_batch.append(n_item)
                            target_idx += 1

                        # Perform batch insertion: one rowsInserted for the
                        # whole block (inserting row by row shifts every
                        # persistent index once per row).
                        self._insert_model_rows(model_idx, new_items_batch)

                        model_idx += len(new_items_batch)

                # Remove any remaining trailing items in the model (e.g. if list shrank)
                if model_idx < self.thumbnail_model.rowCount():
                    for row in range(model_idx, self.thumbnail_model.rowCount()):
                        item = self.thumbnail_model.item(row)
                        if item and item.data(ITEM_TYPE_ROLE) == 'thumbnail':
                            path = item.data(PATH_ROLE)
                            if path in self._path_to_model_index:
                                # Only delete if it points to this specific row (stale)
                                # otherwise we might delete the index for a newly
                                # inserted item
                                p_idx = self._path_to_model_index[path]
                                if not p_idx.isValid() or p_idx.row() == row:
                                    del self._path_to_model_index[path]
                    self.thumbnail_model.removeRows(
                        model_idx, self.thumbnail_model.rowCount() - model_idx)
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"Error in rebuild_view: {e}")
        finally:
            self._suppress_updates = False
            self._insert_navigation_items()
            self.apply_filters()
            self.thumbnail_view.setUpdatesEnabled(True)
            if selected_paths:
                self.restore_selection(selected_paths)
            self._update_selected_group_names()
            self._schedule_section_scrubber_update()

            if self.main_dock.isVisible() and \
               self.sidebar_tabs.currentWidget() == self.browse_tabs and \
               self.browse_tabs.currentWidget() == self.filter_widget:
                if not self.filter_refresh_timer.isActive():
                    self.filter_refresh_timer.start()

    def _header_rows_by_group(self):
        """Return the header rows of the thumbnail model by group name.

        The references follow the rows moved, inserted and removed while the
        model is synchronized (see _RowRef).

        Returns:
            dict[str, list[_RowRef]]: Group name to its header rows, in row
            order.
        """
        rows = {}
        model = self.thumbnail_model
        for row in range(model.rowCount()):
            item = model.item(row)
            if item is not None and item.data(ITEM_TYPE_ROLE) == 'header':
                rows.setdefault(item.data(GROUP_NAME_ROLE), []).append(
                    _RowRef(item))
        return rows

    def _move_thumbnail_model_row(self, source_row, target_row):
        """Move one row of the thumbnail model to an earlier position.

        QStandardItemModel does not implement moveRows(), so moveRow() is a
        no-op that returns False. The row is taken out and inserted again,
        which keeps the item (and its data) and lets the proxy model see a
        regular removal and insertion. The item's _RowRef follows it.
        """
        row_items = self.thumbnail_model.takeRow(source_row)
        self.thumbnail_model.insertRow(target_row, row_items)

    def _create_thumbnail_item(self, path, qi, mtime, dir_path,
                               tags, rating, inode=None, dev=None):
        """Helper to create a standard item for the model."""
        thumb_item = QStandardItem()
        # Optimization: Do NOT create QIcon/QPixmap here.
        # The delegate handles painting from cache directly.
        # This avoids expensive main-thread image conversions during scanning.
        # thumb_item.setIcon(QIcon(QPixmap.fromImage(qi)))
        thumb_item.setText(os.path.basename(path))
        tooltip_text = f"{os.path.basename(path)}\n{path}"
        if tags:
            display_tags = [t.split('/')[-1] for t in tags]
            tooltip_text += f"\n{i18nc("@title:tab", "Tags")}: {', '.join(display_tags)}"
        thumb_item.setToolTip(tooltip_text)
        thumb_item.setEditable(False)
        thumb_item.setData('thumbnail', ITEM_TYPE_ROLE)
        thumb_item.setData(path, PATH_ROLE)
        thumb_item.setData(mtime, MTIME_ROLE)
        _set_sort_keys(thumb_item, os.path.basename(path), mtime)
        cached_gps = self._gps_status_cache.get(path)
        gps_status = cached_gps[1] if cached_gps and cached_gps[0] == mtime \
            else None
        thumb_item.setData(gps_status, GPS_STATUS_ROLE)
        thumb_item.setData(dir_path, DIR_ROLE)
        if qi:
            thumb_item.setData(qi, IMAGE_DATA_ROLE)
        # Set metadata that was loaded in the background thread
        thumb_item.setData(tags, TAGS_ROLE)
        thumb_item.setData(rating, RATING_ROLE)

        if inode is not None and dev is not None:
            thumb_item.setData(inode, INODE_ROLE)
            thumb_item.setData(dev, DEVICE_ROLE)
        return thumb_item

    def request_gps_status(self, path, mtime):
        """Read GPS metadata off the UI thread for a visible thumbnail."""
        if not path:
            return
        cached = self._gps_status_cache.get(path)
        if cached and cached[0] == mtime:
            return
        version = self._gps_status_versions[path]
        request = (path, mtime, version)
        if request in self._gps_status_pending:
            return
        self._gps_status_pending.add(request)
        worker = GpsLookupWorker(path, mtime, version)
        worker.signals.finished.connect(self._on_gps_status_read)
        self.thread_pool_manager.get_pool().start(worker)

    def _on_gps_status_read(self, path, mtime, version, has_gps, current):
        """Show the GPS indicator read by a GpsLookupWorker.

        Args:
            path (str): The image.
            mtime (float): The mtime the request was made for.
            version (int): The GPS version of the request.
            has_gps (bool): Whether the image has GPS coordinates.
            current (bool): Whether the file still had that mtime.
        """
        self._gps_status_pending.discard((path, mtime, version))
        if self._gps_status_versions[path] != version or not current:
            return
        self._gps_status_cache[path] = (mtime, has_gps)
        persistent_index = self._path_to_model_index.get(path)
        if persistent_index is not None and persistent_index.isValid():
            item = self.thumbnail_model.itemFromIndex(
                _model_index(persistent_index))
            if item and item.data(MTIME_ROLE) == mtime:
                item.setData(has_gps, GPS_STATUS_ROLE)
                self.thumbnail_view.viewport().update()

    def invalidate_geolocation_status(self, paths):
        """Invalidate GPS indicators after GPS metadata is edited."""
        for path in paths:
            self._gps_status_versions[path] += 1
            self._gps_status_cache.pop(path, None)
            persistent_index = self._path_to_model_index.get(path)
            if persistent_index is not None and persistent_index.isValid():
                item = self.thumbnail_model.itemFromIndex(
                    _model_index(persistent_index))
                if item:
                    item.setData(None, GPS_STATUS_ROLE)
        self.thumbnail_view.viewport().update()

    def update_progress_bar(self, value):
        """Updates the circular progress bar value."""
        self.progress_bar.setValue(value)

    def on_thumbnail_loaded(self, _path, _size):
        """
        Called when a thumbnail has been loaded/generated and added to the
        in-memory cache.
        """
        # Once the thumbnail is in the in-memory cache, we can clear the QImage
        # from IMAGE_DATA_ROLE to save memory.
        if _path in self._path_to_model_index:
            p_idx = self._path_to_model_index[_path]
            if p_idx.isValid():
                source_index = _model_index(p_idx)
                item = self.thumbnail_model.itemFromIndex(source_index)
                mtime = item.data(MTIME_ROLE) if item else None
                mtime_key = int(mtime * 1000) if mtime else 0
                for tier in THUMBNAIL_SIZES:
                    QPixmapCache.remove(
                        f"thumb_{_path}_{mtime_key}_{self.current_thumb_size}_{tier}")
                QPixmapCache.remove(f"fb_{_path}_{mtime}")
                if item and item.data(IMAGE_DATA_ROLE):
                    item.setData(None, IMAGE_DATA_ROLE)
                proxy_index = self.proxy_model.mapFromSource(source_index)
                rect = self.thumbnail_view.visualRect(proxy_index)
                if rect.intersects(self.thumbnail_view.viewport().rect()):
                    self.thumbnail_view.viewport().update(rect)

    def on_metadata_tab_changed(self, index):
        """Refresh the active Metadata tab."""
        if (not self._sidebar_ready or not self.main_dock.isVisible()
                or self.sidebar_tabs.currentWidget() != self.metadata_tabs):
            return
        widget = self.metadata_tabs.widget(index)
        content = self._ensure_sidebar_tab(widget)
        if widget == self.tag_edit_widget:
            content.load_available_tags()
            self.update_tag_edit_widget()
        elif widget == self.info_widget:
            self.update_info_widget()

    def on_browse_tab_changed(self, index):
        """Refresh the active Browse tab."""
        if (not self._sidebar_ready or not self.main_dock.isVisible()
                or self.sidebar_tabs.currentWidget() != self.browse_tabs):
            return
        widget = self.browse_tabs.widget(index)
        content = self._ensure_sidebar_tab(widget)
        if widget == self.filter_widget:
            self.update_tag_list()
            self._update_extension_filter_list()
        elif widget == self.bookmarks_tab:
            content.refresh_list()
        elif widget == self.history_tab:
            content.refresh_list()
        self._update_regions_tab_state()

    def _update_regions_tab_state(self):
        """Tell the region browser whether the Regions tab is visible."""
        browser = getattr(self, "region_browser", None)
        if browser is None:
            return
        visible = bool(
            self._sidebar_ready and self.main_dock.isVisible() and
            self.sidebar_tabs.currentWidget() == self.browse_tabs and
            self.browse_tabs.currentWidget() == self.regions_tab)
        browser.set_tree_active(visible)

    def on_sidebar_tab_changed(self, _index=None):
        """Refresh active nested tabs and lazily activate Maps."""
        if not self._sidebar_ready:
            return
        self._update_regions_tab_state()
        widget = self.sidebar_tabs.currentWidget()
        if widget == self.metadata_tabs:
            self.on_metadata_tab_changed(self.metadata_tabs.currentIndex())
        elif widget == self.browse_tabs:
            self.on_browse_tab_changed(self.browse_tabs.currentIndex())

        # Activate / deactivate map tab (lazy refresh on activation)
        is_map = (widget == self.maps_tab and self.main_dock.isVisible())
        if is_map:
            map_widget = self._ensure_sidebar_tab(self.maps_tab)
        else:
            map_widget = self._sidebar_content.get(self.maps_tab)
        if map_widget is not None:
            map_widget.set_active(is_map)
            if is_map:
                map_widget.refresh(self._sidebar_selected_paths())
        if (self.main_dock.isVisible()
                and widget is getattr(self, "layouts_tab", None)):
            self._ensure_sidebar_tab(widget)

    def _update_extension_filter_list(self, paths=None):
        """Add and sort checkboxes for all discovered file extensions."""
        if not hasattr(self, "extension_filter_layout"):
            return

        if paths is None:
            paths = (item[0] for item in self.found_items_data)

        extensions = set(self._extension_checkboxes)
        for path in paths:
            extension = os.path.splitext(path)[1].lower()
            extensions.add(extension)

        for extension in extensions:
            if extension in self._extension_checkboxes:
                continue
            label = extension or i18nc("@label", "(no extension)")
            checkbox = QCheckBox(label, self.extension_filter_widget)
            checkbox.setChecked(
                extension not in self._pending_excluded_extensions)
            checkbox.toggled.connect(lambda _checked: self.apply_filters())
            self._extension_checkboxes[extension] = checkbox

        while self.extension_filter_layout.count():
            self.extension_filter_layout.takeAt(0)
        for index, extension in enumerate(sorted(extensions)):
            self.extension_filter_layout.addWidget(
                self._extension_checkboxes[extension], index // 2, index % 2)
        self._resize_extension_filter_list()

    def _resize_extension_filter_list(self):
        """Size the two-column extension list to at most two rows."""
        checkboxes = list(self._extension_checkboxes.values())
        row_count = min(2, (len(checkboxes) + 1) // 2)
        height = max(
            (checkbox.sizeHint().height() for checkbox in checkboxes),
            default=0)
        height *= row_count
        self.extension_filter_scroll.setFixedHeight(height)
        self.extension_filter_group.setVisible(bool(checkboxes))

    def _reset_extension_filter_list(self):
        """Discard extension filters when starting a new image collection."""
        if not hasattr(self, "extension_filter_layout"):
            return

        while self.extension_filter_layout.count():
            self.extension_filter_layout.takeAt(0)
        for checkbox in self._extension_checkboxes.values():
            checkbox.deleteLater()
        self._extension_checkboxes.clear()
        self.proxy_model.excluded_extensions = set(
            self._pending_excluded_extensions)
        self.extension_filter_scroll.setFixedHeight(0)
        self.extension_filter_group.hide()

    def _on_main_dock_visibility_changed(self, visible):
        if self._sidebar_ready:
            self.on_sidebar_tab_changed()

    def _sidebar_selected_paths(self):
        """Return the files the sidebar tabs show and edit.

        These are the images of the selected regions while the region
        thumbnails are shown (the image selection is hidden then), and the
        selected images otherwise.
        """
        if MainWindow.is_region_view_active(self):
            return self.region_browser.selected_paths()
        return self.get_selected_paths()

    def _sidebar_files_data(self):
        """Return ``{path: tags}`` of the files the sidebar tabs edit."""
        if MainWindow.is_region_view_active(self):
            return self.region_browser.selected_files_data()
        files_data = {}
        for proxy_idx in self.thumbnail_view.selectedIndexes():
            if self.proxy_model.data(proxy_idx, ITEM_TYPE_ROLE) != 'thumbnail':
                continue
            path = proxy_idx.data(PATH_ROLE)
            if path:
                files_data[path] = proxy_idx.data(TAGS_ROLE)
        return files_data

    def update_tag_edit_widget(self):
        """Updates the tag editor widget with data from the currently selected files."""
        editor = self._sidebar_content.get(self.tag_edit_widget)
        if self._suppress_updates or editor is None:
            return
        editor.set_files_data(self._sidebar_files_data())

    def get_available_tags(self):
        editor = self._sidebar_content.get(self.tag_edit_widget)
        if editor is not None:
            return editor.available_tags
        tags = read_available_baloo_tags()
        if tags is None:
            return []
        available = set(tags)
        for index in self.thumbnail_view.selectedIndexes():
            available.update(index.data(TAGS_ROLE) or [])
        return sorted(available)

    def update_info_widget(self):
        """Updates the information widget (rating, comment) with the current file's
        data."""
        if self._suppress_updates or self.info_widget not in self._sidebar_content:
            return
        paths = self._sidebar_selected_paths()
        self.rating_widget.set_files(paths)
        self.comment_widget.set_files(paths)

    def toggle_main_dock(self):
        """Toggles the visibility of the main sidebar dock widget."""
        if self.main_dock.isVisible():
            self.main_dock.hide()
        else:
            self.update_tag_list()
            self.main_dock.show()
            if self.tag_edit_widget.isVisible():
                self.update_tag_edit_widget()

    def toggle_faces(self):
        """Toggles the global 'show_faces' state and updates open viewers."""
        self.show_faces = not self.show_faces
        self.save_config()
        for viewer in list(self.viewers):
            try:
                if isinstance(viewer, ImageViewer) and viewer.isVisible():
                    viewer.controller.show_regions = self.show_faces
                    viewer.update_view(resize_win=False)
            except RuntimeError:
                continue

    def _model_item_of(self, path):
        """Return the source model item of a path of the current set."""
        persistent = self._path_to_model_index.get(path)
        if persistent is None or not persistent.isValid():
            return None
        return self.thumbnail_model.itemFromIndex(_model_index(persistent))

    def on_tags_edited(self, tags_per_file=None):
        """Update the files whose tags were edited in the tag editor.

        Args:
            tags_per_file (dict | None): The new tags of each edited file.
                When None, the tags of the files the sidebar edits are read
                again from disk (e.g. after renaming a tag).

        The edited files can be outside the current set: the tag editor
        edits the images of the selected regions while the region
        thumbnails are shown.
        """
        if not isinstance(tags_per_file, dict):
            tags_per_file = dict.fromkeys(self._sidebar_selected_paths())
        outside = []
        for path, tags in tags_per_file.items():
            item = self._model_item_of(path)
            if item is None:
                outside.append(path)
                continue
            rating = item.data(RATING_ROLE) or 0
            data = _reread_metadata(self.cache, path)
            if data is not None:
                tags, rating = data.tags, data.rating
            _show_item_metadata(self, item, path, tags or [], rating)
        if outside:
            # Files shown by the region browser only ("Only in displayed
            # images" unchecked).
            _notify_region_browser(self, "notify_tags_changed", outside)
        _refresh_viewers_metadata(self, tags_per_file)

        self.update_tag_list()
        self.apply_filters()
        self._schedule_tag_regroup()

    def _schedule_tag_regroup(self):
        """Move edited files to their new group when grouping by tags."""
        if self.proxy_model.group_by_tags:
            self._visible_paths_cache = None
            self.rebuild_timer.start()

    def on_rating_edited(self, paths=None):
        """Update the files whose rating was edited in the information tab.

        Args:
            paths (list[str] | None): The edited files; when None, the
                selected images.
        """
        if paths is None:
            paths = self.get_selected_paths()
        for path in paths:
            item = self._model_item_of(path)
            data = None if item is None else _reread_metadata(self.cache, path)
            if data is not None:
                _show_item_metadata(self, item, path, data.tags, data.rating)
        # The region rows keep the rating of their file.
        _notify_region_browser(self, "notify_tags_changed", list(paths))
        _refresh_viewers_metadata(self, paths)

    def update_tag_list(self):
        """Updates the list of available tags in the filter panel from all loaded
        items."""
        if not hasattr(self, 'tags_list'):
            return
        if self._suppress_updates:
            return
        checked_tags = set(self._pending_include_tags)
        not_tags = set(self._pending_exclude_tags)
        # Preserve current filter state; existing rows win over the
        # filters pending from navigation.
        for i in range(self.tags_list.rowCount()):
            item_tag = self.tags_list.item(i, 0)
            item_not = self.tags_list.item(i, 1)

            tag_name = item_tag.data(Qt.UserRole) if item_tag else None
            if not tag_name and item_tag:
                tag_name = item_tag.text()
            checked_tags.discard(tag_name)
            not_tags.discard(tag_name)

            if item_tag and item_tag.checkState() == Qt.Checked:
                checked_tags.add(tag_name)
            if item_tag and item_not and item_not.checkState() == Qt.Checked:
                not_tags.add(tag_name)

        self.tags_list.blockSignals(True)
        self.tags_list.setRowCount(0)

        # Gather all unique tags from found_items_data (Optimized)
        tag_counts = {}
        for item in self.found_items_data:
            # item structure: (path, qi, mtime, tags, rating, inode, dev)
            tags = item[3]
            if tags:
                for tag in tags:
                    tag_counts[tag] = tag_counts.get(tag, 0) + 1

        # Repopulate the filter list
        sorted_tags = sorted(list(tag_counts.keys()))
        self.tags_list.setRowCount(len(sorted_tags))

        for i, tag in enumerate(sorted_tags):
            count = tag_counts[tag]
            display_text = f"{tag} ({count})"

            item = QTableWidgetItem(display_text)
            item.setToolTip(display_text)
            item.setData(Qt.UserRole, tag)
            item.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            item.setCheckState(Qt.Checked if tag in checked_tags else Qt.Unchecked)
            self.tags_list.setItem(i, 0, item)
            item_not = QTableWidgetItem()
            item_not.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            item_not.setCheckState(Qt.Checked if tag in not_tags else Qt.Unchecked)
            self.tags_list.setItem(i, 1, item_not)

        self.tags_list.blockSignals(False)

        if hasattr(self, 'tag_search_input'):
            self.filter_tags_list(self.tag_search_input.text())

    def filter_tags_list(self, text):
        """Filters the rows in the tags list table based on the search text."""
        search_text = text.strip().lower()
        for row in range(self.tags_list.rowCount()):
            item = self.tags_list.item(row, 0)
            if item:
                should_show = search_text in item.text().lower()
                self.tags_list.setRowHidden(row, not should_show)

    def _shown_paths(self):
        """Return the files whose thumbnails are shown.

        These are the images of the regions while the region thumbnails are
        shown. Otherwise, the images that pass the filters, without those in
        collapsed groups.
        """
        if MainWindow.is_region_view_active(self):
            return sorted(self.region_browser.model.paths())
        return list(self.get_visible_image_paths())

    def _confirm_tag_files(self, tag, add_tag, count):
        """Ask before changing a tag in all the files shown.

        Args:
            tag (str): The full tag.
            add_tag (bool): The tag is to be added instead of removed.
            count (int): The number of files.

        Returns:
            bool: Whether the user accepts.
        """
        if add_tag:
            title = i18nc("@title:window", "Add Tag")
            text = i18ncp(
                "@info", "Do you want to add the tag '%2' to %1 file?",
                "Do you want to add the tag '%2' to %1 files?", count, tag)
        else:
            title = i18nc("@title:window", "Remove Tag")
            text = i18ncp(
                "@info", "Do you want to remove the tag '%2' from %1 file?",
                "Do you want to remove the tag '%2' from %1 files?", count, tag)
        text += "\n\n" + i18nc("@info", "This action CANNOT be undone.")
        return QMessageBox.question(
            self, title, text, QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No) == QMessageBox.Yes

    def _show_tags_list_context_menu(self, position):
        """Show the menu of a tag of the filter list.

        It adds the tag to the files shown or selected, or removes it from
        them, and shows the regions of a region tag.
        """
        item = self.tags_list.itemAt(position)
        if item is None:
            return
        tag_item = self.tags_list.item(item.row(), 0)
        tag = tag_item.data(Qt.UserRole) if tag_item else None
        if not tag:
            return
        menu = QMenu(self.tags_list)
        region_type = region_type_for_tag(tag)
        if region_type is not None:
            action = menu.addAction(
                QIcon.fromTheme("edit-image-face-show"),
                i18nc("@action:inmenu", "Show Regions of '%1'",
                      tag.rsplit("/", 1)[-1]))
            action.triggered.connect(
                lambda: self.show_regions_of_tag(region_type, tag))
            menu.addSeparator()

        shown = self._shown_paths()
        selected = self._sidebar_selected_paths()

        def add_tag_action(icon, text, add_tag, paths, confirm=False):
            def apply():
                if not confirm or self._confirm_tag_files(tag, add_tag, len(paths)):
                    self.apply_quick_tag_to_selection(tag, add_tag, paths)

            action = menu.addAction(QIcon.fromTheme(icon), text)
            action.setEnabled(bool(paths))
            action.triggered.connect(apply)

        add_tag_action(
            "list-add", i18nc("@action:inmenu", "Add tag to files"),
            True, shown, confirm=True)
        add_tag_action(
            "list-remove", i18nc("@action:inmenu", "Remove tag from files"),
            False, shown, confirm=True)
        menu.addSeparator()
        add_tag_action(
            "list-add", i18nc("@action:inmenu", "Add tag to selected files"),
            True, selected)
        add_tag_action(
            "list-remove",
            i18nc("@action:inmenu", "Remove tag from selected files"),
            False, selected)
        menu.exec(self.tags_list.viewport().mapToGlobal(position))
        menu.deleteLater()

    def on_tag_changed(self, item):
        """Handles checkbox changes in the tag filter list."""
        # When a checkbox is checked, uncheck the other in the same row to make
        # them mutually exclusive (a tag can't be both included and excluded).
        if item.checkState() == Qt.Checked:
            self.tags_list.blockSignals(True)
            row = item.row()
            if item.column() == 0:  # 'Tag' checkbox
                other_item = self.tags_list.item(row, 1)  # 'NOT' checkbox
                if other_item:
                    other_item.setCheckState(Qt.Unchecked)
            elif item.column() == 1:  # 'NOT' checkbox
                other_item = self.tags_list.item(row, 0)  # 'Tag' checkbox
                if other_item:
                    other_item.setCheckState(Qt.Unchecked)
            self.tags_list.blockSignals(False)

        self.apply_filters()

    def on_selection_changed(self, selected, deselected):
        """Callback to update dock widgets when the thumbnail selection changes."""
        self._update_selected_group_names()
        self.thumbnail_view.viewport().update()
        self._update_selection_widgets()

    def _update_selection_widgets(self):
        """Show the selected files (see _sidebar_selected_paths) in the
        tags, information and map tabs."""
        # Always update tag edit widget data so available_tags is kept fresh
        # for name autocompletion in viewers, even if the sidebar is hidden.
        self.update_tag_edit_widget()

        if self.info_widget.isVisible():
            self.update_info_widget()

        # Refresh the map tab only when it is currently active (lazy refresh).
        map_widget = self._sidebar_content.get(self.maps_tab)
        if map_widget is not None and map_widget.is_active():
            map_widget.refresh(self._sidebar_selected_paths())

    def _update_selected_group_names(self):
        """Cache group names containing selected headers or thumbnails."""
        self._selected_group_names = set()
        for index in self.thumbnail_view.selectedIndexes():
            item_type = self.proxy_model.data(index, ITEM_TYPE_ROLE)
            if item_type == "header":
                group_name = self.proxy_model.data(index, GROUP_NAME_ROLE)
            elif item_type == "thumbnail":
                group_name = self._get_group_info(
                    self.proxy_model.data(index, PATH_ROLE),
                    self.proxy_model.data(index, MTIME_ROLE),
                    self.proxy_model.data(index, RATING_ROLE),
                    self.proxy_model.data(index, TAGS_ROLE))[1]
            else:
                continue
            if group_name:
                self._selected_group_names.add(group_name)

    def _is_grouped_view(self):
        return any((
            self.proxy_model.group_by_folder,
            self.proxy_model.group_by_day,
            self.proxy_model.group_by_week,
            self.proxy_model.group_by_month,
            self.proxy_model.group_by_year,
            self.proxy_model.group_by_rating,
            self.proxy_model.group_by_tags,
        ))

    def _timeline_group_label(self, group_name):
        """Return the compact timeline label for the active grouping mode."""
        if self.proxy_model.group_by_tags:
            if group_name == i18nc("@label", "Unclassified"):
                return group_name
            tags = group_name.split(TAG_GROUP_SEPARATOR)
            label = tags[0].rsplit("/", 1)[-1]
            return f"{label} +{len(tags) - 1}" if len(tags) > 1 else label
        if self.proxy_model.group_by_folder:
            return os.path.basename(os.path.normpath(group_name)) or group_name
        if self.proxy_model.group_by_day:
            try:
                date = datetime.strptime(group_name, "%Y-%m-%d")
            except ValueError:
                return group_name
            return f"{date.day:02d} {date.month:02d}"
        if self.proxy_model.group_by_week:
            parts = group_name.split()
            if len(parts) >= 4 and parts[0].isdigit() and parts[-1].isdigit():
                return f"{int(parts[-1]):02d} {parts[0]}"
            return group_name
        if self.proxy_model.group_by_month:
            month, separator, year = group_name.rpartition(" ")
            if separator and year.isdigit():
                for month_number, month_name in enumerate(month_names(), 1):
                    if month.casefold() == month_name.casefold():
                        return f"{month_number:02d} {year}"
            return group_name
        if self.proxy_model.group_by_year:
            return group_name
        if self.proxy_model.group_by_rating:
            return group_name.split(maxsplit=1)[0]
        return group_name

    def _update_section_scrubber_visibility(self):
        visible = self._is_grouped_view() and APP_CONFIG.get(
            "thumbnails_timeline_enabled", True)
        self.thumbnail_scrubber.setVisible(visible)
        if visible:
            self._update_section_scrubber()
        else:
            self.thumbnail_scrubber.set_sections([])

    def _schedule_section_scrubber_update(self, *_args):
        if not hasattr(self, "thumbnail_scrubber"):
            return
        if not hasattr(self, "_section_scrubber_timer"):
            self._section_scrubber_timer = QTimer(self)
            self._section_scrubber_timer.setSingleShot(True)
            self._section_scrubber_timer.setInterval(50)
            self._section_scrubber_timer.timeout.connect(
                self._update_section_scrubber)
        self._section_scrubber_timer.start()

    def _update_section_scrubber(self):
        if not self._is_grouped_view() or not APP_CONFIG.get(
                "thumbnails_timeline_enabled", True):
            self.thumbnail_scrubber.hide()
            self.thumbnail_scrubber.set_sections([])
            return

        tooltips = {}
        keys = []
        current_group = None
        has_group_header = False
        for row in range(self.proxy_model.rowCount()):
            index = self.proxy_model.index(row, 0)
            item_type = self.proxy_model.data(index, ITEM_TYPE_ROLE)
            if item_type == "header":
                has_group_header = True
                current_group = self.proxy_model.data(index, GROUP_NAME_ROLE)
                tooltips[current_group] = self.proxy_model.data(index, DIR_ROLE)
            elif item_type == "thumbnail" and not has_group_header:
                # Grouped rows always follow their header, which already gave
                # current_group: only a thumbnail before the first header
                # needs its group computed (saves 3 data() calls and a date
                # conversion per row on every model change).
                current_group = self._get_group_info(
                    self.proxy_model.data(index, PATH_ROLE),
                    self.proxy_model.data(index, MTIME_ROLE),
                    self.proxy_model.data(index, RATING_ROLE),
                    self.proxy_model.data(index, TAGS_ROLE))[1]
                tooltips.setdefault(current_group, current_group)
            if current_group is not None:
                keys.append(current_group)

        if not has_group_header:
            self.thumbnail_scrubber.set_sections([])
            self.thumbnail_scrubber.hide()
            return

        sections = build_sections(keys, self._timeline_group_label)
        section_tooltips = [
            tooltips.get(keys[row], label) for label, row, _count in sections
        ]
        self.thumbnail_scrubber.set_sections(sections, section_tooltips)
        self.thumbnail_scrubber.setVisible(bool(sections))

    def select_by_paths(self, paths: list):
        """Selects thumbnails matching the given file paths.
        Called by GeoMapWidget when the user clicks a marker on the map.
        Args:
            paths (list[str]): File paths to select in the thumbnail grid.
        """
        if not paths:
            return
        path_set = set(paths)
        selection_model = self.thumbnail_view.selectionModel()
        from PySide6.QtCore import QItemSelection, QItemSelectionModel
        selection = QItemSelection()
        for path, p_idx in self._path_to_model_index.items():
            if path not in path_set:
                continue
            if not p_idx.isValid():
                continue
            source_idx = _model_index(p_idx)
            proxy_idx = self.proxy_model.mapFromSource(source_idx)
            if proxy_idx.isValid():
                selection.select(proxy_idx, proxy_idx)
        selection_model.select(selection,
                               QItemSelectionModel.ClearAndSelect)
        # Scroll to first selected item
        if selection.indexes():
            self.thumbnail_view.scrollTo(selection.indexes()[0])

    def invert_tag_selection(self):
        """Inverts the selection of the 'include' checkboxes in the filter."""
        self.tags_list.blockSignals(True)
        for i in range(self.tags_list.rowCount()):
            item = self.tags_list.item(i, 0)
            if item.flags() & Qt.ItemIsUserCheckable:
                new_state = Qt.Unchecked \
                    if item.checkState() == Qt.Checked else Qt.Checked
                item.setCheckState(new_state)
                other_item = self.tags_list.item(i, 1)  # 'NOT' checkbox
                if other_item:
                    other_item.setCheckState(Qt.Unchecked
                                             if item.checkState() == Qt.Checked and new_state == Qt.Checked
                                             else other_item.checkState())
        self.tags_list.blockSignals(False)
        self.apply_filters()

    def clear_filters(self):
        """Clears the selection of the 'include' checkboxes in the filter."""
        self.tags_list.blockSignals(True)
        for i in range(self.tags_list.rowCount()):
            item = self.tags_list.item(i, 0)
            if item.flags() & Qt.ItemIsUserCheckable:
                item.setCheckState(Qt.Unchecked)
                other_item = self.tags_list.item(i, 1)  # 'NOT' checkbox
                other_item.setCheckState(Qt.Unchecked)
        self.tags_list.blockSignals(False)
        for checkbox in self._extension_checkboxes.values():
            checkbox.blockSignals(True)
            checkbox.setChecked(True)
            checkbox.blockSignals(False)
        self.apply_filters()

    def apply_filters(self):
        """Applies all current name and tag filters to the proxy model."""
        has_controls = (hasattr(self, 'tags_list') and
                        hasattr(self, 'filter_mode_group') and
                        bool(self.filter_mode_group.buttons()))
        if not has_controls and not getattr(self, '_sidebar_ready', False):
            return

        if self.is_cleaning or self._suppress_updates:
            return

        # Preserve selection
        selected_paths = self.get_selected_paths()

        # Gather filter criteria from the UI
        include_tags = set(self._pending_include_tags)
        exclude_tags = set(self._pending_exclude_tags)
        if has_controls:
            for i in range(self.tags_list.rowCount()):
                item_tag = self.tags_list.item(i, 0)
                item_not = self.tags_list.item(i, 1)

                tag_name = item_tag.data(Qt.UserRole)
                include_tags.discard(tag_name)
                exclude_tags.discard(tag_name)

                if item_tag.checkState() == Qt.Checked:
                    include_tags.add(tag_name)
                if item_not.checkState() == Qt.Checked:
                    exclude_tags.add(tag_name)

        # Set filter properties on the proxy model
        self.proxy_model.include_tags = include_tags
        self.proxy_model.exclude_tags = exclude_tags
        name_filter = self.filter_name_input.text().strip().lower() \
            if has_controls else self.proxy_model.name_filter
        self.proxy_model.name_filter = name_filter
        self.proxy_model.excluded_extensions = {
            extension for extension in self._pending_excluded_extensions
            if extension not in self._extension_checkboxes
        } | {
            extension for extension, checkbox
            in self._extension_checkboxes.items()
            if not checkbox.isChecked()
        }
        if has_controls:
            self.proxy_model.match_mode = (
                "AND" if self.filter_mode_group.buttons()[0].isChecked()
                else "OR")

        # Optimization: Warm the filter cache before invalidating.
        # This ensures filterAcceptsRow uses O(1) lookups for all items.
        self.proxy_model.prepare_filter()

        # Invalidate the model to force a re-filter
        self.proxy_model.invalidate()
        self._visible_paths_cache = None

        # Count image paths rather than model rows, which may include group
        # headers or directory navigation items. Both counts come from
        # found_items_data: during a flat scan the model lags behind it (rows
        # are added in chunks), and walking every model row is slow.
        visible_paths = self.get_visible_image_paths()
        visible_count = len(visible_paths)
        total_count = len(self.found_items_data)
        hidden_count = total_count - visible_count

        if has_controls:
            self.filter_stats_lbl.setText(
                i18nc("@label", "%1 items hidden, %2 items shown", hidden_count, visible_count))

        is_filter_active = bool(
            include_tags or exclude_tags or name_filter or
            self.proxy_model.excluded_extensions)
        if is_filter_active:
            self.filtered_count_lbl.setText(
                i18nc("@label", "Filtered: %1", visible_count))
        else:
            self.filtered_count_lbl.setText(i18nc("@label", "Filtered: 0"))

        # Restore selection if it's still visible
        if selected_paths:
            self.restore_selection(selected_paths)

        # Sync open viewers with the new list of visible paths
        self.update_viewers_filter(visible_paths)
        _notify_region_browser(self, "schedule_scope_refresh")

    def update_viewers_filter(self, visible_paths):
        """Updates all open viewers with the new filtered list of visible paths."""
        for w in list(self.viewers):
            try:
                if not isinstance(w, ImageViewer) or not w.isVisible():
                    continue
            except RuntimeError:
                # The widget was deleted, remove it from the list
                self.viewers.remove(w)
                continue
            if getattr(w, "region_focus", None) is not None:
                # Navigates the regions it was opened with, not the images.
                continue

            # Get tags and rating for the current image in this viewer
            current_path_in_viewer = w.controller.get_current_path()
            # None means "unknown": the controller then reads metadata from disk.
            # An empty list would be taken as "this image has no tags".
            viewer_tags = None
            viewer_rating = 0
            if current_path_in_viewer in self._known_paths:
                item_data = _get_item_data(self, current_path_in_viewer)
                if item_data is not None:
                    viewer_tags = item_data[3]
                    viewer_rating = item_data[4]
            # Optimization: avoid update if list is identical
            current_path = w.controller.get_current_path()
            target_list = visible_paths
            new_index = -1

            if current_path:
                try:
                    new_index = target_list.index(current_path)
                except ValueError:
                    # Current image not in list.
                    # Check if it was explicitly filtered out (known but hidden) or
                    # just not loaded yet.
                    # A persistent viewer keeps its image, which is not loaded
                    # again below: its list must not move to another one.
                    is_filtered = (current_path in self._known_paths
                                   and not w._is_persistent)

                    if is_filtered and target_list:
                        # Filtered out: Move to nearest available neighbor
                        new_index = min(w.controller.index, len(target_list) - 1)
                    else:
                        # Not known (loading) or filtered but list empty: Preserve it
                        target_list = list(visible_paths)
                        target_list.append(current_path)
                        new_index = len(target_list) - 1

            # Check if we are preserving the image to pass correct metadata
            tags_to_pass = None
            rating_to_pass = 0

            if new_index != -1 and new_index < len(target_list):
                if target_list[new_index] == current_path_in_viewer:
                    tags_to_pass = viewer_tags
                    rating_to_pass = viewer_rating

            w.controller.update_list(
                target_list, new_index if new_index != -1 else None,
                tags_to_pass, rating_to_pass)
            if not w._is_persistent and not w.controller.image_list:
                w.close()
                continue

            w.populate_filmstrip()

            # Reload image if it changed, otherwise just sync selection
            if not w._is_persistent and w.controller.get_current_path() != current_path:
                if w._awaiting_face_dialog_activation:
                    w._resize_after_face_dialog_activation = True
                w.load_and_fit_image(resize_win=True)
            else:
                w.sync_filmstrip_selection(w.controller.index)

    def _setup_viewer_sync(self, viewer):
        """Connects viewer signals to main window slots for selection
        synchronization."""

        def sync_selection_from_viewer(*args):
            """Synchronize selection from a viewer to the main window.

            If the image from the viewer is not found in the main view, it may
            be because the main view has been filtered. This function will
            attempt to resynchronize the viewer's image list.
            """
            path = viewer.controller.get_current_path()
            if not path:
                return

            if getattr(viewer, "region_keys", None) is not None:
                # Opened from the region browser: follow the region.
                index = viewer.controller.index
                if 0 <= index < len(viewer.region_keys) and \
                        self.region_browser.is_active():
                    self.region_browser.select_rid(viewer.region_keys[index])
                return

            # First, try to select the image directly. This is the common case
            if self.find_and_select_path(path):
                return  # Success, image was found and selected.

            # If not found, it might be because the main view is filtered.
            # Attempt to resynchronize the viewer's list with the current view.
            # We perform the check inside the lambda to ensure it runs AFTER the sync.
            def sync_and_retry():
                self.update_viewers_filter(self.get_visible_image_paths())
                if not self.find_and_select_path(path):
                    self.status_lbl.setText(i18nc("@info", "Image '%1' not in current view.", os.path.basename(path)))

            QTimer.singleShot(0, sync_and_retry)

        # This signal is emitted when viewer.controller.index changes
        viewer.index_changed.connect(sync_selection_from_viewer)
        viewer.activated.connect(sync_selection_from_viewer)
        self.viewers_watcher.add_viewer(viewer)
        viewer.filmstrip.viewport_changed.connect(self._schedule_thumbnail_priority)

    def open_viewer(self, proxy_index, persistent=False):
        """
        Opens a new image viewer for the selected item.

        Args:
            proxy_index (QModelIndex): The index of the item in the proxy model.
            persistent (bool): Whether the viewer is part of a persistent layout.
        """
        if not proxy_index.isValid() or \
           self.proxy_model.data(proxy_index, ITEM_TYPE_ROLE) != 'thumbnail':
            return

        visible_paths = self.get_visible_image_paths()

        # The index of the clicked item in the visible list is NOT its row in the
        # proxy model when headers are present. We must find it.
        clicked_path = self.proxy_model.data(proxy_index, PATH_ROLE)
        try:
            new_idx = visible_paths.index(clicked_path)
        except ValueError:
            return  # Should not happen if get_visible_image_paths is correct

        if not visible_paths:
            return

        # Get tags and rating for the current image
        current_image_data = _get_item_data(self, clicked_path)
        if current_image_data is None:
            return
        initial_tags = current_image_data[3]
        initial_rating = current_image_data[4]
        viewer = ImageViewer(self.cache, visible_paths, new_idx,
                             initial_tags, initial_rating, self, persistent=persistent)

        self._setup_viewer_sync(viewer)
        self.viewers.append(viewer)
        _forget_when_closed(self, viewer)
        viewer.show()
        return viewer

    def open_comparison_viewer(self, paths):
        """
        Opens an ImageViewer specifically for comparing a set of paths.
        """
        if not paths:
            return

        viewer = self.open_viewer_for_paths(paths)
        if viewer and len(paths) > 1:
            viewer.set_comparison_mode(len(paths))
        return viewer

    def open_viewer_for_paths(self, paths, current_index=0, region_focus=None,
                              region_keys=None):
        """Opens a navigable viewer for paths at the selected index.

        Args:
            paths (list[str]): Paths to navigate.
            current_index (int): Index of the path shown first.
            region_focus (list[tuple[str, dict]] | None): One region per
                path to highlight (viewer opened from the region browser);
                a path then appears once per region.
            region_keys (list[str] | None): Region row ids aligned with
                ``region_focus``, to keep the region browser selection in
                sync with the viewer.
        """
        if not paths or not 0 <= current_index < len(paths):
            return

        viewer = ImageViewer(
            self.cache, paths, current_index, None, 0, self)
        if region_focus:
            viewer.set_region_focus(region_focus, region_keys)
        self._setup_viewer_sync(viewer)
        self.viewers.append(viewer)
        _forget_when_closed(self, viewer)
        viewer.show()
        return viewer

    # --- Region browser support ---

    def region_item_data(self, path):
        """Return ``(mtime, tags, rating)`` of a file of the current set."""
        item = _get_item_data(self, path)
        if item is None:
            return None
        return item[2], item[3] or [], item[4] or 0

    def region_scope_paths(self):
        """Return the paths whose regions the region browser can show.

        These are the images of the current set that pass the filters,
        including those in collapsed groups.
        """
        return self.get_visible_image_paths(include_collapsed=True)

    def show_region_page(self, show):
        """Switch the central area between image and region thumbnails.

        The grouping combo only applies to the image thumbnails, so it is
        disabled while the regions are shown. Showing the regions leaves the
        focus to the region browser, which keeps it in the region tree while
        the tree is browsed with the keyboard.
        """
        self.view_mode_combo.setEnabled(not show)
        self.view_mode_combo.setToolTip(i18nc(
            "@info:tooltip",
            "Grouping does not apply to the region thumbnails.")
            if show else "")
        if show:
            self.central_stack.setCurrentWidget(self.region_browser.page)
        else:
            self.central_stack.setCurrentWidget(self._thumbnail_area)
            self.thumbnail_view.setFocus()
        # The sidebar edits the files of the selection that is shown.
        self._update_selection_widgets()

    def is_region_view_active(self):
        """Return whether the region thumbnails are shown."""
        return bool(_notify_region_browser(self, "is_active"))

    def show_regions_of_tag(self, region_type, tag):
        """Show the region thumbnails of a tag (from a menu)."""
        if not self.isVisible():
            self.toggle_visibility()
        self.raise_()
        self.activateWindow()
        self.region_browser.show_tag(region_type, tag)

    def open_viewer_for_path(self, path):
        """Opens a navigable viewer for a visible path, or just that path."""
        if not path:
            return

        paths = self.get_visible_image_paths()
        try:
            current_index = paths.index(path)
        except ValueError:
            paths = [path]
            current_index = 0
        return self.open_viewer_for_paths(paths, current_index)

    def load_full_history(self):
        """Loads the persistent browsing/search history from its JSON file.

        It is also read again before each change: another window may have
        saved it meanwhile. If it cannot be read, the one in memory is kept.
        """
        try:
            with open(HISTORY_PATH, 'r', encoding='utf-8') as f:
                self.full_history = json.load(f)
        except FileNotFoundError:
            self.full_history = []
        except (OSError, ValueError):
            logger.warning("Could not read %s", HISTORY_PATH, exc_info=True)

    def save_full_history(self):
        """Saves the persistent browsing/search history to its JSON file."""
        try:
            with replace_file(HISTORY_PATH) as f:
                json.dump(self.full_history, f, indent=4)
        except Exception:
            pass

    def add_to_history(self, term):
        """Adds a new term to both the recent (in-memory) and persistent history."""
        # Update recent items in the ComboBox
        if term in self.history:
            self.history.remove(term)
        self.history.insert(0, term)
        if len(self.history) > 25:
            self.history = self.history[:25]
        self.save_config()

        # Update the full, persistent history
        MainWindow.load_full_history(self)
        entry = {
            "path": term,
            "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        # Remove duplicate to bump it to the top
        self.full_history = [x for x in self.full_history if x['path'] != term]
        self.full_history.insert(0, entry)
        self.save_full_history()
        MainWindow._refresh_history_tab(self)

    def _refresh_history_tab(self):
        """Show the history in its tab, if it has been opened."""
        history = getattr(self, "_sidebar_content", {}).get(
            getattr(self, "history_tab", None))
        if history is not None:
            history.refresh_list()

    def rename_tag_in_searches(self, old_tag, new_tag):
        """Write the new name of a tag in the searches of the window.

        Args:
            old_tag (str): The tag renamed.
            new_tag (str): Its new name.
        """
        searches = SearchRenamer(old_tag, new_tag)
        self._navigation_history = [
            searches.rename(term) for term in self._navigation_history]
        known = self.full_history
        self.load_full_history()
        history = renamed_history(self.full_history, old_tag, new_tag)
        if history is not None:
            self.full_history = history
            self.save_full_history()
        if self.full_history != known:
            self._refresh_history_tab()

        recent = searches.rename_all(self.history)
        text = self.search_input.currentText()
        new_text = searches.rename(text)
        if recent != self.history:
            self.history = recent
            self.update_search_input()
            self.search_input.setCurrentIndex(
                self.search_input.findText(new_text))
            self.search_input.setEditText(new_text)
        elif new_text != text:
            self.search_input.setEditText(new_text)

    def _on_application_state_changed(self, state):
        """Show the new names of the tags renamed in another application."""
        if state == Qt.ApplicationActive:
            follow_tag_renames(self)

    def add_to_mru_tags(self, tag):
        """Adds a tag to the Most Recently Used list."""
        if tag in self.mru_tags:
            self.mru_tags.remove(tag)
        self.mru_tags.appendleft(tag)
        self.session_tags.add(tag)
        self.save_config()  # Save on change

    def update_metadata_for_path(self, path, metadata=None, refresh=True):
        """Show the tags and the rating a file has after changing them.

        Args:
            path (str): The file.
            metadata (dict | None): The 'tags' and the 'rating' that the
                caller knows. Only used if the file is not there: another
                window or program may have changed the value that the caller
                did not edit.
            refresh (bool): Update the sidebar and the filters too. Pass
                False when updating many paths, then call
                _refresh_after_metadata_change() once at the end.
        """
        if not path:
            return

        path = os.path.abspath(os.path.expanduser(path))
        data = _reread_metadata(self.cache, path)
        if data is not None:
            tags, rating = data.tags, data.rating
        else:
            metadata = metadata or {}
            tags = metadata.get('tags', [])
            rating = metadata.get('rating', 0)

        item = self._model_item_of(path)
        if item is not None:
            _show_item_metadata(self, item, path, tags, rating)
        else:
            # A file outside the current set, e.g. shown by the region
            # browser with "Only in displayed images" unchecked.
            _notify_region_browser(self, "notify_tags_changed", [path])
        _refresh_viewers_metadata(self, [path])

        if refresh:
            self._refresh_after_metadata_change()
        self._schedule_tag_regroup()

    def _refresh_after_metadata_change(self):
        """Refreshes the sidebar and filters after metadata edits."""
        if self.main_dock.isVisible():
            self.on_sidebar_tab_changed()

        # Re-apply filters in case the tag change affects visibility
        self.apply_filters()

    def on_view_mode_changed(self, index, rescan=True):
        """Callback for when the view mode (Flat/Folder) changes."""
        self._suppress_updates = True
        self._apply_group_mode(index)

        self.proxy_model.collapsed_groups.clear()
        self._group_info_cache.clear()
        self._date_group_memo = {}
        self._tag_group_cache.clear()

        is_grouped = index > 0

        # Disable uniform item sizes in grouped modes to allow headers of different
        # height
        self.thumbnail_view.setUniformItemSizes(not is_grouped)

        if is_grouped:
            self.thumbnail_view.setGridSize(QSize())
        else:
            self.thumbnail_view.setGridSize(self.delegate.sizeHint(None, None))
        directory_root = self._directory_navigation_source_root
        needs_directory_rescan = bool(
            directory_root and
            ((index == 0 and not self._directory_navigation_root) or
             (index > 0 and self._directory_navigation_root)))
        if rescan and needs_directory_rescan:
            self.start_scan([directory_root])
        else:
            self.rebuild_view(full_reset=True)
        self._update_section_scrubber_visibility()

        self.save_config()
        self.setFocus()

    def _set_view_mode(self, mode):
        """Select a view mode by its data without rescanning the old content."""
        previous = self.view_mode_combo.currentData()
        index = view_mode_index(self.view_mode_combo, mode)
        if index < 0:
            logger.warning("Unknown view mode: %r", mode)
            return
        # Reusing the current tag entry for another tag keeps the index.
        if self.view_mode_combo.currentIndex() != index or previous != mode:
            with QSignalBlocker(self.view_mode_combo):
                self.view_mode_combo.setCurrentIndex(index)
            self.on_view_mode_changed(index, rescan=False)

    def _set_sort_mode(self, mode):
        """Select a sort order by its data without rebuilding the old content."""
        index = self.sort_combo.findData(mode)
        if index < 0:
            logger.warning("Unknown sort mode: %r", mode)
            return
        if self.sort_combo.currentIndex() != index:
            with QSignalBlocker(self.sort_combo):
                self.sort_combo.setCurrentIndex(index)
            self.save_config()

    def _set_flat_for_new_path(self):
        self._remember_navigation_state()
        self._set_view_mode("flat")

    def _capture_navigation_state(self):
        """Return the grouping, sort order and filters of the current view."""
        proxy = self.proxy_model
        name_input = getattr(self, "filter_name_input", None)
        return {
            "group": self.view_mode_combo.currentData(),
            "sort": self.sort_combo.currentData(),
            "include_tags": set(proxy.include_tags),
            "exclude_tags": set(proxy.exclude_tags),
            "name_filter": (name_input.text() if name_input is not None
                            else proxy.name_filter),
            "excluded_extensions": set(proxy.excluded_extensions),
            "match_mode": proxy.match_mode,
        }

    def _remember_navigation_state(self):
        """Save the current entry's view state before a new search changes it.

        Callers that adjust the grouping or sort order for a new search call
        this first, so the entry being left keeps the state it was shown with.
        """
        if self._leaving_navigation_state is None and \
                0 <= self._navigation_index < len(self._navigation_history):
            self._leaving_navigation_state = (
                self._navigation_index, self._capture_navigation_state())

    def _store_navigation_state(self):
        """Store the view state of the current navigation entry."""
        index = self._navigation_index
        leaving = self._leaving_navigation_state
        self._leaving_navigation_state = None
        if not 0 <= index < len(self._navigation_history):
            return
        state = leaving[1] if leaving and leaving[0] == index else \
            self._capture_navigation_state()
        del self._navigation_states[len(self._navigation_history):]
        self._navigation_states.extend(
            [None] * (len(self._navigation_history) -
                      len(self._navigation_states)))
        self._navigation_states[index] = state

    def _clear_pending_filters(self):
        self._pending_include_tags = set()
        self._pending_exclude_tags = set()
        self._pending_excluded_extensions = set()

    def _restore_navigation_state(self, state):
        """Restore the grouping, sort order and filters saved for an entry.

        Tag and extension filters stay pending until the scan creates their
        rows and checkboxes, so they apply to the new content as it arrives.
        """
        if not state:
            return
        self._set_view_mode(state["group"])
        self._set_sort_mode(state["sort"])

        self._pending_include_tags = set(state["include_tags"])
        self._pending_exclude_tags = set(state["exclude_tags"])
        self._pending_excluded_extensions = set(state["excluded_extensions"])
        proxy = self.proxy_model
        proxy.include_tags = set(state["include_tags"])
        proxy.exclude_tags = set(state["exclude_tags"])
        proxy.excluded_extensions = set(state["excluded_extensions"])
        proxy.name_filter = state["name_filter"].strip().lower()
        proxy.match_mode = state["match_mode"]

        tags_list = getattr(self, "tags_list", None)
        if tags_list is not None:
            # Rows of the previous content would override the pending tags.
            with QSignalBlocker(tags_list):
                tags_list.setRowCount(0)
        name_input = getattr(self, "filter_name_input", None)
        if name_input is not None:
            with QSignalBlocker(name_input):
                name_input.setText(state["name_filter"])
        mode_group = getattr(self, "filter_mode_group", None)
        buttons = mode_group.buttons() if mode_group is not None else []
        if len(buttons) > 1:
            buttons[0 if state["match_mode"] == "AND" else 1].setChecked(True)

    def _prune_pending_filters(self):
        """Drop pending filters the scanned content cannot match and apply."""
        if not (self._pending_include_tags or self._pending_exclude_tags or
                self._pending_excluded_extensions):
            return
        tags = set()
        extensions = set()
        for item in self.found_items_data:
            tags.update(item[3] or ())
            extensions.add(os.path.splitext(item[0])[1].lower())
        self._pending_include_tags &= tags
        self._pending_exclude_tags &= tags
        self._pending_excluded_extensions &= extensions
        self.apply_filters()

    def on_sort_changed(self):
        """Callback for when the sort order dropdown changes."""
        self.rebuild_view(full_reset=True)
        _notify_region_browser(self, "on_sort_changed")
        self.save_config()
        history = getattr(self, "_sidebar_content", {}).get(
            getattr(self, "history_tab", None))
        if history is not None:
            history.refresh_list()
        self.setFocus()

    def _get_tier_for_size(self, requested_size):
        """Determines the ideal thumbnail tier based on the requested size."""
        if requested_size < 192:
            return 128
        if requested_size < 320:
            return 256
        return 512

    def on_slider_changed(self, v):
        """Callback for when the thumbnail size slider changes."""
        self.current_thumb_size = v
        self.size_label.setText(f"{v}px")

        new_tier = self._get_tier_for_size(v)

        # If the required tier for the new size is different, we trigger generation.
        if new_tier != self._current_thumb_tier:
            self._current_thumb_tier = new_tier

            # 2. For all images ALREADY loaded, start a background job to
            #    generate the newly required thumbnail size. This is interruptible.
            if not self._is_loading:
                force_refresh = bool(
                    self.thumbnail_generator and
                    self.thumbnail_generator.isRunning() and
                    self.thumbnail_generator.force_thumbnail_refresh)
                self.generate_missing_thumbnails(
                    new_tier, force_thumbnail_refresh=force_refresh)

        # Update the delegate's size hint and the view's grid size
        new_hint = self.delegate.sizeHint(None, None)

        is_grouped = self._is_grouped_view()

        if is_grouped:
            self.thumbnail_view.setGridSize(QSize())
            self.thumbnail_view.doItemsLayout()
        else:
            self.thumbnail_view.setGridSize(new_hint)
        self.thumbnail_view.update()
        _notify_region_browser(self, "on_thumb_size_changed")
        if MainWindow.is_region_view_active(self):
            self.region_browser.view.setFocus()
        else:
            self.setFocus()

    def generate_missing_thumbnails(self, size, force_thumbnail_refresh=False,
                                    changed_paths=()):
        """
        Starts a background thread to generate thumbnails of a specific size for all
        currently loaded images.

        Args:
            size (int): Tier of the thumbnails.
            force_thumbnail_refresh (bool): Generate them all again.
            changed_paths (Iterable[str]): Images that may have changed since
                they were scanned: their thumbnails are always checked.
        """
        self._thumbnail_generation += 1
        if self.thumbnail_generator and self.thumbnail_generator.isRunning():
            # Its results are ignored from now on; it ends on its own.
            self.thumbnail_generator.stop(timeout_ms=0)
        if force_thumbnail_refresh:
            QPixmapCache.clear()

        paths = self.get_all_image_paths()
        if not paths:
            return

        changed = set(changed_paths)
        known = () if force_thumbnail_refresh else [
            (data[0], data[2], data[5], data[6])
            for data in self.found_items_data
            if len(data) > 6 and data[0] not in changed]
        self._start_thumbnail_generator(
            paths, size, force_thumbnail_refresh, known)

    def _start_thumbnail_generator(self, paths, size,
                                   force_thumbnail_refresh=False,
                                   known_files=()):
        # Generators restarted while earlier ones are blocked on storage
        # would pile up: wait for one of them to finish instead.
        def start():
            if not getattr(self, '_is_shutting_down', False):
                self._start_thumbnail_generator_now(
                    paths, size, force_thumbnail_refresh, known_files)

        run_when_few_lingering(
            ThumbnailGenerator, start, key=(id(self), "thumbnail_generator"))

    def _start_thumbnail_generator_now(self, paths, size,
                                       force_thumbnail_refresh=False,
                                       known_files=()):
        self._thumbnail_generation += 1
        generation = self._thumbnail_generation
        self.thumbnail_generator = ThumbnailGenerator(
            self.cache, paths, size, self.thread_pool_manager,
            force_thumbnail_refresh=force_thumbnail_refresh,
            known_files=known_files)
        self.thumbnail_generator.prioritize(self._priority_thumbnail_paths())

        def is_current():
            """Return whether this generator is the last one, with thumbnails.

            It must not refer to the generator itself: what is connected to
            its signals goes away with it, so neither would ever be freed.
            """
            return (self._thumbnail_generation == generation
                    and self.thumbnail_generator.generated_count)

        self.thumbnail_generator.generation_complete.connect(
            lambda: self.on_high_res_generation_finished()
            if is_current() else None)
        self.thumbnail_generator.progress.connect(
            lambda p, t: self.status_lbl.setText(
                i18nc("@info:status", "Generating %1 px thumbnails: %2/%3", size, p, t))
            if is_current() else None)
        self.thumbnail_generator.start()
        self._thumbnail_priority_timer.start()

    def _queue_thumbnail_refresh(self, paths):
        """Regenerates the thumbnails of a path or a list of paths."""
        if self._is_loading:
            return
        paths = [paths] if isinstance(paths, str) else list(paths)
        if not paths:
            return
        size = self._get_tier_for_size(self.current_thumb_size)
        generator = self.thumbnail_generator
        if generator and generator.isRunning():
            if generator.size == size and generator.add_paths(paths):
                generator.prioritize(paths + self._priority_thumbnail_paths())
                return
            self.generate_missing_thumbnails(size, changed_paths=paths)
        else:
            self._start_thumbnail_generator(paths, size)

        if self.thumbnail_generator and self.thumbnail_generator.isRunning():
            self.thumbnail_generator.prioritize(
                paths + self._priority_thumbnail_paths())

    def on_high_res_generation_finished(self):
        """Slot called when the background thumbnail generation is complete."""
        _show_loaded_message(
            self, i18nc("@label", "High-res thumbnails generated."))
        self.thumbnail_view.viewport().update()

    def refresh_content(self):
        """Refreshes the current view by re-running the last search or scan."""
        if self._navigation_index < 0:
            return

        current_selection = self.get_selected_paths()
        term = self._navigation_history[self._navigation_index]
        # The rescan recreates the extension checkboxes: keep their filter.
        self._pending_excluded_extensions = set(
            self.proxy_model.excluded_extensions)
        if term.startswith("file:/"):
            path = term[6:]
            if os.path.isfile(path):
                self._show_search_term(term)
                self.start_scan([os.path.dirname(path)], select_paths=current_selection)
                return
        self.process_term(term, select_paths=current_selection, record_history=False)

    def hard_refresh_content(self):
        """Invalidates directory cache and re-scans content."""
        if self._navigation_index < 0:
            return

        term = self._navigation_history[self._navigation_index]
        path = term[6:] if term.startswith("file:/") else term
        # Don't invalidate for searches/layouts as they don't use directory cache
        if not term.startswith(("search:/", "layout:/")):
            abs_path = os.path.abspath(os.path.expanduser(path))
            target_dir = abs_path if os.path.isdir(abs_path) else \
                os.path.dirname(abs_path)
            self.cache.invalidate_directory_cache(target_dir)

        self._force_thumbnail_refresh = True
        self.refresh_content()

    def _update_search_navigation_buttons(self):
        self.btn_search_previous.setEnabled(self._navigation_index > 0)
        self.btn_search_next.setEnabled(
            0 <= self._navigation_index < len(self._navigation_history) - 1)
        self.btn_search_refresh.setEnabled(self._navigation_index >= 0)

    def _record_search_navigation(self, term):
        term = _navigation_term(term)
        self._store_navigation_state()
        del self._navigation_history[self._navigation_index + 1:]
        del self._navigation_states[self._navigation_index + 1:]
        if not self._navigation_history or self._navigation_history[-1] != term:
            self._navigation_history.append(term)
            self._navigation_states.append(None)
        self._navigation_index = len(self._navigation_history) - 1
        self._update_search_navigation_buttons()

    def _navigate_search(self, direction):
        index = self._navigation_index + direction
        if not 0 <= index < len(self._navigation_history):
            return
        self._store_navigation_state()
        _notify_region_browser(self, "leave")
        previous_index = self._navigation_index
        previous_state = self._navigation_states[previous_index]
        self._navigation_index = index
        self._update_search_navigation_buttons()
        self._restore_navigation_state(self._navigation_states[index])
        if not self.process_term(self._navigation_history[index], record_history=False):
            self._navigation_index = previous_index
            self._restore_navigation_state(previous_state)
            self._update_search_navigation_buttons()

    def _show_search_term(self, term):
        index = self.search_input.findData(term)
        if index >= 0:
            self.search_input.setCurrentIndex(index)
            self.search_input.setEditText(self.search_input.itemText(index))
        else:
            text = term[8:] if term.startswith("search:/") else (
                term[6:] if term.startswith("file:/") else term)
            self.search_input.setCurrentIndex(-1)
            self.search_input.setEditText(text)

    def process_term(self, term, select_paths=None, record_history=True,
                     flat_for_folder=True):
        """Processes a search term, file path, or layout directive.

        Args:
            term: A ``search:/``, ``file:/`` or ``layout:/`` term.
            select_paths: Paths to select once the scan finishes.
            record_history: Whether this is a new search, recorded in the
                history and the back/forward navigation. A file is kept in
                the history, but navigation and the search bar use its folder.
            flat_for_folder: Whether a new folder search switches the view
                to Flat.

        Returns:
            bool: False if the term could not be processed.
        """
        if getattr(self, "_is_shutting_down", False):
            return False

        if term.startswith("layout:/"):
            if not (self.is_xcb or self.is_wayland):
                return False
            filename = _layout_path_from_term(term)
            if not os.path.isfile(filename):
                QMessageBox.critical(
                    self,
                    i18nc("@title:window", "%1: Error", PROG_NAME),
                    i18nc("@info", "Failed to load layout file:\n\"%1\"", term[8:]))
                return False

        if record_history:
            # A new search shows its images, not the regions of the old set.
            _notify_region_browser(self, "leave")
            if flat_for_folder and _is_folder_term(term):
                self._set_flat_for_new_path()
            self.add_to_history(term)
            self._record_search_navigation(term)
            self._clear_pending_filters()
            self.update_search_input()
            navigation_term = _navigation_term(term)
            if navigation_term != term:
                # A file loads its folder: show the folder in the search bar.
                self._show_search_term(navigation_term)
        else:
            self._show_search_term(term)

        # Ensure loading UI is active (backup for history/bookmark calls)
        self.status_lbl.setText(i18nc("@label", "Preparing query..."))
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        self.btn_load_all.hide()
        self.btn_load_more.hide()
        self.btn_cancel_duplicates.hide()
        QApplication.processEvents()
        if getattr(self, "_is_shutting_down", False):
            # The window was closed by one of those events: nothing would
            # wait for the threads started now.
            return False

        if term.startswith("layout:/"):
            self.restore_layout(_layout_path_from_term(term))

        else:
            # Handle a file path or search query
            if term.startswith("search:/"):
                path = term[8:]
            else:
                path = term[6:] if term.startswith("file:/") else term
            if os.path.isfile(path):
                # If a single file is passed, open it in a viewer and scan its directory
                self._set_thumbnail_model()
                self.active_viewer = ImageViewer(self.cache, [path], 0,
                                                 initial_tags=None,
                                                 initial_rating=0, parent=self,
                                                 persistent=True)
                self.start_scan([os.path.dirname(path)],
                                active_viewer=self.active_viewer,
                                scan_max_level=0)
                self._setup_viewer_sync(self.active_viewer)
                self.viewers.append(self.active_viewer)
                _forget_when_closed(self, self.active_viewer)
                self.active_viewer.show()

            else:
                # If a directory or search term, start a scan
                self.start_scan(
                    [path], select_paths=select_paths,
                    allow_directory_navigation=not term.startswith("search:/"))
        return True

    def update_search_input(self):
        """Updates the search input combo box with history items and icons."""
        self.search_input.clear()
        for h in self.history:
            icon = QIcon.fromTheme("system-search")
            text = h.replace("search:/", "").replace("file:/", "")

            if h.startswith("file:/"):
                path = os.path.expanduser(h[6:])
                if os.path.isdir(path):
                    text = path
                    icon = QIcon.fromTheme("folder")
                else:
                    icon = QIcon.fromTheme("image-x-generic")
            elif h.startswith("layout:/"):
                icon = QIcon.fromTheme("view-grid")
            elif h.startswith("search:/"):
                icon = QIcon.fromTheme("system-search")

            self.search_input.addItem(icon, text, h)

    def on_search_triggered(self):
        """Callback for when a search is triggered from the input box."""
        t = self.search_input.currentText().strip()
        if t:
            # Detect if the term is an existing path or a search query
            is_file = os.path.exists(os.path.expanduser(t))
            self.process_term(f"file:/{t}" if is_file else f"search:/{t}")

    def select_directory(self):
        """Opens a file dialog to select an image or directory."""
        dialog = QFileDialog(self)
        dialog.setWindowTitle(i18nc("@title:window", "Select Image"))
        default_folder = os.path.expanduser("~")

        dialog.setDirectory(default_folder)
        dialog.setFileMode(QFileDialog.ExistingFile)
        # Don't force.
        # dialog.setOption(QFileDialog.Option.DontUseNativeDialog, False)

        dialog.setNameFilters([IMAGE_MIME_TYPES])

        if self.scanner and self.scanner._is_running:
            _request_thread_stop(self.scanner)
            self._retire_thread(self.scanner)

        if dialog.exec():
            selected = dialog.selectedFiles()
            if selected:
                # Process the first selected file
                self.process_term(f"file:/{selected[0]}")

    def _restore_sidebar_tabs(self, config):
        """Restore nested tabs and translate tab indexes from older configs."""
        if "active_metadata_tab" in config or "active_browse_tab" in config:
            metadata_index = config.get("active_metadata_tab", 0)
            browse_index = config.get("active_browse_tab", 0)
            self.metadata_tabs.setCurrentIndex(
                min(max(metadata_index, 0), self.metadata_tabs.count() - 1))
            self.browse_tabs.setCurrentIndex(
                min(max(browse_index, 0), self.browse_tabs.count() - 1))
            sidebar_index = config.get("active_dock_tab", 0)
            self.sidebar_tabs.setCurrentIndex(
                min(max(sidebar_index, 0), self.sidebar_tabs.count() - 1))
            return

        old_index = config.get("active_dock_tab")
        if old_index is None:
            return
        if self.is_xcb:
            old_index_map = {
                0: (0, 0, None),
                1: (0, 1, None),
                2: (1, 0, None),
                3: (1, None, 1),
                4: (2, None, None),
                5: (1, None, 2),
                6: (3, None, None),
            }
        else:
            old_index_map = {
                0: (0, 0, None),
                1: (0, 1, None),
                2: (1, 0, None),
                3: (1, None, 1),
                4: (1, None, 2),
                5: (2, None, None),
            }
        state = old_index_map.get(old_index)
        if state is None:
            self.sidebar_tabs.setCurrentIndex(
                min(max(old_index, 0), self.sidebar_tabs.count() - 1))
            return

        sidebar_index, metadata_index, browse_index = state
        if metadata_index is not None:
            self.metadata_tabs.setCurrentIndex(metadata_index)
        if browse_index is not None:
            self.browse_tabs.setCurrentIndex(browse_index)
        self.sidebar_tabs.setCurrentIndex(sidebar_index)

    def load_config(self):
        """Loads application settings from the JSON configuration file."""
        d = {}
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, 'r') as f:
                    d = json.load(f)
            except Exception as e:
                # Log the error to help diagnose why config might not be loading
                print(f"Error loading config file {CONFIG_PATH}: {e}")
                # import traceback; traceback.print_exc() # Uncomment for full traceback

        self.history = d.get("history", [])
        self.current_thumb_size = d.get("thumb_size",
                                        THUMBNAILS_DEFAULT_SIZE)
        self.slider.setValue(self.current_thumb_size)
        self.size_label.setText(f"{self.current_thumb_size}px")
        self.sort_combo.setCurrentIndex(d.get("sort_order", 0))
        view_mode_tag = d.get("view_mode_tag")
        if view_mode_tag:
            view_mode_index(self.view_mode_combo, tag_group_mode(view_mode_tag))
        view_mode = d.get("view_mode", 0)
        if not isinstance(view_mode, int) or \
                not 0 <= view_mode < self.view_mode_combo.count():
            view_mode = 0
        self.view_mode_combo.setCurrentIndex(view_mode)
        self.show_viewer_status_bar = d.get("show_viewer_status_bar", True)
        self.filmstrip_position = d.get("filmstrip_position", "bottom")
        self.show_filmstrip = d.get("show_filmstrip", False)
        self.show_faces = d.get("show_faces", False)
        self._restore_sidebar_tabs(d)
        self.face_names_history = d.get("face_names_history", [])
        self.pet_names_history = d.get("pet_names_history", [])
        self.body_names_history = d.get("body_names_history", [])
        self.object_names_history = d.get("object_names_history", [])
        self.landmark_names_history = d.get("landmark_names_history", [])

        max_tags = APP_CONFIG.get("tags_menu_max_items", TAGS_MENU_MAX_ITEMS_DEFAULT)
        self.mru_tags = deque(d.get("mru_tags", []),
                              maxlen=max_tags)
        # The number of the last tag rename that these names have.
        self.last_tag_rename = last_tag_rename(d)

        self._load_shortcuts_config(d)

        # Restore window geometry and state
        if "geometry" in d:
            g = d["geometry"]
            self.setGeometry(g["x"], g["y"], g["w"], g["h"])
        if "window_state" in d:
            self.restoreState(
                QByteArray.fromBase64(d["window_state"].encode()))

    def _load_shortcuts_config(self, config_dict):
        """Loads global, viewer and dialog shortcuts from the configuration
        dictionary."""
        # Load global shortcuts
        self.loaded_global_shortcuts = config_dict.get("global_shortcuts")

        # Load viewer shortcuts
        # 1. Load defaults into a temporary dict.
        default_shortcuts = {}
        for action, (key, mods) in DEFAULT_VIEWER_SHORTCUTS.items():
            if action in VIEWER_ACTIONS:
                desc, _ = VIEWER_ACTIONS[action]
                default_shortcuts[(int(key),
                                   Qt.KeyboardModifiers(mods))] = (action, desc)

        # 2. Load user's config if it exists.
        v_shortcuts = config_dict.get("viewer_shortcuts", [])
        if v_shortcuts:
            user_shortcuts = {
                (k, Qt.KeyboardModifiers(m)): (act, desc)
                for (k, m), (act, desc) in v_shortcuts
            }

            # Configurations older than "compare_3" hold the previous default
            # shortcuts of the number of panes: replace those not customized.
            if all(val[0] != "compare_3" for val in user_shortcuts.values()):
                for count in (1, 2, 4):
                    action = f"compare_{count}"
                    old_key = (int(getattr(Qt, f"Key_{count}")),
                               Qt.KeyboardModifiers(Qt.AltModifier))
                    key, mods = DEFAULT_VIEWER_SHORTCUTS[action]
                    new_key = (int(key), Qt.KeyboardModifiers(mods))
                    if user_shortcuts.get(old_key, ("",))[0] == action and \
                            new_key not in user_shortcuts:
                        user_shortcuts[new_key] = user_shortcuts.pop(old_key)

            # 3. Merge: Start with user's config, then add missing defaults.
            user_actions = {val[0] for val in user_shortcuts.values()}
            user_keys = set(user_shortcuts.keys())

            for key, (action, desc) in default_shortcuts.items():
                if action not in user_actions and key not in user_keys:
                    user_shortcuts[key] = (action, desc)

            self.viewer_shortcuts = user_shortcuts
        else:
            # No user config for viewer shortcuts, just use the defaults.
            self.viewer_shortcuts = default_shortcuts

        # Load dialog shortcuts (duplicate/similar manager dialogs). These
        # are keyed by action name because the same key can be bound in
        # different dialog contexts, so they cannot share the viewer or
        # global shortcut dictionaries.
        default_dialog_shortcuts = {
            action: (int(key), Qt.KeyboardModifiers(mods))
            for action, (key, mods) in DEFAULT_DIALOG_SHORTCUTS.items()
        }
        d_shortcuts = config_dict.get("dialog_shortcuts", [])
        if d_shortcuts:
            user_dialog_shortcuts = {
                action: (k, Qt.KeyboardModifiers(m))
                for action, (k, m) in d_shortcuts
                if action in DIALOG_ACTIONS
            }
            # Start with the user's config, then add missing defaults.
            for action, key_combo in default_dialog_shortcuts.items():
                if action not in user_dialog_shortcuts:
                    user_dialog_shortcuts[action] = key_combo
            self.dialog_shortcuts = user_dialog_shortcuts
        else:
            # No user config for dialog shortcuts, just use the defaults.
            self.dialog_shortcuts = default_dialog_shortcuts

    def get_dialog_shortcut(self, action):
        """Returns the configured shortcut for a dialog action.

        Args:
            action (str): One of the keys in ``DIALOG_ACTIONS``.

        Returns:
            tuple: A ``(key, modifiers)`` tuple with the configured shortcut,
            falling back to the default binding when the action has no user
            override.
        """
        if action in self.dialog_shortcuts:
            return self.dialog_shortcuts[action]
        return DEFAULT_DIALOG_SHORTCUTS.get(
            action, (Qt.Key_unknown, Qt.NoModifier))

    def save_config(self):
        """Saves application settings to the JSON configuration file."""
        follow_tag_renames(self)
        # Update the global APP_CONFIG with the current state of the MainWindow
        APP_CONFIG["history"] = self.history
        APP_CONFIG["thumb_size"] = self.current_thumb_size
        APP_CONFIG["sort_order"] = self.sort_combo.currentIndex()
        APP_CONFIG["view_mode"] = self.view_mode_combo.currentIndex()
        APP_CONFIG["view_mode_tag"] = tag_group_mode_root(
            self.view_mode_combo.currentData()) or ""
        APP_CONFIG["show_viewer_status_bar"] = self.show_viewer_status_bar
        APP_CONFIG["filmstrip_position"] = self.filmstrip_position
        APP_CONFIG["show_filmstrip"] = self.show_filmstrip
        APP_CONFIG["show_faces"] = self.show_faces
        APP_CONFIG["window_state"] = self.saveState().toBase64().data().decode()
        APP_CONFIG["active_dock_tab"] = self.sidebar_tabs.currentIndex()
        APP_CONFIG["active_metadata_tab"] = self.metadata_tabs.currentIndex()
        APP_CONFIG["active_browse_tab"] = self.browse_tabs.currentIndex()
        APP_CONFIG["face_names_history"] = self.face_names_history
        APP_CONFIG["pet_names_history"] = self.pet_names_history
        APP_CONFIG["body_names_history"] = self.body_names_history
        APP_CONFIG["object_names_history"] = self.object_names_history
        APP_CONFIG["landmark_names_history"] = self.landmark_names_history
        APP_CONFIG["mru_tags"] = list(self.mru_tags)

        # Save viewer shortcuts as list for JSON serialization
        v_shortcuts_list = []
        for (k, m), (act, desc) in self.viewer_shortcuts.items():
            try:
                mod_int = int(m)
            except TypeError:
                mod_int = m.value
            v_shortcuts_list.append([[k, mod_int], [act, desc]])
        APP_CONFIG["viewer_shortcuts"] = v_shortcuts_list

        # Save dialog shortcuts as list for JSON serialization
        d_shortcuts_list = []
        for action, (k, m) in self.dialog_shortcuts.items():
            try:
                mod_int = int(m)
            except TypeError:
                mod_int = m.value
            d_shortcuts_list.append([action, [int(k), mod_int]])
        APP_CONFIG["dialog_shortcuts"] = d_shortcuts_list

        # Save global shortcuts
        if hasattr(self, 'shortcut_controller') and self.shortcut_controller:
            g_shortcuts_list = []
            for (k, m), (act, ignore, desc, cat) in \
                    self.shortcut_controller._shortcuts.items():
                try:
                    mod_int = int(m)
                except TypeError:
                    mod_int = m.value
                g_shortcuts_list.append([[k, mod_int], [act, ignore, desc, cat]])
            APP_CONFIG["global_shortcuts"] = g_shortcuts_list

        APP_CONFIG["geometry"] = {"x": self.x(), "y": self.y(),
                                  "w": self.width(), "h": self.height()}

        save_app_config()

    def resizeEvent(self, e):
        """Handles window resize events to trigger a debounced grid refresh."""
        super().resizeEvent(e)
        self.thumbnails_refresh_timer.start()

    def eventFilter(self, source, event):
        """Filters events from child widgets, like viewport resize."""
        mouse_events = (
            QEvent.MouseButtonPress, QEvent.MouseButtonRelease,
            QEvent.MouseButtonDblClick)
        if source is self._thumbnail_viewport and \
                event.type() in mouse_events and event.button() == Qt.LeftButton:
            position = event.position().toPoint()
            index = self.thumbnail_view.indexAt(position)
            if index.isValid() and \
                    self.proxy_model.data(index, ITEM_TYPE_ROLE) == "header":
                control = self.delegate.header_button_at(
                    self.thumbnail_view.visualRect(index), position)
                if control:
                    if event.type() == QEvent.MouseButtonRelease:
                        if control == "previous":
                            self._navigate_to_adjacent_group(index, -1)
                        elif control == "next":
                            self._navigate_to_adjacent_group(index, 1)
                        else:
                            group_name = self.proxy_model.data(
                                index, GROUP_NAME_ROLE)
                            if group_name:
                                self.toggle_group_collapse(group_name)
                    event.accept()
                    return True

        if (source is self.thumbnail_view or
                source is self._thumbnail_viewport) \
                and event.type() == QEvent.KeyPress:
            modifiers = event.modifiers() & (
                Qt.ShiftModifier | Qt.ControlModifier |
                Qt.AltModifier | Qt.MetaModifier)
            shortcut = (event.key(), modifiers)
            rating_actions = getattr(self, "_thumbnail_rating_actions", {})
            if shortcut in rating_actions:
                rating = rating_actions[shortcut]
                self.set_selected_rating(rating)
                event.accept()
                return True
            if source is self.thumbnail_view and event.key() in (
                    Qt.Key_Return, Qt.Key_Enter):
                current_index = self.thumbnail_view.currentIndex()
                if current_index.isValid():
                    self.on_view_double_clicked(current_index)
                event.accept()
                return True
        if source is self._thumbnail_viewport:
            if event.type() == QEvent.Resize:
                self.thumbnails_refresh_timer.start()
            if event.type() in (QEvent.Resize, QEvent.Show):
                self._thumbnail_priority_timer.start()
        return super().eventFilter(source, event)

    def _invalidate_group_header_rows(self):
        self._group_header_rows_cache = None

    def _group_header_neighbor_row(self, current_row, direction):
        """Return the adjacent group header row, or None at either boundary."""
        if self._group_header_rows_cache is None:
            self._group_header_rows_cache = [
                row for row in range(self.proxy_model.rowCount())
                if self.proxy_model.data(
                    self.proxy_model.index(row, 0), ITEM_TYPE_ROLE) == "header"
            ]
        header_rows = self._group_header_rows_cache
        # The rows are ascending: bisect instead of a linear list.index(),
        # since every painted header asks for both of its neighbours.
        position = bisect_left(header_rows, current_row)
        if position == len(header_rows) or header_rows[position] != current_row:
            return None
        target_position = position + direction
        if 0 <= target_position < len(header_rows):
            return header_rows[target_position]
        return None

    def _navigate_to_adjacent_group(self, current_index, direction):
        """Scroll the adjacent group header to the top of the thumbnail view."""
        target_row = self._group_header_neighbor_row(
            current_index.row(), direction)
        if target_row is None:
            return False
        target_index = self.proxy_model.index(target_row, 0)
        self.thumbnail_view.scrollTo(
            target_index, QAbstractItemView.PositionAtTop)
        return True

    def open_current_folder(self):
        """Opens the directory of the selected image in the default file manager."""
        path = self.region_browser.current_path() \
            if MainWindow.is_region_view_active(self) \
            else self.get_current_selected_path()
        if path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))

    def handle_initial_args(self, args):
        """Handles command-line arguments passed to the application at startup."""
        path = " ".join(args).strip()
        full_path = _initial_file_path(args)

        if full_path:
            self.add_to_history(f"file:/{full_path}")
            self._record_search_navigation(f"file:/{full_path}")
            # Refresh combo box with history
            self.update_search_input()  # This is a disk read.
            # The thumbnails show the file's folder, so the search bar does too.
            self._show_search_term(_navigation_term(f"file:/{full_path}"))

            # Open viewer directly
            initial_future = None
            if self._initial_image and self._initial_image[0] == full_path:
                initial_future = self._initial_image[1]
            self._initial_image = None
            self.active_viewer = ImageViewer(
                self.cache, [full_path], 0, initial_tags=None, initial_rating=0,
                parent=self, persistent=True, initial_image_future=initial_future)
            self._setup_viewer_sync(self.active_viewer)
            self.viewers.append(self.active_viewer)
            _forget_when_closed(self, self.active_viewer)
            self.active_viewer.show()
            self.hide()  # Main window is hidden in direct view mode

            # Scan the file's directory in the background for context
            self._scan_all = False
            self.start_scan([full_path, str(Path(full_path).parent)],
                            sync_viewer=True,
                            active_viewer=self.active_viewer,
                            scan_max_level=0)
        else:
            # If not a file, process as a generic term (path, search, or layout)
            self._initial_image = None
            term = path if path.startswith(("search:/", "file:/", "layout:/")) \
                else f"file:/{path}"
            self.process_term(term)

    def set_app_icon(self):
        """Sets the application icon from the current theme."""
        icon = QIcon.fromTheme(ICON_THEME, QIcon.fromTheme(ICON_THEME_FALLBACK))
        self.setWindowIcon(icon)

    # --- Context Menu ---
    def show_context_menu(self, pos):
        """Shows the context menu for the thumbnail view."""
        # Check if clicked on a header (which isn't usually selectable)
        index_at_pos = self.thumbnail_view.indexAt(pos)
        if index_at_pos.isValid() and \
           self.proxy_model.data(index_at_pos, ITEM_TYPE_ROLE) in (
               "directory", "parent_directory"):
            self.show_directory_context_menu(index_at_pos, pos)
            return
        if index_at_pos.isValid() and \
           self.proxy_model.data(index_at_pos, ITEM_TYPE_ROLE) == 'header':
            group_name = self.proxy_model.data(index_at_pos, GROUP_NAME_ROLE)
            if group_name:
                menu = QMenu(self)
                action_toggle = menu.addAction(i18nc("@action:inmenu", "Collapse/Expand Group"))
                action_toggle.triggered.connect(
                    lambda: self.toggle_group_collapse(group_name))
                menu.addSeparator()
                action_select_all = menu.addAction(
                    QIcon.fromTheme("edit-select-all"),
                    i18nc("@action:inmenu", "Select All"))
                action_select_all.triggered.connect(
                    lambda: self._select_group_thumbnails(
                        group_name, QItemSelectionModel.Select))
                action_select_none = menu.addAction(
                    QIcon.fromTheme("edit-clear"),
                    i18nc("@action:inmenu", "Select None"))
                action_select_none.triggered.connect(
                    lambda: self._select_group_thumbnails(
                        group_name, QItemSelectionModel.Deselect))
                action_invert_selection = menu.addAction(
                    QIcon.fromTheme("edit-select-invert"),
                    i18nc("@action:inmenu", "Invert Selection"))
                action_invert_selection.triggered.connect(
                    lambda: self._select_group_thumbnails(
                        group_name, QItemSelectionModel.Toggle))
                menu.exec(self.thumbnail_view.mapToGlobal(pos))
                menu.deleteLater()
                return

        selected_indexes = self.thumbnail_view.selectedIndexes()
        selected_indexes = [
            index for index in selected_indexes
            if self.proxy_model.data(index, ITEM_TYPE_ROLE) == 'thumbnail']
        if not selected_indexes:
            return

        menu = QMenu(self)
        menu.setStyleSheet("QMenu { border: 1px solid #555; }")

        def add_action_with_shortcut(target_menu, text, icon_name, action_name, slot):
            shortcut_str = ""
            if action_name and hasattr(self, 'shortcut_controller'):
                shortcut_map = self.shortcut_controller.action_to_shortcut
                if action_name in shortcut_map:
                    key, mods = shortcut_map[action_name]
                    try:
                        mod_val = int(mods)
                    except TypeError:
                        mod_val = mods.value
                    seq = QKeySequence(mod_val | key)
                    shortcut_str = seq.toString(QKeySequence.NativeText)

            display_text = f"{text}\t{shortcut_str}" if shortcut_str else text
            action = target_menu.addAction(QIcon.fromTheme(icon_name), display_text)
            action.triggered.connect(slot)
            return action

        action_view = menu.addAction(QIcon.fromTheme("image-x-generic"),
                                     i18nc("@action:inmenu", "View"))
        # The view may be rebuilt while the menu is open, which deletes the
        # item of the index: the entries find it again by its path.
        path = self.proxy_model.data(selected_indexes[0], PATH_ROLE)
        action_view.triggered.connect(
            lambda: self.open_viewer(self._proxy_index_of_path(path)))

        menu.addSeparator()

        selection_menu = menu.addMenu(QIcon.fromTheme("edit-select"), i18nc("@title:menu", "Select"))
        add_action_with_shortcut(selection_menu, i18nc("@action:inmenu", "Select All"),
                                 "edit-select-all", "select_all",
                                 self.select_all_thumbnails)
        add_action_with_shortcut(selection_menu, i18nc("@action:inmenu", "Select None"),
                                 "edit-clear", "select_none",
                                 self.select_none_thumbnails)
        add_action_with_shortcut(selection_menu,
                                 i18nc("@action:inmenu", "Invert Selection"),
                                 "edit-select-invert", "invert_selection",
                                 self.invert_selection_thumbnails)
        menu.addSeparator()

        open_submenu = menu.addMenu(QIcon.fromTheme("document-open"),
                                    i18nc("@title:menu", "Open"))
        full_path = os.path.abspath(
            self.proxy_model.data(selected_indexes[0], PATH_ROLE))
        p_data = self.proxy_model.data(selected_indexes[0], PATH_ROLE)
        full_path = os.path.abspath(p_data) if p_data else ""
        self.populate_open_with_submenu(open_submenu, full_path)

        action_open_fullscreen = menu.addAction(
            QIcon.fromTheme("view-fullscreen"),
            i18nc("@action:inmenu", "Open in Fullscreen Viewer"))
        action_open_fullscreen.triggered.connect(
            lambda: self.open_in_fullscreen_viewer(
                self._proxy_index_of_path(path)))

        action_open_location = menu.addAction(QIcon.fromTheme("folder-search"),
                                              i18nc("@action:inmenu", "Open and search location"))
        action_open_location.triggered.connect(
            lambda: self.open_and_search_location(path))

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

        reverse_search_menu = menu.addMenu(
            QIcon.fromTheme("edit-find"), i18nc("@title:menu", "Reverse Image Search"))
        self.populate_reverse_image_search_submenu(
            reverse_search_menu, path)

        quick_tag_paths = []
        for index in selected_indexes:
            image_path = self.proxy_model.data(index, PATH_ROLE)
            extension = os.path.splitext(image_path or "")[1].lower()
            if image_path and extension in IMAGE_EXTENSIONS:
                quick_tag_paths.append(image_path)
        if quick_tag_paths:
            menu.addSeparator()
            self.add_thumbnail_quick_tags_menu(menu, quick_tag_paths)

        if HAVE_IMAGEHASH:
            menu.addSeparator()
            # An image may be selected in several groups.
            selected_paths = {self.proxy_model.data(index, PATH_ROLE)
                              for index in selected_indexes}
            compare_paths = list(dict.fromkeys(quick_tag_paths))
            if len(selected_paths) == 2 and len(compare_paths) == 2:
                action_compare = menu.addAction(
                    QIcon.fromTheme("view-split-left-right"),
                    i18nc("@action:inmenu", "Compare"))
                action_compare.triggered.connect(
                    lambda: self.compare_images(*compare_paths))
            action_find_similar = menu.addAction(QIcon.fromTheme("edit-find"), i18nc("@action:inmenu", "Find similar images"))
            action_find_similar.triggered.connect(lambda: self.find_similar_images(path))

        menu.addSeparator()

        add_action_with_shortcut(menu, i18nc("@action:inmenu", "Rename..."), "edit-rename",
                                 "rename_image",
                                 self.rename_selected_images)

        action_move = menu.addAction(QIcon.fromTheme("edit-move"), i18nc("@action:inmenu", "Move to..."))
        action_move.triggered.connect(self.move_current_image)

        action_copy = menu.addAction(QIcon.fromTheme("edit-copy"), i18nc("@action:inmenu", "Copy to..."))
        action_copy.triggered.connect(self.copy_current_image)

        menu.addSeparator()

        modify_menu = menu.addMenu(QIcon.fromTheme("document-edit"), i18nc("@title:menu", "Modify Image"))

        rotate_menu = modify_menu.addMenu(QIcon.fromTheme("transform-rotate"), i18nc("@title:menu", "Rotate"))

        action_rotate_ccw = rotate_menu.addAction(QIcon.fromTheme("object-rotate-left"),
                                                  i18nc("@action:inmenu", "Left"))
        action_rotate_ccw.triggered.connect(lambda: self.rotate_current_image(-90))

        action_rotate_cw = rotate_menu.addAction(QIcon.fromTheme("object-rotate-right"),
                                                 i18nc("@action:inmenu", "Right"))
        action_rotate_cw.triggered.connect(lambda: self.rotate_current_image(90))

        flip_menu = modify_menu.addMenu(QIcon.fromTheme("transform-flip"), i18nc("@title:menu", "Flip"))

        action_flip_horizontal = flip_menu.addAction(QIcon.fromTheme("object-flip-horizontal"),
                                                     i18nc("@action:inmenu", "Horizontal"))
        action_flip_horizontal.triggered.connect(lambda: self.flip_current_image(horizontal=True))

        action_flip_vertical = flip_menu.addAction(QIcon.fromTheme("object-flip-vertical"),
                                                   i18nc("@action:inmenu", "Vertical"))
        action_flip_vertical.triggered.connect(lambda: self.flip_current_image(horizontal=False))

        if HAVE_EXIV2 and quick_tag_paths:
            modify_menu.addSeparator()
            action_export = modify_menu.addAction(
                QIcon.fromTheme("document-export"),
                i18nc("@action:inmenu", "Export Metadata to the Images..."))
            action_export.triggered.connect(
                lambda: self.show_metadata_export(quick_tag_paths))

        menu.addSeparator()

        # The 'move_to_trash' action now uses the configurable default behavior
        add_action_with_shortcut(menu, i18nc("@action:inmenu", "Move to Trash"), "user-trash",
                                 "move_to_trash",
                                 lambda: self.delete_current_image(permanent=None))
        add_action_with_shortcut(menu, i18nc("@action:inmenu", "Delete"), "edit-delete",
                                 "delete_permanently",
                                 lambda: self.delete_current_image(permanent=True))
        menu.addSeparator()

        clipboard_menu = menu.addMenu(QIcon.fromTheme("edit-copy"),
                                      i18nc("@title:menu", "Clipboard"))

        action_copy_image = clipboard_menu.addAction(QIcon.fromTheme("image-x-generic"),
                                                     i18nc("@action:inmenu", "Copy Image to Clipboard"))
        action_copy_image.triggered.connect(self.copy_image_to_clipboard)
        if len(selected_indexes) > 1:
            action_copy_image.setEnabled(False)

        action_copy_path = clipboard_menu.addAction(
            QIcon.fromTheme("document-properties"), i18nc("@action:inmenu", "Copy File Path"))
        action_copy_path.triggered.connect(self.copy_file_path_to_clipboard)

        action_copy_dir = clipboard_menu.addAction(QIcon.fromTheme("folder"),
                                                   i18nc("@action:inmenu", "Copy Directory Path"))
        action_copy_dir.triggered.connect(self.copy_dir_path)

        menu.addSeparator()
        action_regenerate_thumbnail = menu.addAction(i18nc("@action:inmenu", "Regenerate Thumbnail"))
        action_regenerate_thumbnail.triggered.connect(
            lambda: self.regenerate_thumbnail(path))

        menu.addSeparator()

        action_props = menu.addAction(QIcon.fromTheme("document-properties"),
                                      i18nc("@action:inmenu", "Properties"))
        action_props.triggered.connect(self.show_properties)

        menu.exec(self.thumbnail_view.mapToGlobal(pos))
        menu.deleteLater()

    def add_thumbnail_quick_tags_menu(self, menu, paths):
        """Add the image viewer's quick-tag actions for selected thumbnails."""
        quick_tags_menu = NumberKeyMenu(
            i18nc("@title:menu", "Quick Tags"), menu)
        quick_tags_menu.setIcon(QIcon.fromTheme("tag"))
        menu.addMenu(quick_tags_menu)
        if not paths:
            quick_tags_menu.setEnabled(False)
            return

        tags_by_path = {}
        for path in paths:
            item_index = self._path_to_model_index.get(
                os.path.abspath(os.path.expanduser(path)))
            if item_index and item_index.isValid():
                item = self.thumbnail_model.itemFromIndex(_model_index(item_index))
                tags = item.data(TAGS_ROLE) if item else None
            else:
                tags = None
            if tags is None:
                tags = load_common_metadata(path).tags
            tags_by_path[path] = set(tags or [])

        all_tags = set.union(*tags_by_path.values()) if tags_by_path else set()
        common_tags = set.intersection(*tags_by_path.values()) \
            if tags_by_path else set()
        mru_tags = [tag for tag in self.mru_tags if tag not in common_tags]

        def add_mru_action(target, label, tag):
            action = target.addAction(label)
            action.setCheckable(True)
            action.setChecked(False)
            action.triggered.connect(
                lambda checked, tag=tag:
                self.apply_quick_tag_to_selection(tag, checked, paths))
            return action

        plain = plain_quick_tags()
        if plain:
            for tag in mru_tags:
                add_mru_action(quick_tags_menu, tag, tag)
        else:
            # The latest quick tags, then all of them grouped by level
            recent = mru_tags[:QUICK_TAGS_RECENT_COUNT]
            # Selected by the keys 1 to 5
            for number, tag in enumerate(recent, 1):
                set_number_key(
                    add_mru_action(quick_tags_menu, menu_label(tag), tag),
                    number)
            if recent:
                quick_tags_menu.addSeparator()
            add_quick_tag_tree(quick_tags_menu, mru_tags, add_mru_action)

        if mru_tags:
            quick_tags_menu.addSeparator()

        # Its mnemonic (A) selects it
        add_tag_action = quick_tags_menu.addAction(
            with_mnemonic_hint(i18nc("@action:inmenu", "&Add tag")))
        add_tag_action.triggered.connect(
            lambda: self.add_quick_tag_to_selection(paths))

        current_tags_to_show = all_tags - set(mru_tags)
        if current_tags_to_show:
            quick_tags_menu.addSeparator()
            for tag in sorted(current_tags_to_show,
                              key=None if plain else quick_tag_sort_key):
                action = quick_tags_menu.addAction(
                    tag if plain else menu_label(tag))
                action.setCheckable(True)
                action.setChecked(tag in common_tags)
                action.triggered.connect(
                    lambda checked, tag=tag:
                    self.apply_quick_tag_to_selection(tag, checked, paths))

    def apply_quick_tag_to_selection(self, tag, add_tag, paths):
        """Add a tag to some files, or remove it from them.

        Args:
            tag (str): The full tag.
            add_tag (bool): Add the tag instead of removing it.
            paths (list[str]): The files.
        """
        failed_paths = []
        added_tag = False
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for path in paths:
                try:
                    change_file_tags(
                        path, lambda tags: tags | {tag} if add_tag else tags - {tag})
                except OSError as exc:
                    logger.warning("Could not save the tags of %s: %s", path, exc)
                    failed_paths.append(path)
                    continue

                if add_tag:
                    added_tag = True
                self.update_metadata_for_path(path, refresh=False)
            # One sidebar refresh and filter pass for all the files
            self._refresh_after_metadata_change()

            if added_tag:
                self.add_to_mru_tags(tag)
        finally:
            QApplication.restoreOverrideCursor()
        if failed_paths:
            QMessageBox.critical(
                self, i18nc("@title:window", "Error"),
                i18ncp("@info", "The tags of %1 file could not be saved:\n%2",
                       "The tags of %1 files could not be saved:\n%2",
                       len(failed_paths), "\n".join(failed_paths[:20])))

    def add_quick_tag_to_selection(self, paths):
        """Prompt for a tag and add it to all selected image thumbnails."""
        dialog = TagSelectorDialog(self)
        if dialog.exec() == QDialog.Accepted:
            tag = dialog.get_selected_tag()
            if tag:
                self.apply_quick_tag_to_selection(tag, True, paths)

    def show_directory_context_menu(self, proxy_index, pos):
        """Show only navigation and system-open actions for a directory."""
        path = self.proxy_model.data(proxy_index, PATH_ROLE)
        if not path:
            return
        is_parent = self.proxy_model.data(
            proxy_index, ITEM_TYPE_ROLE) == "parent_directory"
        menu = QMenu(self)
        open_menu = menu.addMenu(
            QIcon.fromTheme("document-open"), i18nc("@title:menu", "Open"))
        self.populate_open_with_submenu(
            open_menu, path, mime_type="inode/directory")
        if not is_parent:
            menu.addAction(
                QIcon.fromTheme("folder-search"),
                i18nc("@action:inmenu", "Open and search location")
            ).triggered.connect(lambda: self.open_and_search_location(path))
        menu.addAction(
            QIcon.fromTheme("system-run"),
            i18nc("@action:inmenu", "Open with Dolphin")
        ).triggered.connect(lambda: subprocess.Popen(["dolphin", path]))
        if is_parent:
            menu.addSeparator()
            self._add_shortcut_menu_action(
                menu, "go-up", i18nc("@action:inmenu", "Go up folder"),
                "go_up_folder", self.open_parent_folder)
            self._add_shortcut_menu_action(
                menu, "go-next", i18nc("@action:inmenu", "Next folder"),
                "next_folder", lambda: self.open_sibling_folder(1))
            self._add_shortcut_menu_action(
                menu, "go-previous", i18nc("@action:inmenu", "Previous folder"),
                "previous_folder", lambda: self.open_sibling_folder(-1))
        menu.exec(self.thumbnail_view.mapToGlobal(pos))
        menu.deleteLater()

    def is_parent_folder_shown(self):
        """Return whether the view has the thumbnail of the parent folder."""
        # It is always the first row, and grouped views filter it out.
        return (self.thumbnail_view.isVisible()
                and self.proxy_model.index(0, 0).data(ITEM_TYPE_ROLE)
                == "parent_directory")

    def open_parent_folder(self):
        """Open the folder of the parent folder thumbnail, the first row.

        The folder left is selected there.
        """
        root = self._directory_navigation_root
        self.open_and_search_location(
            self.proxy_model.index(0, 0).data(PATH_ROLE),
            select_paths=[root] if root else None)

    def open_sibling_folder(self, step):
        """Open the folder next to the one shown, in their parent folder.

        The current folder is opened again if there are no more.

        Args:
            step (int): 1 for the next folder, -1 for the previous one.
        """
        root = self._directory_navigation_root
        if not root:
            return
        mode = self.sort_combo.currentData() or ""
        self.open_and_search_location(_sibling_folder(
            root, step, by_date=mode.startswith("date"),
            descending=_sort_descending(self)))

    def open_and_search_location(self, path, select_paths=None):
        """Navigate using the same search flow as the existing context action.

        Args:
            path (str): The folder to open, or a file in it.
            select_paths (list): Paths to select once the scan finishes.
        """
        if not path:
            return
        target = path if os.path.isdir(path) else os.path.dirname(path)
        self.process_term(f"file:/{target}", select_paths=select_paths)

    def open_reverse_image_search(self, image_path, engines=None):
        """Send an image to the search engines and open their results in a browser."""
        if not image_path or not os.path.isfile(image_path):
            QMessageBox.critical(self, i18nc("@title:window", "Error"), i18nc("@info", "File not found"))
            return

        if not APP_CONFIG.get("reverse_image_search_confirmed", False):
            box = QMessageBox(QMessageBox.Question, i18nc("@title:window", "Reverse Image Search"),
                              i18nc(
                                  "@info",
                                  "The image will be sent to the selected search engines (Bing, Google Lens, TinEye or "
                                  "Yandex), which may keep it according to their own policies. Continue?"),
                              QMessageBox.Yes | QMessageBox.No, self)
            box.setDefaultButton(QMessageBox.No)
            dont_ask = QCheckBox(i18nc("@option:check", "Don't ask again"))
            box.setCheckBox(dont_ask)
            if box.exec() != QMessageBox.Yes:
                return
            if dont_ask.isChecked():
                APP_CONFIG["reverse_image_search_confirmed"] = True
                save_app_config()

        # Image preparation and upload can take seconds: run off the GUI thread.
        worker = _ReverseSearchThread(image_path, engines, self)
        worker.urls_ready.connect(self._on_reverse_search_ready)
        worker.failed.connect(
            lambda message: QMessageBox.critical(self, i18nc("@title:window", "Error"), message))
        worker.finished.connect(worker.deleteLater)
        self.status_lbl.setText(i18nc("@label", "Reverse Image Search") + "…")
        worker.start()

    def _on_reverse_search_ready(self, urls, errors):
        from .reverse_image_search import SEARCH_ENGINES, open_search_urls
        self.status_lbl.setText(i18nc("@label", "Ready"))
        open_search_urls(urls)
        if errors:
            details = "\n".join(
                f"{SEARCH_ENGINES[engine]['name']}: {message}"
                for engine, message in errors.items())
            QMessageBox.warning(
                self, i18nc("@title:window", "Reverse Image Search"),
                i18nc("@info", "Some search engines could not be queried:\n%1", details))

    def populate_reverse_image_search_submenu(self, menu, image_path):
        """Adds the all-engines and per-engine reverse-search actions."""
        menu.addAction(i18nc("@action:inmenu", "All available")).triggered.connect(
            lambda checked=False:
            self.open_reverse_image_search(image_path))
        menu.addSeparator()
        for label, engine in (
                (i18nc("@label", "Bing"), "bing"),
                (i18nc("@label", "Google"), "google"),
                (i18nc("@label", "TinEye"), "tineye"),
                (i18nc("@label", "Yandex"), "yandex")):
            menu.addAction(label).triggered.connect(
                lambda checked=False, selected_engine=engine:
                self.open_reverse_image_search(
                    image_path, engines=[selected_engine]))

    def toggle_group_collapse(self, group_name):
        """Toggles the collapsed state of a group."""
        expanding = group_name in self.proxy_model.collapsed_groups
        if expanding:
            self.proxy_model.collapsed_groups.remove(group_name)
        else:
            self.proxy_model.collapsed_groups.add(group_name)
        self._invalidate_group_header_rows()
        self.proxy_model.invalidate()
        self._visible_paths_cache = None
        self._schedule_section_scrubber_update()
        if expanding:
            QTimer.singleShot(
                0, lambda group_name=group_name: self._scroll_to_group(
                    group_name))

    def _scroll_to_group(self, group_name):
        """Bring a group's header and visible thumbnails into the viewport."""
        if group_name in self.proxy_model.collapsed_groups:
            return False
        for row in range(self.proxy_model.rowCount()):
            index = self.proxy_model.index(row, 0)
            if self.proxy_model.data(index, ITEM_TYPE_ROLE) == "header" and \
                    self.proxy_model.data(index, GROUP_NAME_ROLE) == group_name:
                self.thumbnail_view.scrollTo(
                    index, QAbstractItemView.PositionAtTop)
                return True
        return False

    def regenerate_thumbnail(self, path):
        """Regenerates the thumbnail for the specified path."""
        if not path:
            return

        generator = self.thumbnail_generator
        running = generator and generator.isRunning()
        if running:
            self._thumbnail_generation += 1
            # Its results are ignored from now on; it ends on its own.
            generator.stop(timeout_ms=0)

        QPixmapCache.clear()
        self.cache.invalidate_path(path)
        for i, data in enumerate(self.found_items_data):
            if data[0] == path:
                self.found_items_data[i] = (data[0], None, *data[2:])
                break
        self._model_update_queue = deque(
            (data[0], None, *data[2:]) if data[0] == path else data
            for data in self._model_update_queue
        )
        persistent_index = self._path_to_model_index.get(path)
        if persistent_index is not None and persistent_index.isValid():
            item = self.thumbnail_model.itemFromIndex(_model_index(persistent_index))
            if item:
                item.setData(None, IMAGE_DATA_ROLE)
        self.thumbnail_view.viewport().update()

        if running:
            size = self._get_tier_for_size(self.current_thumb_size)
            self._start_thumbnail_generator(
                self.get_all_image_paths(), size,
                force_thumbnail_refresh=generator.force_thumbnail_refresh)
            self.thumbnail_generator.prioritize(
                [path] + self._priority_thumbnail_paths())
        else:
            self._queue_thumbnail_refresh(path)

    def get_app_info(self, desktop_file_id):
        """Gets the readable name and icon of an application from its .desktop file."""
        if desktop_file_id in self._app_info_cache:
            return self._app_info_cache[desktop_file_id]

        desktop_file_id = desktop_file_id.split(':')[-1].strip()
        desktop_path = desktop_file_id
        if not desktop_path.startswith("/"):
            # Search in standard application paths including flatpak/snap/local
            search_paths = [
                "/usr/share/applications",
                os.path.expanduser("~/.local/share/applications"),
                "/usr/local/share/applications",
                "/var/lib/flatpak/exports/share/applications",
                "/var/lib/snapd/desktop/applications"
            ]

            if "XDG_DATA_DIRS" in os.environ:
                for path in os.environ["XDG_DATA_DIRS"].split(":"):
                    if path:
                        app_path = os.path.join(path, "applications")
                        if app_path not in search_paths:
                            search_paths.append(app_path)

            for path in search_paths:
                full_p = os.path.join(path, desktop_file_id)
                if os.path.exists(full_p):
                    desktop_path = full_p
                    break

        name = ""
        icon = ""
        try:
            if os.path.exists(desktop_path):
                name = subprocess.check_output(
                    ["kreadconfig6", "--file", desktop_path,
                     "--group", "Desktop Entry", "--key", "Name"],
                    text=True
                ).strip()

                icon = subprocess.check_output(
                    ["kreadconfig6", "--file", desktop_path,
                     "--group", "Desktop Entry", "--key", "Icon"],
                    text=True
                ).strip()
        except Exception:
            pass

        if not name:
            name = os.path.basename(
                desktop_file_id).replace(".desktop", "").capitalize()

        result = (name, icon, desktop_path)
        self._app_info_cache[desktop_file_id] = result
        return result

    def populate_open_with_submenu(self, menu, full_path, mime_type=None):
        """Populates the 'Open With' submenu with associated applications."""
        if not full_path:
            return
        try:
            # 1. Get the mimetype of the file. QMimeDatabase uses the same
            # shared-mime-info data as kmimetypefinder, without starting a
            # process on every context menu.
            mime_query = mime_type or \
                QMimeDatabase().mimeTypeForFile(full_path).name()

            if mime_query in self._open_with_cache:
                app_entries = self._open_with_cache[mime_query]
            else:
                # 2. Query for associated applications using 'gio mime'
                apps_cmd = ["gio", "mime", mime_query]
                output = subprocess.check_output(apps_cmd, text=True).splitlines()

                app_entries = []
                seen_resolved_paths = set()  # For deduplication based on resolved path

                for line in output:
                    line = line.strip()
                    if ":" not in line and line.endswith(".desktop"):
                        app_name, icon_name, resolved_path = self.get_app_info(line)
                        if resolved_path in seen_resolved_paths:
                            continue
                        seen_resolved_paths.add(resolved_path)
                        # Store original line for gtk-launch
                        app_entries.append((app_name, icon_name, line))
                self._open_with_cache[mime_query] = app_entries

            if not app_entries:
                menu.addAction(i18nc("@action:inmenu", "No apps found")).setEnabled(False)
            else:
                for app_name, icon_name, desktop_file_id_from_gio_mime in app_entries:
                    icon = QIcon.fromTheme(icon_name) if icon_name else QIcon()
                    action = menu.addAction(icon, app_name)
                    action.triggered.connect(
                        lambda checked=False, df=desktop_file_id_from_gio_mime:
                        subprocess.Popen(["gtk-launch", df, full_path]))

            # menu.addSeparator()
            # action_other = menu.addAction(QIcon.fromTheme("applications-other"),
            #                               i18nc("@label", "Open with other application..."))
            # action_other.triggered.connect(
            #     lambda: self.open_with_system_chooser(full_path))
        except Exception:
            action = menu.addAction(i18nc("@action:inmenu", "Error listing apps"))
            action.setEnabled(False)

    def open_with_system_chooser(self, path):
        """Opens the system application chooser using xdg-desktop-portal."""
        if not path:
            return

        # Use QDBusMessage directly to avoid binding issues with
        # QDBusInterface.asyncCall
        msg = QDBusMessage.createMethodCall(
            "org.freedesktop.portal.Desktop",
            "/org/freedesktop/portal/desktop",
            "org.freedesktop.portal.OpenURI",
            "OpenURI"
        )
        # Arguments: parent_window (str), uri (str), options (dict/a{sv})
        msg.setArguments(["", QUrl.fromLocalFile(path).toString(), {"ask": True}])
        QDBusConnection.sessionBus().call(msg, QDBus.NoBlock)

    def copy_image_to_clipboard(self):
        """Copies the full image of the selected thumbnail to the clipboard."""
        path = self.get_current_selected_path()
        if not path:
            return
        # This is a disk read, but it's on user action.
        img = QImage(path)
        if not img.isNull():
            QApplication.clipboard().setImage(img)

    def copy_file_path_to_clipboard(self):
        """Copies the file path(s) of the selected image(s) to the clipboard."""
        paths = self.get_selected_paths()
        if not paths:
            return
        paths = [f"'{p}'" for p in paths]
        QApplication.clipboard().setText("\n".join(paths))

    def copy_dir_path(self):
        """Copies the directory path(s) of the selected image(s) to the clipboard."""
        paths = self.get_selected_paths()
        if not paths:
            return
        dir_paths = sorted(list(set(os.path.dirname(p) for p in paths)))
        dir_paths = [f"'{p}'" for p in dir_paths]
        QApplication.clipboard().setText("\n".join(dir_paths))

    def show_properties(self):
        """Shows the custom properties dialog for the selected file."""
        full_path = self.get_current_selected_path()
        if not full_path:
            return
        full_path = os.path.abspath(full_path)

        # Extract metadata from selected item
        tags = []
        rating = 0
        selected_indexes = self.thumbnail_view.selectedIndexes()
        selected_image = next(
            (idx for idx in selected_indexes
             if self.proxy_model.data(idx, ITEM_TYPE_ROLE) == 'thumbnail'),
            None)
        if selected_image:
            idx = selected_image
            tags = self.proxy_model.data(idx, TAGS_ROLE)
            rating = self.proxy_model.data(idx, RATING_ROLE) or 0

        dlg = PropertiesDialog(
            full_path, initial_tags=tags, initial_rating=rating, parent=self)
        dlg.exec()

    def open_in_fullscreen_viewer(self, proxy_index):
        """Opens the selected image in a new ImageViewer in fullscreen mode."""
        viewer = self.open_viewer(proxy_index)
        if viewer:
            viewer.toggle_fullscreen()

    def _cache_busy_message(self):
        """Return why the cache cannot be cleared now, or None if it can.

        These operations use the cache all the time they last, also between
        two accesses to it. ThumbnailCache.clear_cache detects any other.
        """
        if self._cache_cleaner_running():
            return i18nc("@info", "Cache maintenance is running. Try again when it finishes.")
        # The scanner thread keeps running, idle, once the images are loaded,
        # and one stopped halfway leaves _is_loading set.
        loading = (self._is_loading and self.scanner is not None
                   and self.scanner.isRunning())
        generator = self.thumbnail_generator
        if loading or (generator is not None and generator.isRunning()):
            return i18nc("@info", "Images are being loaded. Try again when it finishes.")
        return None

    def _inform_cache_busy(self, message):
        """Tell the user that the cache cannot be cleared now."""
        QMessageBox.information(
            self, i18nc("@title:window", "Confirm Clear Cache"), message)

    def clear_thumbnail_cache(self):
        """Clears the entire in-memory and on-disk thumbnail cache.

        Nothing is cleared while the cache is being used.
        """
        busy = self._cache_busy_message()
        if busy:
            self._inform_cache_busy(busy)
            return
        confirm = QMessageBox(self)
        confirm.setIcon(QMessageBox.Warning)
        confirm.setWindowTitle(i18nc("@title:window", "Confirm Clear Cache"))
        confirm.setText(i18nc("@info", "Are you sure you want to permanently delete the entire thumbnail cache?"))
        confirm.setInformativeText(i18nc(
            "@info",
            "This will remove all cached thumbnails from memory and disk. They will be regenerated as you browse, which may "
            "be slow. This action cannot be undone."))
        confirm.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        confirm.setDefaultButton(QMessageBox.No)
        if confirm.exec() != QMessageBox.Yes:
            return

        # Something may have started while the question was open.
        busy = self._cache_busy_message()
        if busy:
            self._inform_cache_busy(busy)
            return
        try:
            self.cache.clear_cache()
        except CacheBusyError as e:
            logger.info("Cache not cleared: %s", e)
            self._inform_cache_busy(i18nc(
                "@info", "The cache is being used by another operation or another window of the application. "
                "Wait for it to finish and try again."))
            return
        except OSError as e:
            logger.warning("Cannot delete the thumbnail cache: %s", e)
            QMessageBox.warning(
                self, i18nc("@title:window", "Error"),
                i18nc("@info", "The cache could not be deleted: %1", str(e)))
            return
        QPixmapCache.clear()
        _notify_region_browser(self, "clear_crops")
        self.status_lbl.setText(i18nc("@label", "Thumbnail cache cleared."))

    def on_fs_file_created(self, path):
        """Handles a new file being created in a monitored directory."""
        path = os.path.abspath(path)
        if _is_app_change(self, path):
            return
        if path in self._known_paths and path not in self._pending_fs_deletes:
            # Replaced with another file, as many programs do to save.
            self.on_fs_file_modified(path)
            return
        if not _is_in_view(self, path):
            return
        # Add to batch queue and (re)start the debounce timer
        self._fs_created_queue.add(path)
        self._fs_created_timer.start()

    def _process_fs_created_batch(self):
        """Processes all accumulated file creation events at once."""
        paths = list(self._fs_created_queue)
        self._fs_created_queue.clear()

        valid_new_items = []
        for p in paths:
            p = os.path.abspath(p)
            if os.path.exists(p) and p not in self._known_paths:
                if os.path.splitext(p)[1].lower() in IMAGE_EXTENSIONS:
                    valid_new_items.append(p)

        if not valid_new_items:
            return

        # If the batch is very large, a full scan is more efficient than individual
        # stats
        if len(valid_new_items) > 50:
            self.refresh_content()
            return

        # For smaller batches, process metadata and update model
        for path in valid_new_items:
            try:
                res = load_common_metadata(path)
                stat_res = os.stat(path)
                mtime = stat_res.st_mtime
                inode = stat_res.st_ino
                dev = stat_res.st_dev

                # tuple: (path, qi, mtime, tags, rating, inode, dev)
                new_item_data = (path, None, mtime, res.tags, res.rating, inode, dev)
                self.found_items_data.append(new_item_data)
                self._update_extension_filter_list([path])
                self._known_paths.add(path)
                self.proxy_model.add_to_cache(path, res.tags)
            except Exception:
                continue

        # Trigger an incremental rebuild of the view
        self.rebuild_view()

        # Start background generation for the new items
        if not self._is_loading:
            self.generate_missing_thumbnails(self._current_thumb_tier)

        if len(valid_new_items) == 1:
            self.status_lbl.setText(i18nc(
                "@info:status", "New file: %1",
                os.path.basename(valid_new_items[0])))
        else:
            self.status_lbl.setText(i18ncp(
                "@info:status", "%1 new file", "%1 new files",
                len(valid_new_items)))

    def on_fs_file_deleted(self, path):
        """Handles a file being deleted from a monitored directory."""
        path = os.path.abspath(path)
        if _is_app_change(self, path):
            return
        if path not in self._known_paths:
            return  # Not a file we're tracking

        # Deleting many files sends one event per file: collect them and
        # process them together, with a single list pass and rebuild.
        self._pending_fs_deletes.add(path)
        self._fs_delete_timer.start()

    def _process_pending_fs_modified(self):
        """Refreshes views once for all the externally modified files."""
        written = self._pending_fs_modified & self._known_paths
        attributes = getattr(self, "_pending_fs_attributes", set()) \
            & self._known_paths
        self._pending_fs_modified = set()
        self._pending_fs_attributes = set()
        paths = written | attributes
        if not paths:
            return

        # Handle grouped vs flat views
        is_grouped = self.view_mode_combo.currentIndex() > 0
        if is_grouped:
            # Grouped views need a full rebuild to ensure correct group headers and order
            self.rebuild_view(full_reset=True)
        else:
            # Flat view: invalidate proxy model to update sorting and filtering on the item
            self.proxy_model.invalidate()

        if written:
            self._queue_thumbnail_refresh(list(written))

        # Update sidebar/status panel if a modified file is selected
        if not paths.isdisjoint(self.get_selected_paths()):
            self.update_tag_edit_widget()
            self.update_info_widget()

        # Update other open viewers showing these files
        _refresh_viewers_metadata(self, attributes - written)
        _reload_viewers_image(self, written)
        for v in list(self.viewers):
            try:
                if isinstance(v, ImageViewer) and v.isVisible() and \
                        not written.isdisjoint(v.controller.image_list):
                    v.populate_filmstrip()
            except RuntimeError:
                continue

        if len(paths) == 1:
            self.status_lbl.setText(i18nc(
                "@info:status", "File modified: %1",
                os.path.basename(next(iter(paths)))))
        else:
            self.status_lbl.setText(i18ncp(
                "@info:status", "%1 file modified", "%1 files modified",
                len(paths)))

    def _process_pending_fs_deletes(self):
        """Applies the externally deleted files collected so far, in one go."""
        paths = self._pending_fs_deletes
        self._pending_fs_deletes = set()
        paths = {p for p in paths if p in self._known_paths}
        if not paths:
            return

        # Pending moves first: a renamed file may be the one deleted.
        _flush_moved_files(self)
        identities = _file_identities(self, paths)

        # Remove from internal data structures (one O(N) pass)
        self.found_items_data = [item for item in self.found_items_data
                                 if item[0] not in paths]
        for path in paths:
            self._known_paths.discard(path)
            self.proxy_model.remove_from_cache(path)
            self.cache.invalidate_path(path)  # Clear from cache
        _notify_region_browser(self, "notify_forget", paths)
        _clean_deleted_files(self, external=identities)

        _forget_in_viewers(paths)

        # Invalidate caches that might hold references to the deleted paths
        self._visible_paths_cache = None
        self.rebuild_view()
        if len(paths) == 1:
            self.status_lbl.setText(i18nc(
                "@info:status", "File deleted: %1",
                os.path.basename(next(iter(paths)))))
        else:
            self.status_lbl.setText(i18ncp(
                "@info:status", "%1 file deleted", "%1 files deleted",
                len(paths)))

    def on_fs_file_moved(self, old_path, new_path):
        """Handles a file being renamed or moved."""
        old_path = os.path.abspath(old_path)
        new_path = os.path.abspath(new_path)

        if _is_app_change(self, old_path, new_path):
            return

        is_old_img = os.path.splitext(old_path)[1].lower() in IMAGE_EXTENSIONS
        is_new_img = os.path.splitext(new_path)[1].lower() in IMAGE_EXTENSIONS

        if is_old_img and is_new_img:
            if old_path in self._known_paths and \
                    new_path in self._known_paths:
                # It replaced another image that is shown too.
                self.on_fs_file_deleted(old_path)
                self.on_fs_file_created(new_path)
            elif old_path in self._known_paths and (
                    _is_in_view(self, new_path) or not self._scanned_folders
                    and not trash.is_trashed(new_path)):
                # The images of a search are not looked for again.
                self.propagate_rename(old_path, new_path, defer=True)
            elif old_path in self._known_paths:
                # Like one that leaves the watched folders, but its data
                # follows it, unless it may be restored.
                if not trash.is_trashed(new_path):
                    _queue_moved_file(self, old_path, new_path)
                self.on_fs_file_deleted(old_path)
            else:
                self.on_fs_file_created(new_path)
        elif is_old_img:
            # Moved out or renamed to non-image
            self.on_fs_file_deleted(old_path)
        elif is_new_img:
            # Moved in from outside
            self.on_fs_file_created(new_path)

    def on_fs_file_attributes_changed(self, path):
        """Handles new tags, rating or dates of a file, with the same image."""
        self.on_fs_file_modified(path, only_attributes=True)

    def on_fs_file_modified(self, path, only_attributes=False):
        """Handles a file being modified in a monitored directory.

        Args:
            path (str): The file.
            only_attributes (bool): Nothing was written in it, so that its
                thumbnails are still good, unless its date changed.
        """
        path = os.path.abspath(path)
        if path not in self._known_paths:
            return  # Not a file we're tracking

        # If this modification was initiated by the app, ignore it
        if _is_app_change(self, path):
            return

        # External modification: refresh thumbnail, metadata, name
        try:
            new_stat = os.stat(path)
            new_mtime = new_stat.st_mtime

            # Invalidate the cache to force thumbnail regeneration.
            # QPixmapCache keys include the mtime, so a changed mtime already
            # misses; clearing the whole app-wide cache is only needed when
            # the mtime stayed the same.
            old_mtime = None
            p_idx = self._path_to_model_index.get(path)
            if p_idx is not None and p_idx.isValid():
                old_mtime = self.thumbnail_model.data(
                    _model_index(p_idx), MTIME_ROLE)
            same_mtime = old_mtime is not None and \
                int(old_mtime * 1000) == int(new_mtime * 1000)
            only_attributes = only_attributes and same_mtime
            if only_attributes:
                _notify_region_browser(self, "notify_tags_changed", [path])
            else:
                if same_mtime or old_mtime is None:
                    QPixmapCache.clear()
                self.cache.invalidate_path(path)
                # The regions may have changed too (read them again).
                _notify_region_browser(self, "notify_file_modified", path)

            # Re-read metadata from disk
            res = _reread_metadata(self.cache, path)
            if res is None:
                return  # Deleted meanwhile.

            # Update our internal tracking list
            self._update_internal_data(
                path, mtime=new_mtime, tags=res.tags, rating=res.rating,
                inode=new_stat.st_ino, dev=new_stat.st_dev)

            # Update proxy filter cache
            self.proxy_model.add_to_cache(path, res.tags)

            # Update the standard item in the model directly
            if path in self._path_to_model_index:
                p_idx = self._path_to_model_index[path]
                if p_idx.isValid():
                    item = self.thumbnail_model.itemFromIndex(_model_index(p_idx))
                    if item:
                        # Refresh name in case it changed
                        basename = os.path.basename(path)
                        item.setText(basename)

                        # Update metadata roles
                        item.setData(new_mtime, MTIME_ROLE)
                        _set_sort_keys(item, item.text(), new_mtime)
                        item.setData(res.tags, TAGS_ROLE)
                        item.setData(res.rating, RATING_ROLE)
                        item.setData(new_stat.st_ino, INODE_ROLE)
                        item.setData(new_stat.st_dev, DEVICE_ROLE)

                        # Clear fallback scan thumbnail to force high-res reload
                        if not only_attributes:
                            item.setData(None, IMAGE_DATA_ROLE)

                        # Update tooltip with new tags
                        item.setToolTip(_thumbnail_tooltip(path, res.tags))

                        # Notify views that this item has changed
                        source_index = _model_index(p_idx)
                        self.thumbnail_model.dataChanged.emit(source_index, source_index)

            # The view rebuild, thumbnail regeneration and viewer refresh are
            # costly: batch them, since a bulk edit sends one event per file.
            (self._pending_fs_attributes if only_attributes
             else self._pending_fs_modified).add(path)
            self._fs_modified_timer.start()
        except Exception:
            # Fallback to full refresh if error occurs
            self.refresh_content()

    def _mark_path_as_app_modified(self, path):
        """Marks a path as being modified by the application to ignore FS events."""
        path = os.path.abspath(path)
        self._paths_being_modified_by_app.add(path)
        timer = self._app_modified_path_timers.get(path)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(10000)
            timer.timeout.connect(
                lambda: self._expire_app_modified_path(path))
            self._app_modified_path_timers[path] = timer
        timer.start()

    def _expire_app_modified_path(self, path):
        """Stop suppressing watcher events after the final app mutation."""
        timer = self._app_modified_path_timers.pop(path, None)
        if timer is not None:
            timer.deleteLater()
        self._paths_being_modified_by_app.discard(path)
        _check_ignored_events(self, path)

    def on_fs_watcher_status_changed(self, is_monitoring):
        """Updates the UI indicator for the FileSystemWatcher."""
        if is_monitoring:
            self.fs_watcher_status_lbl.setPixmap(
                QIcon.fromTheme("folder-open").pixmap(16, 16))
            self.fs_watcher_status_lbl.show()
        else:
            self.fs_watcher_status_lbl.hide()

    def on_fs_directory_modified(self, path):
        """Handles a directory being modified (e.g., new subfolder, mass changes)."""
        # Trigger a debounced full refresh. This is useful for syncing large
        # external changes (bulk operations, directory deletions) that are
        # more robustly handled by a full scan than incremental updates.
        if not self._is_loading and not self.is_cleaning:
            self._fs_dir_refresh_timer.start()

    def on_fs_directory_moved(self, old_path, new_path):
        """Handles a directory being renamed or moved."""
        # For directory moves, a full refresh is the most reliable way to sync
        # since all child paths have changed and individual file move signals
        # might not be emitted for every item inside.
        self.on_fs_directory_modified(new_path)

    def propagate_rename(self, old_path, new_path, source_viewer=None,
                         defer=False):
        """Propagates a file rename across the application.

        Args:
            old_path (str): The path before the rename (no longer on disk).
            new_path (str): The new path.
            source_viewer (ImageViewer | None): The viewer that renamed it.
            defer (bool): Update the reference faces and the duplicate cache
                with the next moves (external renames come one by one).
        """
        old_path = os.path.abspath(old_path)
        new_path = os.path.abspath(new_path)
        _queue_moved_file(self, old_path, new_path)
        if not defer:
            _flush_moved_files(self)

        self._visible_paths_cache = None
        # Update found_items_data to ensure consistency on future rebuilds
        current_tags = None
        i = _find_item_data_index(self, old_path)
        if i is not None:
            item_data = self.found_items_data[i]
            # tuple structure: (path, qi, mtime, tags, rating, inode, dev)
            self.found_items_data[i] = (new_path,) + item_data[1:]
            self._found_items_index.pop(old_path, None)
            self._found_items_index[new_path] = i
            current_tags = item_data[3]
            self._known_paths.discard(old_path)
            self._known_paths.add(new_path)

        # Update proxy model cache to avoid stale entries
        self.proxy_model.remove_from_cache(old_path)
        if current_tags is not None:
            self.proxy_model.add_to_cache(new_path, current_tags)

        # Update the main model
        if old_path in self._path_to_model_index:
            p_idx = self._path_to_model_index.pop(old_path)
            if p_idx.isValid():
                item = self.thumbnail_model.itemFromIndex(_model_index(p_idx))
                if item:
                    item.setData(new_path, PATH_ROLE)
                    item.setText(os.path.basename(new_path))
                    _set_sort_keys(item, os.path.basename(new_path),
                                   item.data(MTIME_ROLE))
                    item.setData(os.path.dirname(new_path), DIR_ROLE)
                    # Actualizar el tooltip ya que contiene la ruta antigua
                    tags = item.data(TAGS_ROLE) or []
                    tooltip_text = f"{os.path.basename(new_path)}\n{new_path}"
                    if tags:
                        display_tags = [t.split('/')[-1] for t in tags]
                        tooltip_text += f"\n{i18nc("@title:tab", "Tags")}: {', '.join(display_tags)}"
                    item.setToolTip(tooltip_text)

                    self._path_to_model_index[new_path] = p_idx
                    source_index = _model_index(p_idx)
                    self.thumbnail_model.dataChanged.emit(source_index, source_index)

        # Update the cache entry
        self.cache.rename_entry(old_path, new_path)

        # Invalidate parent directory cache to force re-scan
        self.cache.invalidate_directory_cache(os.path.dirname(old_path))
        new_dir = os.path.dirname(new_path)
        if new_dir != os.path.dirname(old_path):
            self.cache.invalidate_directory_cache(new_dir)

        # Update other open viewers (a viewer navigating regions lists a
        # path once per region)
        for v in list(self.viewers):
            try:
                if v is not source_viewer and isinstance(v, ImageViewer) \
                        and v.isVisible() and v.follow_rename(old_path, new_path):
                    v.populate_filmstrip()
            except RuntimeError:
                continue

        _notify_region_browser(self, "notify_rename", old_path, new_path)

        # rebuild_view(full_reset=False) garantiza que el orden se actualice
        # quirúrgicamente sin parpadeos ni re-escaneos de disco.
        # Coalesced: a bulk external rename sends one event per file.
        self._rename_rebuild_timer.start()

    def rename_selected_images(self):
        """Renames each selected image in turn; Cancel stops the whole batch."""
        self.rename_images(self.get_selected_paths())

    def rename_image(self, proxy_row_index):
        """Renames a single image row in the main thumbnail view."""
        proxy_index = self.proxy_model.index(proxy_row_index, 0)
        if proxy_index.isValid():
            path = self.proxy_model.data(proxy_index, PATH_ROLE)
            if path:
                self.rename_images([path])

    def rename_images(self, paths):
        """Prompts for names and renames files until done or the user cancels."""
        for old_path in paths:
            if not os.path.exists(old_path):
                continue
            old_dir = os.path.dirname(old_path)
            old_filename = os.path.basename(old_path)
            base_name, extension = os.path.splitext(old_filename)

            while True:
                new_base, ok = QInputDialog.getText(
                    self, i18nc("@title:window", "Rename File"),
                    i18nc("@label:textbox", "New name for '%1':", old_filename),
                    QLineEdit.Normal, base_name
                )
                if not ok:
                    return

                new_base = new_base.strip()
                if not new_base:
                    QMessageBox.warning(
                        self, i18nc("@title:window", "Rename Error"),
                        i18nc("@info", "The file name cannot be empty."))
                    continue
                if new_base == base_name:
                    break

                # Re-add the original extension when the user omitted it.
                new_base_name, new_extension = os.path.splitext(new_base)
                new_filename = (
                    new_base if new_extension == extension
                    else new_base_name + extension)
                new_path = os.path.join(old_dir, new_filename)
                if os.path.abspath(new_path) == os.path.abspath(old_path):
                    break
                if os.path.exists(new_path):
                    QMessageBox.warning(self,
                                        i18nc("@title:window", "Rename Error"),
                                        i18nc("@info", "File '%1' already exists.", new_filename))
                else:
                    try:
                        self._mark_path_as_app_modified(old_path)
                        self._mark_path_as_app_modified(new_path)
                        os.rename(old_path, new_path)
                        self.propagate_rename(old_path, new_path)
                        self.status_lbl.setText(
                            i18nc("@label", "File renamed to %1", new_filename))
                        break
                    except Exception as e:
                        QMessageBox.critical(self,
                                             i18nc("@title:window", "System Error"),
                                             i18nc("@info", "Could not rename file: %1", str(e)))
                        break

    def select_all_thumbnails(self):
        """Selects all visible items in the thumbnail view."""
        if not self.thumbnail_view.isVisible() or self.proxy_model.rowCount() == 0:
            return
        selection_model = self.thumbnail_view.selectionModel()
        selection = QItemSelection()
        for row in range(self.proxy_model.rowCount()):
            index = self.proxy_model.index(row, 0)
            if self.proxy_model.data(index, ITEM_TYPE_ROLE) == 'thumbnail':
                selection.select(index, index)
        selection_model.select(selection, QItemSelectionModel.ClearAndSelect)

    def select_none_thumbnails(self):
        """Clears the selection in the thumbnail view."""
        if not self.thumbnail_view.isVisible():
            return
        self.thumbnail_view.selectionModel().clearSelection()

    def invert_selection_thumbnails(self):
        """Inverts the current selection of visible items."""
        if not self.thumbnail_view.isVisible() or self.proxy_model.rowCount() == 0:
            return
        selection_model = self.thumbnail_view.selectionModel()

        to_select = QItemSelection()
        for row in range(self.proxy_model.rowCount()):
            index = self.proxy_model.index(row, 0)
            if self.proxy_model.data(index, ITEM_TYPE_ROLE) == 'thumbnail' and \
               not selection_model.isSelected(index):
                to_select.select(index, index)
        selection_model.clearSelection()
        selection_model.select(to_select, QItemSelectionModel.Select)

    def _select_group_thumbnails(self, group_name, command):
        """Applies a selection command only to thumbnails in one group."""
        if not self.thumbnail_view.isVisible():
            return

        selection = QItemSelection()
        for row in range(self.proxy_model.rowCount()):
            index = self.proxy_model.index(row, 0)
            if self.proxy_model.data(index, ITEM_TYPE_ROLE) != 'thumbnail':
                continue
            image_group = self._get_group_info(
                self.proxy_model.data(index, PATH_ROLE),
                self.proxy_model.data(index, MTIME_ROLE),
                self.proxy_model.data(index, RATING_ROLE),
                self.proxy_model.data(index, TAGS_ROLE))[1]
            if image_group == group_name:
                selection.select(index, index)
        if not selection.isEmpty():
            self.thumbnail_view.selectionModel().select(selection, command)

    def update_load_all_button_state(self):
        """Updates the text and tooltip of the 'load all' button based on its state."""
        if self._is_loading_all:
            self.btn_load_all.setIcon(QIcon.fromTheme("process-stop"))
            self.btn_load_all.setToolTip(i18nc("@info:tooltip", "Cancel loading all images (Ctrl+Shift+D)"))
        else:
            self.btn_load_all.setIcon(QIcon.fromTheme("media-playback-start"))
            self.btn_load_all.setToolTip(i18nc("@info:tooltip", "Load all images (Ctrl+Shift+D)"))

    def _create_language_menu(self):
        """Creates the language selection menu and adds it to the menubar."""
        # Assuming you have a settings or view menu. Add it where you see fit.
        # If you don't have one, you can add it directly to the menu bar.
        settings_menu = self.menuBar().addMenu("&Settings")  # Or get an existing menu

        language_menu = settings_menu.addMenu(i18nc("@title:menu", "Language"))
        lang_group = QActionGroup(self)
        lang_group.setExclusive(True)
        lang_group.triggered.connect(self._on_language_changed)

        for code, name in SUPPORTED_LANGUAGES.items():
            action = QAction(name, self, checkable=True)
            action.setData(code)
            if code == APP_CONFIG.get("language", DEFAULT_LANGUAGE):
                action.setChecked(True)
            language_menu.addAction(action)
            lang_group.addAction(action)

    def _on_language_changed(self, action):
        """Handles language change, saves config, and prompts for restart."""
        new_lang = action.data()
        # Only save and show message if the language actually changed
        if new_lang != APP_CONFIG.get("language", DEFAULT_LANGUAGE):
            APP_CONFIG["language"] = new_lang
            save_app_config()

            # Inform user that a restart is needed for the change to take effect
            msg_box = QMessageBox(self)
            msg_box.setWindowTitle(i18nc("@title:window", "Restart Required"))
            msg_box.setText(i18nc(
                "@info",
                "The language has been changed to %1.\n"
                "Please restart the application for the changes to take full effect.",
                action.text()))
            msg_box.setIcon(QMessageBox.Information)
            msg_box.setStandardButtons(QMessageBox.Ok)
            msg_box.exec()

    def start_duplicate_detection(self, force_full=False, custom_paths=None,
                                  library=None):
        """Initiates the duplicate image detection process.

        Args:
            force_full (bool): Compare every image again.
            custom_paths (list[str] | None): Images to compare; the loaded
                images by default.
            library (tuple | None): Library settings whose images the
                detection thread lists and compares (see DuplicateDetector).
        """
        if self.duplicate_detector and self.duplicate_detector.isRunning():
            QMessageBox.information(self, i18nc("@title:window", "Duplicate Detection"),
                                    i18nc("@info", "Duplicate detection is already in progress."))
            return
        if self._hashes_maintenance_running():
            self._warn_hashes_maintenance_running()
            return

        # Get all image paths currently known to the application or provided list
        if library is not None:
            paths_to_scan = []
        else:
            paths_to_scan = custom_paths \
                if custom_paths is not None else self.get_all_image_paths()
            if not paths_to_scan:
                QMessageBox.information(self, i18nc("@title:window", "Duplicate Detection"),
                                        i18nc("@info", "No images loaded to detect duplicates."))
                return

        # Get settings from APP_CONFIG
        method = APP_CONFIG.get("duplicate_method", "histogram_hashing")
        threshold = APP_CONFIG.get("duplicate_threshold", 90)

        self.duplicate_detector = DuplicateDetector(
            paths_to_scan, self.duplicate_cache,
            self.thread_pool_manager, method, threshold, force_full=force_full,
            ai_enabled=(bool(APP_CONFIG.get("duplicate_ai_enabled", True))
                        and HAVE_FAISS_LIBS),
            ai_threshold=APP_CONFIG.get(
                "duplicate_ai_threshold", DUPLICATE_AI_THRESHOLD_DEFAULT),
            library=library)

        self.duplicate_detector.progress_update.connect(
            self.on_duplicate_detection_progress)
        self.duplicate_detector.duplicates_found.connect(
            self.on_duplicates_found)
        self._duplicate_detection_error = None
        self.duplicate_detector.detection_failed.connect(
            self.on_duplicate_detection_error)
        self.duplicate_detector.detection_finished.connect(
            self.on_duplicate_detection_finished)

        self.progress_bar.setValue(0)
        self.progress_bar.setCustomColor(None)
        self.progress_bar.show()
        self.btn_cancel_duplicates.show()
        self.status_counter_lbl.show()
        self.status_lbl.setText(i18nc("@label", "Starting duplicate detection..."))

        self.duplicate_detector.start()

    def on_duplicate_detection_progress(self, current, total, message):
        """Updates the UI with progress during duplicate detection."""
        percent = int((current / total) * 100) if total > 0 else 0

        # Visual differentiation of detection phases using colors:
        if percent < 50:
            # Phase 1: Hashing images (Blue)
            self.progress_bar.setCustomColor(QColor("#3498db"))
        elif percent < 90:
            # Phase 2: Mathematical comparison (Orange/Amber)
            self.progress_bar.setCustomColor(QColor("#f39c12"))
        else:
            # Phase 3: AI similarity / embeddings (Purple)
            self.progress_bar.setCustomColor(QColor("#9b59b6"))

        self.progress_bar.setValue(percent)
        self.status_counter_lbl.setText(f"[{current}/{total}]")
        self.status_lbl.setText(message)

    def on_duplicates_found(self, duplicates):
        """Handles the list of found duplicate image pairs."""
        if not duplicates:
            QMessageBox.information(self, i18nc("@title:window", "Duplicate Detection"),
                                    i18nc("@info", "No duplicates found."))
            return

        dialog = DuplicateManagerDialog(duplicates, self.duplicate_cache, self)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.show()

    def _retire_thread(self, thread):
        """Keep a still-running QThread alive until it finishes.

        The shutdown waits for it too (see lingering_threads).
        """
        if thread is not None:
            linger(thread)

    def on_duplicate_detection_finished(self):
        """Cleans up after duplicate detection is complete."""
        error = self._duplicate_detection_error
        if not error:
            self.progress_bar.setValue(100)
            self.progress_bar.setCustomColor(QColor("#2ecc71"))
        self.hide_progress_timer.start(2000)  # Hide after 2 seconds
        self.btn_cancel_duplicates.hide()
        self.status_counter_lbl.hide()
        self.status_lbl.setText(i18nc("@info", "Error") if error else i18nc("@label", "Duplicate detection finished."))
        self._retire_thread(self.duplicate_detector)
        self.duplicate_detector = None
        if error:
            QMessageBox.warning(
                self, i18nc("@title:window", "Error"),
                i18nc("@info", "Duplicate detection cache error: %1", error))

    def on_duplicate_detection_error(self, error):
        self._duplicate_detection_error = error

    def cancel_duplicate_detection(self):
        """Stops the duplicate detection thread."""
        if self.duplicate_detector and self.duplicate_detector.isRunning():
            self.duplicate_detector.stop()
            self.status_lbl.setText(i18nc("@label", "Cancel"))
            self.btn_cancel_duplicates.hide()
            self.status_counter_lbl.hide()

    def compare_images(self, path1, path2):
        """Opens the comparison dialog for two images."""
        if not HAVE_IMAGEHASH:
            return
        dialog = ImageCompareDialog(path1, path2, self.duplicate_cache, self)
        dialog.show()

    def find_similar_images(self, path, query_image=None):
        """Opens the similar images search dialog for the given path."""
        if not HAVE_IMAGEHASH:
            return
        try:
            from .similardialog import SimilarImagesDialog
        except (ImportError, OSError) as error:
            QMessageBox.warning(self, i18nc("@title:window", "Error"),
                                i18nc("@info", "Similar image search failed: %1", error))
            return
        dialog = SimilarImagesDialog(path, self, query_image=query_image)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.show()


def _restart_for_dir_options():
    """Start again through bagheeraview.cli when folder options are left.

    The constants (and the folders they hold) were computed when this
    module was imported, before main() could read --config-dir or
    --data-dir. bagheeraview.cli reads them first and removes them, so they
    only reach this point from a launcher installed with the previous entry
    point: run the application again through bagheeraview.cli.
    """
    try:
        _remaining, overrides = extract_dir_options(sys.argv[1:])
    except ValueError as error:
        print(i18nc("@info:shell", "Error: %1", error), file=sys.stderr)
        sys.exit(2)
    if overrides:
        os.execv(sys.executable,
                 [sys.executable, "-m", "bagheeraview", *sys.argv[1:]])


def main():
    """The main entry point for the Bagheera Image Viewer application."""
    _restart_for_dir_options()
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu"

    app = QApplication(sys.argv)

    # Raise the QPixmapCache limit (Qt's default is 10 MB). setCacheLimit()
    # takes KILOBYTES: share the thumbnail cache's RAM budget instead of the
    # previous 104857600 KB (100 GB), which made the cache unbounded.
    QPixmapCache.setCacheLimit(PIXMAP_CACHE_LIMIT_KB)

    app.setApplicationName(PROG_NAME)
    app.setDesktopFileName(PROG_ID)
    app.setOrganizationName(PROG_ORGANIZATION_NAME)
    app.setOrganizationDomain(PROG_ORGANIZATION_DOMAIN)

    icon_path = os.path.join(os.path.dirname(__file__), "..", "assets", "bagheeraview.png")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    args = [a for a in sys.argv[1:] if a != "--x11"]
    args, resolution = _extract_resolution(args)
    args, library = _extract_library(args)
    _apply_library_option(library)
    initial_path = _initial_file_path(args)
    executor = ThreadPoolExecutor(max_workers=1) if initial_path else None
    try:
        initial_image = (initial_path, executor.submit(read_image, initial_path)) \
            if executor else None
        duplicate_cache = DuplicateCache() if HAVE_IMAGEHASH else None
        thread_pool_manager = ThreadPoolManager()
        cache = ThumbnailCache()
        win = MainWindow(cache, args, thread_pool_manager, duplicate_cache,
                         resolution=resolution, initial_image=initial_image)
    finally:
        if executor:
            executor.shutdown(wait=True)
    map_widget = getattr(win, "_sidebar_content", {}).get(win.maps_tab)
    if map_widget is not None and map_widget.is_active():
        map_widget.set_active(True)

    application_exit(app.exec())


if __name__ == "__main__":
    main()
