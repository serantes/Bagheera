"""
Background cleanup of the data kept about deleted files.

Classes:
    DeletedFilesCleaner: Background thread removing that data.
"""
import logging
import threading

from PySide6.QtCore import QThread

from .embeddingcache import forget_embeddings
from .utils import call_abandonable, check_paths, stop_thread

logger = logging.getLogger(__name__)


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
