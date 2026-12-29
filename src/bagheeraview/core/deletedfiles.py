"""
Cleanup of the data kept about deleted files.

Classes:
    DeletedFilesCleaner: Background thread removing that data.

Functions:
    find_names_left: Find the files that remain after deleting some paths.
"""
import collections
import logging
import os
import stat
import threading

from PySide6.QtCore import QThread

from .embeddingcache import forget_embeddings
from .utils import call_abandonable, check_paths, stop_thread

logger = logging.getLogger(__name__)


def find_names_left(paths, shown=()):
    """Find the files that remain after deleting some paths.

    A file is only deleted with the last of its names (hard links), and never
    with a symbolic link to it. What was decided about it, such as its ignored
    pairs, is still valid then. Call it before deleting the paths.

    Args:
        paths (Iterable[str]): The absolute paths to delete.
        shown (Iterable[tuple[str, int, int]]): The files where another name
            is looked for, with their device and inode. They are only read
            when a file remains.

    Returns:
        dict[str, str | None]: The paths whose file remains, to another name
        of it, or None when it is not known.
    """
    paths = set(paths)
    deleted = collections.Counter()  # (device, inode) -> names to delete
    links = []  # (path, (device, inode), names of the file, target)
    for path in paths:
        try:
            info, target = os.lstat(path), None
            if stat.S_ISLNK(info.st_mode):
                info, target = os.stat(path), os.path.realpath(path)
        except OSError:
            continue  # Not found, or a link to nothing.
        identity = (info.st_dev, info.st_ino)
        if target is None:
            deleted[identity] += 1
        if target is not None or info.st_nlink > 1:
            links.append((path, identity, info.st_nlink, target))
    left = {path: (identity, target) for path, identity, count, target in links
            if count > deleted[identity]}
    if not left:
        return {}
    wanted = {identity for identity, _target in left.values()}
    names = {}
    for path, device, inode in shown:
        # Nor the symbolic links to a deleted name.
        if (device, inode) in wanted and path not in paths and \
                os.path.realpath(path) not in paths:
            try:
                info = os.stat(path)
            except OSError:
                continue
            # The list may be older than the file.
            if (info.st_dev, info.st_ino) == (device, inode):
                names[device, inode] = path
    return {path: target if target and target not in paths
            else names.get(identity)
            for path, (identity, target) in left.items()}


class DeletedFilesCleaner(QThread):
    """Background thread removing the data kept about deleted files.

    The application removes most of the data of the files it deletes by
    itself, and only their similarity vectors are left to this thread. The
    files deleted by other programs are checked first: those that exist
    again (many programs replace a file to save it) and those in folders that
    are not available (e.g. an unmounted drive) keep their data. Their
    reference faces and ignored pairs, which cannot be calculated again, are
    always kept: the maintenance actions remove the faces.

    What is not removed because the thread is stopped is left to the
    maintenance actions too.
    """

    def __init__(self, cache, duplicate_cache, deleted, external, parent=None):
        """Initialize the thread.

        Args:
            cache (ThumbnailCache): The thumbnail cache.
            duplicate_cache (DuplicateCache | None): The duplicate cache.
            deleted (Iterable[str]): Files deleted by the application.
            external (Mapping[str, tuple | None]): Files deleted by other
                programs, with their identity (see ThumbnailCache.forget_files).
            parent (QObject | None): Parent object.
        """
        super().__init__(parent)
        self.setObjectName("DeletedFilesCleanerThread")
        self._cache = cache
        self._duplicate_cache = duplicate_cache
        self._deleted = set(deleted)
        self._external = dict(external)
        self._stop_event = threading.Event()

    def request_stop(self):
        """Ask the thread to stop, without waiting for it."""
        self._stop_event.set()

    def stop(self):
        """Stop the thread and wait for it, for a bounded time."""
        stop_thread(self)

    def run(self):
        """Remove the data of the files."""
        stopped = self._stop_event.is_set
        gone = set(self._deleted)
        try:
            if self._external:
                done, checked = call_abandonable(
                    lambda stop, progress: check_paths(
                        self._external, stop, progress, follow_symlinks=False,
                        devices={path: {identity[0]} for path, identity
                                 in self._external.items() if identity}),
                    stopped, name="DeletedFilesCheck")
                if not done or checked is None or stopped():
                    return
                files = {path: identity
                         for path, identity in self._external.items()
                         if checked.is_gone(path)}
                if files:
                    gone.update(files)
                    self._cache.forget_files(files)
                    if self._duplicate_cache:
                        self._duplicate_cache.forget_files(
                            files, keep_ignored=True)
            forget_embeddings(gone, stopped)
        except Exception:  # noqa: BLE001 - the maintenance removes it later
            logger.exception("Could not remove the data of deleted files")
