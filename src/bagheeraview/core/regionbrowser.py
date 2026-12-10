"""
Region browser for Bagheera.

Shows the regions stored in the images of the current set as thumbnails:
the "Regions" sidebar tab lists them per type and tag, and selecting a node
replaces the image thumbnails with the thumbnails of its regions. Double
clicking a region opens its image in a viewer that navigates region by
region, with the current region highlighted.

Unchecking "Only in displayed images" shows the regions of every image of
the library instead: for now, the folders of the duplicate detection
whitelist minus its blacklist, following the hidden file settings of the
scanner.

The region view uses its own list view and model, so the image thumbnail
view (its selection, scroll position and the many features that assume one
item per file) is left untouched while regions are shown.

Changes are applied incrementally: when a region is renamed, moved or
removed, or the tags of a file change, only the rows of that file are
updated, and a renamed region keeps its cached thumbnail.

Classes:
    RegionListModel: The region thumbnails of a selection.
    RegionListView: List view of the region thumbnails.
    RegionBrowserPage: Central page with a header bar and the view.
    RegionTreeView: Tree of region nodes browsed with the keyboard.
    RegionTreeWidget: Sidebar tree of region types and tags.
    RegionBrowser: Controller connecting the index, cache, model and UI.

Functions:
    apply_region_rename: Rename a region of a file and update its tags.
    apply_region_removal: Remove a region from a file.
"""
import functools
import logging
import os
import time
from bisect import bisect_left

from PySide6.QtCore import (
    QAbstractListModel, QEvent, QItemSelection, QItemSelectionModel,
    QModelIndex, QObject, QSize, Qt, QTimer, Signal, Slot)
from PySide6.QtGui import QAction, QFont, QGuiApplication, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QHBoxLayout, QLabel, QLineEdit, QListView,
    QMenu, QMessageBox, QToolButton, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget)

from bagheerainfo.core.aliases import normalize_name, tag_name
from bagheerainfo.gui.aliasui import (
    AliasDelegate, alias_brush, alias_tooltip, is_real_name,
    stored_alias_index, style_alias_font)

from .constants import (
    ALIAS_OF_ROLE, APP_CONFIG, DIR_ROLE, GROUP_NAME_ROLE, ITEM_TYPE_ROLE,
    MTIME_ROLE, NORMALIZED_TEXT_ROLE, PATH_ROLE, RATING_ROLE, REAL_NAME_ROLE,
    REGION_KEY_ROLE, REGION_ROLE, REGION_ROOT_TAG_KEYS, REGION_TYPE_TAG_KEYS,
    TAGS_ROLE,
    THUMBNAILS_BG_COLOR_DEFAULT, XATTR_NAME)
from .i18n import i18nc, i18ncp
from .metadatamanager import XattrManager, load_common_metadata
from .regioncrops import RegionCropCache
from .imagelibrary import library_settings
from .regionindex import RegionIndex, RegionLibraryScanner
from .regionutils import (
    RegionSelection, clamp_region_geometry, normalize_region_type,
    region_display_name, region_geom_key, region_tag_tree,
    region_type_for_tag, region_type_label, resolve_region_tag,
    resolved_region_tags)
from .utils import stop_thread
from .xmpmanager import XmpManager

logger = logging.getLogger(__name__)

# Above this number of changed files, the model is reset instead of being
# updated row by row (a reset is cheaper than thousands of row signals).
_RECONCILE_LIMIT = 300

# Rows laid out by the region view between two event loop iterations.
_LAYOUT_BATCH_SIZE = 2000

# Library images found by the walk are added to the model at most once per
# interval: _LIBRARY_FLUSH_FACTOR times what the last addition took, between
# these limits (milliseconds).
_LIBRARY_FLUSH_MIN_MS = 1000
_LIBRARY_FLUSH_MAX_MS = 5000
_LIBRARY_FLUSH_FACTOR = 4
# Name history attribute of the main window for each region type.
_HISTORY_ATTRIBUTES = {
    "Pet": "pet_names_history",
    "Body": "body_names_history",
    "Object": "object_names_history",
    "Landmark": "landmark_names_history",
}


def unnamed_region_label():
    """Return the text shown for regions without a name."""
    return i18nc("@item region without name", "Unnamed")


@functools.total_ordering
class _Descending:
    """Sort key wrapper that reverses the order of its value."""
    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value

    def __eq__(self, other):
        return self.value == other.value

    def __lt__(self, other):
        return other.value < self.value

    def __hash__(self):
        return hash(self.value)


class _Row:
    """A row of the region model: a group header or a region."""
    __slots__ = ("kind", "sort_key", "group", "path", "file_regions",
                 "region", "tag", "key", "rid", "mtime", "rating")

    def __init__(self, kind, sort_key, group, path=None, file_regions=None,
                 region=None, tag=None, key=None, mtime=0.0, rating=0):
        self.kind = kind
        self.sort_key = sort_key
        self.group = group
        self.path = path
        self.file_regions = file_regions
        self.region = region
        self.tag = tag
        self.key = key
        self.rid = f"{key}#{region.index}" if region is not None else None
        self.mtime = mtime
        self.rating = rating

    def same_content(self, other):
        """Return whether two rows of the same region show the same data."""
        return (self.tag == other.tag and self.mtime == other.mtime and
                self.rating == other.rating and self.key == other.key and
                self.region == other.region and self.path == other.path)


class RegionListModel(QAbstractListModel):
    """The region thumbnails of a selection, sorted and optionally grouped.

    Rows are region thumbnails (``ITEM_TYPE_ROLE`` == "region") and, when
    the regions belong to several tags, group headers ("header"). The model
    is fed through providers so it can be tested without the main window.
    """

    def __init__(self, regions_provider, crop_key_provider, parent=None):
        """Initialize the model.

        Args:
            regions_provider (Callable[[str], FileRegions | None]): Indexed
                regions of a path.
            crop_key_provider (Callable[[FileRegions, Region], str]):
                Thumbnail key of a region.
            parent (QObject | None): Parent object.
        """
        super().__init__(parent)
        self._regions_provider = regions_provider
        self._crop_key_provider = crop_key_provider
        self._item_provider = lambda _path: None
        self._resolve_cache = {}
        self._rows = []
        self._sort_keys = []
        self._by_path = {}  # path -> list of region rows
        self._by_key = {}  # thumbnail key -> set of region rows
        self._group_counts = {}
        self._selection = None
        self._sort_mode = "name_asc"
        self._grouped = False
        self._scope = []
        self._scope_set = set()
        # Tree node id (see RegionSelection.node_id) -> paths of the scope
        # with regions under it, and the node ids of each path: a click in
        # the tag tree only matches the files of its node. None while it is
        # not built or no longer valid; built again on the next rebuild.
        self._node_index = None
        self._path_nodes = {}
        self._index_roots = None

    # --- Configuration ---

    def set_item_provider(self, provider):
        """Set the callable returning ``(mtime, tags, rating)`` of a path."""
        self._item_provider = provider

    def set_resolve_cache(self, cache):
        """Share the resolved tags of the files (see resolved_region_tags).

        Changing the selection then only matches the regions again, and
        the tag tree and the rows resolve each file once. The cache must
        be cleared when the region root tags change.
        """
        self._resolve_cache = cache

    def selection(self):
        """Return the current RegionSelection (or None)."""
        return self._selection

    def is_grouped(self):
        """Return whether rows are grouped by tag under headers."""
        return self._grouped

    def set_selection(self, selection):
        """Show the regions of a selection (None clears the model)."""
        self._selection = selection
        self.rebuild()

    def set_sort_mode(self, mode):
        """Sort by "name_asc", "name_desc", "date_asc" or "date_desc"."""
        if mode == self._sort_mode:
            return
        self._sort_mode = mode
        self.rebuild()

    def set_scope(self, paths, update=True):
        """Set the ordered paths whose regions can be shown.

        Args:
            paths (Iterable[str]): The paths, in display order.
            update (bool): Update the rows now. Paths entering or leaving
                the scope are reconciled one by one when they are few;
                otherwise the model is rebuilt. Pass False when the model is
                rebuilt right after.
        """
        paths = list(paths)
        new_set = set(paths)
        changed = self._scope_set.symmetric_difference(new_set)
        self._scope = paths
        self._scope_set = new_set
        if not changed:
            return
        if not update or self._selection is None:
            self.update_index(changed)
            return
        # reconcile() only looks at the files with rows before or after the
        # change, and rebuilds when they are many.
        self.reconcile(changed)

    def extend_scope(self, paths):
        """Add paths to the scope, updating only the rows they bring.

        Cheaper than set_scope for a scope that grows in batches (the
        library images found by a folder walk).
        """
        new = [path for path in dict.fromkeys(paths)
               if path not in self._scope_set]
        if not new:
            return
        self._scope.extend(new)
        self._scope_set.update(new)
        if self._selection is not None:
            self.reconcile(new)

    def scope(self):
        """Return the ordered paths in scope."""
        return list(self._scope)

    # --- Building rows ---

    def _file_sort_key(self, path, mtime):
        name = os.path.basename(path)
        mode = self._sort_mode
        if mode == "name_desc":
            return _Descending((name.casefold(), name))
        if mode == "date_asc":
            return (mtime or 0.0, name.casefold())
        if mode == "date_desc":
            return _Descending((mtime or 0.0, name.casefold()))
        return (name.casefold(), name)

    def _group_of(self, tag):
        return tag if self._grouped else None

    @staticmethod
    def _group_sort(group, grouped):
        if not grouped:
            return (0, "", "")
        if group is None:
            return (1, "", "")
        return (0, group.casefold(), group)

    def _resolved_for(self, path):
        """Return ``(file_regions, item, resolved tags)`` of a path.

        Returns None when the path is out of scope or has no regions.
        """
        if path not in self._scope_set:
            return None
        item = self._item_provider(path)
        if item is None:
            return None
        file_regions = self._regions_provider(path)
        if not file_regions or not file_regions.regions:
            return None
        return file_regions, item, resolved_region_tags(
            path, file_regions, item[1], self._resolve_cache)

    def _matches_in(self, path, entry):
        """Return the regions of a resolved path in the selection."""
        if entry is None or self._selection is None:
            return []
        file_regions, (mtime, _tags, rating), resolved = entry
        matches = self._selection.matches
        return [(path, file_regions, region, tag, mtime, rating or 0)
                for region, (region_type, tag) in zip(file_regions.regions,
                                                      resolved)
                if matches(region_type, tag)]

    def _matches_for(self, path):
        """Return the regions of a path that belong to the selection."""
        if self._selection is None:
            return []
        return self._matches_in(path, self._resolved_for(path))

    # --- Tag index ---

    @staticmethod
    def _node_ids(resolved):
        """Return the tree node ids whose selection matches some region.

        A region of a tag is under the node of the tag, of each of its
        parents and of its type; a region without a tag is under the
        "Unnamed" node and the node of its type.
        """
        nodes = set()
        for region_type, tag in resolved:
            nodes.add((region_type, None, False))
            if tag is None:
                nodes.add((region_type, None, True))
                continue
            end = tag.find("/")
            while end != -1:
                nodes.add((region_type, tag[:end], False))
                end = tag.find("/", end + 1)
            nodes.add((region_type, tag, False))
        return frozenset(nodes)

    def _index_valid(self):
        """Return whether the tag index can be used (and keep it if so).

        The region root tags decide how regions resolve: when they change,
        the index is dropped.
        """
        if self._node_index is None:
            return False
        if tuple(map(APP_CONFIG.get, REGION_ROOT_TAG_KEYS)) != \
                self._index_roots:
            self.invalidate_index()
            return False
        return True

    def invalidate_index(self):
        """Drop the tag index (changes were not followed); it is built
        again on the next rebuild."""
        self._node_index = None
        self._path_nodes = {}

    def _build_index(self):
        self._node_index = {}
        self._path_nodes = {}
        self._index_roots = tuple(map(APP_CONFIG.get, REGION_ROOT_TAG_KEYS))
        index, path_nodes = self._node_index, self._path_nodes
        # Many files resolve to the same tags: work their nodes out once.
        known = {}
        for path in self._scope:
            entry = self._resolved_for(path)
            if entry is None:
                continue
            resolved = entry[2]
            nodes = known.get(resolved)
            if nodes is None:
                nodes = known[resolved] = self._node_ids(resolved)
            path_nodes[path] = nodes
            for node in nodes:
                paths = index.get(node)
                if paths is None:
                    index[node] = {path}
                else:
                    paths.add(path)

    def _index_path(self, path, entry):
        """Set the node ids of a path from its resolved regions."""
        nodes = self._node_ids(entry[2]) if entry is not None else frozenset()
        old = self._path_nodes.get(path, frozenset())
        if nodes == old:
            return
        index = self._node_index
        for node in old - nodes:
            paths = index.get(node)
            if paths is not None:
                paths.discard(path)
                if not paths:
                    del index[node]
        for node in nodes - old:
            index.setdefault(node, set()).add(path)
        if nodes:
            self._path_nodes[path] = nodes
        else:
            self._path_nodes.pop(path, None)

    def update_index(self, paths):
        """Follow changes of some files in the tag index, without touching
        the rows (the regions are not shown)."""
        if self._index_valid():
            for path in paths:
                self._index_path(path, self._resolved_for(path))

    def _row_from_match(self, match):
        path, file_regions, region, tag, mtime, rating = match
        group = self._group_of(tag)
        sort_key = (self._group_sort(group, self._grouped), 1,
                    self._file_sort_key(path, mtime), path, region.index)
        return _Row("region", sort_key, group, path, file_regions, region,
                    tag, self._crop_key_provider(file_regions, region),
                    mtime, rating)

    def _header_row(self, group):
        return _Row("header", (self._group_sort(group, True), 0), group,
                    tag=group)

    def _needs_grouping(self, tags):
        selection = self._selection
        if selection is None or selection.unnamed:
            return False
        if selection.tag is None:
            return True
        return any(tag != selection.tag for tag in tags)

    def rebuild(self):
        """Rebuild every row from the scope and the selection."""
        self.beginResetModel()
        matches = []
        if self._selection is not None:
            if not self._index_valid():
                self._build_index()
            # Rows are sorted below: the order of the paths does not matter.
            for path in self._node_index.get(self._selection.node_id, ()):
                matches.extend(self._matches_for(path))
        self._grouped = self._needs_grouping(match[3] for match in matches)
        rows = [self._row_from_match(match) for match in matches]
        self._group_counts = {}
        for row in rows:
            self._group_counts[row.group] = \
                self._group_counts.get(row.group, 0) + 1
        if self._grouped:
            rows.extend(self._header_row(group) for group in self._group_counts)
        rows.sort(key=lambda row: row.sort_key)
        self._rows = rows
        self._sort_keys = [row.sort_key for row in rows]
        self._by_path = {}
        self._by_key = {}
        for row in rows:
            if row.kind == "region":
                self._by_path.setdefault(row.path, []).append(row)
                self._by_key.setdefault(row.key, set()).add(row)
        self.endResetModel()

    def reconcile(self, paths):
        """Update the rows of some files, leaving the others untouched.

        Args:
            paths (Iterable[str]): Files whose regions, tags or scope
                membership may have changed.
        """
        indexed = self._index_valid()
        if self._selection is None and not indexed:
            return
        # Only the files with rows now or after the change matter: while
        # the index loads, most files have no region of the selection.
        pending = []
        for path in dict.fromkeys(paths):
            entry = self._resolved_for(path)
            if indexed:
                self._index_path(path, entry)
            matches = self._matches_in(path, entry)
            if matches or path in self._by_path:
                pending.append((path, matches))
        if len(pending) > _RECONCILE_LIMIT:
            self._reconcile_many(pending)
            return
        for path, matches in pending:
            if not self._grouped and \
                    self._needs_grouping(match[3] for match in matches):
                self.rebuild()
                return
            new_rows = {row.rid: row
                        for row in map(self._row_from_match, matches)}
            old_rows = {row.rid: row for row in self._by_path.get(path, [])}
            for rid, old in old_rows.items():
                new = new_rows.get(rid)
                if new is None or new.sort_key != old.sort_key:
                    self._remove_row(old)
            for rid, new in new_rows.items():
                old = old_rows.get(rid)
                if old is not None and old.sort_key == new.sort_key:
                    if not old.same_content(new):
                        self._replace_row(old, new)
                else:
                    self._insert_row(new)

    def _reconcile_many(self, pending):
        """Replace the rows of many files in one model reset.

        Only the given files are matched again; their new rows are merged
        with the others, which keep their order. A full rebuild would match
        every file of the scope again: while the library is listed in
        batches, that made each batch cost more than the previous one. The
        rows that stay are copied in blocks, so a batch costs little more
        than the rows it brings.

        Args:
            pending (list[tuple[str, list]]): Each file with its matches.
        """
        changed = {path for path, _matches in pending}
        new_rows = [self._row_from_match(match)
                    for _path, matches in pending for match in matches]
        if not self._grouped and \
                self._needs_grouping(row.tag for row in new_rows):
            self.rebuild()
            return
        self.beginResetModel()
        old_counts = self._group_counts
        counts = dict(old_counts)
        removed = [row for path in changed
                   for row in self._by_path.get(path, ())]
        for row in removed:
            counts[row.group] -= 1
        for row in new_rows:
            counts[row.group] = counts.get(row.group, 0) + 1
        gone = {group for group, count in counts.items() if not count}
        counts = {group: count for group, count in counts.items() if count}
        rows, keys = self._rows, self._sort_keys
        if removed or gone:
            dropped = {id(row) for row in removed}
            rows = [row for row in rows if id(row) not in dropped and
                    not (row.kind == "header" and row.group in gone)]
            keys = [row.sort_key for row in rows]
        additions = new_rows
        if self._grouped:
            additions = new_rows + [self._header_row(group) for group in counts
                                    if group not in old_counts]
        additions.sort(key=lambda row: row.sort_key)
        merged_rows, merged_keys, start = [], [], 0
        for row in additions:
            position = bisect_left(keys, row.sort_key, start)
            merged_rows += rows[start:position]
            merged_keys += keys[start:position]
            merged_rows.append(row)
            merged_keys.append(row.sort_key)
            start = position
        merged_rows += rows[start:]
        merged_keys += keys[start:]
        self._rows = merged_rows
        self._sort_keys = merged_keys
        self._group_counts = counts
        for path in changed:
            for row in self._by_path.pop(path, []):
                keyed = self._by_key.get(row.key)
                if keyed is not None:
                    keyed.discard(row)
                    if not keyed:
                        self._by_key.pop(row.key, None)
        for row in new_rows:
            self._by_path.setdefault(row.path, []).append(row)
            self._by_key.setdefault(row.key, set()).add(row)
        self.endResetModel()

    def _position_of(self, row):
        position = bisect_left(self._sort_keys, row.sort_key)
        if position < len(self._rows) and self._rows[position] is row:
            return position
        # Equal keys cannot happen (paths and indexes are unique), but
        # fall back to a scan rather than corrupting the model.
        return self._rows.index(row)

    def _insert_at(self, row):
        position = bisect_left(self._sort_keys, row.sort_key)
        self.beginInsertRows(QModelIndex(), position, position)
        self._rows.insert(position, row)
        self._sort_keys.insert(position, row.sort_key)
        self.endInsertRows()
        return position

    def _remove_at(self, position):
        self.beginRemoveRows(QModelIndex(), position, position)
        del self._rows[position]
        del self._sort_keys[position]
        self.endRemoveRows()

    def _header_position(self, group):
        key = (self._group_sort(group, True), 0)
        position = bisect_left(self._sort_keys, key)
        if position < len(self._rows) and self._sort_keys[position] == key:
            return position
        return None

    def _refresh_header(self, group):
        position = self._header_position(group)
        if position is not None:
            index = self.index(position, 0)
            self.dataChanged.emit(index, index, [Qt.DisplayRole, DIR_ROLE])

    def _insert_row(self, row):
        count = self._group_counts.get(row.group, 0)
        if self._grouped and count == 0:
            self._insert_at(self._header_row(row.group))
        self._group_counts[row.group] = count + 1
        self._insert_at(row)
        self._by_path.setdefault(row.path, []).append(row)
        self._by_key.setdefault(row.key, set()).add(row)
        if self._grouped:
            self._refresh_header(row.group)

    def _remove_row(self, row):
        self._remove_at(self._position_of(row))
        rows = self._by_path.get(row.path, [])
        if row in rows:
            rows.remove(row)
        if not rows:
            self._by_path.pop(row.path, None)
        keyed = self._by_key.get(row.key)
        if keyed is not None:
            keyed.discard(row)
            if not keyed:
                self._by_key.pop(row.key, None)
        count = self._group_counts.get(row.group, 1) - 1
        if count > 0:
            self._group_counts[row.group] = count
            if self._grouped:
                self._refresh_header(row.group)
        else:
            self._group_counts.pop(row.group, None)
            if self._grouped:
                position = self._header_position(row.group)
                if position is not None:
                    self._remove_at(position)

    def _replace_row(self, old, new):
        position = self._position_of(old)
        self._rows[position] = new
        rows = self._by_path.get(old.path, [])
        rows[rows.index(old)] = new
        keyed = self._by_key.get(old.key)
        if keyed is not None:
            keyed.discard(old)
            if not keyed:
                self._by_key.pop(old.key, None)
        self._by_key.setdefault(new.key, set()).add(new)
        index = self.index(position, 0)
        self.dataChanged.emit(index, index)

    # --- Access ---

    def row_at(self, row):
        """Return the internal row object at a position (or None)."""
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def region_rows(self):
        """Return the region rows, in display order."""
        return [row for row in self._rows if row.kind == "region"]

    def region_count(self):
        """Return the number of region rows."""
        return sum(self._group_counts.values())

    def row_of_rid(self, rid):
        """Return the position of a region row by its id, or -1."""
        for position, row in enumerate(self._rows):
            if row.rid == rid:
                return position
        return -1

    def paths(self):
        """Return the paths with rows in the model."""
        return set(self._by_path)

    @Slot(str)
    def on_crop_ready(self, key):
        """Repaint the rows showing a thumbnail that became available."""
        for row in self._by_key.get(key, ()):
            position = self._position_of(row)
            index = self.index(position, 0)
            self.dataChanged.emit(index, index, [Qt.DecorationRole])

    def refresh_all(self):
        """Repaint every row (e.g. after the thumbnails were cleared)."""
        if self._rows:
            self.dataChanged.emit(self.index(0, 0),
                                  self.index(len(self._rows) - 1, 0))

    # --- QAbstractListModel ---

    def rowCount(self, parent=QModelIndex()):
        """Return the number of rows."""
        return 0 if parent.isValid() else len(self._rows)

    def _header_text(self, row):
        label = row.group if row.group is not None else unnamed_region_label()
        return f"{label} ({self._group_counts.get(row.group, 0)})"

    def _region_label(self, row):
        return region_display_name(row.region, row.tag) or \
            unnamed_region_label()

    def data(self, index, role=Qt.DisplayRole):
        """Return the data of a row for a role."""
        if not index.isValid():
            return None
        row = self.row_at(index.row())
        if row is None:
            return None
        if row.kind == "header":
            if role == ITEM_TYPE_ROLE:
                return "header"
            if role in (Qt.DisplayRole, DIR_ROLE):
                return self._header_text(row)
            if role == GROUP_NAME_ROLE:
                return row.group if row.group is not None else ""
            return None
        if role == ITEM_TYPE_ROLE:
            return "region"
        if role == Qt.DisplayRole:
            return self._region_label(row)
        if role == PATH_ROLE:
            return row.path
        if role == MTIME_ROLE:
            return row.mtime
        if role == RATING_ROLE:
            return row.rating
        if role == TAGS_ROLE:
            return [row.tag] if row.tag else []
        if role == DIR_ROLE:
            return os.path.dirname(row.path)
        if role == GROUP_NAME_ROLE:
            return row.group if row.group is not None else ""
        if role == REGION_KEY_ROLE:
            return row.key
        if role == REGION_ROLE:
            return row.region.as_dict(name=row.tag or row.region.name)
        if role == Qt.ToolTipRole:
            lines = [self._region_label(row),
                     region_type_label(row.region.type)]
            if row.tag:
                lines.append(row.tag)
            lines.append(row.path)
            return "\n".join(lines)
        return None

    def flags(self, index):
        """Headers cannot be selected."""
        row = self.row_at(index.row()) if index.isValid() else None
        if row is None:
            return Qt.NoItemFlags
        if row.kind == "header":
            return Qt.ItemIsEnabled
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable


class RegionListView(QListView):
    """List view of the region thumbnails.

    Signals:
        open_requested(QModelIndex): Return/Enter pressed on a region.
        back_requested(): Escape pressed.
    """
    open_requested = Signal(QModelIndex)
    back_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        # Time spent laying out the rows since take_layout_ms, and whether
        # a layout step is being timed (they can nest). Set first: the
        # settings below lay the view out.
        self._layout_ms = 0.0
        self._timing = False
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setUniformItemSizes(True)
        # Grouped views have no uniform sizes: laying out tens of thousands
        # of regions asks the delegate for each size and takes seconds. In
        # batches, the interface keeps responding meanwhile.
        self.setLayoutMode(QListView.Batched)
        self.setBatchSize(_LAYOUT_BATCH_SIZE)
        self.setSpacing(5)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.apply_background()

    def take_layout_ms(self):
        """Return the time spent laying out the rows since the last call."""
        elapsed, self._layout_ms = self._layout_ms, 0.0
        return elapsed

    def _timed(self, method, *args):
        if self._timing:
            return method(*args)
        self._timing = True
        started = time.monotonic()
        try:
            return method(*args)
        finally:
            self._timing = False
            self._layout_ms += (time.monotonic() - started) * 1000

    def doItemsLayout(self):
        """Lay the rows out again, with the current thumbnail size.

        The first batch of rows is laid out here; the others follow from
        timerEvent.
        """
        delegate = self.itemDelegate()
        refresh_size = getattr(delegate, "refresh_size", None)
        if refresh_size is not None:
            refresh_size()
        self._timed(super().doItemsLayout)

    def timerEvent(self, event):
        """Time the batches of the layout (see take_layout_ms)."""
        self._timed(super().timerEvent, event)

    def apply_background(self):
        """Use the thumbnail background color of the settings."""
        color = APP_CONFIG.get("thumbnails_bg_color",
                               THUMBNAILS_BG_COLOR_DEFAULT)
        self.setStyleSheet(f"background-color: {color};")

    def keyPressEvent(self, event):
        """Open the current region with Return/Enter; go back with Escape."""
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and \
                event.modifiers() == Qt.NoModifier:
            if self.currentIndex().isValid():
                self.open_requested.emit(self.currentIndex())
            event.accept()
            return
        if event.key() == Qt.Key_Escape:
            self.back_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class RegionBrowserPage(QWidget):
    """Central page showing the region thumbnails under a header bar.

    Signals:
        back_requested(): The user wants to see the image thumbnails again.
    """
    back_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)

        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        self.back_button = QToolButton()
        self.back_button.setIcon(QIcon.fromTheme("go-previous"))
        self.back_button.setText(i18nc("@action:button", "Images"))
        self.back_button.setToolTip(i18nc(
            "@info:tooltip", "Show the image thumbnails again (Esc)"))
        self.back_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.back_button.setAutoRaise(True)
        self.back_button.setFocusPolicy(Qt.NoFocus)
        self.back_button.clicked.connect(self.back_requested)
        bar.addWidget(self.back_button)

        self.title_label = QLabel()
        font = QFont(self.title_label.font())
        font.setBold(True)
        self.title_label.setFont(font)
        bar.addWidget(self.title_label, 1)

        self.status_label = QLabel()
        self.status_label.setStyleSheet("color: gray;")
        bar.addWidget(self.status_label)
        layout.addLayout(bar)

        self.view = RegionListView()
        self.view.back_requested.connect(self.back_requested)
        layout.addWidget(self.view, 1)

    def set_title(self, text):
        """Set the description of what is shown."""
        self.title_label.setText(text)

    def set_status(self, text):
        """Set the secondary status text (e.g. reading progress)."""
        self.status_label.setText(text)


class RegionTreeView(QTreeWidget):
    """Tree of region nodes browsed with the keyboard.

    Up and Down move to the previous and next visible node, Left to the
    parent, Right expands the node and moves to its first child, and Home
    and End go to the first and last visible node. These keys are always
    accepted, so they never reach the main window (which would move the
    focus or the image selection), and they win over the application
    shortcuts (Home and End go to the first and last image) while the tree
    has the focus. Return and Enter emit return_pressed.

    Signals:
        return_pressed(): Return or Enter pressed.
    """
    return_pressed = Signal()

    _CURSOR_ACTIONS = {
        Qt.Key_Up: QAbstractItemView.MoveUp,
        Qt.Key_Down: QAbstractItemView.MoveDown,
        Qt.Key_Home: QAbstractItemView.MoveHome,
        Qt.Key_End: QAbstractItemView.MoveEnd,
    }
    _NAVIGATION_KEYS = frozenset((*_CURSOR_ACTIONS, Qt.Key_Left, Qt.Key_Right))
    _RETURN_KEYS = frozenset((Qt.Key_Return, Qt.Key_Enter))

    @staticmethod
    def _is_plain(event, keys):
        """Return whether the event is one of keys, without modifiers."""
        # Keypad keys carry the keypad modifier.
        modifiers = event.modifiers() & ~Qt.KeypadModifier
        return event.key() in keys and modifiers == Qt.NoModifier

    def event(self, event):
        """Claim the navigation keys before the application shortcuts."""
        if event.type() == QEvent.ShortcutOverride and \
                self._is_plain(event, self._NAVIGATION_KEYS):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        """Move between the nodes with the arrows, Home and End."""
        if self._is_plain(event, self._RETURN_KEYS):
            event.accept()
            self.return_pressed.emit()
            return
        if not self._is_plain(event, self._NAVIGATION_KEYS):
            super().keyPressEvent(event)
            return
        event.accept()
        target = self._navigation_target(event.key())
        if target is not None and target is not self.currentItem():
            self.setCurrentItem(target)
            self.scrollToItem(target)

    def _navigation_target(self, key):
        """Return the item a navigation key moves to, or None."""
        if key in self._CURSOR_ACTIONS:
            # The view skips the hidden (filtered) and collapsed nodes.
            index = self.moveCursor(self._CURSOR_ACTIONS[key], Qt.NoModifier)
            return self.itemFromIndex(index) if index.isValid() else None
        current = self.currentItem()
        if current is None:
            return None
        if key == Qt.Key_Left:
            return current.parent()
        child = next((current.child(position)
                      for position in range(current.childCount())
                      if not current.child(position).isHidden()), None)
        if child is not None:
            current.setExpanded(True)
        return child


class RegionTreeWidget(QWidget):
    """Sidebar tree of region types, tags and unnamed regions.

    Signals:
        selection_requested(object): A RegionSelection chosen by the user.
        displayed_only_toggled(bool): The "Only in displayed images" option
            changed.
        thumbnails_requested(): Return or Enter pressed in the tree, to move
            to the region thumbnails.
    """
    selection_requested = Signal(object)
    displayed_only_toggled = Signal(bool)
    thumbnails_requested = Signal()

    def __init__(self, displayed_only=True, parent=None):
        """Initialize the widget.

        Args:
            displayed_only (bool): Initial state of the "Only in displayed
                images" option.
            parent (QWidget | None): Parent widget.
        """
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.displayed_only_check = QCheckBox(
            i18nc("@option:check", "Only in displayed images"))
        self.displayed_only_check.setToolTip(i18nc(
            "@info:tooltip",
            "Show the regions of the images in the thumbnails. When "
            "unchecked, the regions of all the images of the library (its "
            "active scope) are shown."))
        self.displayed_only_check.setChecked(displayed_only)
        self.displayed_only_check.toggled.connect(self.displayed_only_toggled)
        layout.addWidget(self.displayed_only_check)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText(
            i18nc("@info:placeholder", "Search regions..."))
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._apply_filter)
        layout.addWidget(self.search_input)

        self.tree = RegionTreeView()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(1)
        # Tag aliases are children of their tags (see aliasui).
        self.tree.setItemDelegate(AliasDelegate(self.tree))
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.currentItemChanged.connect(self._on_current_item_changed)
        self.tree.itemClicked.connect(self._on_item_clicked)
        self.tree.return_pressed.connect(self.thumbnails_requested)
        layout.addWidget(self.tree, 1)

        self.status_label = QLabel()
        self.status_label.setAlignment(Qt.AlignCenter)
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color: gray; font-style: italic;")
        layout.addWidget(self.status_label)

        self._items = {}
        self._expanded = set()
        self._seen = set()
        self._updating = False
        self._current_node = None
        self._status_text = ""
        self._empty_text = i18nc("@info", "No regions in the current images.")

    # --- Building ---

    def set_data(self, tree_data):
        """Rebuild the tree from region_tag_tree data, keeping its state."""
        self._expanded = {node for node, item in self._items.items()
                          if item.isExpanded()}
        # The tree is rebuilt about once a second while regions are read,
        # so it keeps its scroll position instead of jumping to the top.
        scroll_bar = self.tree.verticalScrollBar()
        scroll = scroll_bar.value()
        self._updating = True
        self.tree.setUpdatesEnabled(False)
        aliases = stored_alias_index()
        try:
            self.tree.clear()
            self._items = {}
            for region_type in REGION_TYPE_TAG_KEYS:
                node = tree_data.get(region_type)
                if not node or not node["total"]:
                    continue
                type_item = QTreeWidgetItem([
                    f"{region_type_label(region_type)} ({node['total']})"])
                type_id = (region_type, None, False)
                type_item.setData(0, Qt.UserRole, type_id)
                font = QFont(type_item.font(0))
                font.setBold(True)
                type_item.setFont(0, font)
                self.tree.addTopLevelItem(type_item)
                self._items[type_id] = type_item
                for tag in sorted(node["tags"],
                                  key=lambda value: (value.casefold(), value)):
                    parent_tag = tag.rsplit("/", 1)[0] if "/" in tag else None
                    parent = self._items.get((region_type, parent_tag, False),
                                             type_item)
                    item = QTreeWidgetItem(
                        [f"{tag.rsplit('/', 1)[-1]} ({node['tags'][tag]})"])
                    node_id = (region_type, tag, False)
                    item.setData(0, Qt.UserRole, node_id)
                    item.setData(0, NORMALIZED_TEXT_ROLE, normalize_name(tag))
                    item.setToolTip(0, alias_tooltip(aliases, tag))
                    if is_real_name(aliases, tag, tag_name(tag)):
                        item.setData(0, REAL_NAME_ROLE, True)
                    parent.addChild(item)
                    self._items[node_id] = item
                    self._add_alias_items(item, node_id, aliases)
                if node["unnamed"]:
                    item = QTreeWidgetItem(
                        [f"{unnamed_region_label()} ({node['unnamed']})"])
                    node_id = (region_type, None, True)
                    item.setData(0, Qt.UserRole, node_id)
                    font = QFont(item.font(0))
                    font.setItalic(True)
                    item.setFont(0, font)
                    type_item.addChild(item)
                    self._items[node_id] = item
            for node_id, item in self._items.items():
                if node_id in self._seen:
                    item.setExpanded(node_id in self._expanded)
                else:
                    # New nodes: region types start expanded.
                    item.setExpanded(node_id[1] is None and not node_id[2])
            self._seen.update(self._items)
            if self._current_node in self._items:
                self.tree.setCurrentItem(self._items[self._current_node])
            self._apply_filter(self.search_input.text())
            # Lay the items out now, so the scroll range is that of the new
            # tree (setting the current item may have scrolled too).
            self.tree.doItemsLayout()
            scroll_bar.setValue(scroll)
        finally:
            self.tree.setUpdatesEnabled(True)
            self._updating = False
        self._update_status_label()

    @staticmethod
    def _add_alias_items(item, node_id, aliases):
        """Show the aliases of a tag as children of its item.

        They have no count of their own: selecting one shows the regions of
        the tag. They are not in ``_items``, which holds one item per node.
        """
        tag = node_id[1]
        for alias in aliases.aliases(tag):
            alias_item = QTreeWidgetItem([alias])
            alias_item.setData(0, Qt.UserRole, node_id)
            alias_item.setData(0, ALIAS_OF_ROLE, tag)
            alias_item.setData(0, NORMALIZED_TEXT_ROLE, normalize_name(alias))
            if is_real_name(aliases, tag, alias):
                alias_item.setData(0, REAL_NAME_ROLE, True)
            alias_item.setFont(0, style_alias_font(QFont(alias_item.font(0))))
            alias_item.setForeground(0, alias_brush())
            alias_item.setToolTip(0, alias_tooltip(aliases, tag))
            item.addChild(alias_item)

    def set_displayed_only(self, displayed_only):
        """Set the "Only in displayed images" option without signals."""
        self.displayed_only_check.blockSignals(True)
        try:
            self.displayed_only_check.setChecked(displayed_only)
        finally:
            self.displayed_only_check.blockSignals(False)

    def set_status(self, text, empty_text):
        """Show a progress text, or ``empty_text`` when there is no region.

        Args:
            text (str): Progress of the search or reading ("" when idle).
            empty_text (str): Shown when idle and the tree is empty.
        """
        self._status_text = text
        self._empty_text = empty_text
        self._update_status_label()

    def _update_status_label(self):
        if self._status_text:
            self.status_label.setText(self._status_text)
        elif self._items:
            self.status_label.setText("")
        else:
            self.status_label.setText(self._empty_text)

    def select_node(self, selection):
        """Highlight the node of a selection (None clears it), silently."""
        self._current_node = selection.node_id if selection else None
        self._updating = True
        try:
            item = self._items.get(self._current_node)
            if item is None:
                self.tree.clearSelection()
                self.tree.setCurrentItem(None)
            else:
                parent = item.parent()
                while parent is not None:
                    parent.setExpanded(True)
                    parent = parent.parent()
                self.tree.setCurrentItem(item)
                self.tree.scrollToItem(item)
        finally:
            self._updating = False

    # --- Filtering ---

    def _apply_filter(self, text):
        """Show the items whose tag, name or alias contains a text.

        Case, accents and katakana versus hiragana are ignored.
        """
        text = normalize_name(text)

        def visit(item):
            key = item.data(0, NORMALIZED_TEXT_ROLE)
            if key is None:
                key = normalize_name(item.text(0))
            own = not text or text in key
            child_visible = False
            for position in range(item.childCount()):
                child_visible = visit(item.child(position)) or child_visible
            visible = own or child_visible
            item.setHidden(not visible)
            if text and child_visible:
                item.setExpanded(True)
            return visible

        for position in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(position))

    # --- Signals ---

    @staticmethod
    def _selection_of(item):
        node_id = item.data(0, Qt.UserRole) if item is not None else None
        if not node_id:
            return None
        region_type, tag, unnamed = node_id
        return RegionSelection(region_type, tag, unnamed)

    def _on_current_item_changed(self, current, _previous):
        if self._updating or current is None:
            return
        selection = self._selection_of(current)
        if selection is not None:
            self._current_node = selection.node_id
            self.selection_requested.emit(selection)

    def _on_item_clicked(self, item, _column):
        if self._updating:
            return
        selection = self._selection_of(item)
        if selection is not None:
            self._current_node = selection.node_id
            self.selection_requested.emit(selection)


def _find_raw_region(raw_regions, region):
    """Return the position of a Region in a list read with load_regions."""
    for position, data in enumerate(raw_regions):
        box = clamp_region_geometry(
            data.get('x'), data.get('y'), data.get('w'), data.get('h'))
        if box is None or region_geom_key(*box) != region.geom:
            continue
        if normalize_region_type(data.get('type')) != region.type:
            continue
        if str(data.get('name') or "").strip() != region.name:
            continue
        return position
    return None


def apply_region_rename(path, region, old_tag, new_tag):
    """Rename a region of a file and update the tags of the file.

    The XMP data stores the last level of the new tag. The new tag is added
    to the file and the old one removed when no other region of the file
    still resolves to it, as the viewer does.

    Args:
        path (str): Image path.
        region (Region): The region to rename.
        old_tag (str | None): Its current resolved tag.
        new_tag (str): The new full tag.

    Returns:
        list[str]: The new tags of the file.

    Raises:
        LookupError: The region is no longer in the file.
        IOError: The metadata could not be written.
    """
    raw_regions = XmpManager.load_regions(path, strict=True)
    position = _find_raw_region(raw_regions, region)
    if position is None:
        raise LookupError(f"Region not found in {path}")
    file_tags = load_common_metadata(path).tags
    raw_regions[position]['name'] = new_tag.rsplit("/", 1)[-1]
    XmpManager.save_regions(path, raw_regions)

    tags = set(file_tags)
    if old_tag and old_tag != new_tag:
        still_used = any(
            resolve_region_tag(data.get('name'),
                               normalize_region_type(data.get('type')),
                               file_tags) == old_tag
            for other, data in enumerate(raw_regions) if other != position)
        if not still_used:
            tags.discard(old_tag)
    tags.add(new_tag)
    new_tags = sorted(tags)
    XattrManager.set_attribute(path, XATTR_NAME,
                               ",".join(new_tags) if new_tags else None)
    return new_tags


def apply_region_removal(path, region, tag=None):
    """Remove a region from a file.

    As in the viewer, the tag of the region is removed from the file when no
    other region of the file still resolves to it.

    Args:
        path (str): Image path.
        region (Region): The region to remove.
        tag (str | None): Its resolved tag.

    Returns:
        list[str] | None: The new tags of the file, or None when they did
        not change.

    Raises:
        LookupError: The region is no longer in the file.
        IOError: The metadata could not be written.
    """
    raw_regions = XmpManager.load_regions(path, strict=True)
    position = _find_raw_region(raw_regions, region)
    if position is None:
        raise LookupError(f"Region not found in {path}")
    del raw_regions[position]
    XmpManager.save_regions(path, raw_regions)
    if not tag:
        return None
    file_tags = load_common_metadata(path).tags
    if tag not in file_tags or any(
            resolve_region_tag(data.get('name'),
                               normalize_region_type(data.get('type')),
                               file_tags) == tag
            for data in raw_regions):
        return None
    new_tags = sorted(set(file_tags) - {tag})
    XattrManager.set_attribute(path, XATTR_NAME,
                               ",".join(new_tags) if new_tags else None)
    return new_tags


class RegionBrowser(QObject):
    """Connects the region index, the thumbnail cache, the model and the UI.

    The regions shown come from the current set or, when the "Only in
    displayed images" option is off, from every image of the library.

    The main window provides:
        - ``region_item_data(path)`` -> ``(mtime, tags, rating)`` or None;
        - ``region_scope_paths()`` -> ordered paths of the current set;
        - ``show_region_page(bool)`` to switch the central page;
        - ``open_viewer_for_paths(paths, index, region_focus, region_keys)``;
        - ``open_sidebar_tab(tab)``, ``regions_tab`` and ``status_lbl``.

    Signals:
        selection_changed(): The selected regions changed while the region
            thumbnails are shown (the sidebar edits the files of the
            selected regions, see selected_files_data).
    """

    selection_changed = Signal()

    def __init__(self, main_win, store, thread_pool=None, parent=None,
                 start_loader=True):
        """Initialize the region browser.

        Args:
            main_win (MainWindow): The main window.
            store (ThumbnailCache | None): LMDB store for region lists and
                region thumbnails.
            thread_pool (QThreadPool | None): Pool for thumbnail jobs.
            parent (QObject | None): Parent object.
            start_loader (bool): Start the region index loader thread.
        """
        super().__init__(parent)
        self.main_win = main_win
        if store is not None and not all(
                hasattr(store, name) for name in (
                    "get_regions_record", "set_regions_record",
                    "get_region_crop", "set_region_crop")):
            store = None  # A stand-in cache without region storage.
        self.index = RegionIndex(store, self, start_loader=start_loader)
        self.crop_cache = RegionCropCache(store, thread_pool, self)
        self.model = RegionListModel(self.index.get, self.crop_cache.key_for,
                                     self)
        self.model.set_item_provider(self._item_data)
        self.page = RegionBrowserPage()
        self.view = self.page.view
        self.view.setModel(self.model)
        self.tree = None
        self._active = False
        self._tree_active = False

        # Library mode ("Only in displayed images" unchecked).
        self._displayed_only = bool(
            APP_CONFIG.get("region_browser_displayed_only", True))
        self._library_scanner = None
        # Abandoned scanners still listing a folder (never waited for: a
        # folder on a slow mount can take minutes to list).
        self._retired_scanners = set()
        self._library_settings = None  # Settings of the last scan.
        # Resolved tags per file for the tree and the rows (see
        # resolved_region_tags), and the shortest time between two tree
        # refreshes, which grows with the time a refresh takes (large
        # libraries).
        self._tree_cache = {}
        self.model.set_resolve_cache(self._tree_cache)
        self._tree_min_interval_ms = 0
        # Region root settings and size of the region thumbnails when the
        # rows were last built and laid out (see on_settings_changed).
        self._settings_roots = self._region_roots_settings()
        self._grid_hint = None
        self._library_generation = 0
        # Library images found by the walk (in the order found), the same
        # as a set, and those renamed or moved away that are still in the
        # list (see notify_rename and _library_scope_paths).
        self._library_paths = []
        self._library_set = set()
        self._library_stale = set()
        # Whether the model scope must take the list again: the batches of
        # the walk are added to it directly (see _flush_library_paths).
        self._library_scope_dirty = False
        self._library_scanning = False
        self._library_error = ""
        self._region_error = ""

        self.index.files_changed.connect(self._on_files_changed)
        self.index.progress_changed.connect(self._on_progress)
        self.index.read_failed.connect(self._on_region_read_failed)
        self.crop_cache.crop_ready.connect(self.model.on_crop_ready)
        self.page.back_requested.connect(self.leave)
        self.view.doubleClicked.connect(self.open_index)
        self.view.open_requested.connect(self.open_index)
        self.view.customContextMenuRequested.connect(self._show_context_menu)
        self.model.modelReset.connect(self._update_title)
        self.model.modelAboutToBeReset.connect(self._save_view_state)
        self.model.modelReset.connect(self._restore_view_state)
        self._saved_view_state = None
        self._keep_view_state = True
        self.model.rowsInserted.connect(self._update_title)
        self.model.rowsRemoved.connect(self._update_title)
        self.view.selectionModel().selectionChanged.connect(
            self._on_view_selection_changed)
        # A model reset clears the selection without selectionChanged; the
        # connection comes after _restore_view_state so that it reports the
        # restored selection.
        self.model.modelReset.connect(self._on_view_selection_changed)

        self._scope_timer = QTimer(self)
        self._scope_timer.setSingleShot(True)
        self._scope_timer.setInterval(200)
        self._scope_timer.timeout.connect(self.refresh_scope)
        # Library images found by the walk and not in the model yet: they
        # are added together, at most once per interval (see
        # _on_library_paths).
        self._pending_library_paths = []
        self._library_flush_timer = QTimer(self)
        self._library_flush_timer.setSingleShot(True)
        self._library_flush_timer.timeout.connect(self._flush_library_paths)
        self._tree_timer = QTimer(self)
        self._tree_timer.setSingleShot(True)
        self._tree_timer.setInterval(400)
        self._tree_timer.timeout.connect(self._refresh_tree)

    # --- State ---

    def is_active(self):
        """Return whether the region thumbnails are shown."""
        return self._active

    def selection(self):
        """Return the RegionSelection shown (or None)."""
        return self.model.selection()

    def create_tree_widget(self):
        """Create the content of the Regions sidebar tab."""
        if self.tree is None:
            self.tree = RegionTreeWidget(self._displayed_only)
            self.tree.selection_requested.connect(self.show_selection)
            self.tree.displayed_only_toggled.connect(self.set_displayed_only)
            self.tree.thumbnails_requested.connect(self.focus_view)
            self.tree.select_node(self.selection() if self._active else None)
            self._update_status()
        return self.tree

    def set_tree_active(self, active):
        """Report whether the Regions tab is visible (it needs the index)."""
        self._tree_active = bool(active)
        if self._tree_active:
            self.refresh_scope()
            self._refresh_tree()

    def displayed_only(self):
        """Return whether only the regions of the current set are shown."""
        return self._displayed_only

    def set_displayed_only(self, displayed_only):
        """Show the regions of the current set or of the whole library.

        Args:
            displayed_only (bool): True for the images of the current set
                (with its filters), False for every image of the library.
        """
        displayed_only = bool(displayed_only)
        if displayed_only == self._displayed_only:
            return
        self._displayed_only = displayed_only
        APP_CONFIG["region_browser_displayed_only"] = displayed_only
        # The tags of a file come from elsewhere (see _item_data).
        self.model.invalidate_index()
        if self.tree is not None:
            self.tree.set_displayed_only(displayed_only)
        if displayed_only:
            # Forget the library list: it is listed again next time, so
            # new and removed images are followed.
            self._retire_library_scanner()
            self._library_generation += 1
            self._library_scanning = False
            self._library_settings = None
            self._clear_library_paths()
            self._tree_cache.clear()
            self.index.cancel_pending(keep=self.main_win.region_scope_paths())
        self.refresh_scope()
        self._update_status()

    # --- Showing regions ---

    def show_selection(self, selection):
        """Show the region thumbnails of a selection."""
        if selection is None:
            return
        if self._active and selection == self.selection():
            return
        if not self._active:
            self._active = True
            self.main_win.show_region_page(True)
        self._keep_view_state = False
        try:
            self.model.set_sort_mode(self._sort_mode())
            self.refresh_scope(rebuild=False)
            self.model.set_selection(selection)
        finally:
            self._keep_view_state = True
        self._update_grid()
        if self.tree is not None:
            self.tree.select_node(selection)
        self._update_title()
        if self.model.rowCount():
            first = next((row for row in range(self.model.rowCount())
                          if self.model.row_at(row).kind == "region"), 0)
            self.view.setCurrentIndex(self.model.index(first, 0))
        self.view.scrollToTop()
        # Keep the focus in the tree while it is browsed with the keyboard;
        # Return there hands it to the region thumbnails.
        if self.tree is None or not self.tree.tree.hasFocus():
            self.view.setFocus()

    def focus_view(self):
        """Give the focus to the region thumbnails, when they are shown."""
        if self._active:
            self.view.setFocus()

    def show_tag(self, region_type, tag):
        """Open the Regions tab and show the regions of a tag."""
        region_type = normalize_region_type(
            region_type or region_type_for_tag(tag))
        tab = getattr(self.main_win, "regions_tab", None)
        if tab is not None and hasattr(self.main_win, "open_sidebar_tab"):
            self.main_win.open_sidebar_tab(tab)
        self.show_selection(RegionSelection(region_type, tag or None))

    def leave(self):
        """Show the image thumbnails again."""
        if not self._active:
            return
        self._active = False
        self.main_win.show_region_page(False)
        if self.tree is not None:
            self.tree.select_node(None)

    # --- View state across model resets ---

    @Slot()
    def _save_view_state(self):
        if not self._keep_view_state:
            self._saved_view_state = None
            return
        current = self.model.row_at(self.view.currentIndex().row())
        self._saved_view_state = (
            current.rid if current is not None else None,
            {row.rid for row in self.selected_rows()},
            self.view.verticalScrollBar().value())

    @Slot()
    def _restore_view_state(self):
        state, self._saved_view_state = self._saved_view_state, None
        if state is None:
            return
        current_rid, selected_rids, scroll = state
        selection = QItemSelection()
        current_index = QModelIndex()
        for position in range(self.model.rowCount()):
            row = self.model.row_at(position)
            if row.rid is None:
                continue
            if row.rid in selected_rids:
                index = self.model.index(position, 0)
                selection.select(index, index)
            if row.rid == current_rid:
                current_index = self.model.index(position, 0)
        selection_model = self.view.selectionModel()
        if current_index.isValid():
            selection_model.setCurrentIndex(current_index,
                                            QItemSelectionModel.NoUpdate)
        selection_model.select(selection, QItemSelectionModel.ClearAndSelect)
        QTimer.singleShot(
            0, lambda: self.view.verticalScrollBar().setValue(scroll))

    # --- Scope and changes ---

    def schedule_scope_refresh(self):
        """Refresh the scope soon (the current set or its filters changed)."""
        if self._active or self._tree_active:
            self._scope_timer.start()

    def _item_data(self, path):
        """Return ``(mtime, tags, rating)`` of a path for the model.

        Files of the current set use its data, which the application keeps
        up to date. In library mode every file uses the tags read with its
        regions, kept up to date by the change notifications: most library
        files are not in the current set, and each miss of a lookup there
        rebuilds its path index (a cost proportional to the current set).
        """
        if not self._displayed_only:
            return self.index.item_data(path)
        item = self.main_win.region_item_data(path)
        if item is None:
            item = self.index.item_data(path)
        return item

    def _priority_paths(self, scope):
        selection = self.selection() if self._active else None
        if selection is None or selection.tag is None:
            return ()
        leaf = selection.tag.rsplit("/", 1)[-1]
        priority = []
        for path in scope:
            item = self._item_data(path)
            if item and any(tag == selection.tag or
                            tag.startswith(selection.tag + "/") or
                            tag.rsplit("/", 1)[-1] == leaf
                            for tag in item[1] or ()):
                priority.append(path)
        return priority

    @Slot()
    def refresh_scope(self, rebuild=True):
        """Follow the current set (or the library): index new files and
        update the rows."""
        self._scope_timer.stop()
        if not (self._active or self._tree_active):
            return
        if self._displayed_only:
            scope = self.main_win.region_scope_paths()
            self.model.set_scope(scope, update=rebuild)
            self.index.ensure(scope, self._priority_paths(scope))
        else:
            settings = library_settings()
            if settings != self._library_settings:
                self._start_library_scan(settings)
            # The filters of the current set do not change the library:
            # copying the list of a large library for each one is wasted.
            if self._library_scope_dirty:
                self._library_scope_dirty = False
                self.model.set_scope(self._library_scope_paths(),
                                     update=rebuild)
        self._schedule_tree_refresh()

    def _start_library_scan(self, settings):
        """List the library images again, from scratch."""
        self._tree_cache.clear()
        self._library_settings = settings
        self._library_error = ""
        self._library_generation += 1
        self._clear_library_paths()
        self._retire_library_scanner()
        self._library_scanning = bool(settings[0])
        if self._library_scanning:
            scanner = RegionLibraryScanner(settings, self._library_generation,
                                           self)
            scanner.paths_found.connect(self._on_library_paths)
            scanner.scan_finished.connect(self._on_library_scanned)
            scanner.scan_failed.connect(self._on_library_scan_failed)
            self._library_scanner = scanner
            scanner.start()
        self._update_status()

    def _retire_library_scanner(self):
        """Abandon the running library scan without waiting for it."""
        scanner, self._library_scanner = self._library_scanner, None
        if scanner is None:
            return
        scanner.abort()
        self._retired_scanners.add(scanner)
        # A slot of this object runs in the GUI thread (queued connection).
        scanner.finished.connect(self._on_scanner_retired)
        if not scanner.isRunning():
            self._retired_scanners.discard(scanner)
            scanner.deleteLater()

    @Slot()
    def _on_scanner_retired(self):
        scanner = self.sender()
        if scanner is not None and scanner in self._retired_scanners:
            self._retired_scanners.discard(scanner)
            scanner.deleteLater()

    @Slot(list, int)
    def _on_library_paths(self, paths, generation):
        if generation != self._library_generation or self._displayed_only:
            return
        new = [path for path in paths if path not in self._library_set]
        if not new:
            return
        self._library_set.update(new)
        self._library_paths.extend(new)
        # The library is not followed by the file system watcher: files
        # already indexed are checked again (changed ones are reported).
        self.index.ensure(new, refresh=True)
        # Updating the rows (and laying out the view) costs about the same
        # for a batch as for many: add the batches together, so a large
        # library does not keep the interface busy while it is listed.
        self._pending_library_paths.extend(new)
        if not self._library_flush_timer.isActive():
            self._library_flush_timer.start()

    def _clear_library_paths(self):
        """Forget the library images found (a new walk starts)."""
        self._library_paths = []
        self._library_set = set()
        self._library_stale = set()
        self._library_scope_dirty = True
        self._drop_pending_library_paths()

    def _library_scope_paths(self):
        """Return the library images, without those renamed away.

        notify_rename leaves them in the list, so renaming many files
        does not search the whole list once per file.
        """
        if self._library_stale:
            stale = self._library_stale
            self._library_paths = [path for path in self._library_paths
                                   if path not in stale]
            self._library_stale = set()
        return self._library_paths

    def _drop_pending_library_paths(self):
        self._library_flush_timer.stop()
        self._library_flush_timer.setInterval(0)  # Show a new list soon.
        self._pending_library_paths = []

    @Slot()
    def _flush_library_paths(self):
        """Add the library images found since the last flush to the model.

        The next flush waits several times what this one took (at least
        _LIBRARY_FLUSH_MIN_MS), so the interface stays responsive. The view
        lays the rows out afterwards, in batches: what the previous layout
        took stands for this one (grouped views lay out several times slower
        than the model changes).
        """
        self._library_flush_timer.stop()
        new, self._pending_library_paths = self._pending_library_paths, []
        if not new:
            return
        layout_ms = self.view.take_layout_ms()
        started = time.monotonic()
        self.model.extend_scope(new)
        elapsed_ms = (time.monotonic() - started) * 1000 + layout_ms
        self._library_flush_timer.setInterval(int(min(
            _LIBRARY_FLUSH_MAX_MS,
            max(_LIBRARY_FLUSH_MIN_MS, elapsed_ms * _LIBRARY_FLUSH_FACTOR))))
        self._update_status()
        self._schedule_tree_refresh()

    @Slot(int, int)
    def _on_library_scanned(self, generation, _total):
        if generation != self._library_generation:
            return
        self._flush_library_paths()
        self._library_scanning = False
        self._update_status()
        self._schedule_tree_refresh()

    @Slot(int, str)
    def _on_library_scan_failed(self, generation, error):
        if generation != self._library_generation:
            return
        self._library_scanning = False
        self._library_error = i18nc("@info:status", "Library scan failed: %1", error)
        self._update_status()

    def _scope_paths(self):
        """Return the paths whose regions are shown or counted."""
        if not self._displayed_only:
            return self._library_scope_paths()
        return self.model.scope() or self.main_win.region_scope_paths()

    @Slot(list)
    def _on_files_changed(self, paths):
        if self._active:
            self.model.reconcile(paths)
        elif len(paths) > _RECONCILE_LIMIT:
            # Hidden rows are not updated: following many files in the tag
            # index costs more than building it again on the next click.
            self.model.invalidate_index()
        else:
            self.model.update_index(paths)
        if self._tree_active:
            self._schedule_tree_refresh()

    def _schedule_tree_refresh(self):
        """Refresh the tree soon, at most once per interval while loading."""
        if not self._tree_timer.isActive():
            self._tree_timer.setInterval(max(
                400 if self._displayed_only else 1000,
                self._tree_min_interval_ms))
            self._tree_timer.start()

    @Slot(int, int)
    def _on_progress(self, pending, total):
        if total and pending == total:
            self._region_error = ""
        self._update_status()

    @Slot(str, str)
    def _on_region_read_failed(self, path, error):
        self._region_error = i18nc(
            "@info:status", "Could not read regions for %1: %2", path, error)
        self._update_status()

    def _update_status(self):
        """Show the search and reading progress in the page and the tree."""
        pending, total = self.index.progress()
        if not self._displayed_only and self._library_error:
            text = self._library_error
        elif self._region_error:
            text = self._region_error
        elif not self._displayed_only and self._library_scanning:
            text = i18nc("@info:status", "Searching images: %1 found",
                         len(self._library_set))
        elif pending:
            text = i18nc("@info:status", "Reading regions: %1 of %2",
                         total - pending, total)
        else:
            text = ""
        self.page.set_status(text)
        if self.tree is None:
            return
        if self._displayed_only:
            empty = i18nc("@info", "No regions in the current images.")
        elif self._library_settings is not None and \
                not self._library_settings[0]:
            empty = i18nc(
                "@info",
                "Add folders to the whitelist in Settings > Library to "
                "show the regions of all the images.")
        else:
            empty = i18nc("@info", "No regions in the library folders.")
        self.tree.set_status(text, empty)

    @Slot()
    def _refresh_tree(self):
        if self.tree is None or not self._tree_active:
            return
        started = time.monotonic()
        items = []
        for path in self._scope_paths():
            file_regions = self.index.get(path)
            if file_regions is None or not file_regions.regions:
                continue
            item = self._item_data(path)
            if item is not None:
                items.append((path, item[1] or ()))
        self.tree.set_data(region_tag_tree(items, self.index.get,
                                           cache=self._tree_cache))
        self._update_status()
        if self._active:
            self.tree.select_node(self.selection())
        # Keep refreshing the tree from taking more than a fifth of the
        # time while the regions load.
        self._tree_min_interval_ms = int(
            (time.monotonic() - started) * 5000)

    def notify_tags_changed(self, paths):
        """The tags or the rating of some files changed.

        Their regions may resolve to other tags, and their rows show the
        new data.
        """
        self.index.tags_changed(paths)

    def notify_file_modified(self, path):
        """A file changed outside the application (re-read its regions)."""
        self.index.invalidate(path)

    def notify_forget(self, paths):
        """Some files left the application."""
        self.index.forget(paths)

    def notify_rename(self, old_path, new_path):
        """A file was moved or renamed."""
        self.index.rename(old_path, new_path)
        if old_path in self._library_set:
            # The old path leaves the list on the next scope refresh (see
            # _library_scope_paths); the order of the list does not matter.
            self._library_set.discard(old_path)
            self._library_stale.add(old_path)
            self._library_scope_dirty = True
            if new_path in self._library_stale:
                # Renamed back: its entry is still in the list.
                self._library_stale.discard(new_path)
                self._library_set.add(new_path)
            elif new_path not in self._library_set:
                self._library_paths.append(new_path)
                self._library_set.add(new_path)
        self.schedule_scope_refresh()

    def on_thumb_size_changed(self):
        """Lay the thumbnails out again for the new size."""
        self._update_grid()
        self.view.viewport().update()

    def on_sort_changed(self):
        """Follow the sort order of the main window."""
        if self._active:
            self.model.set_sort_mode(self._sort_mode())
            self._update_grid()

    def on_margin_changed(self):
        """The crop margin changed: every thumbnail key changed."""
        self.crop_cache.clear()
        if self._active:
            self.model.rebuild()
            self._update_grid()

    @staticmethod
    def _region_roots_settings():
        return tuple(map(APP_CONFIG.get, REGION_ROOT_TAG_KEYS))

    def _region_size_hint(self):
        delegate = self.view.itemDelegate()
        return delegate.sizeHint(None, None) if delegate is not None else None

    def on_settings_changed(self):
        """Follow the settings that change the regions shown.

        When the region root tags change, every region is resolved again.
        When the library folders (or the active library scope) change, they
        are listed again before the rows are rebuilt, so the rows of the
        previous library are not built again for nothing. Other settings
        rebuild nothing: in a large library a rebuild takes seconds.
        """
        roots = self._region_roots_settings()
        roots_changed = roots != self._settings_roots
        self._settings_roots = roots
        if roots_changed:
            self._tree_cache.clear()
        library_changed = False
        if not self._displayed_only:
            library_changed = library_settings() != self._library_settings
            self.refresh_scope(rebuild=not library_changed)
        if self._active:
            if roots_changed or library_changed:
                self.model.rebuild()
                self._update_grid()
            elif self._region_size_hint() != self._grid_hint:
                self._update_grid()  # The thumbnail size or text changed.
        if self._tree_active and roots_changed:
            self._schedule_tree_refresh()

    def on_background_changed(self):
        """Follow the thumbnail background color."""
        self.view.apply_background()

    def clear_crops(self):
        """Forget the thumbnails in memory (the cache was cleared)."""
        self.crop_cache.clear()
        self.model.refresh_all()

    def stop(self):
        """Stop the background work (application shutdown)."""
        self._scope_timer.stop()
        self._tree_timer.stop()
        self._drop_pending_library_paths()
        self._library_generation += 1
        scanners = list(self._retired_scanners)
        if self._library_scanner is not None:
            scanners.append(self._library_scanner)
        for scanner in scanners:
            scanner.abort()
        for scanner in scanners:
            stop_thread(scanner, request_stop=scanner.abort)
        self.index.stop()
        self.crop_cache.stop()

    def _sort_mode(self):
        combo = getattr(self.main_win, "sort_combo", None)
        return (combo.currentData() if combo is not None else None) or \
            "name_asc"

    def _update_grid(self):
        delegate = self.view.itemDelegate()
        self._grid_hint = self._region_size_hint()
        grouped = self.model.is_grouped()
        self.view.setUniformItemSizes(not grouped)
        if grouped or delegate is None:
            self.view.setGridSize(QSize())
        else:
            self.view.setGridSize(delegate.sizeHint(None, None))
        self.view.doItemsLayout()

    def _update_title(self, *_args):
        selection = self.selection()
        if selection is None:
            self.page.set_title("")
            return
        if selection.unnamed:
            what = f"{region_type_label(selection.region_type)} / " \
                   f"{unnamed_region_label()}"
        elif selection.tag:
            what = selection.tag
        else:
            what = region_type_label(selection.region_type)
        count = self.model.region_count()
        self.page.set_title(i18ncp("@label region browser title",
                                   "%2: %1 region", "%2: %1 regions",
                                   count, what))

    # --- Navigation and selection (used by the shortcuts) ---

    def _region_positions(self):
        return [row for row in range(self.model.rowCount())
                if self.model.row_at(row).kind == "region"]

    def _select_position(self, position, modifiers=Qt.NoModifier):
        index = self.model.index(position, 0)
        if not index.isValid():
            return
        flags = QItemSelectionModel.ClearAndSelect
        if modifiers & Qt.ShiftModifier:
            flags = QItemSelectionModel.Select
        self.view.selectionModel().setCurrentIndex(index, flags)
        self.view.scrollTo(index, QAbstractItemView.EnsureVisible)

    def go_home_end(self, key):
        """Select the first (Home) or last (End) region."""
        positions = self._region_positions()
        if positions:
            self._select_position(
                positions[0] if key == Qt.Key_Home else positions[-1])

    def page_nav(self, key):
        """Move one page up (PageUp) or down (PageDown)."""
        positions = self._region_positions()
        if not positions:
            return
        grid = self.view.gridSize()
        delegate = self.view.itemDelegate()
        if (grid.width() <= 0 or grid.height() <= 0) and delegate is not None:
            grid = delegate.sizeHint(None, None)
        if grid.width() <= 0 or grid.height() <= 0:
            return
        viewport = self.view.viewport()
        step = max(1, viewport.width() // grid.width()) * \
            max(1, viewport.height() // grid.height())
        current = self.view.currentIndex().row()
        try:
            ordinal = positions.index(current)
        except ValueError:
            ordinal = 0
        if key == Qt.Key_PageUp:
            ordinal = max(0, ordinal - step)
        else:
            ordinal = min(len(positions) - 1, ordinal + step)
        self._select_position(positions[ordinal])

    def select_all(self):
        """Select every region."""
        self.view.selectAll()

    def select_none(self):
        """Clear the region selection."""
        self.view.clearSelection()

    def invert_selection(self):
        """Invert the region selection."""
        selection_model = self.view.selectionModel()
        selection = QItemSelection()
        for position in self._region_positions():
            index = self.model.index(position, 0)
            selection.select(index, index)
        selection_model.select(selection, QItemSelectionModel.Toggle)

    def selected_rows(self):
        """Return the selected region rows, in display order."""
        positions = sorted(index.row() for index in
                           self.view.selectionModel().selectedIndexes())
        rows = [self.model.row_at(position) for position in positions]
        return [row for row in rows if row is not None and row.kind == "region"]

    def selected_paths(self):
        """Return the images of the selected regions, each once, in order."""
        return list(dict.fromkeys(row.path for row in self.selected_rows()))

    def selected_files_data(self):
        """Return ``{path: tags}`` for the images of the selected regions.

        These are the files the sidebar edits while the region thumbnails
        are shown.
        """
        files_data = {}
        for path in self.selected_paths():
            item = self._item_data(path)
            if item is None:
                # Never hand out "no tags" for an unknown file: the tag
                # editor would write its tags back without them.
                tags = load_common_metadata(path).tags
            else:
                tags = item[1]
            files_data[path] = list(tags or [])
        return files_data

    @Slot()
    def _on_view_selection_changed(self, *_args):
        if self._active:
            self.selection_changed.emit()

    def current_row(self):
        """Return the current region row, or the first selected one."""
        row = self.model.row_at(self.view.currentIndex().row())
        if row is not None and row.kind == "region":
            return row
        rows = self.selected_rows()
        return rows[0] if rows else None

    def current_path(self):
        """Return the image path of the current region (or None)."""
        row = self.current_row()
        return row.path if row is not None else None

    def select_rid(self, rid):
        """Select a region by its row id (viewer synchronization)."""
        position = self.model.row_of_rid(rid)
        if position >= 0:
            self._select_position(position)
            return True
        return False

    # --- Actions ---

    @Slot(QModelIndex)
    def open_index(self, index):
        """Open the image of a region in a viewer that navigates regions."""
        row = self.model.row_at(index.row()) if index.isValid() else None
        if row is None or row.kind != "region":
            return None
        rows = self.model.region_rows()
        position = rows.index(row)
        focus = [(r.path, r.region.as_dict(name=r.tag or r.region.name))
                 for r in rows]
        return self.main_win.open_viewer_for_paths(
            [r.path for r in rows], position, region_focus=focus,
            region_keys=[r.rid for r in rows])

    def rename_selected(self):
        """Rename the current region."""
        row = self.current_row()
        if row is not None:
            self.rename_row(row)

    def rename_row(self, row):
        """Ask for a new name for a region and apply it."""
        from .imageviewer import FaceNameDialog
        from .personrecognition import update_person_recognition_for_region

        attribute = _HISTORY_ATTRIBUTES.get(row.region.type,
                                            "face_names_history")
        history = list(getattr(self.main_win, attribute, []) or [])
        current_name = row.tag or row.region.name
        new_tag, updated_history, ok = FaceNameDialog.get_name(
            self.view, history, current_name, main_win=self.main_win,
            region_type=row.region.type,
            title=i18nc("@label", "Rename"))
        if not ok or not new_tag or new_tag == current_name:
            return
        setattr(self.main_win, attribute, updated_history)
        try:
            new_tags = apply_region_rename(row.path, row.region, row.tag,
                                           new_tag)
        except LookupError:
            QMessageBox.warning(
                self.view, i18nc("@title:window", "Rename"),
                i18nc("@info", "The region is no longer in '%1'.",
                      os.path.basename(row.path)))
            self.index.invalidate(row.path)
            return
        except Exception as e:
            logger.exception("Error renaming a region of %s", row.path)
            QMessageBox.critical(self.view, i18nc("@title:window", "Error"),
                                 str(e))
            return
        self.main_win.update_metadata_for_path(
            row.path, {'tags': new_tags, 'rating': row.rating})
        if row.region.type == "Face":
            try:
                update_person_recognition_for_region(
                    row.path, row.region.as_dict(), new_tag)
            except Exception:
                logger.exception("Error updating person recognition data")

    def remove_rows(self, rows):
        """Remove regions from their files, after confirmation."""
        if not rows:
            return
        answer = QMessageBox.question(
            self.view, i18nc("@title:window", "Remove Regions"),
            i18ncp("@info", "Remove %1 region from its image?",
                   "Remove %1 regions from their images?", len(rows)),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        from .personrecognition import PersonRecognitionDB
        for row in rows:
            try:
                new_tags = apply_region_removal(row.path, row.region, row.tag)
            except LookupError:
                self.index.invalidate(row.path)
                continue
            except Exception as e:
                logger.exception("Error removing a region of %s", row.path)
                QMessageBox.critical(self.view,
                                     i18nc("@title:window", "Error"), str(e))
                return
            if new_tags is not None:
                self.main_win.update_metadata_for_path(
                    row.path, {'tags': new_tags, 'rating': row.rating})
            if row.region.type == "Face":
                try:
                    region = row.region
                    PersonRecognitionDB.get_instance().remove_face_by_source(
                        row.path, {"path": row.path, "x": region.x,
                                   "y": region.y, "w": region.w,
                                   "h": region.h})
                except Exception:
                    logger.exception("Error removing person recognition data")

    def locate_image(self, row):
        """Show the image of a region in the image thumbnails."""
        self.leave()
        if hasattr(self.main_win, "locate_path_in_view"):
            self.main_win.locate_path_in_view(row.path)

    def _show_context_menu(self, position):
        index = self.view.indexAt(position)
        row = self.model.row_at(index.row()) if index.isValid() else None
        if row is None or row.kind != "region":
            return
        if not self.view.selectionModel().isSelected(index):
            self.view.selectionModel().setCurrentIndex(
                index, QItemSelectionModel.ClearAndSelect)
        rows = self.selected_rows() or [row]

        menu = QMenu(self.view)
        action = QAction(QIcon.fromTheme("document-open"),
                         i18nc("@action:inmenu", "Open Image"), menu)
        action.triggered.connect(lambda: self.open_index(index))
        menu.addAction(action)
        action = QAction(QIcon.fromTheme("edit-find"),
                         i18nc("@action:inmenu", "Show Image in Thumbnails"),
                         menu)
        action.triggered.connect(lambda: self.locate_image(row))
        menu.addAction(action)
        menu.addSeparator()
        action = QAction(QIcon.fromTheme("edit-rename"),
                         i18nc("@action:inmenu", "Rename Region..."), menu)
        action.triggered.connect(lambda: self.rename_row(row))
        menu.addAction(action)
        remove_text = i18nc("@action:inmenu", "Remove Region...") \
            if len(rows) == 1 else i18ncp(
                "@action:inmenu", "Remove %1 Region...",
                "Remove %1 Regions...", len(rows))
        action = QAction(QIcon.fromTheme("edit-delete"), remove_text, menu)
        action.triggered.connect(lambda: self.remove_rows(rows))
        menu.addAction(action)
        menu.addSeparator()
        action = QAction(QIcon.fromTheme("edit-copy"),
                         i18nc("@action:inmenu", "Copy File Path"), menu)
        action.triggered.connect(
            lambda: QGuiApplication.clipboard().setText(row.path))
        menu.addAction(action)
        menu.exec(self.view.viewport().mapToGlobal(position))
