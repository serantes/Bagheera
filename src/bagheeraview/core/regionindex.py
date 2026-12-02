"""
Region index for Bagheera.

Keeps, for the files of the current set, the MWG regions stored in their XMP
data. Reading XMP data is slow, so each file's region list is persisted in
the thumbnail LMDB environment and validated with the file's ``st_ctime``:
writing the regions keeps ``st_mtime`` (see utils.preserve_mtime) but always
changes ``st_ctime``.

Region writes made by the application are applied from the data written
(XmpManager notifies them), so the XMP data is never read back. External
changes are detected by the file system watcher, which asks for a reload.

The index can also cover every image of the library (see imagelibrary):
RegionLibraryScanner lists them, and the tags of the files with regions are
read with them, since those files are not in the current set.

Classes:
    RegionIndexLoader: Background thread reading region lists.
    RegionIndex: In-memory index with change notifications.
    RegionLibraryScanner: Background thread listing the library images.

Functions:
    read_file_regions: Regions of a file, from the store when valid.
"""
import collections
import logging
import os
import threading
import time

from PySide6.QtCore import (
    QMutex, QObject, QThread, QTimer, QWaitCondition, Signal, Slot)

from .imagelibrary import iter_library_images_background
from .metadatamanager import load_common_metadata
from .regionutils import (
    FileRegions, file_cache_key, regions_from_dicts, regions_from_json,
    regions_to_json)
from .utils import AbandonableWorker, stop_thread
from .xmpmanager import (
    XmpManager, add_regions_saved_listener, remove_regions_saved_listener)

logger = logging.getLogger(__name__)

# Number of files reported together by the loader, and the longest time a
# loaded file waits to be reported.
_LOADER_BATCH_SIZE = 64
_LOADER_BATCH_MS = 250
# Delay used to coalesce change notifications (a tag rename can touch
# thousands of files, one notification each).
_CHANGES_COALESCE_MS = 150
# Paths reported together by the library scanner, and the longest time a
# found path waits to be reported.
_SCANNER_BATCH_SIZE = 2000
_SCANNER_BATCH_MS = 300


def _read_direct(function, *args):
    return function(*args)


def _file_regions(path, st, regions, read=_read_direct):
    """Build the FileRegions of a file, with its tags when it has regions."""
    tags, rating = None, 0
    if regions:
        metadata = read(load_common_metadata, path)
        tags, rating = tuple(metadata.tags), metadata.rating
    return FileRegions(path, st.st_dev, st.st_ino, st.st_ctime, regions,
                       st.st_mtime, tags, rating)


def read_file_regions(path, store=None, force=False, *, _read=_read_direct):
    """Return the regions of a file, from the store when still valid.

    Args:
        path (str): The file path.
        store (ThumbnailCache | None): Object providing
            ``get_regions_record`` and ``set_regions_record``. When given, a
            valid stored list is used, and a list read from the XMP data is
            stored.
        force (bool): Read the XMP data even if the stored list looks valid
            (the file is known to have changed).

    Returns:
        FileRegions | None: The regions (with the file tags when there are
        regions), or ``None`` when the file cannot be accessed.
    """
    try:
        st = _read(os.stat, path)
    except OSError:
        return None
    file_key = file_cache_key(st.st_dev, st.st_ino)
    if store is not None and not force:
        record = store.get_regions_record(file_key)
        if record is not None and abs(record[0] - st.st_ctime) < 0.001:
            try:
                regions = regions_from_json(record[2])
            except ValueError:
                pass  # Corrupted entry: read the XMP data again.
            else:
                return _file_regions(path, st, regions, _read)

    regions = regions_from_dicts(_read(XmpManager.load_regions, path))
    file_regions = _file_regions(path, st, regions, _read)
    if store is not None:
        store.set_regions_record(st.st_dev, st.st_ino, st.st_ctime, path,
                                 regions_to_json(regions))
    return file_regions


class _ReadStopped(Exception):
    pass


class RegionIndexLoader(QThread):
    """Background thread that reads the region lists of files.

    Requests are processed in order; priority requests go first. Each
    result carries the token of the latest request of its path, so the
    caller can ignore results of superseded requests.

    Signals:
        loaded(list): A batch of ``(path, FileRegions | None, token)``
            tuples.
    """
    loaded = Signal(list)
    failed = Signal(str, int, str)

    def __init__(self, store, parent=None):
        """Initialize the loader.

        Args:
            store (ThumbnailCache | None): Region list store (see
                read_file_regions).
            parent (QObject | None): Parent object.
        """
        super().__init__(parent)
        self.setObjectName("RegionIndexLoaderThread")
        self._store = store
        self._queue = collections.deque()
        self._queued = set()
        self._forced = set()
        self._tokens = {}
        self._mutex = QMutex()
        self._condition = QWaitCondition()
        self._stop_flag = False
        self._stop_event = threading.Event()

    def request(self, paths, priority=False, force=False, token=0):
        """Queue paths to be read.

        Args:
            paths (Iterable[str]): The paths. Already queued paths are not
                added twice; with ``priority`` they are moved to the front.
            priority (bool): Read these paths before the others.
            force (bool): Read their XMP data even if the stored lists look
                valid.
            token (int): Token reported with the results of these paths.
        """
        paths = list(dict.fromkeys(paths))
        if not paths:
            return
        self._mutex.lock()
        try:
            for path in paths:
                self._tokens[path] = token
            if force:
                self._forced.update(paths)
            if priority:
                moved = [p for p in paths if p in self._queued]
                if moved:
                    moved_set = set(moved)
                    self._queue = collections.deque(
                        p for p in self._queue if p not in moved_set)
                self._queue.extendleft(reversed(paths))
                self._queued.update(paths)
            else:
                for path in paths:
                    if path not in self._queued:
                        self._queued.add(path)
                        self._queue.append(path)
            self._condition.wakeOne()
        finally:
            self._mutex.unlock()

    def cancel(self, paths=None):
        """Drop pending requests (all of them when ``paths`` is None)."""
        self._mutex.lock()
        try:
            if paths is None:
                self._queue.clear()
                self._queued.clear()
                self._forced.clear()
                self._tokens.clear()
            else:
                drop = set(paths)
                self._queue = collections.deque(
                    p for p in self._queue if p not in drop)
                self._queued -= drop
                self._forced -= drop
                for path in drop:
                    self._tokens.pop(path, None)
        finally:
            self._mutex.unlock()

    def pending_count(self):
        """Return the number of paths waiting to be read."""
        self._mutex.lock()
        try:
            return len(self._queue)
        finally:
            self._mutex.unlock()

    def request_stop(self):
        """Ask the thread to stop, without waiting for it."""
        self._mutex.lock()
        self._stop_flag = True
        self._stop_event.set()
        self._queue.clear()
        self._queued.clear()
        self._condition.wakeAll()
        self._mutex.unlock()

    def stop(self):
        """Stop the thread and wait for it, for a bounded time."""
        stop_thread(self)

    def run(self):
        """Read queued paths and report them in batches."""
        self.setPriority(QThread.LowPriority)
        batch = []
        batch_started = None
        io_worker = None
        while True:
            self._mutex.lock()
            if self._stop_flag:
                self._mutex.unlock()
                break
            if not self._queue:
                if io_worker is not None:
                    io_worker.close()
                    io_worker = None
                if batch:
                    self._mutex.unlock()
                    self.loaded.emit(batch)
                    batch, batch_started = [], None
                    continue
                self._condition.wait(self._mutex)
                self._mutex.unlock()
                continue
            path = self._queue.popleft()
            force = path in self._forced
            self._forced.discard(path)
            token = self._tokens.pop(path, 0)
            # A request made while the path is being read queues it again.
            self._queued.discard(path)
            self._mutex.unlock()

            try:
                if io_worker is None:
                    io_worker = AbandonableWorker("RegionIndexRead")

                def read(function, *args):
                    completed, result = io_worker.call(
                        function, args, self._stop_event.is_set)
                    if not completed:
                        raise _ReadStopped
                    return result

                file_regions = read_file_regions(
                    path, self._store, force, _read=read)
            except _ReadStopped:
                break
            except Exception as error:
                logger.exception("Error reading the regions of %s", path)
                self.failed.emit(path, token, str(error))
                continue

            batch.append((path, file_regions, token))
            if batch_started is None:
                batch_started = _monotonic_ms()
            if len(batch) >= _LOADER_BATCH_SIZE or \
                    _monotonic_ms() - batch_started >= _LOADER_BATCH_MS:
                self.loaded.emit(batch)
                batch, batch_started = [], None
        if io_worker is not None:
            io_worker.close()
        if batch:
            self.loaded.emit(batch)


def _monotonic_ms():
    return time.monotonic() * 1000.0


class _SaveBridge(QObject):
    """Delivers XmpManager notifications from any thread to the GUI thread."""
    saved = Signal(str, list)

    def on_regions_saved(self, path, regions):
        """Listener registered in XmpManager (may run in a worker thread)."""
        self.saved.emit(path, regions)


class RegionIndex(QObject):
    """Index of the regions of the files in the current set or the library.

    The index only stores what the XMP data says (types, short names and
    geometries). Full tags are resolved by its users against the current
    tags of each file.

    Signals:
        files_changed(list): Paths whose regions changed, were loaded, or
            whose tags changed (their regions may resolve differently).
            Notifications are coalesced.
        progress_changed(int, int): ``(pending, requested)`` while files are
            being read; ``(0, 0)`` when the loader is idle.
    """
    files_changed = Signal(list)
    progress_changed = Signal(int, int)
    read_failed = Signal(str, str)

    def __init__(self, store, parent=None, start_loader=True):
        """Initialize the index.

        Args:
            store (ThumbnailCache | None): Region list store.
            parent (QObject | None): Parent object.
            start_loader (bool): Allow starting the loader thread (tests
                may disable it and feed the index directly). The thread
                starts with the first read request, so an unused index
                never runs a thread.
        """
        super().__init__(parent)
        self._store = store
        self._files = {}
        self._requested = set()
        self._expected = {}  # path -> token of its latest read request
        self._next_token = 0
        self._requested_total = 0
        self._changed = set()
        self._stopped = False

        self._loader = RegionIndexLoader(store, self)
        self._loader.loaded.connect(self._on_loaded)
        self._loader.failed.connect(self._on_read_failed)
        self._can_start_loader = start_loader

        self._changes_timer = QTimer(self)
        self._changes_timer.setSingleShot(True)
        self._changes_timer.setInterval(_CHANGES_COALESCE_MS)
        self._changes_timer.timeout.connect(self._emit_changes)

        self._bridge = _SaveBridge(self)
        self._bridge.saved.connect(self.update_from_save)
        add_regions_saved_listener(self._bridge.on_regions_saved)

    # --- Queries ---

    def get(self, path):
        """Return the indexed regions of a path, or None when not read yet."""
        return self._files.get(path)

    def is_loaded(self, path):
        """Return whether the regions of a path are in the index."""
        return path in self._files

    def item_data(self, path):
        """Return ``(mtime, tags, rating)`` read with the regions of a path.

        Only known for files with regions; used for files that are not in
        the current set.
        """
        file_regions = self._files.get(path)
        return file_regions.item_data() if file_regions is not None else None

    def is_loading(self):
        """Return whether files are waiting to be read."""
        return bool(self._requested)

    def progress(self):
        """Return ``(pending, requested)`` of the current reading run."""
        return len(self._requested), self._requested_total

    # --- Loading ---

    def ensure(self, paths, priority_paths=(), force=False, refresh=False):
        """Read the regions of the paths that are not in the index yet.

        Args:
            paths (Iterable[str]): Paths that must be indexed.
            priority_paths (Iterable[str]): Paths to read first.
            force (bool): Read the XMP data of the priority paths even if
                their stored lists look valid.
            refresh (bool): Also check the indexed ``paths`` again (files
                not followed by the file system watcher). They keep their
                entries until read, and only the changed ones are reported.
        """
        if self._stopped:
            return
        missing = [p for p in paths
                   if (refresh or p not in self._files) and
                   p not in self._requested]
        priority = [p for p in priority_paths if p not in self._files]
        if not missing and not priority:
            return
        if not self._requested:
            self._requested_total = 0
        new_paths = set(missing) | (set(priority) - self._requested)
        self._requested.update(new_paths)
        self._requested_total += len(new_paths)
        self._next_token += 1
        token = self._next_token
        for path in set(missing) | set(priority):
            self._expected[path] = token
        if priority:
            self._loader.request(priority, priority=True, force=force,
                                 token=token)
        if missing:
            self._loader.request(missing, token=token)
        if self._can_start_loader and not self._loader.isRunning():
            self._loader.start()
        self.progress_changed.emit(len(self._requested),
                                   self._requested_total)

    def cancel_pending(self, keep=()):
        """Drop pending reads of paths that are not in ``keep``."""
        keep = set(keep)
        drop = [p for p in self._requested if p not in keep]
        if not drop:
            return
        self._loader.cancel(drop)
        self._requested.difference_update(drop)
        for path in drop:
            self._expected.pop(path, None)
        if not self._requested:
            self._requested_total = 0
        self.progress_changed.emit(len(self._requested),
                                   self._requested_total)

    @Slot(list)
    def _on_loaded(self, batch):
        if self._stopped:
            return
        for path, file_regions, token in batch:
            if path not in self._requested or \
                    self._expected.get(path) != token:
                continue  # Cancelled, or a newer request is pending.
            self._requested.discard(path)
            self._expected.pop(path, None)
            # An unreadable file is indexed without regions, so it is not
            # requested again and again.
            file_regions = file_regions or FileRegions(path, 0, 0, 0.0)
            if self._files.get(path) != file_regions:
                self._files[path] = file_regions
                self._changed.add(path)
        if not self._requested:
            self._requested_total = 0
        self.progress_changed.emit(len(self._requested),
                                   self._requested_total)
        self._changes_timer.start()

    @Slot(str, int, str)
    def _on_read_failed(self, path, token, error):
        if self._stopped or self._expected.get(path) != token:
            return
        self._requested.discard(path)
        self._expected.pop(path, None)
        if not self._requested:
            self._requested_total = 0
        self.progress_changed.emit(len(self._requested), self._requested_total)
        self.read_failed.emit(path, error)

    # --- Changes ---

    @Slot(str, list)
    def update_from_save(self, path, regions):
        """Apply regions just written to a file by the application.

        Args:
            path (str): The file path.
            regions (list[dict]): The regions written.
        """
        if self._stopped:
            return
        path = os.path.abspath(path)
        try:
            st = os.stat(path)
        except OSError:
            self.forget([path])
            return
        parsed = regions_from_dicts(regions)
        if self._store is not None:
            self._store.set_regions_record(st.st_dev, st.st_ino, st.st_ctime,
                                           path, regions_to_json(parsed))
        if path not in self._files and path not in self._requested:
            # Not followed (e.g. one of the files of a tag rename): the
            # stored list is enough, its tags are read if it is requested.
            return
        self._files[path] = _file_regions(path, st, parsed)
        if path in self._requested:
            self._requested.discard(path)
            self._expected.pop(path, None)
            self._loader.cancel([path])
        self._mark_changed([path])

    def invalidate(self, path):
        """Read the regions of a file again (it changed outside the app)."""
        path = os.path.abspath(path)
        if path not in self._files and path not in self._requested:
            return
        self._files.pop(path, None)
        self._requested.discard(path)
        self._expected.pop(path, None)
        self.ensure([path], priority_paths=[path], force=True)

    def tags_changed(self, paths):
        """Report that the tags of some files changed.

        Their regions keep their short names but may resolve to other tags.
        The tags kept with the regions are read again.
        """
        paths = [p for p in paths if p in self._files]
        for path in paths:
            file_regions = self._files[path]
            try:
                st = os.stat(path)
            except OSError:
                continue
            if (st.st_dev, st.st_ino) != (file_regions.dev,
                                          file_regions.inode):
                continue
            stamp_changed = abs(st.st_ctime - file_regions.stamp) >= 0.001
            if not stamp_changed and not file_regions.regions:
                continue
            self._files[path] = file_regions = _file_regions(
                path, st, file_regions.regions)
            # Writing the tags changed st_ctime: refresh the stored stamp so
            # the region list is not read again from the XMP data.
            if stamp_changed and self._store is not None:
                self._store.set_regions_record(
                    st.st_dev, st.st_ino, st.st_ctime, path,
                    regions_to_json(file_regions.regions))
        if paths:
            self._mark_changed(paths)

    def forget(self, paths):
        """Drop files that left the application (deleted or replaced)."""
        paths = [os.path.abspath(p) for p in paths]
        self._loader.cancel(paths)
        known = []
        for path in paths:
            self._requested.discard(path)
            self._expected.pop(path, None)
            if self._files.pop(path, None) is not None:
                known.append(path)
        if known:
            self._mark_changed(known)

    def rename(self, old_path, new_path):
        """Follow a file that was moved or renamed."""
        old_path = os.path.abspath(old_path)
        new_path = os.path.abspath(new_path)
        file_regions = self._files.pop(old_path, None)
        if file_regions is None:
            return
        try:
            st = os.stat(new_path)
            same_file = (st.st_dev, st.st_ino) == \
                (file_regions.dev, file_regions.inode)
        except OSError:
            same_file = False
        if same_file:
            self._files[new_path] = file_regions.with_path(new_path)
        else:
            self.ensure([new_path], priority_paths=[new_path])
        self._mark_changed([old_path, new_path])

    def clear(self):
        """Forget every indexed file (they are read again when needed)."""
        self._loader.cancel()
        self._files.clear()
        self._requested.clear()
        self._expected.clear()
        self._requested_total = 0
        self.progress_changed.emit(0, 0)

    def _mark_changed(self, paths):
        self._changed.update(paths)
        self._changes_timer.start()

    @Slot()
    def _emit_changes(self):
        if not self._changed or self._stopped:
            return
        paths = list(self._changed)
        self._changed.clear()
        self.files_changed.emit(paths)

    def flush(self):
        """Emit pending change notifications now (used by tests)."""
        self._changes_timer.stop()
        self._emit_changes()

    def stop(self):
        """Stop the loader thread and the notifications."""
        if self._stopped:
            return
        self._stopped = True
        self._changes_timer.stop()
        remove_regions_saved_listener(self._bridge.on_regions_saved)
        if self._loader.isRunning():
            self._loader.stop()


class RegionLibraryScanner(QThread):
    """Background thread listing the images of the library folders.

    One scanner is used per scan. Its generation number is reported with
    its results, so the results of an abandoned scan can be ignored.

    Signals:
        paths_found(list, int): A batch of image paths and the generation.
        scan_finished(int, int): The generation and the number of images.
    """
    paths_found = Signal(list, int)
    scan_finished = Signal(int, int)
    scan_failed = Signal(int, str)

    def __init__(self, settings, generation, parent=None):
        """Initialize the scanner (call start() to run it).

        Args:
            settings (tuple): Value returned by
                imagelibrary.library_settings.
            generation (int): Number reported with the results.
            parent (QObject | None): Parent object.
        """
        super().__init__(parent)
        self.setObjectName("RegionLibraryScannerThread")
        self._settings = settings
        self._generation = generation
        self._abort = False

    def abort(self):
        """Ask the scan to stop, without waiting for it.

        The thread ends within a fraction of a second, even while a folder
        of a slow mount is being listed (see
        imagelibrary.iter_library_images_background).
        """
        self._abort = True

    def cancel(self):
        """Stop the scan and wait for it, for a bounded time (application
        shutdown, tests)."""
        stop_thread(self, request_stop=self.abort)

    def run(self):
        """Walk the library folders and report the images in batches."""
        self.setPriority(QThread.LowPriority)
        generation = self._generation
        batch = []
        total = 0
        started = _monotonic_ms()
        try:
            for path in iter_library_images_background(
                    self._settings, lambda: self._abort):
                batch.append(path)
                if len(batch) >= _SCANNER_BATCH_SIZE or \
                        _monotonic_ms() - started >= _SCANNER_BATCH_MS:
                    total += len(batch)
                    self.paths_found.emit(batch, generation)
                    batch, started = [], _monotonic_ms()
        except Exception as error:
            logger.exception("Error listing the library images")
            if not self._abort:
                self.scan_failed.emit(generation, str(error))
            return
        if self._abort:
            return
        if batch:
            total += len(batch)
            self.paths_found.emit(batch, generation)
        self.scan_finished.emit(generation, total)
