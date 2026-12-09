"""
The files edited by Bagheera Tags: reading their tags and the list model.

The list is always sorted by path. Each file has a check that says whether
the tag editor works on it; the tags shown in the editor are those of the
checked files.
"""
import logging
import os
from bisect import bisect_left
from urllib.parse import unquote, urlparse

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal

from bagheeraview.core.constants import XATTR_NAME
from bagheeraview.core.metadatamanager import XattrManager

from .i18n import i18nc

logger = logging.getLogger(__name__)

CHECK_COLUMN = 0
PATH_COLUMN = 1
TAGS_COLUMN = 2
COLUMN_COUNT = 3


def normalize_path(argument: str) -> str:
    """Return the absolute path of a command line argument.

    Args:
        argument: A path, relative or with ``~``, or a ``file://`` URL.

    Returns:
        The absolute, normalized path.
    """
    if argument.startswith("file://"):
        argument = unquote(urlparse(argument).path)
    return os.path.abspath(os.path.expanduser(argument))


def split_existing(arguments) -> tuple[list[str], list[str]]:
    """Normalize paths and separate the ones that do not exist.

    Args:
        arguments (Iterable[str]): Paths or ``file://`` URLs.

    Returns:
        ``(existing, missing)``: the absolute paths that exist, without
        repetitions and in their order, and the arguments that do not.
    """
    existing, missing, seen = [], [], set()
    for argument in arguments:
        path = normalize_path(argument)
        if not os.path.exists(path):
            missing.append(argument)
        elif path not in seen:
            seen.add(path)
            existing.append(path)
    return existing, missing


def read_tags(path: str) -> set[str]:
    """Return the tags of a file, read from its extended attribute."""
    try:
        raw = XattrManager.get_attribute(path, XATTR_NAME)
    except Exception:  # noqa: BLE001 - an unreadable file has no tags
        logger.warning("Cannot read the tags of %s", path, exc_info=True)
        return set()
    return {tag.strip() for tag in (raw or "").split(",") if tag.strip()}


def _sort_key(path: str) -> tuple[str, str]:
    return path.casefold(), path


class FileListModel(QAbstractTableModel):
    """The edited files, sorted by path, with their check and their tags.

    Signals:
        selection_changed(): The checked files changed (one emission per
            operation, whatever the number of files).
    """

    selection_changed = Signal()

    def __init__(self, parent=None):
        """Create an empty list.

        Args:
            parent (QObject | None): The parent object.
        """
        super().__init__(parent)
        self._paths: list[str] = []
        self._keys: list[tuple[str, str]] = []
        self._checked: dict[str, bool] = {}
        self._tags: dict[str, set[str]] = {}

    # --- Qt model interface ---

    def rowCount(self, parent=QModelIndex()):  # noqa: B008 - Qt signature
        """Return the number of files."""
        return 0 if parent.isValid() else len(self._paths)

    def columnCount(self, parent=QModelIndex()):  # noqa: B008 - Qt signature
        """Return the number of columns."""
        return 0 if parent.isValid() else COLUMN_COUNT

    def data(self, index, role=Qt.DisplayRole):
        """Return the check, the path or the tags of a file."""
        if not index.isValid():
            return None
        path = self._paths[index.row()]
        column = index.column()
        if column == CHECK_COLUMN:
            if role == Qt.CheckStateRole:
                return Qt.Checked if self._checked[path] else Qt.Unchecked
            return None
        if role in (Qt.DisplayRole, Qt.ToolTipRole):
            if column == PATH_COLUMN:
                return path
            if column == TAGS_COLUMN:
                return ", ".join(sorted(self._tags.get(path, ())))
        return None

    def setData(self, index, value, role=Qt.EditRole):
        """Check or uncheck a file from its check column."""
        if (not index.isValid() or index.column() != CHECK_COLUMN
                or role != Qt.CheckStateRole):
            return False
        self.set_checked([index.row()], Qt.CheckState(value) == Qt.Checked)
        return True

    def flags(self, index):
        """Make the check column checkable."""
        if not index.isValid():
            return Qt.NoItemFlags
        flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if index.column() == CHECK_COLUMN:
            flags |= Qt.ItemIsUserCheckable
        return flags

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        """Return the column titles."""
        if orientation != Qt.Horizontal or role != Qt.DisplayRole:
            return None
        if section == PATH_COLUMN:
            return i18nc("@title:column", "File")
        if section == TAGS_COLUMN:
            return i18nc("@title:column", "Tags")
        return None

    # --- Files ---

    def paths(self) -> list[str]:
        """Return every file, sorted by path."""
        return list(self._paths)

    def path_at(self, row: int) -> str:
        """Return the file of a row."""
        return self._paths[row]

    def checked_paths(self) -> list[str]:
        """Return the checked files, sorted by path."""
        return [path for path in self._paths if self._checked[path]]

    def is_checked(self, path: str) -> bool:
        """Return whether a file is checked."""
        return self._checked.get(path, False)

    def tags(self, path: str) -> set[str]:
        """Return the known tags of a file."""
        return set(self._tags.get(path, ()))

    def add_files(self, files: dict[str, set[str]], checked: bool = True) -> int:
        """Add files to the list, keeping it sorted by path.

        Files already in the list are left as they are.

        Args:
            files: Each new file and its tags.
            checked: Whether the new files are checked.

        Returns:
            The number of files added.
        """
        added = 0
        for path, tags in files.items():
            if path in self._checked:
                continue
            key = _sort_key(path)
            row = bisect_left(self._keys, key)
            self.beginInsertRows(QModelIndex(), row, row)
            self._paths.insert(row, path)
            self._keys.insert(row, key)
            self._checked[path] = checked
            self._tags[path] = set(tags)
            self.endInsertRows()
            added += 1
        if added and checked:
            self.selection_changed.emit()
        return added

    def remove_rows(self, rows) -> int:
        """Remove files from the list.

        Args:
            rows (Iterable[int]): The rows to remove.

        Returns:
            The number of files removed.
        """
        rows = sorted({row for row in rows if 0 <= row < len(self._paths)},
                      reverse=True)
        checked_removed = False
        for row in rows:
            path = self._paths[row]
            checked_removed |= self._checked[path]
            self.beginRemoveRows(QModelIndex(), row, row)
            del self._paths[row]
            del self._keys[row]
            del self._checked[path]
            self._tags.pop(path, None)
            self.endRemoveRows()
        if checked_removed:
            self.selection_changed.emit()
        return len(rows)

    def set_tags(self, files: dict) -> None:
        """Update the tags of files of the list.

        Args:
            files (dict[str, Iterable[str]]): Each file and its tags; files
                not in the list are ignored.
        """
        for path, tags in files.items():
            if path not in self._checked:
                continue
            self._tags[path] = set(tags)
            row = self._paths.index(path)
            index = self.index(row, TAGS_COLUMN)
            self.dataChanged.emit(index, index, [Qt.DisplayRole])

    def reload_tags(self) -> None:
        """Read again the tags of every file from disk."""
        self.set_tags({path: read_tags(path) for path in self._paths})

    # --- Checks ---

    def set_checked(self, rows, checked: bool) -> None:
        """Check or uncheck some files.

        Args:
            rows (Iterable[int]): The rows of the files.
            checked: The new state.
        """
        self._change_checks({row: checked for row in rows})

    def toggle_rows(self, rows) -> None:
        """Invert the check of some files."""
        self._change_checks({row: not self._checked[self._paths[row]]
                             for row in rows})

    def check_all(self) -> None:
        """Check every file."""
        self.set_checked(range(len(self._paths)), True)

    def check_none(self) -> None:
        """Uncheck every file."""
        self.set_checked(range(len(self._paths)), False)

    def invert_checks(self) -> None:
        """Invert the check of every file."""
        self.toggle_rows(range(len(self._paths)))

    def _change_checks(self, states: dict[int, bool]) -> None:
        changed = [row for row, checked in states.items()
                   if 0 <= row < len(self._paths)
                   and self._checked[self._paths[row]] != checked]
        if not changed:
            return
        for row in changed:
            self._checked[self._paths[row]] = states[row]
        first = self.index(min(changed), CHECK_COLUMN)
        last = self.index(max(changed), CHECK_COLUMN)
        self.dataChanged.emit(first, last, [Qt.CheckStateRole])
        self.selection_changed.emit()
