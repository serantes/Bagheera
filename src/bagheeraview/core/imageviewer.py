"""Image Viewer Module for Bagheera.

This module implements the main image viewing window (ImageViewer) and its
associated widgets, such as the filmstrip thumbnail browser (FilmStripWidget).
It provides functionalities for navigating, zooming, rotating, and presenting
images in a slideshow mode.

Classes:
    ImageViewer: A standalone window for viewing and manipulating an image.
"""
import os
import subprocess
from collections import OrderedDict
import json
import logging
import uuid
from bisect import bisect_left

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QScrollArea, QLabel, QHBoxLayout, QListView,
    QAbstractItemView, QMenu, QInputDialog, QDialog, QDialogButtonBox,
    QGridLayout, QApplication, QMessageBox, QLineEdit, QFileDialog, QStyle
)
from PySide6.QtGui import (
    QPixmap, QIcon, QTransform, QDrag, QPainter, QPen, QColor, QAction, QCursor,
    QImageReader, QMovie, QKeySequence, QPainterPath, QImage, QDesktopServices,
    QFontMetrics
)
from PySide6.QtCore import (
    Signal, QPoint, QSize, Qt, QMimeData, QUrl, QTimer, QEvent, QRect, Slot, QRectF,
    QThread, QObject, QIdentityProxyModel, QStringListModel
)

from .constants import (
    APP_CONFIG, DEFAULT_FACE_BOX_COLOR, DEFAULT_PET_BOX_COLOR, DEFAULT_VIEWER_SHORTCUTS,
    DEFAULT_BODY_BOX_COLOR,
    DEFAULT_OBJECT_BOX_COLOR, DEFAULT_LANDMARK_BOX_COLOR, ICON_THEME_VIEWER,
    ICON_THEME_VIEWER_FALLBACK, KWINOUTPUTCONFIG_PATH,
    VIEWER_AUTO_RESIZE_WINDOW_DEFAULT, VIEWER_FORM_MARGIN, VIEWER_LABEL,
    VIEWER_WHEEL_SPEED_DEFAULT, XATTR_NAME, ZOOM_DESKTOP_RATIO,
    AVAILABLE_FACE_ENGINES, AVAILABLE_PET_ENGINES, HAVE_IMAGEHASH
)
from .i18n import i18nc
from .imagecontroller import ImageController
from .widgets import (
    QUICK_TAGS_RECENT_COUNT, FaceNameInputWidget, TagSelectorDialog,
    add_quick_tag_tree, hide_menu_chain, menu_label, number_key_action,
    plain_quick_tags, quick_tag_sort_key, set_number_key, with_mnemonic_hint)
from .utils import (
    AbandonableWorker, PowerManager, run_when_few_lingering, stop_thread)
from .propertiesdialog import PropertiesDialog
from .personrecognition import (
    PersonRecognitionDB, extract_face_encoding, update_person_recognition_for_region)
from .regionutils import region_type_label


logger = logging.getLogger(__name__)


def _kwin_primary_screen(screens):
    """Find KDE's primary screen in the saved setup matching Qt's screens."""
    with open(KWINOUTPUTCONFIG_PATH, encoding="utf-8") as config_file:
        sections = {section["name"]: section["data"]
                    for section in json.load(config_file)}
    outputs = sections["outputs"]
    screens_by_name = {screen.name(): screen for screen in screens}
    if len(screens_by_name) != len(screens):
        raise ValueError("Qt reports duplicate screen names")

    candidates = set()
    for setup in sections["setups"]:
        enabled = [output for output in setup["outputs"] if output["enabled"]]
        named = {}
        for output in enabled:
            index = output["outputIndex"]
            if not isinstance(index, int) or not 0 <= index < len(outputs):
                raise ValueError("Invalid KWin output index")
            named[outputs[index]["connectorName"]] = output
        if len(named) != len(enabled) or set(named) != set(screens_by_name):
            continue
        if any(
                (output["position"]["x"], output["position"]["y"])
                != (screens_by_name[name].geometry().x(),
                    screens_by_name[name].geometry().y())
                for name, output in named.items()):
            continue
        primary = [name for name, output in named.items()
                   if output["priority"] == 1]
        if len(primary) == 1:
            candidates.add(primary[0])

    if len(candidates) != 1:
        raise ValueError("No unambiguous KWin primary screen for the current setup")
    return screens_by_name[candidates.pop()]


def _kscreen_primary_screen(screens):
    """Query KDE when its saved configuration does not identify the active setup."""
    result = subprocess.run(
        ["kscreen-doctor", "-o"], capture_output=True, text=True,
        check=True, timeout=2)
    name = None
    for line in result.stdout.splitlines():
        if line.startswith("Output:"):
            fields = line.split()
            name = fields[2] if len(fields) >= 3 else None
        elif line.strip() == "priority 1" and name is not None:
            for screen in screens:
                if screen.name() == name:
                    return screen
            raise ValueError(f"KDE primary screen {name!r} is not reported by Qt")
    raise ValueError("KDE did not report a primary screen")


def rating_menu_label(rating, font=None):
    """Return a star representation when the current font supports it."""
    metrics = QFontMetrics(font or QApplication.font())
    if not all(metrics.inFont(character) for character in ("★", "☆", "½")):
        return str(rating)
    full_stars, has_half_star = divmod(rating, 2)
    empty_stars = 5 - full_stars - has_half_star
    return "★" * full_stars + "½" * has_half_star + "☆" * empty_stars


# Zoom limits: below MIN the image is unusable, and above MAX (or a scaled
# side larger than _MAX_SCALED_SIDE px) the scaled pixmap would need GBs.
_MIN_ZOOM = 0.02
_MAX_ZOOM = 16.0
_MAX_SCALED_SIDE = 32000


def _clamp_zoom(zoom, pixmap):
    """Clamps a zoom factor so the scaled image stays a sane size."""
    max_zoom = _MAX_ZOOM
    if pixmap is not None and not pixmap.isNull():
        side = max(pixmap.width(), pixmap.height())
        if side > 0:
            max_zoom = min(max_zoom, _MAX_SCALED_SIDE / side)
    return min(max(zoom, _MIN_ZOOM), max(max_zoom, _MIN_ZOOM))


class HighlightWidget(QWidget):
    """Widget to show a highlight border around the active pane."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setStyleSheet("border: 2px solid #3498db; background: transparent;")
        self.hide()


class FaceNameDialog(QDialog):
    """A dialog to get a face name using the FaceNameInputWidget."""
    def __init__(self, parent=None, history=None, current_name="", main_win=None,
                 region_type="Face"):
        super().__init__(parent)
        if region_type == "Pet":
            self.setWindowTitle(i18nc("@title:window", "Add Pet"))
            layout_label = i18nc("@label", "Name:")
        elif region_type == "Body":
            self.setWindowTitle(i18nc("@title:window", "Add Body"))
            layout_label = i18nc("@label", "Name:")
        elif region_type == "Object":
            self.setWindowTitle(i18nc("@title:window", "Add Object"))
            layout_label = i18nc("@label", "Name:")
        elif region_type == "Landmark":
            self.setWindowTitle(i18nc("@title:window", "Add Landmark"))
            layout_label = i18nc("@label", "Name:")
        else:
            self.setWindowTitle(i18nc("@title:window", "Add Face"))
            layout_label = i18nc("@label", "Name:")
        self.setMinimumWidth(350)
        self.main_win = main_win

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(layout_label))

        # Our custom widget.
        self.name_input = FaceNameInputWidget(self.main_win, self,
                                              region_type=region_type)
        self.name_input.load_data(history or [])
        if current_name:
            self.name_input.name_combo.setEditText(current_name.split('/')[-1])

        self.name_input.name_combo.lineEdit().selectAll()

        layout.addWidget(self.name_input)

        # OK / Cancel buttons.
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        layout.addWidget(self.button_box)

        # Connections.
        self.button_box.accepted.connect(self.name_input._on_accept)
        self.button_box.rejected.connect(self.reject)
        self.name_input.name_accepted.connect(self._on_tag_selected)

        self.final_tag = ""
        self.final_history = history or []

    def _on_tag_selected(self, full_tag):
        """Handles the signal from the input widget and closes the dialog."""
        self.final_tag = full_tag
        self.final_history = self.name_input.get_history()
        super().accept()

    @staticmethod
    def get_name(parent=None, history=None, current_name="", main_win=None,
                 region_type="Face", title=None):
        """Static method to show the dialog and get the result."""
        dialog = FaceNameDialog(parent, history, current_name, main_win, region_type)
        if title:
            dialog.setWindowTitle(title)
        result = dialog.exec()
        if result == QDialog.Accepted:
            return dialog.final_tag, dialog.final_history, True
        # Return original history if cancelled
        return current_name, history, False


class _FilmstripPriority:
    """Choose the closest pending index without repeatedly sorting the list."""

    def __init__(self, items):
        self._items = sorted(items, key=lambda item: item[0])
        self._indices = [item[0] for item in self._items]
        self._right = list(range(len(self._items) + 1))
        self._left = list(range(len(self._items) + 1))
        self.remaining = len(self._items)

    @staticmethod
    def _root(parents, index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def pop_nearest(self, target):
        split = bisect_left(self._indices, target)
        right = self._root(self._right, split)
        left = self._root(self._left, split) - 1
        if right == len(self._items):
            selected = left
        elif left < 0 or self._indices[right] - target <= target - self._indices[left]:
            selected = right
        else:
            selected = left
        self._right[selected] = self._root(self._right, selected + 1)
        self._left[selected + 1] = self._root(self._left, selected)
        self.remaining -= 1
        return self._items[selected]


class FilmstripLoader(QThread):
    """Thread to load filmstrip thumbnails asynchronously."""
    thumbnail_loaded = Signal(int, str, QImage)
    # A row whose thumbnail is not in the cache (not generated yet).
    thumbnail_missing = Signal(int, str)

    def __init__(self, cache, items_to_load, icon_size, radius=None):
        super().__init__()
        self.cache = cache
        # items_to_load is a list of (index, path) tuples
        self.items = items_to_load
        self.icon_size = icon_size
        # Rows farther than this from the target are left unloaded.
        self.radius = radius
        self.target_index = 0
        self.center = 0
        self._abort = False

    def set_target_index(self, index):
        self.target_index = index

    def run(self):
        self.setPriority(QThread.LowPriority)
        if self._abort or not self.items:
            return
        pending = _FilmstripPriority(self.items)
        self.items = []
        io_worker = AbandonableWorker("FilmstripStat")
        try:
            while pending.remaining:
                if self._abort:
                    return
                target = self.target_index
                index, path = pending.pop_nearest(target)
                if self.radius is not None and abs(index - target) > self.radius:
                    return
                self.msleep(1)
                try:
                    completed, st = io_worker.call(
                        os.stat, (path,), lambda: self._abort)
                    if not completed:
                        return
                    res = self.cache.get_thumbnail(
                        path, self.icon_size, curr_mtime=st.st_mtime,
                        inode=st.st_ino, device_id=st.st_dev)
                    if self._abort:
                        return
                    if res.image and not res.image.isNull():
                        self.thumbnail_loaded.emit(index, path, res.image)
                    else:
                        self.thumbnail_missing.emit(index, path)
                except Exception:
                    logger.exception("Could not load filmstrip thumbnail for %s", path)
                    self.thumbnail_missing.emit(index, path)
        finally:
            io_worker.close()

    def request_stop(self):
        self._abort = True

    def stop(self):
        stop_thread(self)


class FastTagManager:
    """Manages the creation and interaction of the fast tag menu."""
    def __init__(self, viewer):
        self.viewer = viewer
        self.main_win = viewer.main_win

    def show_menu(self):
        """Builds and shows a context menu for quickly adding/removing tags."""
        controller = self.viewer.controller
        if not self.main_win or not controller or not controller.get_current_path():
            return

        current_path = controller.get_current_path()
        try:
            raw_tags = os.getxattr(current_path, XATTR_NAME).decode('utf-8')
            current_tags = {t.strip() for t in raw_tags.split(',') if t.strip()}
        except (OSError, AttributeError):
            current_tags = set()

        mru_tags = list(self.main_win.mru_tags) \
            if hasattr(self.main_win, 'mru_tags') else []

        if not mru_tags and not current_tags:
            return

        menu = FastTagMenu(self)

        mru_tags_to_show = [tag for tag in mru_tags if tag not in current_tags]
        if plain_quick_tags():
            self._fill_plain_menu(menu, mru_tags_to_show, current_tags)
        else:
            self._fill_grouped_menu(menu, mru_tags_to_show, current_tags)

        menu.ensurePolished()

        actions = menu.actions()
        if actions:
            # Activating a submenu entry opens the submenu before the menu
            # is shown, and the window system then misplaces both of them
            first_action = next(
                (a for a in actions if not a.isSeparator() and a.menu() is None),
                None)
            if first_action:
                menu.setActiveAction(first_action)
        menu.exec(QCursor.pos())
        menu.deleteLater()

    def _fill_plain_menu(self, menu, unassigned, current_tags):
        """Quick tags, then "Add tag", then the image's tags, by full name."""
        for tag in unassigned:
            self._add_flat_tag_action(menu, tag, tag, False)

        if unassigned and current_tags:
            menu.addSeparator()

        self._add_add_tag_action(menu)

        menu.addSeparator()

        for tag in sorted(current_tags):
            self._add_flat_tag_action(menu, tag, tag, True)

    def _fill_grouped_menu(self, menu, unassigned, current_tags):
        """The latest quick tags, all of them grouped by level, "Add tag" and
        the image's tags, each section apart from the next."""
        recent = unassigned[:QUICK_TAGS_RECENT_COUNT]
        for number, tag in enumerate(recent, 1):
            set_number_key(
                self._add_flat_tag_action(menu, menu_label(tag), tag, False),
                number)
        if recent:
            menu.addSeparator()

        add_quick_tag_tree(
            menu, unassigned, self._add_tree_tag_action,
            self._add_tree_submenu)
        if unassigned:
            menu.addSeparator()

        self._add_add_tag_action(menu)

        if current_tags:
            menu.addSeparator()
            for tag in sorted(current_tags, key=quick_tag_sort_key):
                self._add_flat_tag_action(menu, menu_label(tag), tag, True)

    def _add_add_tag_action(self, menu):
        """Adds "Add tag", which its mnemonic (A) selects."""
        menu.addAction(with_mnemonic_hint(
            i18nc("@action:inmenu", "&Add tag"))).triggered.connect(
            lambda: self.show_quick_tag_add_tag_dialog() if self else None)

    @staticmethod
    def _add_flat_tag_action(menu, label, tag, checked):
        """Adds the entry ``label`` for ``tag`` by its full name."""
        action = menu.addAction(label)
        action.setData(tag)
        if '/' in tag:
            action.setProperty("is_hierarchical", True)
            menu.style().unpolish(menu)
            menu.style().polish(menu)
        action.setCheckable(True)
        action.setChecked(checked)
        return action

    @staticmethod
    def _add_tree_tag_action(menu, label, tag):
        """Adds an unchecked entry ``label`` for ``tag`` to a grouped menu."""
        action = menu.addAction(label)
        action.setData(tag)
        action.setCheckable(True)
        action.setChecked(False)
        return action

    def _add_tree_submenu(self, menu, title):
        """Adds a submenu that also toggles tags without closing."""
        submenu = FastTagMenu(self, menu)
        submenu.setTitle(title)
        menu.addMenu(submenu)
        return submenu

    def on_tag_toggled(self, action):
        """Handles the toggling of a tag from the fast tag menu."""
        if not isinstance(action, QAction):
            return
        # Grouped entries show only the last levels of their tag
        tag_name = action.data() or action.text()
        is_checked = action.isChecked()
        controller = self.viewer.controller
        current_path = controller.get_current_path() if controller else None
        if not current_path:
            return
        try:
            controller.toggle_tag(tag_name, is_checked)
        except Exception as e:
            QMessageBox.critical(self.viewer, i18nc("@title:window", "Error"), str(e))
        self.viewer.update_status_bar()
        if self.main_win:
            if is_checked:
                self.main_win.add_to_mru_tags(tag_name)
            self.main_win.update_metadata_for_path(current_path)

    def show_quick_tag_add_tag_dialog(self):
        """
        Opens a dialog to quickly add a new tag to the current image.

        This method is triggered from the context menu and allows users
        to add a tag without opening the full tag manager.
        """
        if not self.viewer.controller:
            return

        dialog = TagSelectorDialog()
        if dialog.exec() == QDialog.Accepted:
            new_tag = dialog.get_selected_tag()
            if new_tag:
                try:
                    self.viewer.controller.toggle_tag(new_tag, True)
                except OSError as e:
                    QMessageBox.critical(
                        self.viewer, i18nc("@title:window", "Error"), str(e))
                    return
                self.viewer.main_win.add_to_mru_tags(new_tag)
                if self.viewer.canvas:
                    self.viewer.canvas.update()


class FastTagMenu(QMenu):
    """A QMenu that allows toggling actions with the mouse or spacebar without "
    "closing."""
    def __init__(self, manager, parent=None):
        super().__init__(parent if parent is not None else manager.viewer)
        self.manager = manager
        self.setStyleSheet("""
            QMenu::item[is_hierarchical="true"] {
                color: #a9d0f5;  /* Light blue for hierarchical tags */
                padding-left: 20px;
            }
        """)

    def mouseReleaseEvent(self, event):
        action = self.actionAt(event.pos())
        if action and action.isCheckable():
            action.setChecked(not action.isChecked())
            if self.manager:
                self.manager.on_tag_toggled(action)
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        action = number_key_action(self, event)
        if action is not None:
            # Toggle the tag and close the menu, as choosing an entry does.
            # Triggering would only toggle the check: tags are set here.
            event.accept()
            hide_menu_chain(self)
            action.setChecked(not action.isChecked())
            if self.manager:
                self.manager.on_tag_toggled(action)
            return
        if event.key() == Qt.Key_Space or event.key() == Qt.Key_Return:
            action = self.activeAction()
            if action and action.isCheckable():
                # Manually toggle and trigger to keep menu open
                action.setChecked(not action.isChecked())
                if self.manager:
                    self.manager.on_tag_toggled(action)
                event.accept()
                if event.key() == Qt.Key_Space:
                    return
        super().keyPressEvent(event)


FILMSTRIP_PATH_ROLE = Qt.UserRole
FILMSTRIP_LOADED_ROLE = Qt.UserRole + 1
# Plain values: the model answers these for every row painted.
_DISPLAY_ROLE = int(Qt.DisplayRole)
_DECORATION_ROLE = int(Qt.DecorationRole)
_SIZE_HINT_ROLE = int(Qt.SizeHintRole)
_PATH_ROLE = int(FILMSTRIP_PATH_ROLE)
_LOADED_ROLE = int(FILMSTRIP_LOADED_ROLE)
_FILMSTRIP_ROLES = frozenset(
    (_DECORATION_ROLE, _SIZE_HINT_ROLE, _PATH_ROLE, _LOADED_ROLE))
_FILMSTRIP_ITEM_FLAGS = (
    Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled)
# Memory kept for filmstrip thumbnails; the least recently shown are
# dropped first and loaded again when they come back into view.
FILMSTRIP_MAX_ICON_BYTES = 96 * 1024 * 1024
# Rows loaded on each side of the current or visible image, at most.
FILMSTRIP_LOAD_RADIUS = 500
# Rows around the center that always start a load when they lack thumbnails.
_FILMSTRIP_NEAR_ROWS = 32


class FilmstripModel(QIdentityProxyModel):
    """Paths of the filmstrip with their loaded thumbnails.

    No object is created per image, and the rows are counted by a C++
    QStringListModel: views ask the row count for every row while laying
    them out, and answering from Python made a large folder take seconds.
    Python only answers ``data`` for the rows painted. Thumbnails are kept
    by path, so a path shown in several rows or kept across a rebuild shares
    its icon. Their memory is bounded by ``max_bytes``: the least recently
    painted are dropped first and their rows show the fallback icon again.
    """

    def __init__(self, fallback_icon, parent=None):
        super().__init__(parent)
        self._source = QStringListModel(self)
        self.setSourceModel(self._source)
        self.paths = []
        self._rows = {}
        # path -> (icon, bytes), least recently used first.
        self._icons = OrderedDict()
        self._icon_bytes = 0
        # Paths whose thumbnail was looked for and not found; they are not
        # looked for again until one is announced (see forget_missing).
        self._missing = set()
        self.max_bytes = FILMSTRIP_MAX_ICON_BYTES
        self._fallback_icon = fallback_icon
        self._size_hint = QSize()

    def set_size_hint(self, size):
        self._size_hint = QSize(size)

    def data(self, index, role=_DISPLAY_ROLE):
        # Called for every role of every row painted: the roles not used
        # (most of them) are answered first.
        if role not in _FILMSTRIP_ROLES:
            return None
        if role == _SIZE_HINT_ROLE:
            return self._size_hint
        row = index.row()
        paths = self.paths
        if not 0 <= row < len(paths) or not index.isValid():
            return None
        path = paths[row]
        if role == _DECORATION_ROLE:
            entry = self._icons.get(path)
            if entry is None:
                return self._fallback_icon
            self._icons.move_to_end(path)
            return entry[0]
        if role == _PATH_ROLE:
            return path
        return path in self._icons

    def flags(self, index):
        if not index.isValid():
            return Qt.NoItemFlags
        return _FILMSTRIP_ITEM_FLAGS

    def _index_rows(self):
        # Paths are normally unique: map each one to its row in C speed and
        # only build row lists when a path is repeated.
        rows = dict(zip(self.paths, range(len(self.paths))))
        if len(rows) != len(self.paths):
            rows = {}
            for row, path in enumerate(self.paths):
                rows.setdefault(path, []).append(row)
        self._rows = rows

    def rows_of(self, path):
        """Return the rows showing ``path``."""
        return self._rows_of(path)

    def _rows_of(self, path):
        rows = self._rows.get(path)
        if rows is None:
            return ()
        return (rows,) if isinstance(rows, int) else rows

    def set_paths(self, paths):
        """Show ``paths``, keeping the thumbnails of the paths still shown."""
        paths = list(paths)
        if paths == self.paths:
            return
        start = len(self.paths)
        if start and paths[:start] == self.paths:
            # Appended paths (a folder still being listed): insert the new
            # rows so the view keeps its position.
            self.paths = paths
            rows = self._rows
            for row in range(start, len(paths)):
                path = paths[row]
                existing = rows.get(path)
                if existing is None:
                    rows[path] = row
                elif isinstance(existing, int):
                    rows[path] = [existing, row]
                else:
                    existing.append(row)
            source = self._source
            source.insertRows(start, len(paths) - start)
            for row in range(start, len(paths)):
                source.setData(source.index(row), paths[row])
            return
        self.paths = paths
        self._index_rows()
        rows = self._rows
        self._icons = OrderedDict(
            (path, entry) for path, entry in self._icons.items() if path in rows)
        self._missing.intersection_update(rows)
        self._icon_bytes = sum(entry[1] for entry in self._icons.values())
        self._source.setStringList(paths)

    def path(self, row):
        return self.paths[row] if 0 <= row < len(self.paths) else None

    def is_loaded(self, row):
        path = self.path(row)
        return path is not None and path in self._icons

    def icon(self, row):
        path = self.path(row)
        if path is None:
            return None
        entry = self._icons.get(path)
        return self._fallback_icon if entry is None else entry[0]

    @property
    def icon_bytes(self):
        """Memory used by the thumbnails kept, in bytes."""
        return self._icon_bytes

    def unloaded_rows(self, first=0, last=None):
        """Return ``(row, path)`` for the rows still showing the fallback.

        Args:
            first (int): First row to consider.
            last (int | None): Last row to consider, inclusive; ``None`` is
                the last row.
        """
        first = max(first, 0)
        last = len(self.paths) - 1 if last is None else min(last, len(self.paths) - 1)
        icons, missing = self._icons, self._missing
        return [(row, self.paths[row]) for row in range(first, last + 1)
                if self.paths[row] not in icons and self.paths[row] not in missing]

    def has_unloaded_rows(self, first=0, last=None):
        """Return whether a row from ``first`` to ``last`` lacks its thumbnail."""
        first = max(first, 0)
        last = len(self.paths) - 1 if last is None else min(last, len(self.paths) - 1)
        if last < first:
            return False
        icons, missing = self._icons, self._missing
        if all(map(icons.__contains__, self.paths[first:last + 1])):
            return False
        return any(path not in icons and path not in missing
                   for path in self.paths[first:last + 1])

    def mark_missing(self, path):
        """Remember that ``path`` has no thumbnail to load yet."""
        if path in self._rows and path not in self._icons:
            self._missing.add(path)

    def forget_missing(self, path):
        """Look for the thumbnail of ``path`` again on the next load."""
        self._missing.discard(path)

    def has_path(self, path):
        return path in self._rows

    def set_thumbnail(self, path, image):
        """Show ``image`` in every row of ``path``."""
        rows = self._rows_of(path)
        if not rows:
            return
        old = self._icons.pop(path, None)
        if old is not None:
            self._icon_bytes -= old[1]
        self._missing.discard(path)
        size = max(image.sizeInBytes(), 1)
        self._icons[path] = (QIcon(QPixmap.fromImage(image)), size)
        self._icon_bytes += size
        self._emit_changed(rows)
        # The thumbnail just added is kept even if it alone is too large.
        while self._icon_bytes > self.max_bytes and len(self._icons) > 1:
            evicted, (_icon, evicted_size) = self._icons.popitem(last=False)
            self._icon_bytes -= evicted_size
            self._emit_changed(self._rows_of(evicted))

    def _emit_changed(self, rows):
        roles = [Qt.DecorationRole, FILMSTRIP_LOADED_ROLE]
        for row in rows:
            index = self.index(row, 0)
            self.dataChanged.emit(index, index, roles)

    def discard_thumbnail(self, path):
        """Forget the thumbnail of ``path`` so it is loaded again."""
        entry = self._icons.pop(path, None)
        if entry is None:
            return
        self._icon_bytes -= entry[1]
        self._emit_changed(self._rows_of(path))


class FilmStripWidget(QListView):
    """
    A horizontal, scrollable list of thumbnails for image navigation.

    This widget displays thumbnails for all images in the current list,
    allowing the user to quickly jump to an image by clicking its thumbnail.
    It also supports dragging files out of the application. The rows come
    from a FilmstripModel and all have the same size, so the view lays out
    and paints only what is visible, whatever the number of images.
    """
    viewport_changed = Signal()

    def __init__(self, viewer, parent=None):
        """
        Initializes the FilmStripWidget.

        Args:
            viewer (ImageViewer): The viewer that owns this filmstrip.
            parent (QWidget, optional): The parent widget. Defaults to None.
        """
        super().__init__(parent)
        self.viewer = viewer
        fallback_icon = QIcon.fromTheme(
            "image-x-generic", self.style().standardIcon(QStyle.SP_FileIcon))
        self.setModel(FilmstripModel(fallback_icon, self))
        self.setUniformItemSizes(True)
        self.setMovement(QListView.Static)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setDragEnabled(True)
        # The strip is navigated with the mouse; the keys stay with the
        # viewer, whose own navigation keeps the strip in step.
        self.setFocusPolicy(Qt.NoFocus)
        # A step of the viewer scrolls the strip several times (selection,
        # centering, layout): notify once those changes are done.
        self._viewport_timer = QTimer(self)
        self._viewport_timer.setSingleShot(True)
        self._viewport_timer.setInterval(0)
        self._viewport_timer.timeout.connect(self.viewport_changed.emit)
        self.horizontalScrollBar().valueChanged.connect(
            lambda _value: self._viewport_timer.start())
        self.verticalScrollBar().valueChanged.connect(
            lambda _value: self._viewport_timer.start())

    def showEvent(self, event):
        super().showEvent(event)
        self._viewport_timer.start()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._viewport_timer.start()

    @property
    def controller(self):
        """Returns the controller of the active pane in the viewer."""
        return self.viewer.controller

    def startDrag(self, supportedActions):
        """
        Initiates a drag-and-drop operation for the selected image(s).
        """
        rows = self._selected_rows()
        if not rows:
            return

        urls = []
        for row in rows:
            if self.controller and 0 <= row < len(self.controller.image_list):
                path = self.controller.image_list[row]
                urls.append(QUrl.fromLocalFile(path))

        if not urls:
            return

        drag = QDrag(self)
        mime_data = QMimeData()
        mime_data.setUrls(urls)
        drag.setMimeData(mime_data)

        icon = self.model().icon(rows[0])
        if icon is not None and not icon.isNull():
            pixmap = icon.pixmap(64, 64)
            drag.setPixmap(pixmap)
            drag.setHotSpot(QPoint(pixmap.width() // 2, pixmap.height() // 2))

        drag.exec(Qt.CopyAction)

    def setIconSize(self, size):
        """Sets the icon size, which is also the size of every row."""
        super().setIconSize(size)
        self.model().set_size_hint(size)

    def _selected_rows(self):
        return sorted(index.row() for index in self.selectedIndexes())

    def _get_selected_paths(self):
        """Helper to get paths of all selected items."""
        model = self.model()
        return [path for path in map(model.path, self._selected_rows()) if path]

    def contextMenuEvent(self, event):
        """Shows a context menu for the selected items."""
        selected_items = self._selected_rows()
        if not selected_items:
            return

        menu = QMenu(self)

        # Clipboard Submenu
        clipboard_menu = menu.addMenu(
            QIcon.fromTheme("edit-copy"), i18nc("@title:menu", "Clipboard"))

        # Copy Image
        action_copy_image = clipboard_menu.addAction(
            QIcon.fromTheme("image-x-generic"), i18nc("@action:inmenu", "Copy Image to Clipboard"))
        action_copy_image.triggered.connect(self._copy_image_to_clipboard)
        if len(selected_items) > 1:
            action_copy_image.setEnabled(False)

        # Copy Path
        action_copy_path = clipboard_menu.addAction(
            QIcon.fromTheme("document-properties"), i18nc("@action:inmenu", "Copy File Path"))
        action_copy_path.triggered.connect(self._copy_path_to_clipboard)

        # Copy Directory Path
        action_copy_dir = clipboard_menu.addAction(
            QIcon.fromTheme("folder"), i18nc("@action:inmenu", "Copy Directory Path"))
        action_copy_dir.triggered.connect(self._copy_dir_to_clipboard)

        menu.exec(event.globalPos())
        menu.deleteLater()

    def _copy_image_to_clipboard(self):
        """Copies the currently selected image to the system clipboard."""
        paths = self._get_selected_paths()
        if len(paths) == 1 and paths[0] and os.path.exists(paths[0]):
            img = QImage(paths[0])
            if not img.isNull():
                QApplication.clipboard().setImage(img)

    def _copy_path_to_clipboard(self):
        """Copies the file path(s) of the selected image(s) to the clipboard."""
        paths = self._get_selected_paths()
        if paths:
            paths = [f"'{p}'" for p in paths]
            QApplication.clipboard().setText("\n".join(paths))

    def _copy_dir_to_clipboard(self):
        """Copies the directory path(s) of the selected image(s) to the clipboard."""
        paths = self._get_selected_paths()
        if paths:
            dir_paths = sorted(list(set(os.path.dirname(p) for p in paths)))
            dir_paths = [f"'{p}'" for p in dir_paths]
            QApplication.clipboard().setText("\n".join(dir_paths))


class FaceCanvas(QLabel):
    """
    A custom QLabel that draws face regions on top of the image.
    Handles mouse interaction for creating and managing face regions.
    """
    def __init__(self, image_panel):
        super().__init__()
        self.image_panel = image_panel
        self.controller = image_panel.controller
        self.setMouseTracking(True)
        self.drawing = False
        self.drawing_button = None
        self.start_pos = QPoint()
        self.current_rect = QRect()
        self.dragging = False
        self.drag_start_pos = QPoint()
        self.drag_start_scroll_x = 0
        self.drag_start_scroll_y = 0
        self.editing = False
        self.edit_index = -1
        self.edit_handle = None
        self.edit_start_rect = QRect()
        self.resize_margin = 8

        # Zoom indicator
        self.zoom_indicator_point = None
        self.zoom_indicator_timer = QTimer(self)
        self.zoom_indicator_timer.setSingleShot(True)
        self.zoom_indicator_timer.setInterval(500)  # Show for 500ms
        self.zoom_indicator_timer.timeout.connect(self._clear_zoom_indicator)
        self.crop_rect = QRect()
        self.crop_handle = None
        self.crop_start_pos = QPoint()
        self.crop_start_rect = QRect()

    def _clear_zoom_indicator(self):
        self.zoom_indicator_point = None
        self.update()

    def stop_region_edition(self):
        """Stop moving or resizing a region with the mouse."""
        self.editing = False
        self.edit_index = -1
        self.edit_handle = None

    def map_from_source(self, face_data):
        """Maps original normalized face data to current canvas QRect."""
        nx = face_data.get('x', 0)
        ny = face_data.get('y', 0)
        nw = face_data.get('w', 0)
        nh = face_data.get('h', 0)

        rot = self.controller.rotation % 360
        flip_h = self.controller.flip_h
        flip_v = self.controller.flip_v

        # Same order as ImageController.get_display_pixmap, whose QTransform
        # (rotate() then scale()) maps points flip first, then rotation.
        # 1. Flips (in original image space)
        if flip_h:
            nx = 1.0 - nx
        if flip_v:
            ny = 1.0 - ny

        cx, cy = nx, ny
        cw, ch = nw, nh

        # 2. Rotation (applied to normalized center coordinates 0.5, 0.5)
        if rot == 90:
            cx, cy = 1.0 - ny, nx
            cw, ch = nh, nw
        elif rot == 180:
            cx, cy = 1.0 - nx, 1.0 - ny
        elif rot == 270:
            cx, cy = ny, 1.0 - nx
            cw, ch = nh, nw

        w = self.width()
        h = self.height()

        # Convert Center-Normalized to Top-Left-Pixel
        rx = (cx - cw / 2) * w
        ry = (cy - ch / 2) * h
        rw = cw * w
        rh = ch * h

        return QRect(int(rx), int(ry), int(rw), int(rh))

    def map_to_source(self, rect):
        """Maps a canvas QRect to original normalized coordinates (x, y, w, h)."""
        w = self.width()
        h = self.height()
        if w == 0 or h == 0:
            return 0.5, 0.5, 0.0, 0.0

        # Pixel Rect to Normalized Center
        cx = (rect.x() + rect.width() / 2.0) / w
        cy = (rect.y() + rect.height() / 2.0) / h
        cw = rect.width() / w
        ch = rect.height() / h

        rot = self.controller.rotation % 360
        flip_h = self.controller.flip_h
        flip_v = self.controller.flip_v

        # Inverse of map_from_source: undo the rotation first, then flips.
        nx, ny = cx, cy
        nw, nh = cw, ch

        if rot == 90:
            # Inverse of 90 is 270: (y, 1-x)
            nx, ny = cy, 1.0 - cx
            nw, nh = ch, cw
        elif rot == 180:
            nx, ny = 1.0 - cx, 1.0 - cy
        elif rot == 270:
            # Inverse of 270 is 90: (1-y, x)
            nx, ny = 1.0 - cy, cx
            nw, nh = ch, cw

        # Inverse Flips
        if flip_h:
            nx = 1.0 - nx
        if flip_v:
            ny = 1.0 - ny

        return nx, ny, nw, nh

    def _paint_focused_region(self, painter, region):
        """Highlight the region the viewer was opened for (region browser)."""
        rect = self.map_from_source(region)
        if rect.isEmpty():
            return
        # Dim the rest of the image so the region stands out.
        shade = QPainterPath()
        shade.addRect(QRectF(self.rect()))
        shade.addRect(QRectF(rect))
        shade.setFillRule(Qt.OddEvenFill)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 90))
        painter.drawPath(shade)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(0, 0, 0, 200), 5))
        painter.drawRect(rect)
        painter.setPen(QPen(self.palette().highlight().color(), 3))
        painter.drawRect(rect)
        if self.controller.show_regions:
            return  # The region boxes already show the names.
        name = str(region.get('name') or "").rsplit('/', 1)[-1]
        if not name:
            return
        fm = painter.fontMetrics()
        label = QRect(rect.left(), rect.top() - fm.height() - 4,
                      fm.horizontalAdvance(name) + 8, fm.height() + 4)
        if label.top() < 0:
            label.moveTop(rect.bottom() + 1)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.palette().highlight())
        painter.drawRect(label)
        painter.setPen(self.palette().highlightedText().color())
        painter.drawText(label, Qt.AlignCenter, name)

    def paintEvent(self, event):
        super().paintEvent(event)
        viewer = self.image_panel.viewer
        focused = viewer.focused_region_for_pane(self.image_panel) \
            if hasattr(viewer, "focused_region_for_pane") else None
        if not self.controller.show_regions and not self.image_panel.crop_mode and \
                not self.drawing and focused is None:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        if focused is not None and not self.image_panel.crop_mode:
            self._paint_focused_region(painter, focused)

        # Draw existing faces
        face_color_str = APP_CONFIG.get("face_box_color", DEFAULT_FACE_BOX_COLOR)
        face_color = QColor(face_color_str)
        pet_color_str = APP_CONFIG.get("pet_box_color", DEFAULT_PET_BOX_COLOR)
        pet_color = QColor(pet_color_str)
        body_color_str = APP_CONFIG.get("body_box_color", DEFAULT_BODY_BOX_COLOR)
        body_color = QColor(body_color_str)
        object_color_str = APP_CONFIG.get("object_box_color", DEFAULT_OBJECT_BOX_COLOR)
        object_color = QColor(object_color_str)
        landmark_color_str = APP_CONFIG.get("landmark_box_color",
                                            DEFAULT_LANDMARK_BOX_COLOR)
        landmark_color = QColor(landmark_color_str)

        if self.controller.show_regions:
            for face in self.controller.regions:
                rect = self.map_from_source(face)

                is_pet = face.get('type') == 'Pet'
                is_body = face.get('type') == 'Body'
                is_object = face.get('type') == 'Object'
                is_landmark = face.get('type') == 'Landmark'

                if is_pet:
                    color = pet_color
                elif is_body:
                    color = body_color
                elif is_object:
                    color = object_color
                elif is_landmark:
                    color = landmark_color
                else:
                    color = face_color

                painter.setPen(QPen(color, 2))
                painter.setBrush(Qt.NoBrush)
                painter.drawRect(rect)

                name = face.get('name', '')
                if name:
                    display_name = name.split('/')[-1]
                    fm = painter.fontMetrics()
                    tw = fm.horizontalAdvance(display_name)
                    th = fm.height()

                    bg_height = th + 4
                    bg_width = tw + 8
                    # Default position is top-left, outside the box
                    bg_y = rect.top() - bg_height

                    # If there is no space at the top, move it to the bottom
                    if bg_y < 0:
                        bg_y = rect.bottom()

                    bg_rect = QRect(rect.left(), bg_y, bg_width, bg_height)
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(QColor(100, 100, 100))
                    painter.drawRect(bg_rect)
                    painter.setPen(QPen(color, 1))
                    painter.drawText(bg_rect, Qt.AlignCenter, display_name)

        # Draw rubber band for new face
        if self.drawing and not self.image_panel.crop_mode:
            painter.setPen(QPen(QColor(0, 120, 255), 2, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(self.current_rect)

        # Draw crop rectangle if in crop mode
        if self.image_panel.crop_mode and not self.crop_rect.isNull():
            # Draw dimmed overlay outside crop rect
            painter.setBrush(QColor(0, 0, 0, 160))
            painter.setPen(Qt.NoPen)
            path = QPainterPath()
            path.addRect(QRectF(self.rect()))
            path.addRect(QRectF(self.crop_rect))
            path.setFillRule(Qt.OddEvenFill)
            painter.drawPath(path)

            painter.setPen(QPen(QColor(255, 255, 0), 2, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(self.crop_rect)

            # Draw rule of thirds grid
            if self.crop_rect.width() > 60 and self.crop_rect.height() > 60:
                grid_pen = QPen(QColor(255, 255, 255, 100), 1, Qt.SolidLine)
                painter.setPen(grid_pen)

                x, y = self.crop_rect.x(), self.crop_rect.y()
                w, h = self.crop_rect.width(), self.crop_rect.height()

                x1, x2 = int(x + w / 3), int(x + 2 * w / 3)
                y1, y2 = int(y + h / 3), int(y + 2 * h / 3)

                painter.drawLine(x1, y, x1, y + h)
                painter.drawLine(x2, y, x2, y + h)
                painter.drawLine(x, y1, x + w, y1)
                painter.drawLine(x, y2, x + w, y2)

            # Draw crop handles
            painter.setPen(QPen(QColor(0, 0, 0), 1))
            painter.setBrush(QColor(255, 255, 255))
            handle_size = 8
            offset = handle_size // 2
            handles = [
                self.crop_rect.topLeft(), self.crop_rect.topRight(),
                self.crop_rect.bottomLeft(), self.crop_rect.bottomRight()
            ]
            for pt in handles:
                painter.drawRect(pt.x() - offset, pt.y() - offset,
                                 handle_size, handle_size)

        # Draw zoom indicator
        if self.zoom_indicator_point:
            painter.setPen(QPen(QColor(255, 255, 0), 2))  # Yellow crosshair
            painter.drawLine(self.zoom_indicator_point.x() - 10,
                             self.zoom_indicator_point.y(),
                             self.zoom_indicator_point.x() + 10,
                             self.zoom_indicator_point.y())
            painter.drawLine(self.zoom_indicator_point.x(),
                             self.zoom_indicator_point.y() - 10,
                             self.zoom_indicator_point.x(),
                             self.zoom_indicator_point.y() + 10)

    def _hit_test(self, pos):
        """Determines if the mouse is over a name, handle, or body."""
        if not self.controller.show_regions:
            return -1, None

        margin = self.resize_margin
        fm = self.fontMetrics()

        # Iterate in reverse to pick top-most face if overlapping
        for i in range(len(self.controller.regions) - 1, -1, -1):
            face = self.controller.regions[i]
            rect = self.map_from_source(face)

            # Check if click is on the name label first
            name = face.get('name', '')
            if name:
                display_name = name.split('/')[-1]
                tw = fm.horizontalAdvance(display_name)
                th = fm.height()
                bg_height = th + 4
                bg_width = tw + 8
                bg_y = rect.top() - bg_height
                if bg_y < 0:
                    bg_y = rect.bottom()

                bg_rect = QRect(rect.left(), bg_y, bg_width, bg_height)
                if bg_rect.contains(pos):
                    return i, 'NAME'

            # Check outer boundary with margin
            outer = rect.adjusted(-margin, -margin, margin, margin)
            if not outer.contains(pos):
                continue

            x, y = pos.x(), pos.y()
            l, t, r, b = rect.left(), rect.top(), rect.right(), rect.bottom()

            # Determine proximity to edges
            on_left = abs(x - l) <= margin
            on_right = abs(x - r) <= margin
            on_top = abs(y - t) <= margin
            on_bottom = abs(y - b) <= margin

            # Check Corners
            if on_left and on_top:
                return i, 'TL'
            if on_right and on_top:
                return i, 'TR'
            if on_left and on_bottom:
                return i, 'BL'
            if on_right and on_bottom:
                return i, 'BR'

            # Check Edges
            if on_left:
                return i, 'L'
            if on_right:
                return i, 'R'
            if on_top:
                return i, 'T'
            if on_bottom:
                return i, 'B'

            if rect.contains(pos):
                return i, 'BODY'
        return -1, None

    def _hit_test_crop(self, pos):
        """Determines if mouse is over a crop handle or body."""
        if self.crop_rect.isNull():
            return None

        handle_size = 12  # Hit area slightly larger than drawn handle
        # margin = handle_size // 2

        rects = {
            'TL': QRect(0, 0, handle_size, handle_size),
            'TR': QRect(0, 0, handle_size, handle_size),
            'BL': QRect(0, 0, handle_size, handle_size),
            'BR': QRect(0, 0, handle_size, handle_size)
        }
        rects['TL'].moveCenter(self.crop_rect.topLeft())
        rects['TR'].moveCenter(self.crop_rect.topRight())
        rects['BL'].moveCenter(self.crop_rect.bottomLeft())
        rects['BR'].moveCenter(self.crop_rect.bottomRight())

        for key, r in rects.items():
            if r.contains(pos):
                return key

        if self.crop_rect.contains(pos):
            return 'BODY'
        return None

    def mousePressEvent(self, event):
        """Handles mouse press for drawing new faces or panning."""
        if hasattr(self.image_panel, 'reset_inactivity_timer'):
            self.image_panel.reset_inactivity_timer()
        if self.image_panel.crop_mode and event.button() == Qt.LeftButton:
            handle = self._hit_test_crop(event.position().toPoint())
            if handle:
                self.crop_handle = handle
                self.crop_start_pos = event.position().toPoint()
                self.crop_start_rect = self.crop_rect
                event.accept()
                return

            self.drawing = True
            self.drawing_button = Qt.LeftButton
            self.start_pos = event.position().toPoint()
            self.crop_rect = QRect()
            self.update()
            event.accept()
            return

        # Activate the pane on click
        if hasattr(self.image_panel, 'activate'):
            self.image_panel.activate()

        if self.controller.show_regions and event.button() == Qt.LeftButton:
            self.start_pos = event.position().toPoint()

            # Check if we clicked on an existing face to edit
            idx, handle = self._hit_test(self.start_pos)
            if idx != -1:
                if handle == 'NAME':
                    self.image_panel.rename_face(self.controller.regions[idx])
                    event.accept()
                    return

                self.editing = True
                self.edit_index = idx
                self.edit_handle = handle
                self.edit_start_rect = self.map_from_source(self.controller.regions[idx])
                event.accept()
            else:
                self.drawing = True
                self.drawing_button = Qt.LeftButton
                self.current_rect = QRect(self.start_pos, self.start_pos)
                event.accept()
        elif event.button() == Qt.MiddleButton:
            self.start_pos = event.position().toPoint()
            self.drawing = True
            self.drawing_button = Qt.MiddleButton
            self.current_rect = QRect(self.start_pos, self.start_pos)
            event.accept()
        elif event.button() == Qt.LeftButton:
            self.dragging = True
            self.drag_start_pos = event.globalPosition().toPoint()
            self.drag_start_scroll_x = \
                self.image_panel.scroll_area.horizontalScrollBar().value()
            self.drag_start_scroll_y = \
                self.image_panel.scroll_area.verticalScrollBar().value()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
        else:
            event.ignore()

    def mouseMoveEvent(self, event):
        """Handles mouse move for drawing new faces or panning."""
        if hasattr(self.image_panel, 'reset_inactivity_timer'):
            self.image_panel.reset_inactivity_timer()
        if self.image_panel.crop_mode:
            curr_pos = event.position().toPoint()

            if self.crop_handle:
                dx = curr_pos.x() - self.crop_start_pos.x()
                dy = curr_pos.y() - self.crop_start_pos.y()
                rect = QRect(self.crop_start_rect)

                if self.crop_handle == 'BODY':
                    rect.translate(dx, dy)
                    # Bounds check
                    rect.moveLeft(max(0, rect.left()))
                    rect.moveTop(max(0, rect.top()))
                    if rect.right() > self.width():
                        rect.moveRight(self.width())
                    if rect.bottom() > self.height():
                        rect.moveBottom(self.height())
                else:
                    # Determine fixed anchor point based on handle
                    fixed = None
                    moving = None
                    if self.crop_handle == 'TL':
                        fixed = self.crop_start_rect.bottomRight()
                        moving = self.crop_start_rect.topLeft()
                    elif self.crop_handle == 'TR':
                        fixed = self.crop_start_rect.bottomLeft()
                        moving = self.crop_start_rect.topRight()
                    elif self.crop_handle == 'BL':
                        fixed = self.crop_start_rect.topRight()
                        moving = self.crop_start_rect.bottomLeft()
                    elif self.crop_handle == 'BR':
                        fixed = self.crop_start_rect.topLeft()
                        moving = self.crop_start_rect.bottomRight()

                    if fixed is None or moving is None:
                        return

                    # Calculate new moving point candidate
                    current_moving = moving + QPoint(dx, dy)

                    # Vector from fixed to moving
                    w = current_moving.x() - fixed.x()
                    h = current_moving.y() - fixed.y()

                    # Aspect ratio constraint with Shift
                    if event.modifiers() & Qt.ShiftModifier \
                       and self.crop_start_rect.height() != 0:
                        ratio = self.crop_start_rect.width() / \
                            self.crop_start_rect.height()
                        if abs(w) / ratio > abs(h):
                            h = w / ratio
                        else:
                            w = h * ratio

                    rect = QRect(fixed, QPoint(int(fixed.x() + w), int(fixed.y() + h)))

                self.crop_rect = rect.normalized()
                self.update()
                event.accept()
                return
            elif self.drawing:
                if event.modifiers() & Qt.ShiftModifier:
                    dx = curr_pos.x() - self.start_pos.x()
                    dy = curr_pos.y() - self.start_pos.y()
                    side = max(abs(dx), abs(dy))
                    curr_pos = QPoint(
                        self.start_pos.x() + (side if dx >= 0 else -side),
                        self.start_pos.y() + (side if dy >= 0 else -side))
                self.crop_rect = QRect(self.start_pos,
                                       curr_pos).normalized()
                self.update()
                event.accept()
                return
            else:
                # Cursor update
                handle = self._hit_test_crop(curr_pos)
                if handle in ['TL', 'BR']:
                    self.setCursor(Qt.SizeFDiagCursor)
                elif handle in ['TR', 'BL']:
                    self.setCursor(Qt.SizeBDiagCursor)
                elif handle == 'BODY':
                    self.setCursor(Qt.SizeAllCursor)
                else:
                    self.setCursor(Qt.CrossCursor)
                event.accept()
                return

        if self.drawing:
            self.current_rect = QRect(self.start_pos,
                                      event.position().toPoint()).normalized()
            self.update()
            event.accept()
        elif self.editing:
            curr_pos = event.position().toPoint()
            dx = curr_pos.x() - self.start_pos.x()
            dy = curr_pos.y() - self.start_pos.y()

            # Calculate new rect based on handle
            new_rect = QRect(self.edit_start_rect)
            min_size = 5

            if self.edit_handle == 'BODY':
                new_rect.translate(dx, dy)
            else:
                if 'L' in self.edit_handle:
                    new_rect.setLeft(
                        min(new_rect.right() - min_size,
                            self.edit_start_rect.left() + dx))
                if 'R' in self.edit_handle:
                    new_rect.setRight(
                        max(new_rect.left() + min_size,
                            self.edit_start_rect.right() + dx))
                if 'T' in self.edit_handle:
                    new_rect.setTop(
                        min(new_rect.bottom() - min_size,
                            self.edit_start_rect.top() + dy))
                if 'B' in self.edit_handle:
                    new_rect.setBottom(
                        max(new_rect.top() + min_size,
                            self.edit_start_rect.bottom() + dy))

            # Normalize and update face data
            # Convert screen rect back to normalized source coordinates
            nx, ny, nw, nh = self.map_to_source(new_rect)

            # Update the face in the controller in real-time
            face = self.controller.regions[self.edit_index]
            face['x'], face['y'], face['w'], face['h'] = nx, ny, nw, nh

            self.update()
            event.accept()
        elif not self.drawing and not self.dragging and self.controller.show_regions:
            # Update cursor based on hover
            _, handle = self._hit_test(event.position().toPoint())
            if handle in ['TL', 'BR']:
                self.setCursor(Qt.SizeFDiagCursor)
            elif handle in ['TR', 'BL']:
                self.setCursor(Qt.SizeBDiagCursor)
            elif handle in ['T', 'B']:
                self.setCursor(Qt.SizeVerCursor)
            elif handle in ['L', 'R']:
                self.setCursor(Qt.SizeHorCursor)
            elif handle == 'BODY':
                self.setCursor(Qt.SizeAllCursor)
            elif handle == 'NAME':
                self.setCursor(Qt.PointingHandCursor)
            else:
                self.setCursor(Qt.CrossCursor)
            event.accept()
        elif self.dragging:
            delta = event.globalPosition().toPoint() - self.drag_start_pos
            h_bar = self.image_panel.scroll_area.horizontalScrollBar()
            v_bar = self.image_panel.scroll_area.verticalScrollBar()
            h_bar.setValue(self.drag_start_scroll_x - delta.x())
            v_bar.setValue(self.drag_start_scroll_y - delta.y())
            event.accept()
        else:
            event.ignore()

    def mouseReleaseEvent(self, event):
        """Handles mouse release for drawing new faces or panning."""
        if self.image_panel.crop_mode:
            if self.crop_handle:
                self.crop_handle = None
                self.update()
            elif self.drawing:
                self.drawing = False
                self.drawing_button = None
                self.update()

            event.accept()
            return

        if self.drawing:
            is_middle = (event.button() == Qt.MiddleButton or
                         getattr(self, 'drawing_button', None) == Qt.MiddleButton)
            is_shift = bool(event.modifiers() & Qt.ShiftModifier)
            self.drawing = False
            self.drawing_button = None
            if self.current_rect.width() > 10 and self.current_rect.height() > 10:
                region_type = self.image_panel.viewer._next_region_type
                # Check if Control key was held down or Middle mouse button was used to allow selecting type
                if (event.modifiers() & Qt.ControlModifier) or is_middle:
                    APP_CONFIG["last_region_name"] = ""
                    menu = QMenu(self)
                    action_face = menu.addAction(i18nc("@action:inmenu", "Face"))
                    action_pet = menu.addAction(i18nc("@action:inmenu", "Pet"))
                    action_body = menu.addAction(i18nc("@action:inmenu", "Body"))
                    action_object = menu.addAction(i18nc("@action:inmenu", "Object"))
                    action_landmark = menu.addAction(i18nc("@action:inmenu", "Landmark"))
                    # Show menu at mouse release position
                    res = menu.exec(event.globalPosition().toPoint())
                    menu.deleteLater()
                    if res == action_pet:
                        region_type = "Pet"
                    elif res == action_body:
                        region_type = "Body"
                    elif res == action_object:
                        region_type = "Object"
                    elif res == action_landmark:
                        region_type = "Landmark"
                    elif res == action_face:
                        region_type = "Face"
                    else:
                        # Cancelled
                        self.current_rect = QRect()
                        self.update()
                        return

                last_name = APP_CONFIG.get("last_region_name", "")
                if is_shift and last_name:
                    full_tag = last_name
                    ok = True
                else:
                    history_list = []
                    if self.image_panel.main_win:
                        if region_type == "Pet":
                            history_list = self.image_panel.main_win.pet_names_history
                        elif region_type == "Body":
                            history_list = self.image_panel.main_win.body_names_history
                        elif region_type == "Object":
                            history_list = self.image_panel.main_win.object_names_history
                        elif region_type == "Landmark":
                            history_list = self.image_panel.main_win.landmark_names_history
                        else:
                            history_list = self.image_panel.main_win.face_names_history

                    history = history_list if self.image_panel.main_win else []

                    setting_key = f"{region_type.lower()}_use_last_name"
                    suggested = history[0] if history and APP_CONFIG.get(
                        setting_key, False) else ""

                    if QApplication.platformName().startswith("wayland"):
                        self.image_panel.viewer._awaiting_face_dialog_activation = True
                    full_tag, updated_history, ok = FaceNameDialog.get_name(
                        self.image_panel, history, current_name=suggested,
                        main_win=self.image_panel.main_win, region_type=region_type)

                    if ok and full_tag:
                        APP_CONFIG["last_region_name"] = full_tag
                        if self.image_panel.main_win:
                            if region_type == "Pet":
                                self.image_panel.main_win.pet_names_history = updated_history
                            elif region_type == "Body":
                                self.image_panel.main_win.body_names_history = updated_history
                            elif region_type == "Object":
                                self.image_panel.main_win.object_names_history = updated_history
                            elif region_type == "Landmark":
                                self.image_panel.main_win.landmark_names_history = \
                                    updated_history
                            else:
                                self.image_panel.main_win.face_names_history = updated_history

                if ok and full_tag:
                    if not self.controller.show_regions:
                        self.image_panel.viewer.toggle_faces()

                    center_x, center_y, norm_w, norm_h = self.map_to_source(
                        self.current_rect)

                    self.controller.add_region(
                        full_tag, center_x, center_y, norm_w, norm_h,
                        region_type=region_type)

                    if region_type != "Face" and APP_CONFIG.get("regions_reset_to_face", False):
                        self.image_panel.viewer.set_next_region_type("Face")
                    else:
                        self.image_panel.viewer.set_next_region_type(region_type)

                    self.controller.toggle_tag(full_tag, True)
                    if region_type == "Face":
                        new_face_dict = {
                            'name': full_tag,
                            'x': center_x,
                            'y': center_y,
                            'w': norm_w,
                            'h': norm_h,
                            'type': 'Face'
                        }
                        self.image_panel.viewer._update_person_recognition_for_face(new_face_dict, full_tag)
                    self.update()  # Repaint to show the new face with its name

            self.current_rect = QRect()
            self.update()
            event.accept()
        elif self.editing:
            # Finish editing
            self.stop_region_edition()
            self.controller.save_regions()
            event.accept()
        elif self.dragging:
            self.dragging = False
            self.setCursor(Qt.ArrowCursor)
            event.accept()
        else:
            event.ignore()

    def mouseDoubleClickEvent(self, event):
        """Zooms to a region on double-click."""
        if self.controller.show_regions and event.button() == Qt.LeftButton:
            # The event position is already local to the canvas
            clicked_face = self.image_panel._get_clicked_face(
                event.position().toPoint())
            if clicked_face:
                self.image_panel.viewer.zoom_manager.zoom_to_rect(clicked_face)
                event.accept()
                return

        # Double click to toggle fullscreen if handled by viewer/pane
        if hasattr(self.image_panel.viewer, 'toggle_fullscreen'):
            self.image_panel.viewer.toggle_fullscreen()
        # If no face was double-clicked, pass the event on
        super().mouseDoubleClickEvent(event)


class SlideshowManager(QObject):
    """
    Manages the slideshow functionality for the ImageViewer.
    Separates the timing logic from the UI logic.
    """
    def __init__(self, viewer):
        super().__init__(viewer)
        self.viewer = viewer
        self.timer = QTimer(self)
        self.timer.setInterval(3000)
        self.timer.timeout.connect(self._on_timeout)
        self._reverse = False

    def _on_timeout(self):
        """Called when the timer fires to advance the slideshow."""
        if QApplication.activePopupWidget() or QApplication.activeModalWidget():
            # The open menu or dialog is about the image shown now.
            return
        if self._reverse:
            self.viewer.prev_image()
        else:
            self.viewer.next_image()

    def start(self, reverse=False):
        """Starts the slideshow in the specified direction."""
        self._reverse = reverse
        self.timer.start()

    def stop(self):
        """Stops the slideshow."""
        self.timer.stop()

    def toggle(self, reverse=False):
        """Toggles the slideshow on/off or changes direction."""
        if self.timer.isActive():
            if self._reverse == reverse:
                self.stop()
            else:
                self.start(reverse)
        else:
            self.start(reverse)

    def is_running(self):
        """Returns whether the slideshow is currently active."""
        return self.timer.isActive()

    def is_forward(self):
        """Returns whether the slideshow is running in forward mode."""
        return self.timer.isActive() and not self._reverse

    def is_reverse(self):
        """Returns whether the slideshow is running in reverse mode."""
        return self.timer.isActive() and self._reverse

    def set_interval(self, ms):
        """Sets the interval in milliseconds."""
        self.timer.setInterval(ms)
        if self.timer.isActive():
            self.timer.start()

    def get_interval(self):
        """Returns the current interval in milliseconds."""
        return self.timer.interval()


class ZoomManager(QObject):
    """
    Manages zoom calculations and state for the ImageViewer.
    """
    zoomed = Signal(float)

    def __init__(self, viewer):
        super().__init__(viewer)
        self.viewer = viewer

    def zoom(self, factor=1.1, reset=False, focus_point=None, absolute_factor=None):
        """Applies zoom to the image, centering on focus_point if provided."""
        if not self.viewer.controller or \
           self.viewer.controller.pixmap_original.isNull():
            return

        c_point = None

        if reset:
            self.viewer.controller.zoom_factor = 1.0
            self.viewer.update_view(resize_win=True)
            if self.viewer.canvas:
                c_point = self.viewer.canvas.rect().center()
        elif absolute_factor is not None:  # New: set absolute zoom factor
            self.viewer.controller.zoom_factor = absolute_factor
            # Don't resize window for sync zoom
            self.viewer.update_view(resize_win=False)
            if focus_point is not None and self.viewer.canvas:
                scroll_area = self.viewer.scroll_area
                viewport = scroll_area.viewport()
                v_point = viewport.mapFrom(self.viewer, focus_point)
                c_point = self.viewer.canvas.mapFrom(viewport, v_point)
        else:
            # 1. Determine focus point in viewport coordinates
            scroll_area = self.viewer.scroll_area
            viewport = scroll_area.viewport()

            if focus_point is None:
                v_point = viewport.rect().center()
            else:
                # focus_point is relative to the self.viewer widget
                # (ImageViewer or ImagePane)
                v_point = viewport.mapFrom(self.viewer, focus_point)

            # 2. Map focus point to canvas coordinates before zoom
            c_point = self.viewer.canvas.mapFrom(viewport, v_point)

            controller = self.viewer.controller
            old_zoom = controller.zoom_factor
            controller.zoom_factor = _clamp_zoom(
                old_zoom * factor, controller.pixmap_original)
            if old_zoom > 0 and controller.zoom_factor == old_zoom:
                return  # already at a zoom limit
            # Use the applied ratio, which differs from `factor` when clamped
            factor = controller.zoom_factor / old_zoom if old_zoom > 0 else factor
            # Apply update (this resizes the canvas)
            self.viewer.update_view(resize_win=(not self.viewer.isFullScreen()))

            # 3. Adjust scrollbars to maintain pixel under cursor
            scroll_area.horizontalScrollBar().setValue(
                int(c_point.x() * factor - v_point.x()))
            scroll_area.verticalScrollBar().setValue(
                int(c_point.y() * factor - v_point.y()))

            # Notify the main window that the image (and possibly index) has changed
            # so it can update its selection.
            self.viewer.index_changed.emit(self.viewer.controller.index)

        if focus_point is not None and self.viewer.canvas:
            self.viewer.canvas.zoom_indicator_point = c_point
            self.viewer.canvas.zoom_indicator_timer.start()
            self.viewer.canvas.update()

        self.zoomed.emit(self.viewer.controller.zoom_factor)
        if hasattr(self.viewer, 'sync_filmstrip_selection'):
            self.viewer.sync_filmstrip_selection(self.viewer.controller.index)

    def toggle_fit_to_screen(self):
        """
        Toggles between fitting the image to the window and 100% actual size.
        """
        # If close to 100%, fit to window. Otherwise 100%.
        if abs(self.viewer.controller.zoom_factor - 1.0) < 0.01:
            self.fit_to_window()
        else:
            self.zoom(1.0, reset=True)

    def fit_to_window(self):
        """
        Calculates the zoom factor required to make the image fit perfectly
        within the current viewport dimensions.
        """
        if self.viewer.controller.pixmap_original.isNull():
            return

        viewport = self.viewer.scroll_area.viewport()
        w_avail = viewport.width()
        h_avail = viewport.height()

        # Rotated size without transforming the full-resolution pixmap
        img_w, img_h = self._rotated_size()

        if img_w == 0 or img_h == 0:
            return

        self.viewer.controller.zoom_factor = min(w_avail / img_w, h_avail / img_h)
        self.zoomed.emit(self.viewer.controller.zoom_factor)
        self.viewer.update_view(resize_win=False)

    def _rotated_size(self):
        """Size of the original pixmap once the current rotation is applied."""
        pixmap = self.viewer.controller.pixmap_original
        if pixmap.isNull():
            return 0, 0
        rect = QTransform().rotate(self.viewer.controller.rotation).mapRect(
            QRectF(0, 0, pixmap.width(), pixmap.height()))
        return round(rect.width()), round(rect.height())

    def calculate_initial_zoom(self, available_w, available_h, is_fullscreen):
        """Calculates and sets the initial zoom factor when loading an image."""
        orig_w, orig_h = self._rotated_size()

        if orig_w > 0 and orig_h > 0:
            factor = min(available_w / orig_w, available_h / orig_h)
            if is_fullscreen:
                self.viewer.controller.zoom_factor = factor
            else:
                self.viewer.controller.zoom_factor = min(1.0, factor)
        else:
            self.viewer.controller.zoom_factor = 1.0

        self.zoomed.emit(self.viewer.controller.zoom_factor)

    def zoom_to_rect(self, face_rect):
        """Zooms and pans the view to center on a given normalized rectangle."""
        if self.viewer.controller.pixmap_original.isNull():
            return

        viewport = self.viewer.scroll_area.viewport()
        vp_w = viewport.width()
        vp_h = viewport.height()

        # Rotated size without transforming the full-resolution pixmap
        img_w, img_h = self._rotated_size()

        if img_w == 0 or img_h == 0:
            return

        # Calculate the size of the face in original image pixels
        face_pixel_w = face_rect['w'] * img_w
        face_pixel_h = face_rect['h'] * img_h

        if face_pixel_w == 0 or face_pixel_h == 0:
            return

        # Calculate zoom factor to make the face fill ~70% of the viewport
        zoom_w = (vp_w * 0.7) / face_pixel_w
        zoom_h = (vp_h * 0.7) / face_pixel_h
        new_zoom = min(zoom_w, zoom_h)

        self.viewer.controller.zoom_factor = new_zoom
        self.zoomed.emit(new_zoom)
        self.viewer.update_view(resize_win=False)

        # Defer centering until after the view has been updated
        QTimer.singleShot(0, lambda: self._center_on_face(face_rect))

    def _center_on_face(self, face_rect):
        """Scrolls the viewport to center on the face."""
        canvas_w = self.viewer.canvas.width()
        canvas_h = self.viewer.canvas.height()

        viewport = self.viewer.scroll_area.viewport()
        vp_w = viewport.width()
        vp_h = viewport.height()

        # Face center in the newly zoomed canvas coordinates
        face_center_x_px = face_rect['x'] * canvas_w
        face_center_y_px = face_rect['y'] * canvas_h

        # Calculate the target scrollbar value to center the point
        scroll_x = face_center_x_px - (vp_w / 2)
        scroll_y = face_center_y_px - (vp_h / 2)

        self.viewer.scroll_area.horizontalScrollBar().setValue(int(scroll_x))
        self.viewer.scroll_area.verticalScrollBar().setValue(int(scroll_y))


# Fixed alternatives to the shortcuts of the number of panes, used when nothing
# else has them: window managers may keep Alt+F1 to Alt+F4 for themselves.
COMPARE_ALIASES = {
    (int(getattr(Qt, f"Key_{count}")), Qt.KeyboardModifiers(Qt.AltModifier)):
        f"compare_{count}"
    for count in range(1, 5)
}


class ImagePane(QWidget):
    """
    A single image viewport containing the canvas, scroll area, and controller.
    Used within ImageViewer to support comparison modes.
    """
    activated = Signal()
    index_changed = Signal(int)
    scrolled = Signal(float, float)

    def __init__(self, parent_viewer, cache, image_list, index, initial_tags=None,
                 initial_rating=0, initial_image_future=None):
        super().__init__(parent_viewer)
        self.viewer = parent_viewer  # Reference to main ImageViewer
        self.main_win = parent_viewer.main_win
        self.cache = cache

        self.controller = ImageController(image_list, index, initial_tags,
                                          initial_rating, initial_image_future)
        if self.main_win:
            self.controller.show_regions = self.main_win.show_faces

        # Connect signals
        self.controller.metadata_changed.connect(self.viewer.on_metadata_changed)
        self.controller.list_updated.connect(self.viewer.on_controller_list_updated)
        # Queued: it is sent in the middle of the operation that wrote them,
        # sometimes from another thread.
        self.controller.regions_written.connect(
            self._on_regions_written, Qt.QueuedConnection)

        self.zoom_manager = ZoomManager(self)
        self.canvas = FaceCanvas(self)
        self.movie = None
        self.crop_mode = False

        # Layout
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.scroll_area = QScrollArea()
        self.scroll_area.setAlignment(Qt.AlignCenter)
        self.scroll_area.setStyleSheet("background-color: #000; border: none;")
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll_area.setWidget(self.canvas)
        layout.addWidget(self.scroll_area)

        self.scroll_area.horizontalScrollBar().valueChanged.connect(self._on_scroll)
        self.scroll_area.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self._suppress_scroll_signal = False

    def activate(self):
        """Sets this pane as the active one in the viewer."""
        self.viewer.set_active_pane(self)
        self.activated.emit()

    def reset_inactivity_timer(self):
        """Delegates to parent viewer."""
        self.viewer.reset_inactivity_timer()

    def sync_filmstrip_selection(self, index):
        """Delegates to parent viewer if this is the active pane."""
        if self.viewer.active_pane == self:
            self.viewer.sync_filmstrip_selection(index)

    def load_and_fit_image(self, restore_config=None, resize_win=False):
        """Loads image using shared logic, adapted for Pane."""
        # reuse logic from ImageViewer (now moved/adapted)
        if resize_win:
            self.viewer.load_and_fit_image_for_pane(
                self, restore_config, resize_win=True)
        else:
            self.viewer.load_and_fit_image_for_pane(self, restore_config)
        self.viewer.image_shown.emit()

    def update_view(self, resize_win=False):
        """Updates this pane's view."""
        self.viewer.update_view_for_pane(self, resize_win)

    def refresh_metadata(self, regions=False):
        """Show the tags, the rating and the regions the file has now.

        Args:
            regions (bool): Read the regions too. They are left for later
                while the mouse is moving one, which is saved at the end.
        """
        regions = regions and not self.canvas.editing
        if not self.controller.refresh_metadata(regions):
            return
        self.canvas.update()
        update_status_bar = getattr(self.viewer, "update_status_bar", None)
        if update_status_bar is not None and self.viewer.active_pane == self:
            update_status_bar()

    @Slot(str)
    def _on_regions_written(self, path):
        """Show the regions of the image that were changed elsewhere."""
        if path == self.controller.get_current_path():
            self.refresh_metadata(regions=True)

    def _on_scroll(self):
        if self._suppress_scroll_signal:
            return
        h_bar = self.scroll_area.horizontalScrollBar()
        v_bar = self.scroll_area.verticalScrollBar()

        h_max = h_bar.maximum()
        v_max = v_bar.maximum()

        x_pct = h_bar.value() / h_max if h_max > 0 else 0
        y_pct = v_bar.value() / v_max if v_max > 0 else 0

        self.scrolled.emit(x_pct, y_pct)

    def set_scroll_relative(self, x_pct, y_pct):
        self._suppress_scroll_signal = True
        h_bar = self.scroll_area.horizontalScrollBar()
        v_bar = self.scroll_area.verticalScrollBar()
        h_bar.setValue(int(x_pct * h_bar.maximum()))
        v_bar.setValue(int(y_pct * v_bar.maximum()))
        self._suppress_scroll_signal = False

    def toggle_fullscreen(self):
        self.viewer.toggle_fullscreen()

    def next_image(self):
        self.controller.next()
        self.index_changed.emit(self.controller.index)
        self.load_and_fit_image()

    def prev_image(self):
        self.controller.prev()
        self.index_changed.emit(self.controller.index)
        self.load_and_fit_image()

    def first_image(self):
        self.controller.first()
        self.index_changed.emit(self.controller.index)
        self.load_and_fit_image()

    def last_image(self):
        self.controller.last()
        self.index_changed.emit(self.controller.index)
        self.load_and_fit_image()

    def _get_clicked_face(self, pos):
        return self.viewer._get_clicked_face_for_pane(self, pos)

    def rename_face(self, face):
        self.viewer.rename_face(face)

    def cleanup(self):
        if self.movie:
            self.movie.stop()
        self.controller.cleanup()

    # Event handlers specific to the pane surface (e.g. drop) can go here
    def mousePressEvent(self, event):
        self.activate()
        super().mousePressEvent(event)

    def update_image_list(self, new_list):
        # Logic similar to ImageViewer.update_image_list but for this controller
        current_path = self.controller.get_current_path()
        if not current_path and new_list:
            self.controller.update_list(new_list, 0)
            self.load_and_fit_image()
            return

        if current_path in new_list:
            idx = new_list.index(current_path)
            self.controller.update_list(new_list, idx)
        else:
            self.controller.update_list(new_list)
            if self.controller.get_current_path() != current_path:
                self.load_and_fit_image()


class ImageViewer(QWidget):
    """
    A standalone window for viewing and manipulating a single image.

    This viewer supports navigation (next/previous) through a list of images,
    zooming, panning, rotation, mirroring, and a slideshow mode. It also
    integrates a filmstrip for quick navigation and a status bar for showing
    image information.

    Signals:
        index_changed(int): Emitted when the current image index changes.
        image_shown(): Emitted when a pane loads an image.
    """
    index_changed = Signal(int)
    image_shown = Signal()
    activated = Signal()

    def __init__(self, cache, image_list, current_index, initial_tags=None,
                 initial_rating=0, parent=None,
                 restore_config=None, persistent=False, first_load=True,
                 initial_image_future=None):
        """
        Initializes the ImageViewer window.

        Args:
            cache (ThumbnailCache): The thumbnail cache instance.
            image_list (list): The list of image paths to display.
            current_index (int): The starting index in the image_list.
            parent (QWidget, optional): The parent widget (MainWindow). Defaults to
            None.
            restore_config (dict, optional): A state dictionary to restore a previous
                                             session. Defaults to None.
            persistent (bool, optional): If True, the viewer is part of a saved layout.
                                         Defaults to False.
            initial_image_future: Optional future containing the decoded first image.
        """
        super().__init__()
        self.main_win = parent
        self.cache = cache
        self._layout_window_role = None
        if parent and getattr(parent, "is_wayland", False):
            self._layout_window_role = (
                (restore_config or {}).get("layout_role")
                or f"bagheera-viewer-{uuid.uuid4().hex}")
            self.setWindowRole(self._layout_window_role)
        self.set_window_icon()
        self._next_region_type = APP_CONFIG.get("next_region_type", "Face")
        self.setAttribute(Qt.WA_DeleteOnClose)
        # Standard window buttons
        self.setWindowFlags(self.windowFlags() | Qt.WindowMaximizeButtonHint |
                            Qt.WindowMinimizeButtonHint)

        self._desktop_width = 0
        self._desktop_height = 0

        self._first_load = first_load
        self._is_persistent = persistent
        # Region navigation (viewer opened from the region browser): one
        # (path, region) entry and one row id per image list entry.
        self.region_focus = None
        self.region_keys = None
        self._awaiting_face_dialog_activation = False
        self._resize_after_face_dialog_activation = False
        self.crop_mode = False
        self._wheel_scroll_accumulator = 0
        self.filmstrip_loader = None
        # Rows whose thumbnails are loaded and kept (see _load_filmstrip_window).
        self._filmstrip_window = (0, -1)
        if self.cache:
            self.cache.thumbnail_loaded.connect(self._on_filmstrip_cache_loaded)

        # Pane management
        self.panes = []
        self.active_pane = None
        self.panes_linked = True
        self._arranging_panes = False

        self.fast_tag_manager = FastTagManager(self)
        self._setup_shortcuts()
        self._setup_actions()

        self.inhibit_cookie = None

        filmstrip_position = 'bottom'  # Default
        if self.main_win and hasattr(self.main_win, 'filmstrip_position'):
            filmstrip_position = self.main_win.filmstrip_position

        # UI Layout
        is_vertical_filmstrip = filmstrip_position in ('left', 'right')
        if is_vertical_filmstrip:
            self.layout = QHBoxLayout(self)
        else:
            self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)

        # Container for panes (Grid)
        self.view_container = QWidget()
        self.grid_layout = QGridLayout(self.view_container)
        self.grid_layout.setContentsMargins(0, 0, 0, 0)
        self.grid_layout.setSpacing(2)

        # self.scroll_area = QScrollArea() ... Moved to ImagePane
        # self.canvas = FaceCanvas(self) ... Moved to ImagePane
        # self.scroll_area.setWidget(self.canvas)

        self.filmstrip = FilmStripWidget(self)
        self.filmstrip.setSpacing(2)
        self.filmstrip.clicked.connect(self.on_filmstrip_clicked)
        # Thumbnails are loaded around the visible part as the user scrolls.
        self.filmstrip.viewport_changed.connect(
            lambda: self._load_filmstrip_window())

        self.status_bar_container = QWidget()
        self.status_bar_container.setStyleSheet("background-color: #222; color: #aaa; "
                                                "font-size: 11px;")
        sb_layout = QHBoxLayout(self.status_bar_container)
        sb_layout.setContentsMargins(5, 2, 5, 2)
        self.sb_index_label = QLabel()
        self.sb_tags_label = QLabel()
        self.sb_info_label = QLabel()
        self.sb_info_label.setAlignment(Qt.AlignRight)
        sb_layout.addWidget(self.sb_index_label)
        sb_layout.addWidget(self.sb_tags_label)
        sb_layout.addStretch()
        sb_layout.addWidget(self.sb_info_label)

        if is_vertical_filmstrip:
            center_pane = QWidget()
            center_layout = QVBoxLayout(center_pane)
            center_layout.setContentsMargins(0, 0, 0, 0)
            center_layout.setSpacing(0)
            center_layout.addWidget(self.view_container)
            center_layout.addWidget(self.status_bar_container)

            self.filmstrip.setFixedWidth(120)
            self.filmstrip.setViewMode(QListView.ListMode)
            self.filmstrip.setFlow(QListView.TopToBottom)
            self.filmstrip.setWrapping(False)
            self.filmstrip.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            self.filmstrip.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.filmstrip.setIconSize(QSize(100, 100))

            border_side = "border-right" if filmstrip_position == 'left' \
                else "border-left"
            self.filmstrip.setStyleSheet(f"QListView {{ background-color: #222; "
                                         f"{border_side}: 1px solid #444; }} "
                                         "QListView::item:selected "
                                         "{ background-color: #3498db; }")

            if filmstrip_position == 'left':
                self.layout.addWidget(self.filmstrip)
                self.layout.addWidget(center_pane)
            else:
                self.layout.addWidget(center_pane)
                self.layout.addWidget(self.filmstrip)
        else:
            self.filmstrip.setFixedHeight(100)
            self.filmstrip.setViewMode(QListView.ListMode)
            self.filmstrip.setFlow(QListView.LeftToRight)
            self.filmstrip.setWrapping(False)
            self.filmstrip.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.filmstrip.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            self.filmstrip.setIconSize(QSize(80, 80))

            border_side = "border-top" if filmstrip_position == 'bottom' \
                else "border-bottom"
            self.filmstrip.setStyleSheet(f"QListView {{ background-color: #222; "
                                         f"{border_side}: 1px solid #444; }} "
                                         "QListView::item:selected "
                                         "{ background-color: #3498db; }")

            if filmstrip_position == 'top':
                self.layout.addWidget(self.filmstrip)
                self.layout.addWidget(self.view_container)
                self.layout.addWidget(self.status_bar_container)
            else:  # bottom
                self.layout.addWidget(self.view_container)
                self.layout.addWidget(self.filmstrip)
                self.layout.addWidget(self.status_bar_container)

        if self.main_win:
            self.filmstrip.setVisible(self.main_win.show_filmstrip)
        else:
            self.filmstrip.setVisible(False)

        if self.main_win:
            self.status_bar_container.setVisible(self.main_win.show_viewer_status_bar)

        # Inactivity timer for fullscreen
        self.hide_controls_timer = QTimer(self)
        self.hide_controls_timer.setInterval(3000)
        self.hide_controls_timer.timeout.connect(self.hide_controls)

        # Slideshow
        self.slideshow_manager = SlideshowManager(self)
        self.zoom_manager = ZoomManager(self)

        # Connect viewer-level zoom manager (triggered by shortcuts) to sync
        self.zoom_manager.zoomed.connect(self._sync_zoom)

        # Highlight frame for active pane
        self.highlight = HighlightWidget(self.view_container)

        # Global power management
        self.inhibit_screensaver()

        # Initialize first pane
        self.add_pane(image_list, current_index, initial_tags, initial_rating,
                      initial_image_future)
        self.set_active_pane(self.panes[0])

        # Load image
        if restore_config:
            # If restoring a layout, don't auto-fit to screen. Instead, use
            # the saved geometry and state.
            QTimer.singleShot(1000, self.restore_image_list)
            self.populate_filmstrip()
            self.load_and_fit_image(restore_config)
        else:
            self.populate_filmstrip()
            self.load_and_fit_image()

    @property
    def controller(self):
        return self.active_pane.controller if self.active_pane else None

    @property
    def canvas(self):
        return self.active_pane.canvas if self.active_pane else None

    @property
    def scroll_area(self):
        return self.active_pane.scroll_area if self.active_pane else None

    @property
    def movie(self):
        return self.active_pane.movie if self.active_pane else None

    def add_pane(self, image_list, index, initial_tags, initial_rating,
                 initial_image_future=None):
        pane = ImagePane(self, self.cache, image_list, index, initial_tags,
                         initial_rating, initial_image_future)
        self.panes.append(pane)
        self.update_grid_layout()
        return pane

    def set_active_pane(self, pane):
        if pane in self.panes:
            # Disconnect signals from previous active pane to avoid double-syncing
            if self.active_pane:
                try:
                    self.active_pane.scrolled.disconnect(self._sync_scroll)
                    self.active_pane.zoom_manager.zoomed.disconnect(self._sync_zoom)
                except RuntimeError:
                    pass  # Signal wasn't connected

            self.active_pane = pane

            # Connect new active pane signals
            pane.scrolled.connect(self._sync_scroll)
            pane.zoom_manager.zoomed.connect(self._sync_zoom)

            self.populate_filmstrip()
            self.sync_filmstrip_selection(pane.controller.index)
            self.update_status_bar()
            self.update_highlight()

    def _sync_scroll(self, x_pct, y_pct):
        if len(self.panes) > 1 and self.panes_linked:
            for pane in self.panes:
                if pane != self.active_pane:
                    pane.set_scroll_relative(x_pct, y_pct)

    def _sync_zoom(self, factor):
        if len(self.panes) > 1 and self.panes_linked:
            for pane in self.panes:
                if pane != self.active_pane:
                    pane.controller.zoom_factor = factor
                    pane.update_view(resize_win=False)

            # Re-apply relative scroll after zoom changes bounds
            # We defer this to the next event loop iteration to ensure
            # that QScrollArea has updated its scrollbar maximums.
            if self.active_pane:
                h_bar = self.active_pane.scroll_area.horizontalScrollBar()
                v_bar = self.active_pane.scroll_area.verticalScrollBar()
                h_max = h_bar.maximum()
                v_max = v_bar.maximum()
                x_pct = h_bar.value() / h_max if h_max > 0 else 0
                y_pct = v_bar.value() / v_max if v_max > 0 else 0

                for pane in self.panes:
                    if pane != self.active_pane:
                        QTimer.singleShot(
                            0, lambda p=pane, x=x_pct,
                            y=y_pct: p.set_scroll_relative(x, y))

    @staticmethod
    def _grid_size(count):
        """Return the columns and rows of the grid for ``count`` panes."""
        columns = 1 if count <= 1 else 2
        return columns, max(1, (count + columns - 1) // columns)

    def update_grid_layout(self):
        # Clear layout. Do not use itemAt(): Qt deletes the layout item with
        # its widget, but PySide6 keeps the wrapper of its address, and the
        # application crashes when another object (a tag item) reuses it.
        for pane in self.view_container.findChildren(
                ImagePane, options=Qt.FindDirectChildrenOnly):
            self.grid_layout.removeWidget(pane)
            if pane not in self.panes:
                pane.setParent(None)

        columns, rows = self._grid_size(len(self.panes))
        for i, pane in enumerate(self.panes):
            self.grid_layout.addWidget(pane, i // columns, i % columns)
            pane.show()
        # Same size for all the panes, and none for the unused cells
        for column in range(self.grid_layout.columnCount()):
            self.grid_layout.setColumnStretch(column, int(column < columns))
        for row in range(self.grid_layout.rowCount()):
            self.grid_layout.setRowStretch(row, int(row < rows))

        self.update_highlight()

    @staticmethod
    def _comparison_indexes(index, total, count):
        """Return the list positions shown by ``count`` panes.

        The selected image goes first, then the next ones; when there are not
        enough, the previous ones (the closest first), and when there are no
        more images, the selected one again.

        Args:
            index (int): Position of the selected image.
            total (int): Number of images in the list.
            count (int): Number of panes.
        """
        indexes = list(range(index, min(index + count, total)))
        previous = range(index - 1, -1, -1)
        indexes.extend(previous[:count - len(indexes)])
        indexes.extend([index] * (count - len(indexes)))
        return indexes

    def set_comparison_mode(self, count):
        """Shows ``count`` images at once, starting with the selected one."""
        current_panes = len(self.panes)
        if not self.active_pane or (count == 1 and current_panes == 1):
            return

        if count > 1 and self.slideshow_manager.is_running():
            self.slideshow_manager.stop()
            self.update_title()

        selected = self.active_pane
        controller = selected.controller
        if count > 1 and not controller.image_list:
            return

        cell_size = selected.size()
        for pane in self.panes:
            if pane is not selected:
                pane.hide()
                pane.cleanup()
        self.panes = [selected]
        self.update_grid_layout()

        if count > 1:
            indexes = self._comparison_indexes(
                controller.index, len(controller.image_list), count)
            self._arranging_panes = True
            try:
                for index in indexes[1:]:
                    # Metadata will load
                    pane = self.add_pane(controller.image_list, index, None, 0)
                    pane.controller.show_regions = controller.show_regions
                    pane.load_and_fit_image()
            finally:
                self._arranging_panes = False
            self._resize_for_panes(cell_size)

        # Allow the layout to settle, so that the panes have their final size
        QTimer.singleShot(0, self, self._fit_after_mode_change)

    def _resize_for_panes(self, cell_size):
        """Resizes the window to give each pane ``cell_size`` if it fits."""
        if self.isFullScreen() or self.isMaximized() or not APP_CONFIG.get(
                "viewer_auto_resize_window", VIEWER_AUTO_RESIZE_WINDOW_DEFAULT):
            return
        columns, rows = self._grid_size(len(self.panes))
        spacing = self.grid_layout.spacing()
        extra = self.size() - self.view_container.size()
        available = self.screen().availableGeometry()
        self.resize(
            min(columns * cell_size.width() + (columns - 1) * spacing
                + extra.width(), available.width()),
            min(rows * cell_size.height() + (rows - 1) * spacing
                + extra.height(), available.height()))

    def _fit_after_mode_change(self):
        """Fits the images once the number of panes has changed."""
        if len(self.panes) > 1:
            self._fit_panes(self.panes)
        elif self.active_pane:
            available_w, available_h, should_resize = \
                self._available_image_size(self.active_pane)
            self.active_pane.zoom_manager.calculate_initial_zoom(
                available_w, available_h, self.isFullScreen())
            self.active_pane.update_view(resize_win=should_resize)
        self.update_status_bar()
        self.update_highlight()

    def _fit_panes(self, panes):
        """Fits the images of ``panes`` in their panes.

        Linked panes share the zoom, the one at which all the images fit.
        """
        self.layout.activate()
        self.grid_layout.activate()
        factors = {}
        for pane in panes:
            pane.layout().activate()
            width, height = pane.zoom_manager._rotated_size()
            if width and height:
                viewport = pane.scroll_area.viewport()
                factor = min(viewport.width() / width, viewport.height() / height)
                factors[pane] = factor if self.isFullScreen() else min(1.0, factor)
        if not factors:
            return
        shared = min(factors.values())
        for pane, factor in factors.items():
            pane.controller.zoom_factor = shared if self.panes_linked else factor
            pane.update_view(resize_win=False)

    def toggle_link_panes(self):
        """Toggles the synchronized zoom/scroll for comparison mode."""
        self.panes_linked = not self.panes_linked
        if self.panes_linked and self.active_pane:
            self._sync_zoom(self.active_pane.controller.zoom_factor)
        self.update_status_bar()

    def update_highlight(self):
        if len(self.panes) > 1 and self.active_pane:
            self.highlight.show()
            self.highlight.raise_()
            # Adjust geometry to active pane
            self.highlight.setGeometry(self.active_pane.geometry())
        else:
            self.highlight.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_highlight()

    def event(self, event):
        result = super().event(event)
        if (event.type() == QEvent.WindowActivate
                and getattr(self, "_awaiting_face_dialog_activation", False)):
            self._awaiting_face_dialog_activation = False
            if self._resize_after_face_dialog_activation:
                self._resize_after_face_dialog_activation = False
                if not self.isFullScreen():
                    # Wayland can restore the old size while reactivating the viewer.
                    QTimer.singleShot(
                        0, self, lambda: self.update_view(resize_win=True))
        return result

    def reset_inactivity_timer(self):
        """Resets the inactivity timer and restores controls visibility."""
        if self.active_pane and self.active_pane.canvas:
            self.active_pane.canvas._clear_zoom_indicator()

        if self.isFullScreen():
            self.unsetCursor()
            if self.main_win and self.main_win.show_viewer_status_bar:
                self.status_bar_container.show()
            if not self.hide_controls_timer.isActive():
                self.hide_controls_timer.start()
            else:
                self.hide_controls_timer.start()  # Restart triggers full interval

    def hide_controls(self):
        """Hides cursor and status bar in fullscreen mode."""
        if self.isFullScreen():
            self.setCursor(Qt.BlankCursor)
            self.status_bar_container.hide()

    def _setup_shortcuts(self):
        """Initializes the shortcut mapping from the main window or defaults."""
        self.action_to_shortcut = {}
        if self.main_win and self.main_win.viewer_shortcuts:
            # The dictionary from main_win is already prepared with
            # (int, Qt.KeyboardModifiers) keys. The value is (action, desc).
            # We just need the action.
            self.shortcuts = {key: val[0]
                              for key, val in self.main_win.viewer_shortcuts.items()}
            for key, action in self.shortcuts.items():
                self.action_to_shortcut[action] = key
        else:
            # Use defaults from the new constant structure
            self.shortcuts = {}
            for action, (key, mods) in DEFAULT_VIEWER_SHORTCUTS.items():
                key_combo = (int(key), Qt.KeyboardModifiers(mods))
                self.shortcuts[key_combo] = action
                self.action_to_shortcut[action] = key_combo

    def _setup_actions(self):
        """Initializes the action map for executing shortcuts."""
        self._actions = {
            "close": self.close_or_exit_fullscreen,
            "next": self.next_image,
            "prev": self.prev_image,
            "slideshow": self.toggle_slideshow,
            "slideshow_reverse": self.toggle_slideshow_reverse,
            "fullscreen": self.toggle_fullscreen,
            "rename": self.rename_current_image,
            "toggle_faces": self.toggle_faces,
            "toggle_statusbar": self.toggle_status_bar,
            "toggle_filmstrip": self.toggle_filmstrip,
            "flip_horizontal": self.toggle_flip_horizontal,
            "flip_vertical": self.toggle_flip_vertical,
            "detect_faces": self.run_face_detection,
            "detect_pets": self.run_pet_detection,
            "add_face_mode": lambda: self.set_next_region_type("Face"),
            "add_pet_mode": lambda: self.set_next_region_type("Pet"),
            "add_body_mode": lambda: self.set_next_region_type("Body"),
            "add_object_mode": lambda: self.set_next_region_type("Object"),
            "add_landmark_mode": lambda: self.set_next_region_type("Landmark"),
            "detect_bodies": self.run_body_detection,
            "fast_tag": self.show_fast_tag_menu,
            **{
                f"rating_{rating}": lambda rating=rating: self.set_rating(rating)
                for rating in range(1, 11)
            },
            "delete_rating": lambda: self.set_rating(None),
            "rotate_right": lambda: self.apply_rotation(90, True),
            "rotate_left": lambda: self.apply_rotation(-90, True),
            "zoom_in": lambda: self.zoom_manager.zoom(1.1),
            "zoom_out": lambda: self.zoom_manager.zoom(0.9),
            "reset_zoom": lambda: self.zoom_manager.zoom(1.0, reset=True),
            "zoom_to_region": self.zoom_to_focused_region,
            "toggle_animation": self.toggle_animation_pause,
            "properties": self.show_properties,
            "toggle_visibility": self.toggle_main_window_visibility,
            "toggle_crop": self.toggle_crop_mode,
            "copy_image": self.copy_image_to_clipboard,
            "copy_path": self.copy_file_path_to_clipboard,
            "copy_dir_path": self.copy_dir_path_to_clipboard,
            "save_crop": self.save_cropped_image,
            "compare_1": lambda: self.set_comparison_mode(1),
            "compare_2": lambda: self.set_comparison_mode(2),
            "compare_3": lambda: self.set_comparison_mode(3),
            "compare_4": lambda: self.set_comparison_mode(4),
            "open_folder": lambda: (
                path := self.controller.get_current_path(),
                subprocess.Popen(['dolphin', '--select', path])
                if os.path.isfile(path)
                else QDesktopServices.openUrl(
                    QUrl.fromLocalFile(
                        path if os.path.isdir(path) else os.path.dirname(path)
                    )
                )
            )[-1],
        }

    def set_rating(self, rating):
        """Rate the current image, or remove its rating with None."""
        try:
            self.controller.set_rating(rating)
        except OSError as e:
            QMessageBox.critical(self, i18nc("@title:window", "Error"), str(e))

    def _execute_action(self, action):
        """Executes the method corresponding to the action name."""
        if self.slideshow_manager.is_running():
            allowed_actions = ('slideshow', 'slideshow_reverse', 'close', 'fullscreen')
            if action not in allowed_actions:
                return

        if action in self._actions:
            self._actions[action]()

    def populate_filmstrip(self):
        """
        Populates the filmstrip with the controller's image list.

        The model only copies the path list: rows are not objects, so a
        large folder is shown at once. Thumbnails already loaded for the
        paths still listed are kept, and a background loader fetches the
        others, the closest to the current image first.
        """
        if self.filmstrip.isHidden():
            return

        model = self.filmstrip.model()
        new_list = self.controller.image_list
        if model.paths == new_list:
            self.sync_filmstrip_selection(self.controller.index)
            return

        if self.filmstrip_loader and self.filmstrip_loader.isRunning():
            # Not waited for: what it still loads is checked against the
            # path of its row (see _on_filmstrip_thumb_loaded).
            stop_thread(self.filmstrip_loader, timeout_ms=0)

        model.set_paths(new_list)
        self.filmstrip_loader = None
        self._load_filmstrip_window(self.controller.index)

        self.filmstrip.viewport_changed.emit()
        # Defer selection sync to ensure the view has updated its layout
        # and bounds, fixing issues where the wrong item seems selected or scrolled to.
        QTimer.singleShot(
            0, self, lambda: self.sync_filmstrip_selection(self.controller.index))

    def _filmstrip_load_radius(self):
        """Rows loaded on each side, so that the window fits in memory."""
        side = max(self.filmstrip.iconSize().width(),
                   self.filmstrip.iconSize().height(), 1)
        per_icon = side * side * 4
        fitting = self.filmstrip.model().max_bytes // (3 * per_icon)
        return max(1, min(FILMSTRIP_LOAD_RADIUS, fitting))

    def _filmstrip_center(self):
        """Row at the middle of the visible filmstrip, or None."""
        viewport = self.filmstrip.viewport()
        if not viewport.isVisible():
            return None
        index = self.filmstrip.indexAt(viewport.rect().center())
        return index.row() if index.isValid() else None

    def _load_filmstrip_window(self, center=None):
        """Load the unloaded thumbnails near ``center``.

        A running loader is only retargeted; when it ends, loading resumes
        around the new position if it moved. Without a center, the middle
        of the visible filmstrip, or else the current image, is used.
        """
        if self.filmstrip.isHidden() or not self.controller:
            return
        if center is None:
            center = self._filmstrip_center()
            if center is None:
                center = self.controller.index
        loader = self.filmstrip_loader
        radius = self._filmstrip_load_radius()
        self._filmstrip_window = (center - radius, center + radius)
        if loader is not None and loader.isRunning():
            loader.set_target_index(center)
            return
        if loader is not None and loader.center == center:
            # Already loaded around here; rows that failed are not retried.
            return
        model = self.filmstrip.model()
        # Each load covers the whole window, but a new one starts only when
        # rows near the center lack their thumbnail: stepping through the
        # images would otherwise start a thread for every row entering it.
        near = max(radius // 2, min(radius, _FILMSTRIP_NEAR_ROWS))
        if not model.has_unloaded_rows(center - near, center + near):
            return
        # Loaders replaced while blocked on storage would pile up.
        run_when_few_lingering(
            FilmstripLoader, lambda: self._start_filmstrip_loader(center, radius),
            key=(id(self), "filmstrip_loader"))

    def _start_filmstrip_loader(self, center, radius):
        if self.filmstrip.isHidden():
            return
        items = self.filmstrip.model().unloaded_rows(center - radius, center + radius)
        if not items:
            return
        loader = FilmstripLoader(
            self.cache, items, self.filmstrip.iconSize().width(), radius)
        loader.center = center
        loader.set_target_index(center)
        loader.thumbnail_loaded.connect(self._on_filmstrip_thumb_loaded)
        loader.thumbnail_missing.connect(self._on_filmstrip_thumb_missing)
        loader.finished.connect(self._on_filmstrip_loader_finished)
        self.filmstrip_loader = loader
        loader.start()

    @Slot()
    def _on_filmstrip_loader_finished(self):
        loader = self.sender()
        if loader is None or loader is not self.filmstrip_loader:
            return
        # Loading continues around where the user moved meanwhile.
        if loader.target_index != loader.center:
            self._load_filmstrip_window(loader.target_index)

    @Slot(int, str, QImage)
    def _on_filmstrip_thumb_loaded(self, index, path, image):
        """Shows a thumbnail loaded in the background in the filmstrip."""
        model = self.filmstrip.model()
        if model.path(index) == path and not model.is_loaded(index):
            model.set_thumbnail(path, image)

    @Slot(int, str)
    def _on_filmstrip_thumb_missing(self, index, path):
        model = self.filmstrip.model()
        if model.path(index) == path:
            model.mark_missing(path)

    @Slot(str, int)
    def _on_filmstrip_cache_loaded(self, path, _size):
        model = self.filmstrip.model()
        model.forget_missing(path)
        first, last = self._filmstrip_window
        # Thumbnails generated far away would only push out the nearby ones;
        # they are loaded when the window reaches them.
        if not any(first <= row <= last for row in model.rows_of(path)):
            return
        result = self.cache.get_thumbnail(
            path, self.filmstrip.iconSize().width(), async_load=True)
        if result.image and not result.image.isNull():
            model.set_thumbnail(path, result.image)

    def visible_filmstrip_paths(self):
        """Return the filmstrip items intersecting its viewport."""
        viewport = self.filmstrip.viewport()
        if not viewport.isVisible():
            return []
        width, height = viewport.width(), viewport.height()
        if width <= 0 or height <= 0:
            return []
        paths = {}
        for y in list(range(0, height, 32)) + [height - 1]:
            for x in list(range(0, width, 32)) + [width - 1]:
                index = self.filmstrip.indexAt(QPoint(x, y))
                if index.isValid():
                    paths[index.row()] = index.data(FILMSTRIP_PATH_ROLE)
        return [paths[row] for row in sorted(paths) if paths[row]]

    def sync_filmstrip_selection(self, index):
        """
        Highlights the thumbnail in the filmstrip corresponding to the given index.
        Args:
            index (int): The index of the image to select in the filmstrip.
        """
        if not self.filmstrip:
            return
        model = self.filmstrip.model()
        if 0 <= index < model.rowCount():
            model_index = model.index(index, 0)
            self.filmstrip.setCurrentIndex(model_index)
            self.filmstrip.scrollTo(model_index, QAbstractItemView.PositionAtCenter)

            # Load the thumbnails around the new position first.
            self._load_filmstrip_window(index)

    def on_filmstrip_clicked(self, model_index):
        """
        Slot that handles clicks on a filmstrip item.

        Args:
            model_index (QModelIndex): The clicked row.
        """
        idx = model_index.row()
        if idx != self.controller.index:
            self.controller.index = idx
            self.index_changed.emit(self.controller.index)
            self.load_and_fit_image()

    def restore_image_list(self):
        """Restores the full image list from the main window.

        This is used when a viewer is restored from a layout, ensuring its
        internal image list is synchronized with the main application's list.
        """
        current_path = self.controller.get_current_path()
        image_paths = self.main_win.get_all_image_paths()
        if current_path and current_path in image_paths:
            index = image_paths.index(current_path)
            if index >= 0:
                self.controller.update_list(image_paths, index)

    def get_desktop_resolution(self):
        """Return the primary screen's logical dimensions for an unshown viewer."""
        if self._desktop_width and self._desktop_height:
            return self._desktop_width, self._desktop_height

        screens = QApplication.screens()
        screen = QApplication.primaryScreen()
        if QApplication.platformName().startswith("wayland") and len(screens) > 1:
            try:
                screen = _kwin_primary_screen(screens)
            except (OSError, ValueError, TypeError, KeyError) as error:
                logger.debug("Cannot identify the KWin screen from its configuration: %s",
                             error)
                try:
                    screen = _kscreen_primary_screen(screens)
                except (OSError, subprocess.SubprocessError, ValueError) as error:
                    logger.warning("Cannot identify the KDE primary screen: %s", error)
        if screen is None:
            raise RuntimeError("Qt did not report a primary screen")
        geometry = screen.geometry()
        self._desktop_width = geometry.width()
        self._desktop_height = geometry.height()
        return self._desktop_width, self._desktop_height

    def _available_image_size(self, pane):
        """Return the space for the image of a single pane.

        Returns:
            tuple[int, int, bool]: Width, height and whether the window has to
            be resized to the image.
        """
        if self.isFullScreen():
            viewport = pane.scroll_area.viewport()
            available_w = viewport.width()
            available_h = viewport.height()
            should_resize = False
        else:
            if self._first_load:
                if self.main_win and self.main_win.isVisible():
                    # Get resolution from main windows
                    screen_geo = self.main_win.screen().availableGeometry()
                    screen_width = screen_geo.width()
                    screen_height = screen_geo.height()
                else:
                    # Tried to guess
                    screen_width, screen_height = self.get_desktop_resolution()
                if pane == self.panes[0]:
                    self._first_load = False
            else:
                screen_geo = self.screen().availableGeometry()
                screen_width = screen_geo.width()
                screen_height = screen_geo.height()

            # Calculate available screen space for the image itself
            available_w = int(screen_width * ZOOM_DESKTOP_RATIO)
            available_h = int(screen_height * ZOOM_DESKTOP_RATIO)

            filmstrip_position = self.main_win.filmstrip_position \
                if self.main_win else 'bottom'

            if not self.filmstrip.isHidden():
                if filmstrip_position in ('left', 'right'):
                    available_w -= self.filmstrip.width()
                else:  # top, bottom
                    available_h -= self.filmstrip.height()

            if not self.status_bar_container.isHidden():
                available_h -= self.status_bar_container.sizeHint().height()
            should_resize = True
        return available_w, available_h, should_resize

    def refresh_changed_images(self, paths, written=()):
        """Show what other programs did to the images shown.

        Args:
            paths (Collection[str]): The files that may have changed.
            written (Collection[str]): Those of them that have to be loaded
                again even if they keep their date.
        """
        for pane in self.panes:
            path = pane.controller.get_current_path()
            if path not in paths:
                continue
            if path in written or pane.controller.is_outdated():
                pane.controller.forget_image(path)
                self.load_and_fit_image_for_pane(pane, keep_view=True)
            else:
                pane.refresh_metadata(regions=True)

    def reload_changed_image(self, path):
        """Show again an image whose file changed on disk.

        Args:
            path (str): The file.
        """
        for pane in self.panes:
            if pane.controller.forget_image(path):
                self.load_and_fit_image_for_pane(pane, keep_view=True)

    def load_and_fit_image_for_pane(self, pane, restore_config=None,
                                    resize_win=False, keep_view=False):
        """
        Logic for loading image into a specific pane.

        Args:
            pane (ImagePane): The pane.
            restore_config (dict | None): Saved view to restore.
            resize_win (bool): Adjust the window to an image already loaded.
            keep_view (bool): Keep the zoom, the rotation and the flips if
                the new image has the size of the one shown until now.
        """
        controller = pane.controller
        if keep_view:
            previous_size = controller.pixmap_original.size()
            previous_view = (controller.zoom_factor, controller.rotation,
                             controller.flip_h, controller.flip_v)
        success, reloaded = controller.load_image()

        if not success:
            if pane.movie:
                pane.movie.stop()
                pane.movie = None
            pane.canvas.setPixmap(QPixmap())
            if pane == self.active_pane:
                self.update_status_bar()
            return

        path = pane.controller.get_current_path()

        if reloaded:
            if pane.movie:
                pane.movie.stop()
                pane.movie = None
            pane.canvas.crop_rect = QRect()  # Clear crop rect on new image
            # The region being moved with the mouse is not in this image.
            pane.canvas.stop_region_edition()
            if path:
                reader = QImageReader(path)
                if reader.supportsAnimation() and reader.imageCount() > 1:
                    self._start_movie_for_pane(pane, path)

        self.reset_inactivity_timer()
        if restore_config:
            pane.controller.zoom_factor = restore_config.get("zoom", 1.0)
            pane.controller.rotation = restore_config.get("rotation", 0)
            pane.controller.show_regions = restore_config.get(
                "show_faces", pane.controller.show_regions)
            self.status_bar_container.setVisible(
                restore_config.get("status_bar_visible", False))
            self.filmstrip.setVisible(
                restore_config.get("filmstrip_visible", False))
            if self.filmstrip.isVisible():
                self.populate_filmstrip()
            pane.update_view(resize_win=False)
            QTimer.singleShot(
                0, lambda: self.restore_scroll_for_pane(pane, restore_config))
        elif reloaded and keep_view and \
                controller.pixmap_original.size() == previous_size:
            (controller.zoom_factor, controller.rotation,
             controller.flip_h, controller.flip_v) = previous_view
            pane.update_view(resize_win=False)
        elif reloaded:
            if len(self.panes) > 1:
                # Adding panes fits all of them at the end
                if not self._arranging_panes:
                    self._fit_panes(self.panes if self.panes_linked else [pane])
            else:
                # Calculate zoom to fit the image on the screen
                available_w, available_h, should_resize = \
                    ImageViewer._available_image_size(self, pane)
                pane.zoom_manager.calculate_initial_zoom(available_w, available_h,
                                                         self.isFullScreen())
                self.update_view(resize_win=should_resize)
        else:
            # Image was reused and no restore config; just refresh the view to ensure
            # metadata/faces are up to date without resetting zoom/pan.
            pane.update_view(
                resize_win=resize_win and not self.isFullScreen())

        # Defer sync to ensure layout and scroll area are ready, fixing navigation sync
        if pane == self.active_pane and pane.controller:
            QTimer.singleShot(
                0, lambda: self.sync_filmstrip_selection(pane.controller.index))

    def load_and_fit_image(self, restore_config=None, resize_win=False):
        """Proxy method for active pane."""
        if self.active_pane:
            self.active_pane.load_and_fit_image(
                restore_config, resize_win=resize_win)

    @Slot(list)
    def update_image_list(self, new_list):
        """Updates the controller's image list ensuring the current image remains
        selected."""
        if self.region_focus is not None:
            # Navigates the regions it was opened with, not the images.
            return
        current_path = self.controller.get_current_path()

        # If controller is empty but we have a new list, perform initial load logic
        if not current_path and new_list:
            self.controller.update_list(new_list, 0)
            self.load_and_fit_image()
            return

        final_list = list(new_list)
        new_index = -1

        if current_path:
            # 1. Try exact match
            try:
                new_index = final_list.index(current_path)
            except ValueError:
                # 2. Try normpath match (fixes slashes/dots issues)
                norm_current = os.path.normpath(current_path)
                abs_current = os.path.abspath(current_path)
                real_current = os.path.realpath(current_path)
                for i, path in enumerate(final_list):
                    if os.path.normpath(path) == norm_current or \
                       os.path.abspath(path) == abs_current or \
                       os.path.realpath(path) == real_current:
                        new_index = i
                        break

            # 3. If still not found, add it to preserve context
            if new_index == -1:
                if current_path not in final_list:
                    final_list.append(current_path)
                final_list.sort()
                try:
                    new_index = final_list.index(current_path)
                except ValueError:
                    new_index = 0

        if new_index != -1:
            self.controller.update_list(final_list, new_index)
        else:
            # If current path lost, just update list, index defaults/clamps
            self.controller.update_list(final_list)
            # Only reload if the path actually changed effectively
            if self.controller.get_current_path() != current_path:
                self.load_and_fit_image()

    @Slot(int)
    def on_controller_list_updated(self, new_index):
        """Handles the controller's list_updated signal to refresh the UI."""
        self.populate_filmstrip()
        self.update_status_bar(index=new_index)

    def _start_movie_for_pane(self, pane, path):
        """Play an animated image in a pane."""
        pane.movie = QMovie(path)
        pane.movie.setCacheMode(QMovie.CacheAll)
        pane.movie.frameChanged.connect(
            lambda: self._on_movie_frame_for_pane(pane))
        pane.movie.start()

    def _on_movie_frame_for_pane(self, pane):
        """Updates the view with the current frame from the movie for a specific
        pane."""
        if pane.movie and pane.movie.isValid():
            pane.controller.pixmap_original = pane.movie.currentPixmap()
            pane.update_view(resize_win=False)

    def toggle_animation_pause(self):
        """Pauses or resumes the current animation."""
        if self.movie:
            is_paused = self.movie.state() == QMovie.Paused
            self.movie.setPaused(not is_paused)
            self.update_title()

    def apply_rotation(self, rotation, resize_win=False):
        """
        Applies a rotation to the current image.

        Args:
            rotation (int): The angle in degrees to rotate by.
            resize_win (bool): If True, the window will be resized. Defaults to False.
        """
        if self.controller.pixmap_original.isNull():
            return
        self.controller.rotate(rotation)
        if self.active_pane:
            self.active_pane.update_view(resize_win)

    def update_view_for_pane(self, pane, resize_win=False):
        """
        Updates the canvas with the current pixmap for a specific pane.
        """
        pixmap = pane.controller.get_display_pixmap()
        if pixmap.isNull():
            return

        pane.canvas.setPixmap(pixmap)
        pane.canvas.adjustSize()

        # Disable resizing window in comparison mode (more than 1 pane)
        if len(self.panes) > 1:
            resize_win = False

        if resize_win and APP_CONFIG.get("viewer_auto_resize_window",
                                         VIEWER_AUTO_RESIZE_WINDOW_DEFAULT):
            # Adjust window size to content
            content_w = pane.canvas.width()
            content_h = pane.canvas.height()

            filmstrip_position = self.main_win.filmstrip_position \
                if self.main_win else 'bottom'
            is_vertical_filmstrip = filmstrip_position in ('left', 'right')

            if not self.status_bar_container.isHidden():
                content_h += self.status_bar_container.sizeHint().height()

            if not self.filmstrip.isHidden():
                if is_vertical_filmstrip:
                    content_w += self.filmstrip.width()
                else:  # top, bottom
                    content_h += self.filmstrip.height()

            target_w = content_w + VIEWER_FORM_MARGIN
            target_h = content_h + VIEWER_FORM_MARGIN

            # Use robust resolution detection for standalone mode to fix sizing issues
            if not self.isVisible() and (
               not self.main_win or not self.main_win.isVisible()):
                sw, sh = self.get_desktop_resolution()
                target_w = min(target_w, sw)
                target_h = min(target_h, sh)
            else:
                screen = self.screen()
                if not self.isVisible() and self.main_win and self.main_win.isVisible():
                    screen = self.main_win.screen()
                avail_geo = screen.availableGeometry()
                target_w = min(target_w, avail_geo.width())
                target_h = min(target_h, avail_geo.height())
            self.resize(target_w, target_h)

        if pane == self.active_pane:
            self.update_title()
            self.update_status_bar()

    def update_view(self, resize_win=False):
        if self.active_pane:
            self.active_pane.update_view(resize_win)

    def rename_current_image(self):
        """
        Opens a dialog to rename the current image file.

        Handles the file system rename operation and updates the internal state.
        """
        if not self.controller.image_list:
            return

        old_path = self.controller.get_current_path()
        if not old_path:
            return

        old_dir = os.path.dirname(old_path)
        old_filename = os.path.basename(old_path)
        base_name, extension = os.path.splitext(old_filename)

        new_base, ok = QInputDialog.getText(
            self, i18nc("@title:window", "Rename File"),
            i18nc("@label:textbox", "New name for '%1':", old_filename),
            QLineEdit.Normal, base_name
        )

        if ok and new_base and new_base != base_name:
            new_base_name, new_extension = os.path.splitext(new_base)
            if new_extension == extension:
                new_filename = new_base
            else:
                new_filename = new_base_name + extension

            new_path = os.path.join(old_dir, new_filename)

            if self.main_win:
                self.main_win._mark_path_as_app_modified(old_path)
                self.main_win._mark_path_as_app_modified(new_path)

            if os.path.exists(new_path):
                QMessageBox.warning(self, i18nc("@title:window", "Error"),
                                    i18nc("@info", "File '%1' already exists.", new_filename))
                return

            try:
                os.rename(old_path, new_path)
                self.follow_rename(old_path, new_path)
                if self.main_win:
                    self.main_win.propagate_rename(old_path, new_path, self)
                self.populate_filmstrip()
            except Exception as e:
                QMessageBox.critical(self,
                                     i18nc("@title:window", "System Error"),
                                     i18nc("@info", "Could not rename file: %1", str(e)))

    def follow_rename(self, old_path, new_path):
        """Keep showing a file that was renamed, here or anywhere else.

        Args:
            old_path (str): The path before the rename.
            new_path (str): The new path.

        Returns:
            bool: Whether the file is in the list of images.
        """
        self.rename_region_focus_path(old_path, new_path)
        # The panes of a comparison usually share their list.
        listed = any(old_path in pane.controller.image_list
                     for pane in self.panes)
        for pane in self.panes:
            if not pane.controller.rename_path(old_path, new_path):
                continue
            if pane.movie:
                # It reads the file again by its name.
                pane.movie.stop()
                self._start_movie_for_pane(pane, new_path)
            pane.update_view(resize_win=False)
        return listed

    def toggle_crop_mode(self):
        """Toggles the crop selection mode."""
        if self.active_pane:
            self.active_pane.crop_mode = not self.active_pane.crop_mode
            self.active_pane.canvas.crop_rect = QRect()
            self.active_pane.canvas.update()

            if self.active_pane.crop_mode:
                self.active_pane.canvas.setCursor(Qt.CrossCursor)
                self.sb_info_label.setText(
                    f"{self.sb_info_label.text()}{i18nc("@label", " [CROP]")}")
            else:
                self.active_pane.canvas.setCursor(Qt.ArrowCursor)
                self.update_status_bar()

    def show_crop_menu(self, global_pos):
        """Shows a context menu for the crop selection."""
        menu = QMenu(self)
        save_action = menu.addAction(i18nc("@action:inmenu", "Save Selection..."))
        similar_action = None
        if HAVE_IMAGEHASH and self.main_win:
            similar_action = menu.addAction(
                QIcon.fromTheme("edit-find"), i18nc("@action:inmenu", "Find similar images"))
        cancel_action = menu.addAction(i18nc("@action:inmenu", "Close"))

        res = menu.exec(global_pos)
        menu.deleteLater()
        if res == save_action:
            self.save_cropped_image()
        elif similar_action is not None and res == similar_action:
            cropped = self._cropped_image()
            path = (self.active_pane.controller.get_current_path()
                    if self.active_pane else None)
            if cropped is None or not path:
                QMessageBox.warning(self, i18nc("@title:window", "Error"),
                                    i18nc("@info", "The selected area contains no image."))
                return
            self.main_win.find_similar_images(path, query_image=cropped)
        elif res == cancel_action:
            if self.active_pane:
                self.active_pane.canvas.crop_rect = QRect()
                self.active_pane.canvas.update()

    def _cropped_image(self):
        """Returns the selected area in original image coordinates."""
        if not self.active_pane or not self.active_pane.crop_mode \
           or self.active_pane.canvas.crop_rect.isNull():
            return None

        nx, ny, nw, nh = self.active_pane.canvas.map_to_source(
            self.active_pane.canvas.crop_rect)
        orig = self.active_pane.controller.pixmap_original
        if orig.isNull():
            return None

        W, H = orig.width(), orig.height()
        x = int((nx - nw/2) * W)
        y = int((ny - nh/2) * H)
        w = int(nw * W)
        h = int(nh * H)
        rect = QRect(x, y, w, h).intersected(QRect(0, 0, W, H))
        if rect.isEmpty():
            return None
        return orig.copy(rect).toImage()

    def save_cropped_image(self):
        """Saves the area currently selected in crop mode as a new image."""
        cropped = self._cropped_image()
        if cropped is None:
            return

        default_dir = os.path.dirname(self.controller.get_current_path())
        file_name, _ = QFileDialog.getSaveFileName(
            self, i18nc("@title:window", "Save Cropped Image"), default_dir,
            i18nc("@item:inlistbox", "Images (*.jpg *.jpeg *.png *.bmp *.webp)"))

        if file_name:
            cropped.save(file_name)
            # Optionally stay in crop mode or exit
            self.active_pane.canvas.crop_rect = QRect()
            self.active_pane.canvas.update()

    def update_title(self):
        """Updates the window title with the current image name."""
        title = f"{VIEWER_LABEL} - {os.path.basename(
            self.controller.get_current_path())}"
        if self.slideshow_manager.is_running():
            title += i18nc("@title:window", " [Slideshow]")
        if self.movie and self.movie.state() == QMovie.Paused:
            title += i18nc("@title:window", " [Paused]")
        self.setWindowTitle(title)

    def update_status_bar(self, metadata=None, index=None):
        """
        Updates the status bar with image dimensions, zoom level, and tags
        read from extended attributes.
        """
        total = len(self.controller.image_list)

        # Use provided index if available, otherwise get from controller
        current_idx = index if index is not None else self.controller.index
        idx = current_idx + 1 if total > 0 else 0
        self.sb_index_label.setText(f"[{idx}/{total}]")

        if self.controller.pixmap_original.isNull():
            self.sb_info_label.setText("")
            self.sb_tags_label.setText("")
            return

        w = self.controller.pixmap_original.width()
        h = self.controller.pixmap_original.height()
        zoom = int(self.controller.zoom_factor * 100)
        info_text = f"{w} x {h} px  |  {zoom}%"

        if len(self.panes) > 1:
            info_text += i18nc("@label", " [Linked]") \
                if self.panes_linked else i18nc("@label", " [Unlinked]")

        if self.controller.show_regions and hasattr(self, '_next_region_type') \
           and self._next_region_type:
            type_text = region_type_label(self._next_region_type)
            info_text += f"  |  {i18nc("@label", "Next region: %1", type_text)}"

        self.sb_info_label.setText(info_text)

        # Use tags from metadata if provided (priority to avoid race conditions),
        # otherwise fallback to controller's internal state.
        tags_source = self.controller._current_tags
        if metadata and 'tags' in metadata:
            tags_source = metadata['tags']

        display_tags = [t.strip().split('/')[-1]
                        for t in tags_source if t.strip()]
        self.sb_tags_label.setText(", ".join(display_tags))

    @Slot(str, dict)
    def on_metadata_changed(self, path, metadata=None):
        """
        Slot to handle metadata changes from the controller.
        Updates the status bar and notifies the main window to refresh its views.
        """
        if self.controller.get_current_path() == path:
            self.update_status_bar(metadata)
        if self.main_win:
            self.main_win.update_metadata_for_path(path, metadata)

    def copy_image_to_clipboard(self):
        """Copies the currently displayed image to the system clipboard."""
        if self.controller and not self.controller.pixmap_original.isNull():
            QApplication.clipboard().setImage(self.controller.pixmap_original.toImage())

    def copy_file_path_to_clipboard(self):
        """Copies the current image's file path to the system clipboard."""
        if self.controller:
            path = self.controller.get_current_path()
            if path:
                QApplication.clipboard().setText(f"'{path}'")

    def copy_dir_path_to_clipboard(self):
        """Copies the directory path of the current image to the system clipboard."""
        if self.controller:
            path = self.controller.get_current_path()
            if path:
                QApplication.clipboard().setText(f"'{os.path.dirname(path)}'")

    def _populate_open_with_menu(self, menu):
        """Populates the 'Open With' submenu."""
        if self.main_win:
            path = self.controller.get_current_path()
            if path:
                self.main_win.populate_open_with_submenu(menu, path)

    def _populate_reverse_image_search_menu(self, menu):
        """Populates the reverse image search submenu for the current image."""
        if self.main_win:
            path = self.controller.get_current_path()
            if path:
                self.main_win.populate_reverse_image_search_submenu(menu, path)

    def _build_menu_from_data(self, target_menu, items):
        """Builds a menu or submenu from a list of dictionary items."""
        for item in items:
            if item == "separator":
                target_menu.addSeparator()
                continue

            # Handle dynamic submenus that need to be populated by a function
            if "dynamic_submenu" in item:
                icon = QIcon.fromTheme(item.get("icon", ""))
                submenu = target_menu.addMenu(icon, item["text"])
                item["dynamic_submenu"](submenu)
                continue

            action_name = item.get("action")
            display_text = item["text"]

            # Add shortcut string to display text if available
            if action_name and "submenu" not in item and \
               action_name in self.action_to_shortcut:
                key, mods = self.action_to_shortcut[action_name]
                try:
                    mod_val = int(mods)
                except TypeError:
                    mod_val = mods.value
                seq = QKeySequence(mod_val | key)
                shortcut_str = seq.toString(QKeySequence.NativeText)
                if shortcut_str:
                    display_text += f"\t{shortcut_str}"

            icon = QIcon.fromTheme(item.get("icon", ""))

            if "submenu" in item:
                submenu = target_menu.addMenu(icon, item["text"])
                self._build_menu_from_data(submenu, item["submenu"])
            else:
                action = target_menu.addAction(icon, display_text)
                slot = item.get("slot")
                if action_name:
                    action.triggered.connect(
                        lambda checked=False, name=action_name:
                            self._execute_action(name))
                elif slot:
                    action.triggered.connect(slot)

                if item.get("checkable"):
                    action.setCheckable(True)
                    action.setChecked(item.get("checked", False))

                if "enabled" in item:
                    action.setEnabled(item["enabled"])

                if "tooltip" in item:
                    action.setToolTip(item["tooltip"])
                    action.setStatusTip(item["tooltip"])

    def restore_scroll_for_pane(self, pane, config):
        """
        Applies the saved scrollbar positions from a layout configuration.

        Args:
            config (dict): The layout configuration dictionary.
        """
        pane.scroll_area.horizontalScrollBar().setValue(config.get("scroll_x", 0))
        pane.scroll_area.verticalScrollBar().setValue(config.get("scroll_y", 0))

    def get_state(self):
        """
        Captures the complete state of the viewer for saving to a layout.

        Returns:
            dict: A dictionary containing geometry, zoom, rotation, scroll
                  positions, and the current image path.
        """
        geo = self.geometry()
        return {
            "path": self.controller.get_current_path(),
            "index": self.controller.index,
            "geometry": {
                "x": geo.x(), "y": geo.y(), "w": geo.width(), "h": geo.height()
            },
            "zoom": self.controller.zoom_factor,
            "rotation": self.controller.rotation,
            "show_faces": self.controller.show_regions,
            "flip_h": self.controller.flip_h,
            "flip_v": self.controller.flip_v,
            "scroll_x": self.scroll_area.horizontalScrollBar().value()
            if self.scroll_area else 0,
            "scroll_y": self.scroll_area.verticalScrollBar().value()
            if self.scroll_area else 0,
            "status_bar_visible": self.status_bar_container.isVisible(),
            "filmstrip_visible": self.filmstrip.isVisible()
        }

    def first_image(self):
        """Navigates to the first image in the list."""
        self.controller.first()
        self.index_changed.emit(self.controller.index)
        self._is_persistent = False
        self.load_and_fit_image()

    def last_image(self):
        """Navigates to the last image in the list."""
        self.controller.last()
        self.index_changed.emit(self.controller.index)
        self._is_persistent = False
        self.load_and_fit_image()

    def next_image(self):
        """Navigates to the next image in the list (wraps around)."""
        self.controller.next()
        self.index_changed.emit(self.controller.index)
        self._is_persistent = False
        self.load_and_fit_image()

    def prev_image(self):
        """Navigates to the previous image in the list (wraps around)."""
        self.controller.prev()
        self.index_changed.emit(self.controller.index)
        self._is_persistent = False
        self.load_and_fit_image()

    def toggle_slideshow(self):
        """Starts or stops the automatic slideshow timer."""
        if len(self.panes) > 1:
            return
        self.slideshow_manager.toggle(reverse=False)
        self.update_view(resize_win=False)

    def toggle_slideshow_reverse(self):
        """Starts or stops the automatic reverse slideshow timer."""
        if len(self.panes) > 1:
            return
        self.slideshow_manager.toggle(reverse=True)
        self.update_view(resize_win=False)

    def set_slideshow_interval(self):
        """Opens a dialog to set the slideshow interval in seconds."""
        val, ok = QInputDialog.getInt(self,
                                      i18nc("@title:window", "Slideshow Interval"),
                                      i18nc("@label:spinbox", "Seconds:"),
                                      self.slideshow_manager.get_interval() // 1000,
                                      1, 3600)
        if ok:
            new_interval_ms = val * 1000
            self.slideshow_manager.set_interval(new_interval_ms)

    def toggle_fullscreen(self):
        """Toggles the viewer window between fullscreen and normal states."""
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def close_or_exit_fullscreen(self):
        """Closes the viewer or exits fullscreen if active."""
        if self.isFullScreen():
            self.toggle_fullscreen()
        else:
            self.close()

    def refresh_shortcuts(self):
        """Re-loads shortcuts from the main window configuration."""
        self._setup_shortcuts()

    def _get_clicked_face_for_pane(self, pane, pos):
        """Checks if a click position is inside any face bounding box."""
        for face in pane.controller.regions:
            rect = pane.canvas.map_from_source(face)
            if rect.contains(pos):
                return face
        return None

    def _show_face_context_menu(self, event):
        """
        Shows a context menu for a clicked face region.
        Returns True if a menu was shown, False otherwise.
        """
        if not self.controller.show_regions:
            return False

        pos = self.canvas.mapFromGlobal(event.globalPos()) if self.canvas else QPoint()
        clicked_face = self.active_pane._get_clicked_face(pos) \
            if self.active_pane else None

        if not clicked_face:
            return False

        menu = QMenu(self)
        action_del = menu.addAction(i18nc("@action:inmenu", "Delete region"))
        action_ren = menu.addAction(i18nc("@action:inmenu", "Rename region"))
        action_remove_recognition = None
        if clicked_face.get("type", "Face") == "Face":
            action_remove_recognition = menu.addAction(
                i18nc("@action:inmenu", "Delete person recognition data"))
        action_show_regions = None
        face_tag = clicked_face.get('name', '')
        region_browser = getattr(getattr(self, "main_win", None),
                                 "region_browser", None)
        if region_browser is not None and face_tag and "/" in face_tag:
            menu.addSeparator()
            action_show_regions = menu.addAction(
                QIcon.fromTheme("edit-image-face-show"),
                i18nc("@action:inmenu", "Show All Regions of '%1'",
                      face_tag.rsplit('/', 1)[-1]))
        res = menu.exec(event.globalPos())
        menu.deleteLater()
        if res is None:
            # Closed without a choice; the optional actions are None too.
            return True

        if res == action_del:
            face_name = clicked_face.get('name', '')
            self.remove_region(clicked_face)
            if face_name:
                has_other = any(f.get('name') == face_name
                                for f in self.controller.regions)
                if not has_other:
                    self.controller.toggle_tag(face_name, False)
            if self.canvas:
                self.canvas.update()
        elif res == action_ren:
            self.rename_face(clicked_face)
        elif res == action_remove_recognition:
            self.remove_person_recognition_data(clicked_face)
        elif res is not None and res == action_show_regions:
            self.main_win.show_regions_of_tag(
                clicked_face.get("type", "Face"), face_tag)
        return True

    def remove_region(self, region_to_remove):
        """Opens a dialog to rename a specific face/area."""
        if not region_to_remove:
            return

        self.controller.remove_region(region_to_remove)

        region_type = region_to_remove.get('type', 'Face') \
            if isinstance(region_to_remove, dict) else ''
        if region_type != 'Face':
            return

        current_path = self.controller.get_current_path()
        if not current_path:
            return

        rec_db = PersonRecognitionDB.get_instance()
        source = {
            "path": current_path,
            "x": region_to_remove.get("x"),
            "y": region_to_remove.get("y"),
            "w": region_to_remove.get("w"),
            "h": region_to_remove.get("h"),
        }
        rec_db.remove_face_by_source(current_path, source)

    def remove_person_recognition_data(self, face_region):
        current_path = self.controller.get_current_path()
        removed = bool(current_path) and PersonRecognitionDB.get_instance(
        ).remove_face_for_region(current_path, face_region)
        message = (i18nc("@label", "Person recognition data deleted.") if removed else
                   i18nc("@info", "No person recognition data was found for this region."))
        QMessageBox.information(self, i18nc("@title:window", "Person recognition"), message)

    def rename_face(self, face_to_rename):
        """Opens a dialog to rename a specific face/area."""
        if not face_to_rename:
            return

        region_type = face_to_rename.get('type', 'Face')
        history_list = []
        if self.main_win:
            if region_type == "Pet":
                history_list = self.main_win.pet_names_history
            elif region_type == "Body":
                history_list = self.main_win.body_names_history
            elif region_type == "Object":
                history_list = self.main_win.object_names_history
            elif region_type == "Landmark":
                history_list = self.main_win.landmark_names_history
            else:  # Face
                history_list = self.main_win.face_names_history

        history = history_list if self.main_win else []
        current_name = face_to_rename.get('name', '')

        new_full_tag, updated_history, ok = FaceNameDialog.get_name(
            self, history, current_name, main_win=self.main_win,
            region_type=region_type, title=i18nc("@label", "Rename"))

        if ok and new_full_tag and new_full_tag != current_name:
            # Remove old tag if it's not used by other faces
            if current_name:
                has_other = any(f.get('name') == current_name
                                for f in self.controller.regions
                                if f is not face_to_rename)
                if not has_other:
                    self.controller.toggle_tag(current_name, False)

            # Update face and history
            face_to_rename['name'] = new_full_tag
            if self.main_win:
                if region_type == "Pet":
                    self.main_win.pet_names_history = updated_history
                elif region_type == "Body":
                    self.main_win.body_names_history = updated_history
                elif region_type == "Object":
                    self.main_win.object_names_history = updated_history
                elif region_type == "Landmark":
                    self.main_win.landmark_names_history = updated_history
                else:  # Face
                    self.main_win.face_names_history = updated_history

            # Save changes and add new tag
            try:
                self.controller.save_regions()
                self.controller.toggle_tag(new_full_tag, True)
                if region_type == "Face":
                    self._update_person_recognition_for_face(
                        face_to_rename, new_full_tag)
            except Exception as e:
                QMessageBox.critical(self, i18nc("@title:window", "Error"), str(e))
            if self.canvas:
                self.canvas.update()

    def _update_person_recognition_for_face(self, face_region, new_tag):
        """
        Updates or removes person recognition DB entry for a face region.
        - If new_tag == unrecognized_person_tag: removes the record created
          from this exact face region (same image + region), if any.
        - Otherwise: stores/updates the face encoding + new_tag linked to this
          exact face region, without touching records of any other face.
        """
        update_person_recognition_for_region(
            self.controller.get_current_path(), face_region, new_tag)

    def toggle_main_window_visibility(self):
        """Toggles the visibility of the main window."""
        if self.main_win:
            self.main_win.toggle_visibility()

    def show_properties(self):
        """Shows the properties dialog for the current image."""
        path = self.controller.get_current_path()
        if path:
            tags = self.controller._current_tags
            rating = self.controller._current_rating
            dlg = PropertiesDialog(
                path, initial_tags=tags, initial_rating=rating, parent=self)
            dlg.exec()

    def _open_current_image_in_viewer(self):
        """Opens the current image in a separate viewer window."""
        if self.main_win and self.controller.get_current_path():
            self.main_win.open_viewer_for_paths(
                self.controller.image_list, self.controller.index)

    def _create_viewer_context_menu(self):
        """Builds and returns the general viewer context menu."""
        menu = QMenu(self)

        view_action = {
            "text": i18nc("@action:inmenu", "View"),
            "slot": self._open_current_image_in_viewer,
            "icon": "image-x-generic",
            "enabled": bool(
                self.main_win and self.controller
                and self.controller.get_current_path()),
        }
        menu_structure = []
        if self.slideshow_manager.is_running():
            is_fwd = self.slideshow_manager.is_forward()
            is_rev = self.slideshow_manager.is_reverse()
            menu_structure = [
                view_action,
                "separator",
                {"text": i18nc("@action:inmenu", "Stop Slideshow") if is_fwd
                 else i18nc("@action:inmenu", "Start Slideshow"), "action": "slideshow",
                 "icon": "media-playback-stop" if is_fwd else "media-playback-start"},
                {"text": i18nc("@action:inmenu", "Stop Reverse Slideshow") if is_rev
                 else i18nc("@action:inmenu", "Start Reverse Slideshow"),
                 "action": "slideshow_reverse",
                 "icon": "media-playback-stop" if is_rev else "media-seek-backward"},
                {"text": i18nc("@action:inmenu", "Set Interval..."),
                 "slot": self.set_slideshow_interval, "icon": "preferences-system-time"}
            ]

        else:
            # Build the normal menu structure
            is_fwd = self.slideshow_manager.is_forward()
            is_rev = self.slideshow_manager.is_reverse()

            slideshow_submenu = [
                {"text": i18nc("@action:inmenu", "Stop Slideshow") if is_fwd
                 else i18nc("@action:inmenu", "Start Slideshow"), "action": "slideshow",
                 "icon": "media-playback-stop" if is_fwd else "media-playback-start"},
                {"text": i18nc("@action:inmenu", "Stop Reverse Slideshow") if is_rev
                 else i18nc("@action:inmenu", "Start Reverse Slideshow"),
                 "action": "slideshow_reverse",
                 "icon": "media-playback-stop" if is_rev else "media-seek-backward"},
                {"text": i18nc("@action:inmenu", "Set Interval..."),
                 "slot": self.set_slideshow_interval, "icon": "preferences-system-time"}
            ]

            menu_structure = [
                view_action,
                "separator",
                {"text": i18nc("@action:inmenu", "Open"), "icon": "document-open",
                 "dynamic_submenu": self._populate_open_with_menu},
                {"text": i18nc("@action:inmenu", "Open location with Dolphin"),
                 "action": "open_folder", "icon": "system-run"},
                {"text": i18nc("@label", "Reverse Image Search"), "icon": "edit-find",
                 "dynamic_submenu": self._populate_reverse_image_search_menu},
                "separator",
                {"text": i18nc("@action:inmenu", "Quick tags"),
                 "action": "fast_tag", "icon": "document-properties"},
                {"text": i18nc("@action:inmenu", "Rating"), "icon": "rating",
                 "submenu": [
                    {"text": rating_menu_label(rating),
                     "action": f"rating_{rating}",
                     "tooltip": str(rating)}
                    for rating in range(1, 11)
                 ] + [
                    "separator",
                    {"text": i18nc("@label", "Delete rating"),
                     "action": "delete_rating"}
                 ]},
                {"text": i18nc("@action:inmenu", "Regions management"),
                 "icon": "edit-image-face-recognize", "submenu": [
                    {"text": i18nc("@action:inmenu", "Detect faces"),
                     "action": "detect_faces",
                     "enabled": bool(AVAILABLE_FACE_ENGINES),
                     "tooltip": "" if AVAILABLE_FACE_ENGINES else i18nc(
                         "@label",
                         "No face detection libraries found. Install 'mediapipe' or 'face_recognition'.")},
                    {"text": i18nc("@action:inmenu", "Detect pets"),
                     "action": "detect_pets",
                     "enabled": bool(AVAILABLE_PET_ENGINES),
                     "tooltip": "" if AVAILABLE_PET_ENGINES else i18nc(
                         "@label",
                         "No face detection libraries found. Install 'mediapipe' or 'face_recognition'.")},
                    "separator",
                    {
                        "text": i18nc("@action:inmenu", "Add face"),
                        "action": "add_face_mode",
                        "icon": "list-add"
                    },
                    {
                        "text": i18nc("@action:inmenu", "Add pet"),
                        "action": "add_pet_mode",
                        "icon": "list-add"
                    },
                    {
                        "text": i18nc("@action:inmenu", "Add body"),
                        "action": "add_body_mode",
                        "icon": "list-add"
                    },
                    {
                        "text": i18nc("@action:inmenu", "Add object"),
                        "action": "add_object_mode",
                        "icon": "list-add"
                    },
                    {
                        "text": i18nc("@action:inmenu", "Add landmark"),
                        "action": "add_landmark_mode",
                        "icon": "list-add"
                    },
                    ]},
                "separator",
                {"text": i18nc("@action:inmenu", "Manipulate view"),
                 "icon": "transform", "submenu": [
                    {"text": i18nc("@action:inmenu", "Rotate"),
                     "icon": "transform-rotate", "submenu": [
                        {"text": i18nc("@action:inmenu", "Left"),
                         "action": "rotate_left", "icon": "object-rotate-left"},
                        {"text": i18nc("@action:inmenu", "Right"),
                         "action": "rotate_right", "icon": "object-rotate-right"}
                        ]},
                    {"text": i18nc("@action:inmenu", "Flip"),
                     "icon": "transform-flip", "submenu": [
                        {"text": i18nc("@action:inmenu", "Horizontal"),
                         "action": "flip_horizontal", "icon": "object-flip-horizontal"},
                        {"text": i18nc("@action:inmenu", "Vertical"),
                         "action": "flip_vertical", "icon": "object-flip-vertical"}
                        ]}
                    ]},
                {"text": i18nc("@action:inmenu", "Zoom"), "icon": "zoom", "submenu": [
                    {"text": i18nc("@action:inmenu", "Zoom In"),
                     "action": "zoom_in", "icon": "zoom-in"},
                    {"text": i18nc("@action:inmenu", "Zoom Out"),
                     "action": "zoom_out", "icon": "zoom-out"},
                    "separator",
                    {"text": i18nc("@action:inmenu", "Fit to Screen / Actual Size"),
                     "slot": self.zoom_manager.toggle_fit_to_screen,
                     "icon": "zoom-fit-best"},
                ] + ([
                    {"text": i18nc("@action:inmenu", "Zoom to Highlighted Region"),
                     "action": "zoom_to_region", "icon": "zoom-select"},
                ] if ImageViewer.focused_region(self) is not None else [])},
                "separator",
                {"text": i18nc("@action:inmenu", "Rename"),
                 "action": "rename", "icon": "edit-rename"},
                {"text": i18nc("@action:inmenu", "Clipboard"),
                 "icon": "edit-copy", "submenu": [
                    {"text": i18nc("@action:inmenu", "Copy Image to Clipboard"),
                     "action": "copy_image", "icon": "image-x-generic"},
                    {"text": i18nc("@action:inmenu", "Copy File Path"),
                     "action": "copy_path", "icon": "document-properties"},
                    {"text": i18nc("@action:inmenu", "Copy Directory Path"),
                     "action": "copy_dir_path", "icon": "folder"},
                 ]},
                {"text": i18nc("@action:inmenu", "Crop Mode"),
                 "action": "toggle_crop", "icon": "transform-crop", "checkable": True,
                 "checked": self.crop_mode},
                "separator",
            ]

            if self.movie:
                is_paused = self.movie.state() == QMovie.Paused
                pause_text = i18nc("@action:inmenu", "Resume Animation") \
                    if is_paused else i18nc("@action:inmenu", "Pause Animation")
                pause_icon = "media-playback-start" \
                    if is_paused else "media-playback-pause"
                menu_structure.append(
                    {"text": pause_text, "action": "toggle_animation",
                     "icon": pause_icon})

            menu_structure.extend([
                {"text": i18nc("@action:inmenu", "Slideshow"),
                 "icon": "view-presentation", "submenu": slideshow_submenu},
                "separator",
                {"text": i18nc("@label", "Show Faces && other regions"),
                 "action": "toggle_faces", "icon": "edit-image-face-show",
                 "checkable": True,
                 "checked": self.controller.show_regions if self.controller else False},
                {"text": i18nc("@action:inmenu", "Show Filmstrip"),
                 "action": "toggle_filmstrip", "icon": "view-filmstrip",
                 "checkable": True, "checked": self.filmstrip.isVisible()},
                {"text": i18nc("@action:inmenu", "Show Status Bar"),
                 "action": "toggle_statusbar", "icon": "view-bottom-panel",
                 "checkable": True, "checked": self.status_bar_container.isVisible()},
                "separator",
                {"text": i18nc("@action:inmenu", "Exit Fullscreen ")
                 if self.isFullScreen() else i18nc("@action:inmenu", "Fullscreen"),
                 "action": "fullscreen", "icon": "view-fullscreen"
                 if not self.isFullScreen() else "view-restore"},
                "separator",
                {"text": i18nc("@action:inmenu", "Show/Hide Main Window"),
                 "action": "toggle_visibility", "icon": "view-restore"},
                "separator",
                {"text": i18nc("@action:inmenu", "Properties"),
                 "action": "properties", "icon": "document-properties"}
            ])

        self._build_menu_from_data(menu, menu_structure)

        return menu

    def _show_viewer_context_menu(self, event):
        """Creates and shows the general viewer context menu."""
        menu = self._create_viewer_context_menu()
        menu.exec(event.globalPos())
        menu.deleteLater()

    def _calculate_iou(self, boxA, boxB):
        """Calculates Intersection over Union for two face boxes."""
        # Convert from center-based (x,y,w,h) to corner-based (x1,y1,x2,y2)
        boxA_x1 = boxA['x'] - boxA['w'] / 2
        boxA_y1 = boxA['y'] - boxA['h'] / 2
        boxA_x2 = boxA['x'] + boxA['w'] / 2
        boxA_y2 = boxA['y'] + boxA['h'] / 2

        boxB_x1 = boxB['x'] - boxB['w'] / 2
        boxB_y1 = boxB['y'] - boxB['h'] / 2
        boxB_x2 = boxB['x'] + boxB['w'] / 2
        boxB_y2 = boxB['y'] + boxB['h'] / 2

        # Determine the coordinates of the intersection rectangle
        xA = max(boxA_x1, boxB_x1)
        yA = max(boxA_y1, boxB_y1)
        xB = min(boxA_x2, boxB_x2)
        yB = min(boxA_y2, boxB_y2)

        # Compute the area of intersection
        interArea = max(0, xB - xA) * max(0, yB - yA)

        # Compute the area of both bounding boxes
        boxAArea = boxA['w'] * boxA['h']
        boxBArea = boxB['w'] * boxB['h']

        # Compute the intersection over union
        denominator = float(boxAArea + boxBArea - interArea)
        iou = interArea / denominator if denominator > 0 else 0

        return iou

    def toggle_flip_horizontal(self):
        """Horizontally flips the image."""
        self.controller.toggle_flip_h()
        self.update_view(resize_win=False)

    def toggle_flip_vertical(self):
        """Vertically flips the image."""
        self.controller.toggle_flip_v()
        self.update_view(resize_win=False)

    def set_next_region_type(self, region_type):
        if self._next_region_type != region_type:
            self._next_region_type = region_type
            APP_CONFIG["next_region_type"] = region_type
            APP_CONFIG["last_region_name"] = ""
            self.update_status_bar()
        if not self.controller.show_regions:
            self.toggle_faces()

    def contextMenuEvent(self, event):
        """Shows a context menu with viewer options.

        If a face region is clicked while face display is active, it shows
        a context menu for that face. Otherwise, it shows the general
        viewer context menu.

        Args:
            event (QContextMenuEvent): The context menu event.
        """
        if self.active_pane and self.active_pane.crop_mode \
           and not self.active_pane.canvas.crop_rect.isNull():
            pos = self.active_pane.canvas.mapFromGlobal(event.globalPos())
            if self.active_pane.canvas.crop_rect.contains(pos):
                self.show_crop_menu(event.globalPos())
                return

        if self._show_face_context_menu(event):
            return  # Face menu was shown and handled

        # If no face was clicked or faces are not shown, show the general menu
        self._show_viewer_context_menu(event)

    def run_face_detection(self):
        """Runs face detection on the current image with optional person recognition."""
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            new_faces = self.controller.detect_faces()
        finally:
            QApplication.restoreOverrideCursor()

        if not new_faces:
            return

        recognition_enabled = APP_CONFIG.get("person_recognition_enabled", False)
        unrecognized_tag = APP_CONFIG.get("unrecognized_person_tag", "Unrecognized")
        unrecognized_action = APP_CONFIG.get("unrecognized_person_action", "ask")

        rec_db = PersonRecognitionDB.get_instance() if recognition_enabled else None

        current_path = self.controller.get_current_path()
        IOU_THRESHOLD = 0.7  # If IoU is > 70%, consider it the same face
        added_count = 0

        for new_face in new_faces:
            is_duplicate = False
            for existing_face in self.controller.regions:
                iou = self._calculate_iou(new_face, existing_face)
                if iou > IOU_THRESHOLD:
                    is_duplicate = True
                    break

            if is_duplicate:
                continue

            if not self.controller.show_regions:
                self.toggle_faces()

            self.controller.regions.append(new_face)
            if self.canvas:
                self.canvas.update()

            w = self.canvas.width() if self.canvas else 0
            h = self.canvas.height() if self.canvas else 0
            if self.scroll_area:
                self.scroll_area.ensureVisible(int(new_face.get('x', 0) * w),
                                               int(new_face.get('y', 0) * h), 50, 50)
            QApplication.processEvents()

            face_encoding = None
            if current_path:
                face_encoding = extract_face_encoding(current_path, new_face)

            matched_tag = None
            if recognition_enabled and face_encoding:
                matched_tag, _ = rec_db.identify_person(face_encoding)

            if recognition_enabled and matched_tag:
                # Identified automatically
                new_face['name'] = matched_tag
                self.controller.toggle_tag(matched_tag, True)
                if self.main_win and hasattr(self.main_win, 'face_names_history'):
                    if matched_tag not in self.main_win.face_names_history:
                        self.main_win.face_names_history.insert(0, matched_tag)
                added_count += 1

            elif recognition_enabled and not matched_tag and unrecognized_action == "assign_tag":
                # Unidentified and configured to assign default unrecognized tag.
                # This face has no person-recognition record (it was not
                # matched), so there is nothing to delete from the DB.
                assigned_tag = unrecognized_tag
                new_face['name'] = assigned_tag
                self.controller.toggle_tag(assigned_tag, True)
                if self.main_win and hasattr(self.main_win, 'face_names_history'):
                    if assigned_tag not in self.main_win.face_names_history:
                        self.main_win.face_names_history.insert(0, assigned_tag)
                added_count += 1

            else:
                # Ask user for person name (recognition disabled or action is 'ask')
                history = self.main_win.face_names_history if self.main_win else []
                suggested = history[0] if history and APP_CONFIG.get(
                    "face_use_last_name", False) else ""
                full_tag, updated_history, ok = FaceNameDialog.get_name(
                    self, history, current_name=suggested, main_win=self.main_win)

                if ok and full_tag:
                    new_face['name'] = full_tag
                    self.controller.toggle_tag(full_tag, True)
                    if self.main_win:
                        self.main_win.face_names_history = updated_history
                    self._update_person_recognition_for_face(new_face, full_tag)
                    added_count += 1

                else:
                    # If user cancels, remove the face that was temporarily added
                    self.controller.discard_region(new_face)
                    if self.canvas:
                        self.canvas.update()

        if added_count > 0:
            try:
                self.controller.save_regions()
            except Exception as e:
                QMessageBox.critical(self, i18nc("@title:window", "Error"), str(e))

    def run_pet_detection(self):
        """Runs pet detection on the current image."""
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            new_pets = self.controller.detect_pets()
        finally:
            QApplication.restoreOverrideCursor()

        if not new_pets:
            return

        IOU_THRESHOLD = 0.7
        added_count = 0
        for new_pet in new_pets:
            is_duplicate = False
            for existing_face in self.controller.regions:
                iou = self._calculate_iou(new_pet, existing_face)
                if iou > IOU_THRESHOLD:
                    is_duplicate = True
                    break

            if is_duplicate:
                continue

            if not self.controller.show_regions:
                self.toggle_faces()

            self.controller.regions.append(new_pet)
            if self.canvas:
                self.canvas.update()

            w = self.canvas.width() if self.canvas else 0
            h = self.canvas.height() if self.canvas else 0
            if self.scroll_area:
                self.scroll_area.ensureVisible(int(new_pet.get('x', 0) * w),
                                               int(new_pet.get('y', 0) * h), 50, 50)
            QApplication.processEvents()

            history = self.main_win.pet_names_history if self.main_win else []
            suggested = history[0] if history and APP_CONFIG.get(
                "pet_use_last_name", False) else ""
            full_tag, updated_history, ok = FaceNameDialog.get_name(
                self, history, current_name=suggested, main_win=self.main_win,
                region_type="Pet")

            if ok and full_tag:
                new_pet['name'] = full_tag
                self.controller.toggle_tag(full_tag, True)
                if self.main_win:
                    self.main_win.pet_names_history = updated_history
                added_count += 1
            else:
                self.controller.discard_region(new_pet)
                if self.canvas:
                    self.canvas.update()

        if added_count > 0:
            try:
                self.controller.save_regions()
            except Exception as e:
                QMessageBox.critical(self, i18nc("@title:window", "Error"), str(e))

    def run_body_detection(self):
        """Runs body detection on the current image."""
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            new_bodies = self.controller.detect_bodies()
        finally:
            QApplication.restoreOverrideCursor()

        if not new_bodies:
            return

        IOU_THRESHOLD = 0.7
        added_count = 0
        for new_body in new_bodies:
            is_duplicate = False
            for existing_face in self.controller.regions:
                iou = self._calculate_iou(new_body, existing_face)
                if iou > IOU_THRESHOLD:
                    is_duplicate = True
                    break

            if is_duplicate:
                continue

            if not self.controller.show_regions:
                self.toggle_faces()

            self.controller.regions.append(new_body)
            if self.canvas:
                self.canvas.update()

            w = self.canvas.width() if self.canvas else 0
            h = self.canvas.height() if self.canvas else 0
            if self.scroll_area:
                self.scroll_area.ensureVisible(int(new_body.get('x', 0) * w),
                                               int(new_body.get('y', 0) * h), 50, 50)
            QApplication.processEvents()

            # For bodies, we typically don't ask for a name immediately unless desired
            # Or we can treat it like pets/faces and ask. Let's ask.
            history = self.main_win.body_names_history if self.main_win else []
            suggested = history[0] if history and APP_CONFIG.get(
                "body_use_last_name", False) else ""
            full_tag, updated_history, ok = FaceNameDialog.get_name(
                self, history, current_name=suggested, main_win=self.main_win,
                region_type="Body")

            if ok and full_tag:
                new_body['name'] = full_tag
                self.controller.toggle_tag(full_tag, True)
                if self.main_win:
                    self.main_win.body_names_history = updated_history
                added_count += 1
            else:
                self.controller.discard_region(new_body)
                if self.canvas:
                    self.canvas.update()

        if added_count > 0:
            try:
                self.controller.save_regions()
            except Exception as e:
                QMessageBox.critical(self, i18nc("@title:window", "Error"), str(e))

    def toggle_filmstrip(self):
        """Shows or hides the filmstrip widget."""
        visible = not self.filmstrip.isVisible()
        self.filmstrip.setVisible(visible)
        if visible:
            self.populate_filmstrip()
        if self.main_win:
            self.main_win.show_filmstrip = visible
            self.main_win.save_config()

    def toggle_status_bar(self):
        """Shows or hides the status bar widget."""
        visible = not self.status_bar_container.isVisible()
        self.status_bar_container.setVisible(visible)
        if self.main_win:
            self.main_win.show_viewer_status_bar = visible
            self.main_win.save_config()

    def toggle_faces(self):
        """Toggles the display of face regions."""
        for pane in self.panes:
            pane.controller.show_regions = not pane.controller.show_regions
            pane.canvas.update()

        if self.main_win:
            if self.active_pane:
                self.main_win.show_faces = self.active_pane.controller.show_regions
            self.main_win.save_config()
        self.update_status_bar()

    def show_fast_tag_menu(self):
        """Shows a context menu for quickly adding/removing tags."""
        self.fast_tag_manager.show_menu()

    def changeEvent(self, event):
        """
        Handles window state changes to sync with the main view on activation.
        """
        if event.type() == QEvent.ActivationChange and self.isActiveWindow():
            self.activated.emit()
        elif event.type() == QEvent.WindowStateChange:
            if self.windowState() & Qt.WindowFullScreen:
                self.reset_inactivity_timer()
            else:
                self.hide_controls_timer.stop()
                self.unsetCursor()
                if self.main_win:
                    self.status_bar_container.setVisible(
                        self.main_win.show_viewer_status_bar)
        super().changeEvent(event)

    def wheelEvent(self, event):
        """
        Handles mouse wheel events for zooming (with Ctrl) or navigation.

        Args:
            event (QWheelEvent): The mouse wheel event.
        """
        self.reset_inactivity_timer()
        if event.modifiers() & Qt.ControlModifier:
            # Zoom with Ctrl + Wheel
            focus_pos = event.position().toPoint()
            if event.angleDelta().y() > 0:
                self.zoom_manager.zoom(1.1, focus_point=focus_pos)
            else:
                self.zoom_manager.zoom(0.9, focus_point=focus_pos)
        else:
            # Navigate next/previous based on configurable speed
            speed = APP_CONFIG.get("viewer_wheel_speed", VIEWER_WHEEL_SPEED_DEFAULT)
            # A standard tick is 120. We define a threshold based on speed.
            # Speed 1 (slowest) requires a full 120 delta.
            # Speed 10 (fastest) requires 120/10 = 12 delta.
            # Still too fast so speed / 2.
            threshold = 120 / speed * 2

            self._wheel_scroll_accumulator += event.angleDelta().y()

            # Process all accumulated delta
            while abs(self._wheel_scroll_accumulator) >= threshold:
                if self._wheel_scroll_accumulator < 0:
                    # Scrolled down -> next image
                    self.next_image()
                    self._wheel_scroll_accumulator += threshold
                else:
                    # Scrolled up -> previous image
                    self.prev_image()
                    self._wheel_scroll_accumulator -= threshold

    # --- Keyboard Handling ---
    def keyPressEvent(self, event):
        """
        Handles key press events for navigation and other shortcuts.

        Args:
            event (QKeyEvent): The key press event.
        """
        self.reset_inactivity_timer()
        key_code = event.key()
        modifiers = event.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier |
                                         Qt.AltModifier | Qt.MetaModifier)

        key_combo = (key_code, modifiers)
        action = self.shortcuts.get(key_combo)

        if action:
            self._execute_action(action)
            event.accept()
        else:
            shortcut_controller = getattr(
                self.main_win, "shortcut_controller", None)
            if shortcut_controller and shortcut_controller.activate_from_viewer(
                    key_code, modifiers):
                event.accept()
            elif key_combo in COMPARE_ALIASES:
                self._execute_action(COMPARE_ALIASES[key_combo])
                event.accept()
            else:
                super().keyPressEvent(event)

    # --- Delete Management ---
    def forget_images(self, paths):
        """Take the images that no longer exist out of the list of every pane.

        A pane that shows one of them goes on to the next one. The viewer is
        closed when there are no more.

        Args:
            paths (Collection[str]): The images.
        """
        paths = set(paths)
        panes = [pane for pane in self.panes
                 if not paths.isdisjoint(pane.controller.image_list)]
        if not panes:
            return
        if getattr(self, "region_focus", None) is not None:
            # Keep the region entries aligned with the image list: every
            # entry of a deleted path goes away.
            keep = [i for i, (path, _region) in enumerate(self.region_focus)
                    if path not in paths]
            self.region_focus = [self.region_focus[i] for i in keep]
            if self.region_keys is not None:
                self.region_keys = [self.region_keys[i] for i in keep]
        for pane in panes:
            controller = pane.controller
            old_list = controller.image_list
            # The images deleted before the current one move its position.
            controller.update_list(
                [path for path in old_list if path not in paths],
                sum(path not in paths
                    for path in old_list[:max(controller.index, 0)]))
        left = next((pane.controller for pane in self.panes
                     if pane.controller.image_list), None)
        if left is None:
            self.close()
            return

        for pane in panes:
            if not pane.controller.image_list:
                # The panes of a comparison may have different lists.
                pane.controller.update_list(list(left.image_list), left.index)
        for pane in panes:  # Fitting one may fit the others too.
            # Loads the image only if it is not the one shown.
            pane.load_and_fit_image()
        self.populate_filmstrip()
        self.update_status_bar()

        # Notify the main window that the image (and possibly index) has changed
        # so it can update its selection.
        if self.active_pane in panes:
            self.index_changed.emit(self.controller.index)

    # --- Region navigation ---

    def set_region_focus(self, region_focus, region_keys=None):
        """Navigate regions: highlight one region per image list entry.

        Args:
            region_focus (list[tuple[str, dict]] | None): ``(path, region)``
                for each entry of the image list (a path appears once per
                region), or None to stop highlighting.
            region_keys (list[str] | None): Region row ids, aligned with
                ``region_focus``, used to synchronize the region browser.
        """
        self.region_focus = list(region_focus) if region_focus else None
        self.region_keys = list(region_keys) if region_keys and \
            self.region_focus else None
        for pane in self.panes:
            pane.canvas.update()

    def focused_region_for_pane(self, pane):
        """Return the region highlighted in a pane, or None."""
        if not getattr(self, "region_focus", None) or pane is None:
            return None
        controller = pane.controller
        index = controller.index
        if not 0 <= index < len(self.region_focus):
            return None
        path, region = self.region_focus[index]
        if path != controller.get_current_path():
            return None
        return region

    def focused_region(self):
        """Return the region highlighted in the active pane, or None."""
        return ImageViewer.focused_region_for_pane(
            self, getattr(self, "active_pane", None))

    def zoom_to_focused_region(self):
        """Zoom and center the active pane on its highlighted region."""
        region = self.focused_region()
        if region is not None:
            self.zoom_manager.zoom_to_rect(region)

    def rename_region_focus_path(self, old_path, new_path):
        """Follow a renamed file in the region entries."""
        if not getattr(self, "region_focus", None):
            return
        self.region_focus = [(new_path if path == old_path else path, region)
                             for path, region in self.region_focus]

    # --- Window Close ---
    def closeEvent(self, event):
        """
        Handles the window close event.

        Ensures the screensaver is uninhibited and checks if the application
        should exit if it's the last open viewer.

        Args:
            event (QCloseEvent): The close event.
        """
        for pane in self.panes:
            pane.cleanup()

        self.slideshow_manager.stop()
        if self.filmstrip_loader and self.filmstrip_loader.isRunning():
            self.filmstrip_loader.stop()
        self.uninhibit_screensaver()
        # If we close the last viewer and the main window is hidden, quit.
        if self.main_win and not self.main_win.isVisible():
            # Check how many viewers are left
            viewers = [w for w in QApplication.topLevelWidgets() if isinstance(
                w, ImageViewer) and w.isVisible()]
            # 'viewers' includes 'self' as it's not fully destroyed yet
            if len(viewers) <= 1:
                self.main_win.perform_shutdown()
                QApplication.quit()

    def set_window_icon(self):
        """Sets the window icon from the current theme."""
        icon = QIcon.fromTheme(ICON_THEME_VIEWER,
                               QIcon.fromTheme(ICON_THEME_VIEWER_FALLBACK))
        self.setWindowIcon(icon)

    # --- DBus Inhibition ---
    def inhibit_screensaver(self):
        """
        Prevents the screensaver or power management from activating.

        Uses DBus to send an inhibit request to the session's screen saver
        service, which is common on Linux desktops.
        """
        PowerManager.inhibit()
        self._screensaver_inhibited = True

    def uninhibit_screensaver(self):
        """
        Releases the screensaver inhibit lock.

        Uses DBus to uninhibit the screensaver using the cookie obtained
        during the inhibit call. A viewer releases its request once, even if
        it receives several close events.
        """
        if getattr(self, "_screensaver_inhibited", False):
            self._screensaver_inhibited = False
            PowerManager.uninhibit()
