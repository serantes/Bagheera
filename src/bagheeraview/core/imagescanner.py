"""
Image Scanner Module for Bagheera Image Viewer.

This module handles asynchronous image discovery, thumbnail generation, and
persistent caching. It ensures the main application UI remains responsive by
offloading file I/O and image processing to background threads.

Key Features:
    - Asynchronous Scanning: Directory traversal and image loading in separate
    threads.
    - Two-Tier Caching:
        - In-Memory: LRU-based cache with safe concurrent access.
        - Disk: Persistent storage using LMDB (Lightning Memory-Mapped
          Database).
    - Incremental Loading: Batched image processing for memory efficiency.
    - Cache Maintenance: Automatic cleanup of invalid entries and size
      enforcement.
    - Improved Synchronization: Context managers, proper mutex handling, no
      deadlocks.
    - Better Path Handling: Uses pathlib for robust path operations.
    - Enhanced Error Handling: Detailed logging and recovery mechanisms.
"""
import os
import logging
import random
import re
import shlex
import shutil
import struct
import subprocess
import sys
import threading
import time
import argparse
import collections
import fcntl
import heapq
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from contextlib import contextmanager, nullcontext
import lmdb
from PIL import Image
from PySide6.QtCore import (
    QObject, QThread, Signal, QMutex, QReadWriteLock, QSize, QSemaphore,
    QWaitCondition, QByteArray, QBuffer, QIODevice, Qt, QTimer, QRunnable,
    QThreadPool, QUrl
)
from PySide6.QtGui import QImage, QImageReader, QImageIOHandler, QIcon, QTransform

from .constants import (
    APP_CONFIG, CACHE_PATH, CACHE_MAX_SIZE, CACHE_MAX_RAM_BYTES,
    APP_DATA_DIR, MIN_FREE_RAM_PERCENT, DISK_CACHE_MAX_BYTES,
    HAVE_BAGHEERASEARCH_LIB, IMAGE_EXTENSIONS, RAW_IMAGE_EXTENSIONS,
    SCANNER_SETTINGS_DEFAULTS, SEARCH_CMD, THUMBNAIL_SIZES,
    METADATA_DB_NAME, DIRECTORY_DB_NAME, REGIONS_DB_NAME, REGION_CROPS_DB_NAME,
    CACHE_WRITE_REGIONS_MARKER, CACHE_WRITE_REGION_CROP_MARKER,
    CACHE_FORGET_FILES_MARKER
)
from .embeddingcache import is_encodable
from .i18n import i18nc

from .imageviewer import ImageViewer
from bagheerainfo.gui.aliasui import stored_alias_index
from .metadatamanager import load_common_metadata
from .utils import (
    call_abandonable, check_paths, linger, start_abandonable, stop_thread,
    wait_for_thread)

if HAVE_BAGHEERASEARCH_LIB:
    from bagheerasearch.core.app import build_search_request, parse_search_arguments
    from bagheerasearch.core.search_lib.search import BagheeraSearcher
    from bagheerasearch.tools.entity_tools import entity_loaders

try:
    import exiv2
except ImportError:
    exiv2 = None

# Set up logging for better debugging
logger = logging.getLogger(__name__)

# Result structure for thumbnail retrieval to ensure API stability
ThumbnailResult = collections.namedtuple(
    'ThumbnailResult', ['image', 'mtime', 'tier'])
EMPTY_THUMBNAIL = ThumbnailResult(None, 0, 0)
THUMBNAIL_CACHE_HEADER = b"PTH\x01"
LEGACY_THUMBNAIL_CACHE_HEADER = b"PTH\0"
ORIENTATION_SENSITIVE_EXTENSIONS = RAW_IMAGE_EXTENSIONS | {".png", ".webp"}


_THUMBNAIL_PNG_QUALITY = 80  # see ThumbnailCache._image_to_bytes
_THUMBNAIL_JPEG_QUALITY = 95
# Formats of the opaque images with 8 bits for each channel, the ones stored
# as JPEG: the Pillow mode and the raw mode of their bytes (little-endian).
_JPEG_FORMATS = {
    QImage.Format.Format_RGB32: ("RGB", "BGRX"),
    QImage.Format.Format_RGB888: ("RGB", "RGB"),
    QImage.Format.Format_BGR888: ("RGB", "BGR"),
    QImage.Format.Format_Grayscale8: ("L", "L"),
}
# Minimum seconds between two system memory pressure checks of the cache.
_MEMORY_CHECK_INTERVAL = 0.5
# Share of the disk cache in use at which images are discarded, the share
# discarded each time, and how many go in each transaction.
_DISK_CACHE_HIGH = 0.95
_DISK_CACHE_FREED = 0.05
_DISCARDED_RUN = 64


class SearchArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


_SEARCH_OPTIONS_WITH_VALUES = {
    "-d", "--directory", "-l", "--limit", "-o", "--offset",
    "-s", "--sort", "-t", "--type", "--day", "--month", "--year",
}


def uses_bagheera_engine():
    """Whether the searches use Bagheera Search, not the baloosearch command,
    which has no HAVING nor SUBQUERY."""
    engine = APP_CONFIG.get("search_engine", "Bagheera")
    return HAVE_BAGHEERASEARCH_LIB and (engine == "Bagheera" or not SEARCH_CMD)


def split_search_query(query):
    """Split shell-style options while retaining quotes within expressions."""
    lexer = shlex.shlex(str(query), posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    arguments = []
    start = 0
    expects_value = False
    while True:
        token = lexer.get_token()
        if token is None:
            break
        end = lexer.instream.tell()
        raw = str(query)[start:end].strip()
        start = end
        if not expects_value and not token.startswith("-") and raw[:1] not in ("'", '"'):
            marker = "\0"
            while marker in raw:
                marker += "\0"
            quoted = []
            quote_chars = []
            quote = None
            escaped = False
            for char in raw:
                if escaped:
                    quoted.append(char)
                    escaped = False
                elif char == "\\" and quote != "'":
                    quoted.append(char)
                    escaped = True
                elif quote and char == quote:
                    quoted.extend((char, marker))
                    quote_chars.append(char)
                    quote = None
                elif not quote and char in ("'", '"'):
                    quoted.extend((marker, char))
                    quote_chars.append(char)
                    quote = char
                else:
                    quoted.append(char)
            if marker in "".join(quoted):
                parts = shlex.split("".join(quoted))[0].split(marker)
                token = parts[0]
                for char, part in zip(quote_chars, parts[1:]):
                    token += char + part
        arguments.append(token)
        expects_value = not expects_value and token in _SEARCH_OPTIONS_WITH_VALUES
    return arguments


# A quoted text: in double quotes, or in single quotes where a value starts
# ("artist=O'Brien" has none), as bagheerasearch reads them.
_QUOTED_TEXT = re.compile(r"""("[^"]*"|(?<![^=!:<>(])'[^']*')""")


def _phrase(match):
    words = match.group(0)[1:-1].replace('"', " ").split()
    if not words:
        return match.group(0)
    return '"' + "_".join(words) + '"'


def baloo_search_arguments(query):
    """Split a query for the baloosearch command, keeping its phrases.

    Baloo finds a text in double quotes as a phrase, and words joined by
    "_" too, but knows no single quotes, and baloosearch joins its
    arguments with spaces: 'tags:"Science Fiction"' split as a shell does
    would reach it as tags:Science Fiction, two words anywhere, and
    type:'Image' finds nothing. A quoted text is passed in double quotes with
    its words joined by "_", as bagheerasearch's baloo_phrases does.
    """
    arguments = []
    expects_value = False
    for token in split_search_query(query):
        if not expects_value and not token.startswith("-"):
            token = _QUOTED_TEXT.sub(_phrase, token)
            # A whole quoted word: split_search_query dropped its quotes.
            if len(token.split()) > 1:
                token = '"' + "_".join(token.split()) + '"'
        arguments.append(token)
        expects_value = not expects_value and token in _SEARCH_OPTIONS_WITH_VALUES
    return arguments


class ThreadPoolManager:
    """Manages a global QThreadPool to dynamically adjust thread count."""
    def __init__(self):
        self.pool = QThreadPool()
        self.default_thread_count = APP_CONFIG.get(
            "generation_threads",
            SCANNER_SETTINGS_DEFAULTS.get("generation_threads", 4)
        )
        self.pool.setMaxThreadCount(self.default_thread_count)
        self.is_user_active = False
        logger.info(f"ThreadPoolManager initialized with "
                    f"{self.default_thread_count} threads.")

    def get_pool(self):
        """Returns the managed QThreadPool instance."""
        return self.pool

    def set_user_active(self, active):
        """
        Adjusts thread count based on user activity.

        Args:
            active (bool): True if the user is interacting with the UI.
        """
        if active == self.is_user_active:
            return
        self.is_user_active = active
        if active:
            # User is active, reduce threads to 1 to prioritize UI
            # responsiveness.
            self.pool.setMaxThreadCount(1)
            logger.debug("User is active, reducing thread pool to 1.")
        else:
            # User is idle, restore to default thread count.
            self.pool.setMaxThreadCount(self.default_thread_count)
            logger.debug(f"User is idle, restoring thread pool to "
                         f"{self.default_thread_count}.")

    def update_default_thread_count(self):
        """Updates the default thread count from application settings."""
        self.default_thread_count = APP_CONFIG.get(
            "generation_threads",
            SCANNER_SETTINGS_DEFAULTS.get("generation_threads", 4)
        )
        # Only apply if not in a user-active (low-thread) state.
        if not self.is_user_active:
            self.pool.setMaxThreadCount(self.default_thread_count)
        logger.info(f"Default thread count updated to "
                    f"{self.default_thread_count}.")


def _open_scan_image(path, should_stop):
    """Open and stat an image without retaining the scanner on blocked I/O."""

    def open_image(_stopped, _progress):
        fd = os.open(path, os.O_RDONLY)
        try:
            return fd, os.fstat(fd)
        except BaseException:
            os.close(fd)
            raise

    def close_unclaimed(opened):
        os.close(opened[0])

    completed, opened = call_abandonable(
        open_image, should_stop, name="ScannerImageOpen",
        wait_for_slot=True, discard=close_unclaimed)
    return opened if completed else None


# How long a worker waits for the file opened ahead for it before opening
# the file by itself (the opener may be blocked on another file).
_OPENED_AHEAD_WAIT_SECONDS = 0.5
_OPENER_POLL_SECONDS = 0.05
_OPEN_AHEAD_MIN_DEPTH = 64
# The same when the scanner reads the cached metadata by itself, and the
# largest chunk it reads then (see ImageScanner._read_cached). The files of
# the window are open: the depth must stay well below the usual limit of
# 1024 descriptors.
_OPEN_AHEAD_BULK_DEPTH = 192
_BULK_CHUNK_MAX = 64


class _OpenAhead:
    """Open and stat the images of a scan ahead of their workers.

    Handing each open to a daemon thread (see _open_scan_image) costs two
    thread switches per image, a sixth of a scan of cached thumbnails. One
    daemon thread opens the files instead, a window ahead of the scan
    position, so a worker finds its file already open. A worker whose file
    is out of the window, or not ready in time, opens it by itself; after
    such a wait the others stop waiting until the opener makes progress, so
    a blocked file does not stall the scan.

    Each descriptor belongs to the opener until a worker takes it. Those
    left behind by the scan (files processed first by priority) are closed
    by release_before(), the rest by close(); the daemon thread closes the
    files it opens after close().
    """

    def __init__(self, files, first, depth):
        """
        Args:
            files (list[str]): The scan's file list, read only by the
                thread calling advance().
            first (int): Index of the first file to open.
            depth (int): How many files of the list to open ahead of the
                scan position.
        """
        self._files = files
        self._depth = depth
        self._limit = first  # Files before it were put in the window.
        self._released = first  # Files before it are no longer waited for.
        self._ready = threading.Condition()
        self._queue = collections.deque()  # (index, path) still to open
        self._expected = {}  # path -> index, in the window and not taken
        self._opened = {}  # path -> (fd, stat_result) or OSError
        self._running = False
        self._closed = False
        self._stalled = False

    def _open_all(self):
        while True:
            with self._ready:
                if self._closed or not self._queue:
                    self._running = False
                    return
                index, path = self._queue.popleft()
                if index < self._released:
                    continue  # Processed already.
            try:
                fd = os.open(path, os.O_RDONLY)
                try:
                    result = (fd, os.fstat(fd))
                except BaseException:
                    os.close(fd)
                    raise
            except OSError as error:
                result = error
            with self._ready:
                keep = (not self._closed and self._expected.get(path) == index
                        and path not in self._opened)
                if keep:
                    self._opened[path] = result
                    self._stalled = False
                    self._ready.notify_all()
            if not keep and isinstance(result, tuple):
                _close_quietly(result[0], path)

    def advance(self, front):
        """Open the images up to ``depth`` files beyond index ``front``."""
        limit = min(front + self._depth, len(self._files))
        with self._ready:
            if self._closed or limit <= self._limit:
                return
            for index in range(self._limit, limit):
                path = self._files[index]
                if os.path.splitext(path)[1].lower() in IMAGE_EXTENSIONS \
                        and path not in self._expected:
                    self._expected[path] = index
                    self._queue.append((index, path))
            self._limit = limit
            if self._running or not self._queue:
                return
            self._running = True
        if not start_abandonable(self._open_all, "ScannerOpenAhead"):
            with self._ready:
                # No slot: the workers open their files by themselves.
                self._running = False
                self._queue.clear()
                self._expected.clear()

    def release_before(self, index):
        """Close the files before ``index`` that no worker took."""
        with self._ready:
            self._released = max(self._released, index)
            stale = [path for path, position in self._expected.items()
                     if position < index]
            closing = []
            for path in stale:
                del self._expected[path]
                result = self._opened.pop(path, None)
                if isinstance(result, tuple):
                    closing.append((path, result[0]))
        for path, fd in closing:
            _close_quietly(fd, path)

    def take(self, path, should_stop):
        """Return the file opened for a worker, waiting for it briefly.

        Returns:
            tuple | None: ``(fd, stat_result)``, now owned by the caller, or
            None when the worker must open the file by itself.

        Raises:
            OSError: The error found opening the file.
        """
        deadline = time.monotonic() + _OPENED_AHEAD_WAIT_SECONDS
        with self._ready:
            if path not in self._expected:
                return None
            while path not in self._opened:
                remaining = deadline - time.monotonic()
                if (self._closed or self._stalled or not self._running
                        or path not in self._expected or should_stop()):
                    return None
                if remaining <= 0:
                    self._stalled = True
                    return None
                self._ready.wait(min(remaining, _OPENER_POLL_SECONDS))
            del self._expected[path]
            result = self._opened.pop(path)
        if isinstance(result, OSError):
            raise result
        return result

    def peek(self, paths, should_stop):
        """Return what is known of some files, leaving them in the window.

        It waits for those still being opened, as take() does: briefly, and
        not at all after a blocked file. The files can still be taken by a
        worker, or closed with drop().

        Args:
            paths (list[str]): The files.
            should_stop (Callable[[], bool]): Whether to stop waiting.

        Returns:
            dict[str, os.stat_result | OSError]: The state, or the error
            found opening it, of each file that is ready.
        """
        deadline = time.monotonic() + _OPENED_AHEAD_WAIT_SECONDS
        with self._ready:
            while True:
                ready = {path: self._opened[path] for path in paths
                         if path in self._opened}
                if (self._closed or self._stalled or not self._running
                        or all(path in ready or path not in self._expected
                               for path in paths)
                        or should_stop()):
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._stalled = True
                    break
                self._ready.wait(min(remaining, _OPENER_POLL_SECONDS))
        return {path: result if isinstance(result, OSError) else result[1]
                for path, result in ready.items()}

    def drop(self, paths):
        """Close files of the window that need no worker."""
        closing = []
        with self._ready:
            for path in paths:
                self._expected.pop(path, None)
                result = self._opened.pop(path, None)
                if isinstance(result, tuple):
                    closing.append((path, result[0]))
        for path, fd in closing:
            _close_quietly(fd, path)

    def close(self):
        """Close the files no worker took; later ones are closed when opened."""
        with self._ready:
            self._closed = True
            leftover = list(self._opened.items())
            self._opened.clear()
            self._expected.clear()
            self._queue.clear()
            self._ready.notify_all()
        for path, result in leftover:
            if isinstance(result, tuple):
                _close_quietly(result[0], path)


def _close_quietly(fd, path):
    try:
        os.close(fd)
    except OSError:
        logger.exception("Could not close the unused image read of %s", path)


class ScannerWorker(QRunnable):
    """
    Worker to process a single image in a thread pool.
    Handles thumbnail retrieval/generation and metadata loading.
    """
    def __init__(self, cache, path, target_sizes=None, load_metadata=True,  # Line 102
                 signal_emitter=None, semaphore=None, force_thumbnail_refresh=False,
                 opened_ahead=None):
        super().__init__()
        # _OpenAhead that may have opened this worker's file.
        self.opened_ahead = opened_ahead
        self.cache = cache
        self.path = path
        self.target_sizes = target_sizes
        self.load_metadata_flag = load_metadata
        self.emitter = signal_emitter
        self.semaphore = semaphore
        self.force_thumbnail_refresh = force_thumbnail_refresh
        self._is_cancelled = False
        self.thumbnail_generated = False
        self.done = False  # set just before the semaphore is released
        # Result will be (path, thumb, mtime, tags, rating, inode, dev) or None
        self.result = None

    def shutdown(self):
        """Marks the worker as cancelled."""
        self._is_cancelled = True

    def run(self):
        from .constants import SCANNER_GENERATE_SIZES

        sizes_to_check = self.target_sizes if self.target_sizes is not None \
            else SCANNER_GENERATE_SIZES

        fd = None
        try:
            if self._is_cancelled:
                return

            # Optimize: Open file once to reuse FD for stat and xattrs
            opened = None
            if self.opened_ahead is not None:
                opened = self.opened_ahead.take(
                    self.path, lambda: self._is_cancelled)
                if self._is_cancelled:
                    if opened is not None:
                        _close_quietly(opened[0], self.path)
                    return
            if opened is None:
                opened = _open_scan_image(self.path, lambda: self._is_cancelled)
            if opened is None:
                return
            fd, stat_res = opened
            if self._is_cancelled:
                return
            curr_mtime = stat_res.st_mtime
            curr_inode = stat_res.st_ino
            curr_dev = stat_res.st_dev

            tags, rating = [], 0

            # Attempt to get metadata from cache first to avoid xattr reads
            # Metadata lives in xattrs, whose writes change ctime but not
            # mtime, so the metadata cache is validated by ctime.
            curr_ctime = stat_res.st_ctime
            cached_tags, cached_rating, _ = self.cache.get_metadata(
                curr_dev, curr_inode, curr_ctime
            )
            metadata_cached = cached_tags is not None
            if metadata_cached:
                tags, rating = cached_tags, cached_rating

            smallest_thumb_for_signal = None
            min_size = min(sizes_to_check) if sizes_to_check else 0

            # Ensure required thumbnails exist. A forced refresh invalidates
            # every tier, so do it once and not per size: otherwise each size
            # would wipe the thumbnails just generated for the previous ones.
            force_refresh = self.force_thumbnail_refresh
            for size in sizes_to_check:
                if self._is_cancelled:
                    return

                # Check if a valid thumbnail for this size exists
                res = self.cache.get_thumbnail(
                    self.path, size, curr_mtime=curr_mtime,
                    inode=curr_inode, device_id=curr_dev,
                    force_refresh=force_refresh)
                force_refresh = False
                if not res.image or res.mtime != curr_mtime or res.tier != size:
                    # Use generation lock to prevent multiple threads generating
                    with self.cache.generation_lock(
                            self.path, size, curr_mtime,
                            curr_inode, curr_dev) as should_gen:
                        if self._is_cancelled:
                            return

                        if should_gen:
                            # I am the owner, I generate the thumbnail
                            new_thumb = generate_thumbnail(self.path, size)
                            if self._is_cancelled:
                                return
                            if new_thumb and not new_thumb.isNull():
                                self.thumbnail_generated = True
                                self.cache.set_thumbnail(
                                    self.path, new_thumb, curr_mtime, size,
                                    inode=curr_inode, device_id=curr_dev, block=True)
                                if size == min_size:
                                    smallest_thumb_for_signal = new_thumb
                        else:
                            # Another thread generated it, re-fetch
                            if size == min_size:
                                re_res = self.cache.get_thumbnail(
                                    self.path, size, curr_mtime=curr_mtime,
                                    inode=curr_inode, device_id=curr_dev,
                                    async_load=False,
                                    force_refresh=self.force_thumbnail_refresh)
                                smallest_thumb_for_signal = re_res.image
                elif size == min_size:
                    # valid thumb exists, use it for signal
                    smallest_thumb_for_signal = res.image

            if not metadata_cached and self.load_metadata_flag:
                res_meta = load_common_metadata(fd)
                tags, rating = res_meta.tags, res_meta.rating
                # Update metadata cache for fast future rescans
                self.cache.set_metadata(curr_dev, curr_inode, curr_ctime,
                                        tags, rating, self.path)

            self.result = (self.path, smallest_thumb_for_signal,
                           curr_mtime, tags, rating, curr_inode, curr_dev)
        except (FileNotFoundError, PermissionError) as e:
            logger.debug(f"Skipping {self.path} due to access issue: {e}")
            self.result = None
        except Exception as e:
            logger.warning(f"Unexpected error processing image {self.path}: {e}")
            self.result = None
        finally:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            if self.emitter:
                self.emitter.emit_progress()
            self.done = True
            if self.semaphore:
                self.semaphore.release()


class _ScannedFile:
    """The result of a file that needed no worker (see ScannerWorker)."""

    __slots__ = ("path", "result")

    def __init__(self, path, result):
        self.path = path
        self.result = result


# How long the scanners wait for a worker before checking for a stop
# request, and how many of those waits a stopped scanner grants its workers
# before it stops waiting for them.
_WORKER_POLL_MS = 100
_STOP_GRACE_POLLS = 5

# Workers still running when their scanner stopped waiting for them: reading
# a file on a slow or disconnected mount can take minutes, and the interface
# waits for the scanner when it stops it. The workers are not auto-deleted
# (their results are read after they finish), so they are referenced here
# until they finish, or Python would delete them while the pool runs them.
_abandoned_workers = set()
_abandoned_workers_lock = threading.Lock()


# Most memory cache reads remembered between two evictions (see
# ThumbnailCache._promote_recent_hits); older ones are forgotten.
_RECENT_HITS_MAX = 4096


# How long clearing the cache waits for the batch being written, and then for
# the open transactions, before giving up. They usually take milliseconds.
_CACHE_BUSY_WAIT_MS = 500


def _cache_removal_marker():
    """Return the file with which a previous version asked to delete the cache.

    Built from CACHE_PATH when called, so it follows the cache location.
    """
    return CACHE_PATH + ".remove-on-start"


def _abandon_workers(pool, workers):
    """Stop waiting for some workers without deleting them while they run.

    The queued ones are taken out of the pool, so they never start; the
    running ones are kept in ``_abandoned_workers`` until a later call finds
    them finished.

    Args:
        pool (QThreadPool): The pool running the workers.
        workers (Iterable[ScannerWorker]): Workers of a stopped scan.
    """
    with _abandoned_workers_lock:
        _abandoned_workers.difference_update(
            [worker for worker in _abandoned_workers if worker.done])
        for worker in workers:
            worker.shutdown()
            if worker.done or pool.tryTake(worker):
                continue
            _abandoned_workers.add(worker)


def _apply_exif_orientation(image, orientation):
    """Apply an EXIF orientation to pixels not transformed by the image reader."""
    if orientation in (2, 5, 7):
        image = image.transformed(QTransform().scale(-1, 1))
    elif orientation == 4:
        image = image.transformed(QTransform().scale(1, -1))
    degrees = {3: 180, 5: 270, 6: 90, 7: 90, 8: 270}.get(orientation)
    return image.transformed(QTransform().rotate(degrees)) if degrees else image


_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# Chunks Pillow takes an orientation from: EXIF, or the XMP and the
# "Raw profile type exif" kept in text chunks.
_PNG_METADATA_CHUNKS = frozenset((b"eXIf", b"tEXt", b"zTXt", b"iTXt"))


def _png_has_late_metadata(path):
    """Tell whether a PNG stores metadata chunks after its image data.

    Only the chunk headers are read and the data of each chunk is skipped,
    so the image is not decoded. A file that is not a PNG, or that cannot
    be read, counts as having late metadata: Pillow then decides.

    Args:
        path (str): PNG file path.

    Returns:
        bool: True when an eXIf, tEXt, zTXt or iTXt chunk follows an IDAT.
    """
    try:
        with open(path, "rb", buffering=0) as png:
            if png.read(len(_PNG_SIGNATURE)) != _PNG_SIGNATURE:
                return True
            after_data = False
            while True:
                header = png.read(8)
                if len(header) < 8:
                    return False
                length, kind = struct.unpack(">I4s", header)
                if kind == b"IEND":
                    return False
                if kind == b"IDAT":
                    after_data = True
                elif after_data and kind in _PNG_METADATA_CHUNKS:
                    return True
                png.seek(length + 4, os.SEEK_CUR)  # Chunk data and CRC.
    except OSError:
        return True


def _pillow_orientation(source):
    """Read an EXIF orientation without decoding the image pixels.

    Pillow's PNG getexif() decodes the whole image to reach the metadata
    chunks that may follow the pixels: about 55 ms for a photo-sized PNG,
    and QImageReader decodes it again for the thumbnail. When the file has
    none there, the base class reads the same metadata from the chunks
    Pillow parsed on opening.

    Args:
        source (str | BytesIO): Image path or data.

    Returns:
        int | None: Orientation 1-8, or None when the image has none.
    """
    try:
        with Image.open(source) as image:
            if image.format == "PNG" and isinstance(source, str) and \
                    not _png_has_late_metadata(source):
                exif = Image.Image.getexif(image)
            else:
                exif = image.getexif()
            return _validated_orientation(exif.get(274), source)
    except (OSError, ValueError, SyntaxError) as exc:
        logger.debug("Could not read image orientation from %s: %s", source, exc)
        return None


def _validated_orientation(value, source):
    if value is None:
        return None
    try:
        orientation = int(value)
        if 1 <= orientation <= 8:
            return orientation
    except (TypeError, ValueError):
        pass
    logger.warning("Invalid EXIF orientation for %s: %r", source, value)
    return None


def _read_embedded_jpeg_thumbnail(path, size):
    """Return a scaled JPEG preview embedded in a RAW file, if available."""
    if exiv2 is None:
        return None

    try:
        image = exiv2.ImageFactory.open(path)
        image.readMetadata()
        preview_manager = exiv2.PreviewManager(image)
        properties = preview_manager.getPreviewProperties()
        jpeg_previews = []

        for preview_properties in properties:
            mime_type = getattr(preview_properties, "mimeType", "")
            extension = getattr(preview_properties, "extension", "")
            if str(mime_type).lower() != "image/jpeg" and \
               str(extension).lower() not in ("jpg", "jpeg", ".jpg", ".jpeg"):
                continue
            width = int(getattr(preview_properties, "width", 0))
            height = int(getattr(preview_properties, "height", 0))
            if width > 0 and height > 0:
                jpeg_previews.append((preview_properties, width * height,
                                      max(width, height)))

        if not jpeg_previews:
            return None

        large_enough = [entry for entry in jpeg_previews if entry[2] >= size]
        preview_properties = min(
            large_enough or jpeg_previews,
            key=lambda entry: entry[1] if large_enough else -entry[1]
        )[0]
        preview = preview_manager.getPreviewImage(preview_properties)
        preview_data = bytes(preview.data())
        if not preview_data:
            return None

        # The preview's own orientation wins; the RAW file's applies only
        # when the preview has none.
        orientation = _pillow_orientation(BytesIO(preview_data))
        if orientation is None:
            exif = image.exifData()
            datum = exif.findKey(exiv2.ExifKey("Exif.Image.Orientation"))
            if datum != exif.end():
                orientation = _validated_orientation(datum.toString(), path)

        # Decode with Pillow, not with a QImageReader on a QBuffer: a device
        # created in Python deadlocks QImageReader with the GIL (see
        # generate_thumbnail). draft() lets the JPEG decoder scale by 1/2,
        # 1/4 or 1/8 while it reads, as QImageReader.setScaledSize did.
        with Image.open(BytesIO(preview_data)) as preview_image:
            preview_image.draft("RGB", (size, size))
            rgb = preview_image.convert("RGB")
        image = QImage(rgb.tobytes(), rgb.width, rgb.height, 3 * rgb.width,
                       QImage.Format.Format_RGB888).copy()

        if image.isNull():
            return None
        if orientation is not None:
            image = _apply_exif_orientation(image, orientation)
        return image.scaled(
            size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    except Exception as exc:
        logger.debug("Could not read embedded JPEG preview from %s: %s",
                     path, exc)
        return None


def generate_thumbnail(path, size):
    """Generates a QImage thumbnail for a given path and size."""
    if os.path.splitext(path)[1].lower() in RAW_IMAGE_EXTENSIONS:
        preview = _read_embedded_jpeg_thumbnail(path, size)
        if preview is not None and not preview.isNull():
            return preview

    try:
        # Read by path, never through a QFile or QBuffer created in Python.
        # QImageReader holds a global Qt lock while it probes the device, and
        # every virtual call on a device created from Python needs the GIL.
        # Another thread that decodes while holding the GIL (as
        # QImage.loadFromData does, see decode_thumbnail) then deadlocks
        # with this one and freezes the whole application.
        reader = QImageReader(path)

        orientation = None
        if bytes(reader.format()).lower() in (b"png", b"webp") and \
                reader.transformation() == QImageIOHandler.TransformationNone:
            orientation = _pillow_orientation(path)

        # Optimization: Instruct the image decoder to scale while reading.
        # This drastically reduces memory usage and CPU time for large images
        # (e.g. JPEG).
        if reader.supportsOption(QImageIOHandler.ImageOption.ScaledSize):
            orig_size = reader.size()
            if orig_size.isValid() \
               and (orig_size.width() > size or orig_size.height() > size):
                target_size = QSize(orig_size)
                target_size.scale(size, size, Qt.KeepAspectRatio)
                reader.setScaledSize(target_size)

        reader.setAutoTransform(True)
        img = reader.read()

        logger.debug(f"QImageReader.read() result for {path}: {img.isNull()}")
        # Fallback: If optimization failed (and it wasn't just a missing file),
        # try standard read
        if img.isNull():
            error = reader.error()
            # Optimize: Don't retry for AppleDouble files (._*) if UnknownError
            if os.path.basename(path).startswith("._") and \
               error == QImageReader.ImageReaderError.UnknownError:
                return None

            if error != QImageReader.ImageReaderError.FileNotFoundError:
                reader = QImageReader(path)
                reader.setAutoTransform(True)
                logger.debug(f"Retrying QImageReader.read() for {path}")
                img = reader.read()

        if img.isNull():
            return None
        if orientation is not None:
            img = _apply_exif_orientation(img, orientation)
        # Always scale to the target size. Qt.KeepAspectRatio will handle
        # both upscaling and downscaling correctly. SmoothTransformation gives
        # better quality for upscaling.
        return img.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    except Exception as e:
        logger.debug(f"Could not generate thumbnail for {path}: {e}")
        return None


def _unescape_desktop_value(value):
    """Replace the escape sequences KConfig writes in a desktop file value."""
    codes = {"s": " ", "t": "\t", "n": "\n", "r": "\r", "\\": "\\"}
    return re.sub(r"\\([stnr\\])", lambda match: codes[match[1]], value)


def folder_image_path(folder):
    """Return the image file that KDE shows as the icon of a folder.

    It is the Icon entry of the [Desktop Entry] group of the .directory file
    of the folder: an absolute path, or one relative to the folder ("./").
    The name of a theme icon is not a file, so it gives None.

    Args:
        folder (str): The folder.

    Returns:
        str | None: The path of the image, or None if there is no such file.
    """
    try:
        with open(os.path.join(folder, ".directory"), encoding="utf-8",
                  errors="surrogateescape") as desktop_file:
            group = None
            icon = ""
            for line in desktop_file:
                line = line.strip()
                if line.startswith("["):
                    group = line
                elif group == "[Desktop Entry]":
                    key, separator, value = line.partition("=")
                    if separator and key.strip() == "Icon":
                        icon = _unescape_desktop_value(value.strip())
    except OSError:
        return None
    if not icon.startswith(("/", "./", "../")):
        return None
    path = os.path.normpath(os.path.join(folder, icon))
    return path if os.path.isfile(path) else None


# Pillow modes of the thumbnails Qt saves: the mode and raw mode that give
# the bytes of the QImage format Qt's own PNG reader returns for them. The
# 32-bit formats hold native-endian words: these are the little-endian bytes.
_PNG_MODE_FORMATS = {
    "RGB": ("RGBA", "BGRA", 4, QImage.Format.Format_RGB32),
    "RGBA": ("RGBA", "BGRA", 4, QImage.Format.Format_ARGB32),
    "L": ("L", "L", 1, QImage.Format.Format_Grayscale8),
}
# Every PNG ends with an empty IEND chunk, whose CRC is fixed.
_PNG_END = b"\x00\x00\x00\x00IEND\xaeB`\x82"
_JPEG_START = b"\xff\xd8"
_JPEG_END = b"\xff\xd9"


def decode_thumbnail(data):
    """Decode a cached thumbnail without holding the GIL.

    QImage.loadFromData keeps the GIL while it decodes, about 1 ms per
    thumbnail, and every other Python thread, the GUI one included, waits
    meanwhile. Pillow releases it. The image gets the format Qt's reader
    would give it, so painting it costs the same. The other images (16-bit
    channels, a palette, grey with alpha or a transparent colour), rare in
    thumbnails, are left to Qt: Pillow would not give the same image. So is
    everything on big-endian systems, and data that does not end with the
    IEND chunk: face_recognition turns on Pillow's LOAD_TRUNCATED_IMAGES,
    and Pillow would then fill a truncated thumbnail that Qt rejects. The
    same is done with JPEG data without its end marker.

    Args:
        data (bytes): JPEG data, or PNG (transparent images and the
            thumbnails of version 1.5 and earlier).

    Returns:
        QImage: The thumbnail; a null image when the data cannot be decoded.
    """
    pixels = None
    is_jpeg = data.startswith(_JPEG_START)
    if sys.byteorder == "little" and \
            data.endswith(_JPEG_END if is_jpeg else _PNG_END):
        try:
            with Image.open(BytesIO(data)) as image:
                formats = _PNG_MODE_FORMATS.get(image.mode)
                # IHDR, always the first chunk of a PNG, holds the bit depth
                # at byte 24.
                if formats is not None and (
                        is_jpeg or data[24:25] == b"\x08" and
                        "transparency" not in image.info):
                    mode, raw_mode, depth, qt_format = formats
                    image.load()
                    pixels = (image if image.mode == mode else image.convert(mode)
                              ).tobytes("raw", raw_mode)
                    width, height = image.size
        except Exception as exc:
            logger.debug("Pillow could not decode a cached thumbnail: %s", exc)
            pixels = None
    if pixels is not None:
        # Pillow's buffers are freed by now and had the size of the copy,
        # which reuses their place in the heap. Converting 24-bit pixels
        # with Qt instead kept 70 % more memory than Qt's reader with 10,000
        # thumbnails in the cache: the heap did not reuse the smaller holes.
        return QImage(pixels, width, height, depth * width, qt_format).copy()
    image = QImage()
    image.loadFromData(data, "JPG" if is_jpeg else "PNG")
    return image


def _path_bytes(path):
    """Return a path as stored in the cache.

    File names are bytes that may not be valid UTF-8 (e.g. from an old CD or
    a zip file): Python keeps the wrong ones as surrogates, which the UTF-8
    codec refuses.
    """
    return os.fsencode(path or "")


def _path_text(data):
    """Return the path stored with _path_bytes."""
    return os.fsdecode(bytes(data))


def _move_to_random_key(cursor):
    """Place an LMDB cursor on any key of a database that is not empty."""
    if not cursor.first():
        return
    first = cursor.key()
    cursor.last()
    last = cursor.key()
    # The keys of regions start with the number of their device: random bytes
    # would be out of the range of the keys, always at the same end.
    common = os.path.commonprefix([first, last])
    position = len(common)
    if position < min(len(first), len(last)):
        common += bytes([random.randint(first[position], last[position])])
    if not cursor.set_range(common + random.randbytes(8)):
        cursor.first()


class CacheBusyError(Exception):
    """The thumbnail cache is in use and cannot be disconnected now."""


class CacheWriter(QThread):
    """
    Dedicated background thread for writing thumbnails to LMDB asynchronously.
    Batches writes to improve disk throughput and avoid blocking the scanner.
    """
    def __init__(self, cache):
        super().__init__()
        self.cache = cache
        # Use deque for flexible buffer management and deduplication
        self._queue = collections.deque()
        self._mutex = QMutex()
        self._batch_mutex = QMutex()
        self._condition_new_data = QWaitCondition()
        self._condition_space_available = QWaitCondition()
        # Soft limit for blocking producers (background threads)
        self.setObjectName("CacheWriterThread")  # Add this line
        self._max_size = 50
        self._running = True

    def enqueue(self, item, block=False):
        """Queue an item for writing.

        A thumbnail item is ``(device_id, inode_key, img, mtime, size, path,
        data)``, where data holds the encoded image or None. The other items
        carry a negative marker in place of the size (metadata, folders,
        regions; see ThumbnailCache._batch_write_to_lmdb).

        Args:
            item (tuple): The item to write.
            block (bool): Wait while the queue is full.
        """
        if not self._running:
            return

        self._mutex.lock()
        try:
            if block:
                # Backpressure for background threads (Scanner/Generator)
                while len(self._queue) >= self._max_size and self._running:
                    self._condition_space_available.wait(self._mutex)

                if not self._running:
                    return

            # Ensure we don't accept new items if stopping, especially when block=False
            if not self._running:
                return

            # --- Soft Cleaning: Deduplication ---
            # Remove redundant pending updates for the same image/size (e.g.
            # rapid rotations)
            if len(item) >= 5:
                new_dev, new_inode, _, _, new_size = item[:5]
                if self._queue:
                    # Rebuild deque excluding any item that matches the new one's key
                    self._queue = collections.deque(
                        q for q in self._queue
                        if not (len(q) >= 5 and
                                q[0] == new_dev and
                                q[1] == new_inode and
                                q[4] == new_size)
                    )

            # Always append the new item (it becomes the authoritative version)
            self._queue.append(item)
            self._condition_new_data.wakeOne()
        finally:
            self._mutex.unlock()

    def stop(self):
        self._mutex.lock()
        self._running = False
        # Do not clear the queue here; let the run loop drain it to prevent data loss.
        self._condition_new_data.wakeAll()
        logger.debug(f"{self.objectName()} stop requested, waking all.")
        self._condition_space_available.wakeAll()
        self._mutex.unlock()

    @contextmanager
    def suspended(self, timeout_ms):
        """Keep the thread away from the databases while active.

        The producers wait meanwhile. The writes still queued are discarded
        at the end, unless an exception is raised: they belong to the cache
        that was removed.

        Args:
            timeout_ms (int): How long to wait for the batch being written.

        Raises:
            CacheBusyError: The batch being written did not end in time.
        """
        if not self._mutex.tryLock(timeout_ms):
            raise CacheBusyError("The thumbnail cache is being written")
        try:
            if not self._batch_mutex.tryLock(timeout_ms):
                raise CacheBusyError("The thumbnail cache is being written")
            try:
                yield
                self._queue.clear()
                self._condition_space_available.wakeAll()
            finally:
                self._batch_mutex.unlock()
        finally:
            self._mutex.unlock()

    def invalidate_thumbnail(self, path, device_id, inode_key):
        """Discard pending writes and delete the persisted thumbnail tiers."""
        self._mutex.lock()
        try:
            self._batch_mutex.lock()
            self._queue = collections.deque(
                item for item in self._queue
                if not (len(item) >= 5 and item[0] == device_id and
                        item[1] == inode_key and item[4] in THUMBNAIL_SIZES))
            self._condition_space_available.wakeAll()
        finally:
            self._mutex.unlock()
        try:
            self.cache._delete_from_lmdb(path, device_id, inode_key)
        finally:
            self._batch_mutex.unlock()

    def run(self):
        # Not IdlePriority: on Linux that is SCHED_IDLE, which gives the
        # thread almost no CPU while the workers keep the machine busy, and
        # they wait for room in the queue meanwhile.
        self.setPriority(QThread.LowPriority)
        while self._running or self._queue:
            self._mutex.lock()
            if not self._queue:
                if not self._running:
                    self._mutex.unlock()
                    break
                # Wait for new items
                self._condition_new_data.wait(self._mutex)

            # Auto-flush: if queue has data but not enough for a full batch,
            # wait up to 200ms for more data. If timeout, flush what we have.
            # Only wait if running (flush immediately on stop)
            if self._running and self._queue and len(self._queue) < 50:
                signaled = self._condition_new_data.wait(self._mutex, 200)
                if signaled and self._running and len(self._queue) < 50:
                    self._mutex.unlock()
                    continue

            if not self._queue:
                self._mutex.unlock()
                continue

            # Gather a batch of items
            # Adaptive batch size: if queue is backing up, increase transaction size
            # to improve throughput.
            # Respect max size even during shutdown to avoid OOM or huge transactions
            batch_limit = self._max_size

            batch = []
            while self._queue and len(batch) < batch_limit:
                batch.append(self._queue.popleft())

            # Notify producers that space might be available
            self._condition_space_available.wakeAll()
            self._batch_mutex.lock()
            self._mutex.unlock()

            try:
                if batch:
                    self.cache._batch_write_to_lmdb(batch)
            except Exception as e:
                logger.error(f"CacheWriter batch write error: {e}")
            finally:
                self._batch_mutex.unlock()
        logger.debug(f"{self.objectName()} run method exiting.")


class CacheLoader(QThread):
    """
    Background thread to load and decode thumbnails from LMDB without blocking UI.
    Uses LIFO queue (deque) to prioritize most recently requested images.
    Implements a "drop-oldest" policy when full to ensure new requests (visible images)
    are prioritized over old pending ones (scrolled away).
    When nothing is requested, it loads the images set by preload().
    """
    def __init__(self, cache):
        super().__init__()
        self.cache = cache
        # Use deque for LIFO behavior with drop-oldest capability
        self._queue = collections.deque()
        # More than the thumbnails a window shows at once: one dropped while
        # visible would not be asked for again until the next repaint.
        self._max_size = 500
        self._preload = collections.deque()
        self._mutex = QMutex()
        self._condition = QWaitCondition()
        self._running = True

    def enqueue(self, item):
        if not self._running:
            return False, None

        dropped_item = None
        self._mutex.lock()
        try:
            # If queue is full, drop the OLDEST item (left) to make room for NEWEST
            # (right).
            # This ensures that during fast scrolling, we process what is currently
            # on screen (just added) rather than what was on screen moments ago.
            while len(self._queue) >= self._max_size:
                # Drop oldest and return it so caller can cleanup state
                dropped = self._queue.popleft()
                dropped_item = (dropped[0], dropped[1])  # path, size

            self._queue.append(item)
            self._condition.wakeOne()
            return True, dropped_item
        finally:
            self._mutex.unlock()

    def preload(self, items):
        """Set the images to load when idle, in place of the previous ones."""
        self._mutex.lock()
        self._preload = collections.deque(items)
        self._condition.wakeOne()
        self._mutex.unlock()

    def promote(self, path, size):
        """Moves an item to the front of the line (end of deque) if exists."""
        if not self._running:
            return

        self._mutex.lock()
        try:
            # Find item by path and size
            for item in self._queue:
                if item[0] == path and item[1] == size:
                    # Move to right end (LIFO pop side - highest priority)
                    self._queue.remove(item)
                    self._queue.append(item)
                    break
        finally:
            self._mutex.unlock()

    def stop(self):
        self._running = False
        self._mutex.lock()
        self._condition.wakeAll()
        self._mutex.unlock()

    def run(self):
        self.setPriority(QThread.LowPriority)
        while self._running:
            self._mutex.lock()
            while self._running and not self._queue and not self._preload:
                self._condition.wait(self._mutex)
            # LIFO: Pop from right (newest)
            requested = bool(self._queue)
            if requested:
                item = self._queue.pop()
            else:
                item = self._preload.popleft() if self._preload else None
            self._mutex.unlock()
            if item is None or not self._running:
                continue

            path, size, mtime, inode, dev = item

            # Call synchronous get_thumbnail to fetch and decode
            # This puts the result into the RAM cache
            tier_before = self.cache.get_available_tier(path, size, mtime)
            res = self.cache.get_thumbnail(
                path, size, curr_mtime=mtime, inode=inode,
                device_id=dev, async_load=False
            )
            if not requested:
                continue  # Nobody waits for it.

            # Another tier that was already in memory is not news: whoever
            # shows it would ask again, and so on without end.
            if res.image and (res.tier == size or res.tier != tier_before):
                self.cache.thumbnail_loaded.emit(path, size)

            self.cache._mark_load_complete(path, size)


class GenerationFuture:
    """Helper class to synchronize threads waiting for a thumbnail."""
    def __init__(self):
        self._mutex = QMutex()
        self._condition = QWaitCondition()
        self._finished = False

    def wait(self):
        self._mutex.lock()
        while not self._finished:
            self._condition.wait(self._mutex)
        self._mutex.unlock()

    def complete(self):
        self._mutex.lock()
        self._finished = True
        self._condition.wakeAll()
        self._mutex.unlock()


class ThumbnailCache(QObject):
    """
    Thread-safe in-memory thumbnail cache with LMDB disk persistence.

    Optimization: Uses (device, inode) as LMDB key instead of file paths.
    This gives:
    - Smaller keys (16 bytes vs variable path length)
    - Faster lookups and LMDB operations
    - Automatic handling of file moves/renames
    - Better cache efficiency
    """

    thumbnail_loaded = Signal(str, int)  # path, size

    def __init__(self):
        super().__init__()
        # In-memory cache: {path: {size: (QImage, mtime)}}, least recently
        # used first. Reads only hold the read lock, so they record their
        # hits in _recent_hits and the write path applies them before
        # evicting (see _promote_recent_hits).
        self._thumbnail_cache = collections.OrderedDict()
        self._recent_hits = collections.deque(maxlen=_RECENT_HITS_MAX)
        # Path -> (device, inode) mapping for fast lookup
        self._path_to_inode = {}
        self._loading_set = set()  # Track pending async loads (path, size)
        self._futures = {}  # Map (dev, inode, size) -> GenerationFuture
        self._futures_lock = QMutex()
        self._cache_lock = QReadWriteLock()
        self._disk_cache_lock = QMutex()
        # Bumped by invalidate_path; lets disk lookups decode outside the
        # lock and still avoid caching an entry invalidated meanwhile.
        self._invalidation_gen = 0
        self._db_handles = {}  # Name -> LMDB handle (see _open_databases)
        self._lmdb_env = None
        # Open transactions, and whether the environment is being replaced
        # (see _transaction and _disconnected).
        self._env_condition = threading.Condition()
        self._env_transactions = 0
        self._env_replacing = False
        self._cancel_loading = False
        self._metadata_db = None
        self._directory_db = None
        self._regions_db = None
        self._region_crops_db = None
        self._broken_cache = {}  # (dev, inode, size) -> (mtime, error_msg)
        self._cache_bytes_size = 0
        self._last_memory_check = 0.0  # time.monotonic() of the last check
        self._cache_writer = None
        self._cache_loader = None

        # Pre-generate broken images for standard tiers in the main thread
        self._broken_images = {}
        for size in THUMBNAIL_SIZES:
            icon = QIcon.fromTheme("image-missing",
                                   QIcon.fromTheme("broken-image",
                                                   QIcon.fromTheme("dialog-error")))
            self._broken_images[size] = icon.pixmap(size, size).toImage()

        self.lmdb_open()

    def lmdb_open(self):
        # Initialize LMDB environment
        cache_dir = Path(APP_DATA_DIR)
        cache_dir.mkdir(parents=True, exist_ok=True)
        self._remove_cleared_cache_files()

        try:
            self._open_environment()

            # Start the async writer thread
            self._cache_writer = CacheWriter(self)
            self._cache_writer.start()

            # Start the async loader thread
            self._cache_loader = CacheLoader(self)
            self._cache_loader.start()

        except Exception as e:
            logger.error(f"Failed to open LMDB cache: {e}")
            self._lmdb_env = None

    def _open_environment(self):
        """Open the LMDB environment, created if needed, and its databases."""
        # map_size: the limit of the cache plus some room to delete, which
        # also takes space: older versions could leave it full to the
        # last page (see _make_room).
        # max_dbs: 512 named databases (one per device + main DB)
        self._lmdb_env = lmdb.open(
            CACHE_PATH,
            map_size=DISK_CACHE_MAX_BYTES + DISK_CACHE_MAX_BYTES // 16,
            max_dbs=512,
            readonly=False,
            create=True
        )
        logger.info(f"LMDB cache opened: {CACHE_PATH}")
        self._open_databases()

    @contextmanager
    def _transaction(self, **options):
        """Run a transaction, counted so the environment is not closed under it.

        Closing the environment during a transaction of another thread is a
        use after free inside the LMDB library. Every transaction has to be
        opened here; while the environment is being replaced it waits for
        the new one. A database handle obtained before that is refused with
        an lmdb.Error, as if the entry could not be read.

        Args:
            **options: The arguments of lmdb.Environment.begin.

        Raises:
            lmdb.Error: The cache is closed, or the transaction failed.
        """
        with self._env_condition:
            while self._env_replacing:
                self._env_condition.wait()
            env = self._lmdb_env
            if env is None:
                raise lmdb.Error("The thumbnail cache is closed")
            self._env_transactions += 1
        try:
            with env.begin(**options) as txn:
                yield txn
        finally:
            with self._env_condition:
                self._env_transactions -= 1
                self._env_condition.notify_all()

    @contextmanager
    def _disconnected(self, timeout_ms):
        """Close the environment while active, and open it again afterwards.

        It is only closed once no transaction is open; those that start
        later wait for the new environment.

        Args:
            timeout_ms (int): How long to wait for the open transactions.

        Raises:
            CacheBusyError: A transaction did not end in time. Nothing was
                closed.
        """
        with self._env_condition:
            self._env_replacing = True
            if not self._env_condition.wait_for(
                    lambda: not self._env_transactions, timeout_ms / 1000):
                self._env_replacing = False
                self._env_condition.notify_all()
                raise CacheBusyError("The thumbnail cache is being used")
        try:
            self._lmdb_env.close()
            try:
                yield
            finally:
                try:
                    self._open_environment()
                except (lmdb.Error, OSError) as e:
                    # The application works without it, only slower.
                    logger.error(f"Failed to reopen LMDB cache: {e}")
                    self._lmdb_env = None
        finally:
            with self._env_condition:
                self._env_replacing = False
                self._env_condition.notify_all()

    def lmdb_close(self, timeout_ms=None):
        """Stop the cache threads and close the LMDB environment.

        The writer drains its queue before ending. Each thread is waited for
        at most ``timeout_ms`` (unbounded when None), with the interface
        responsive. When one is still running afterwards it may be using the
        environment: it is left to finish on its own (see utils.linger) and
        the environment is not closed.

        Returns:
            bool: Whether the environment was closed.
        """
        for name in ("_cache_writer", "_cache_loader"):
            thread = getattr(self, name, None)
            if not thread:
                continue
            thread.stop()
            if timeout_ms is None:
                wait_for_thread(thread, 2 ** 31 - 1)
            elif not wait_for_thread(thread, timeout_ms):
                logger.warning("%s still running; the thumbnail cache is "
                               "left open", thread.objectName() or name)
                linger(thread)
                return False
            setattr(self, name, None)
        self._loading_set.clear()
        self._futures.clear()

        self._metadata_db = None
        self._directory_db = None
        self._regions_db = None
        self._region_crops_db = None
        self._db_handles.clear()
        if hasattr(self, '_lmdb_env') and self._lmdb_env:
            self._lmdb_env.close()
            self._lmdb_env = None
        return True

    def __del__(self):
        self.lmdb_close()

    @staticmethod
    def _get_inode_key(path):
        """Get inode (8 bytes) for a file path."""
        try:
            stat_info = os.stat(path)
            # Pack inode as uint64 (8 bytes)
            return struct.pack('Q', stat_info.st_ino)
        except (OSError, AttributeError):
            return None

    @staticmethod
    def _get_device_id(path):
        """Get device ID for a file path."""
        try:
            stat_info = os.stat(path)
            return stat_info.st_dev
        except OSError:
            return 0

    def _open_databases(self):
        """Open every database of the environment, for all the threads.

        LMDB does not allow opening databases from two transactions at the
        same time: both would use the same handle for different databases,
        and the write that came second was lost. So they are only opened in
        write transactions, of which there is only one at a time: the
        existing ones here and the new ones when something is written to them
        (see _get_db). The other threads use the handles kept in
        _db_handles.
        """
        fixed = (METADATA_DB_NAME, DIRECTORY_DB_NAME, REGIONS_DB_NAME,
                 REGION_CROPS_DB_NAME)
        handles = {}
        with self._lmdb_env.begin(write=True) as txn:
            for name in fixed:
                handles[name] = self._lmdb_env.open_db(name, txn=txn, create=True)
            names = [bytes(key) for key in txn.cursor().iternext(values=False)]
            for name in names:
                if name in handles:
                    continue
                try:
                    handles[name] = self._lmdb_env.open_db(
                        name, txn=txn, create=False)
                except lmdb.IncompatibleError:
                    continue  # A plain key of the main database.
                except lmdb.DbsFullError:
                    logger.warning("The thumbnail cache has too many databases; "
                                   "some thumbnails will not be used")
                    break
        self._db_handles = handles
        (self._metadata_db, self._directory_db, self._regions_db,
         self._region_crops_db) = (handles[name] for name in fixed)

    @staticmethod
    def _device_db_name(device_id, size):
        """Return the name of the database of a device and thumbnail tier."""
        return f"dev_{device_id}_{size}".encode('utf-8')

    def _get_db(self, name, txn=None):
        """Return the handle of a named database.

        Args:
            name (bytes): The name.
            txn (lmdb.Transaction | None): A write transaction, in which the
                database is created if it does not exist.

        Returns:
            The handle, or None if there is no such database.
        """
        db = self._db_handles.get(name)
        if db is None and txn is not None:
            db = self._lmdb_env.open_db(name, txn=txn, create=True)
            self._db_handles[name] = db
        return db

    def _get_device_db(self, device_id, size, write=False, txn=None):
        """Get or create the database of a device and thumbnail tier.

        Args:
            device_id (int): The device.
            size (int): The thumbnail tier.
            write (bool): Create it if it does not exist.
            txn (lmdb.Transaction | None): The write transaction to create
                it in.
        """
        if not self._lmdb_env:
            return None
        return self._get_db(self._device_db_name(device_id, size),
                            txn if write else None)

    @contextmanager
    def _write_transaction(self):
        """Run a write transaction, forgetting its new databases if it fails.

        Their handles are not valid when the transaction is undone.
        """
        known = set(self._db_handles)
        try:
            with self._transaction(write=True) as txn:
                yield txn
        except BaseException:
            for name in set(self._db_handles) - known:
                self._db_handles.pop(name, None)
            raise

    def get_metadata(self, dev_id, inode, mtime):
        """Retrieves cached metadata (tags, rating) using dev/inode.

        `mtime` is the validation stamp; callers pass the file's st_ctime,
        which (unlike st_mtime) changes when tags or rating xattrs change.
        """
        if not self._lmdb_env or not self._metadata_db:
            return None, 0, None

        inode_key = struct.pack('Q', inode) if isinstance(inode, int) else inode
        lmdb_key = f"{dev_id}-{inode_key.hex()}".encode('utf-8')

        try:
            with self._transaction(db=self._metadata_db, write=False) as txn:
                val = txn.get(lmdb_key)
            found = self._unpack_metadata(val, mtime)
            if found is not None:
                path_len = struct.unpack('I', val[9:13])[0]
                return *found, _path_text(val[13:13+path_len])
        except Exception:
            pass
        return None, 0, None

    @staticmethod
    def _unpack_metadata(val, stamp):
        """Return the ``(tags, rating)`` of an entry, or None if outdated."""
        if not val or len(val) < 13:
            return None
        if abs(struct.unpack('d', val[:8])[0] - stamp) >= 0.001:
            return None
        path_len = struct.unpack('I', val[9:13])[0]
        tags = val[13 + path_len:].decode('utf-8').split('\0')
        return [tag for tag in tags if tag], int(val[8])

    def get_metadata_many(self, files):
        """Return the cached metadata of several files in one transaction.

        Args:
            files (list[tuple[int, int, float]]): The device, the inode and
                the ``st_ctime`` of each file.

        Returns:
            list[tuple[list[str], int] | None]: The tags and the rating of
            each file, None for those that must be read.
        """
        found = [None] * len(files)
        if not self._lmdb_env or not self._metadata_db or not files:
            return found
        try:
            with self._transaction(db=self._metadata_db) as txn:
                for number, (dev_id, inode, ctime) in enumerate(files):
                    key = f"{dev_id}-{struct.pack('Q', inode).hex()}"
                    try:
                        found[number] = self._unpack_metadata(
                            txn.get(key.encode('utf-8')), ctime)
                    except (ValueError, struct.error):
                        pass  # A damaged entry: the file is read.
        except lmdb.Error as error:
            logger.debug("Could not read the metadata cache: %s", error)
        return found

    def set_metadata(self, dev_id, inode, mtime, tags, rating, path):
        """Queues a metadata update for the cache."""
        if not self._cache_writer:
            return
        inode_key = struct.pack('Q', inode) if isinstance(inode, int) else inode
        # Use Marker -1 for metadata
        self._cache_writer.enqueue(
            (dev_id, inode_key, None, mtime, -1, None, (tags, rating, path)),
            block=False)

    def get_directory_cache(self, path):
        """Retrieves the cached file list for a directory."""
        if not self._lmdb_env or not self._directory_db:
            return 0, []
        try:
            with self._transaction(db=self._directory_db, write=False) as txn:
                val = txn.get(_path_bytes(path))
                if val and len(val) >= 8:
                    mtime = struct.unpack('d', val[:8])[0]
                    files = _path_text(val[8:]).split('\0')
                    return mtime, [f for f in files if f]
        except Exception:
            pass
        return 0, []

    def set_directory_cache(self, path, mtime, file_list):
        """Stores the file listing for a directory."""
        if not self._lmdb_env or not self._directory_db:
            return
        val = struct.pack('d', mtime) + _path_bytes('\0'.join(file_list))
        try:
            with self._transaction(db=self._directory_db, write=True) as txn:
                txn.put(_path_bytes(path), val)
        except lmdb.Error as e:
            logger.debug("Could not cache the list of %s: %s", path, e)

    @staticmethod
    def _pack_path_record(stamp, path, payload):
        """Pack a stamp, a path and a payload: stamp(8) + len(4) + path."""
        path_bytes = _path_bytes(path)
        return struct.pack('d', stamp) + struct.pack('I', len(path_bytes)) + \
            path_bytes + bytes(payload)

    @staticmethod
    def _unpack_path_record(value):
        """Return (stamp, path, payload) of a packed record, or None."""
        if not value or len(value) < 12:
            return None
        value = bytes(value)
        stamp = struct.unpack('d', value[:8])[0]
        path_len = struct.unpack('I', value[8:12])[0]
        if len(value) < 12 + path_len:
            return None
        return stamp, _path_text(value[12:12 + path_len]), value[12 + path_len:]

    @staticmethod
    def _record_path(value):
        """Return only the path of a packed record, or None."""
        if len(value) < 12:
            return None
        path_len = struct.unpack('I', value[8:12])[0]
        if len(value) < 12 + path_len:
            return None
        return _path_text(value[12:12 + path_len])

    def get_regions_record(self, file_key):
        """Return the region list stored for a file.

        Args:
            file_key (str): The file identity key (see
                regionutils.file_cache_key).

        Returns:
            tuple[float, str, bytes] | None: ``(stamp, path, payload)``,
            where the stamp is the ``st_ctime`` the regions were read at.
        """
        if not self._lmdb_env or not self._regions_db:
            return None
        try:
            with self._transaction(db=self._regions_db, write=False) as txn:
                return self._unpack_path_record(txn.get(file_key.encode('utf-8')))
        except lmdb.Error as e:
            logger.debug(f"Error reading regions record {file_key}: {e}")
            return None

    def set_regions_record(self, dev_id, inode, stamp, path, payload):
        """Queue the region list of a file for writing.

        Args:
            dev_id (int): Device id.
            inode (int | bytes): Inode number (or its packed form).
            stamp (float): ``st_ctime`` of the file the regions belong to.
            path (str): File path (used to clean orphan entries).
            payload (bytes): Serialized regions.
        """
        if not self._cache_writer:
            return
        inode_key = struct.pack('Q', inode) if isinstance(inode, int) else inode
        self._cache_writer.enqueue(
            (dev_id, inode_key, None, stamp, CACHE_WRITE_REGIONS_MARKER, path,
             bytes(payload)), block=False)

    def get_region_crop(self, crop_key):
        """Return a stored region thumbnail.

        Args:
            crop_key (str): The region thumbnail key.

        Returns:
            tuple[float, str, bytes] | None: ``(mtime, path, image_bytes)``,
            where the mtime is the ``st_mtime`` of the image it was cropped
            from.
        """
        if not self._lmdb_env or not self._region_crops_db:
            return None
        try:
            with self._transaction(db=self._region_crops_db,
                                   write=False) as txn:
                return self._unpack_path_record(txn.get(crop_key.encode('utf-8')))
        except lmdb.Error as e:
            logger.debug(f"Error reading region thumbnail {crop_key}: {e}")
            return None

    def set_region_crop(self, crop_key, mtime, path, image_bytes):
        """Queue a region thumbnail for writing.

        Args:
            crop_key (str): The region thumbnail key.
            mtime (float): ``st_mtime`` of the source image.
            path (str): Source image path (used to clean orphan entries).
            image_bytes (bytes): The encoded thumbnail.
        """
        if not self._cache_writer or not image_bytes:
            return
        self._cache_writer.enqueue(
            (0, crop_key.encode('utf-8'), None, mtime,
             CACHE_WRITE_REGION_CROP_MARKER, path, bytes(image_bytes)),
            block=False)

    def invalidate_directory_cache(self, path):
        """Removes the file list cache for a specific directory from disk."""
        if not self._lmdb_env or not self._directory_db:
            return
        try:
            with self._transaction(db=self._directory_db, write=True) as txn:
                txn.delete(_path_bytes(path))
        except lmdb.Error:
            pass

    @contextmanager
    def _write_lock(self):
        """Context manager for write-safe access to cache."""
        self._cache_lock.lockForWrite()
        try:
            yield
        finally:
            self._cache_lock.unlock()

    @contextmanager
    def _read_lock(self):
        """Context manager for read-safe access to cache."""
        self._cache_lock.lockForRead()
        try:
            yield
        finally:
            self._cache_lock.unlock()

    def _ensure_cache_limit(self):
        """Enforces cache size limit and reacts to system memory pressure.
        Must be called with a write lock held."""

        # 1. Enforce internal limits. Only evicting a whole path lowers the
        # number of paths; dropping the large tiers of the oldest paths first
        # (see _evict_tiered) is for the memory limit. Dropping tiers for the
        # number of paths emptied up to 100 paths before evicting one.
        if len(self._thumbnail_cache) >= CACHE_MAX_SIZE or \
                self._cache_bytes_size > CACHE_MAX_RAM_BYTES:
            self._promote_recent_hits()
        while self._thumbnail_cache and \
                len(self._thumbnail_cache) >= CACHE_MAX_SIZE:
            self._evict_oldest_path_entirely()
        while self._thumbnail_cache and \
                self._cache_bytes_size > CACHE_MAX_RAM_BYTES:
            self._evict_tiered()

        # Check system-wide memory pressure (Low RAM fallback). Reading
        # /proc/meminfo costs ~60 us and this runs, under the write lock, for
        # every newly cached path: sample it at most every
        # _MEMORY_CHECK_INTERVAL seconds instead.
        now = time.monotonic()
        if now - self._last_memory_check < _MEMORY_CHECK_INTERVAL:
            return
        self._last_memory_check = now
        try:
            import psutil
            mem = psutil.virtual_memory()
            if (mem.available / mem.total) * 100 < MIN_FREE_RAM_PERCENT:
                logger.warning(f"Low system memory detected "
                               f"(< {MIN_FREE_RAM_PERCENT}%). "
                               f"Applying aggressive tiered pruning.")

                # Strategy: first clear ALL cached high-res tiers to free space quickly
                # while keeping the 128px grid thumbnails intact.
                for tier in [512, 256]:
                    self._prune_tier(tier)

                    # Re-check if pressure relieved
                    mem = psutil.virtual_memory()
                    if (mem.available / mem.total) * 100 >= MIN_FREE_RAM_PERCENT:
                        return

                # If still under pressure, remove oldest 10% of remaining entries
                items_to_prune = max(1, len(self._thumbnail_cache) // 10)
                for _ in range(items_to_prune):
                    if not self._thumbnail_cache:
                        break
                    self._evict_oldest_path_entirely()
        except (ImportError, Exception):
            pass

    def _promote_recent_hits(self):
        """Move the paths read since the last eviction to the newest end.

        Must be called with the write lock held.
        """
        hits = self._recent_hits
        while hits:
            try:
                path = hits.popleft()
            except IndexError:
                break
            if path in self._thumbnail_cache:
                self._thumbnail_cache.move_to_end(path)

    def _evict_tiered(self):
        """
        Removes content from cache targeting larger tiers first from the oldest entries.
        Must be called with write lock held.
        """
        # We check the oldest 100 entries for large tiers to avoid O(N) scans
        # on every call while still being very effective for LRU behavior.
        check_limit = 100
        for tier in [512, 256]:
            count = 0
            for path, sizes in self._thumbnail_cache.items():
                if tier in sizes:
                    img, _ = sizes.pop(tier)
                    if img:
                        self._cache_bytes_size -= img.sizeInBytes()
                    if not sizes:
                        self._forget_path(path)
                    return
                count += 1
                if count >= check_limit:
                    break

        self._evict_oldest_path_entirely()

    def _prune_tier(self, tier):
        """Removes all thumbnails of a specific tier from cache to free RAM quickly."""
        emptied = []
        for path, sizes in self._thumbnail_cache.items():
            if tier in sizes:
                img, _ = sizes.pop(tier)
                if img:
                    self._cache_bytes_size -= img.sizeInBytes()
                if not sizes:
                    emptied.append(path)
        for path in emptied:
            self._forget_path(path)

    def _evict_oldest_path_entirely(self):
        """Removes the oldest cache entry completely. Must be called with write lock."""
        oldest_path = next(iter(self._thumbnail_cache))
        cached_sizes = self._thumbnail_cache.pop(oldest_path)
        for img, _ in cached_sizes.values():
            if img:
                self._cache_bytes_size -= img.sizeInBytes()
        self._path_to_inode.pop(oldest_path, None)

    def _forget_path(self, path):
        """Remove a path left without thumbnails from the memory cache.

        An empty entry would still count against CACHE_MAX_SIZE. Must be
        called with the write lock held; a loop over the cache must stop
        right after it.

        Args:
            path (str): The path.
        """
        self._thumbnail_cache.pop(path, None)
        self._path_to_inode.pop(path, None)

    # ------------------------------------------------------------------
    # Maintenance: entries of files and folders that no longer exist.
    #
    # Each cleanup reads its entries first, without touching the file
    # system; the paths are then checked with no transaction open (see
    # utils.check_paths, which keeps the entries of folders that are not
    # available, e.g. an unmounted drive); and the stale entries are
    # deleted in a short write transaction, once their path is confirmed
    # unchanged. CacheCleaner checks the paths of every cleanup at once.
    # ------------------------------------------------------------------

    @staticmethod
    def _metadata_entry_path(value):
        """Return the path of a raw metadata entry.

        Raises:
            Exception: When the entry is corrupted.
        """
        # Value format: mtime(8) + rating(1) + path_len(4) + path + tags
        if len(value) < 13:
            raise ValueError("Metadata entry too short")
        path_len = struct.unpack('I', value[9:13])[0]
        return _path_text(value[13:13 + path_len])

    @staticmethod
    def _same_entry_path(value, path, entry_path):
        """Return whether a raw entry still holds a path.

        A corrupted entry counts as the same: it is deleted anyway.
        """
        try:
            return entry_path(value) == path
        except Exception:
            return True

    def _collect_metadata_entries(self, stop_check=None):
        """Read the metadata entries to check.

        Returns:
            tuple[dict[bytes, str], list[bytes]] | None: Entry key to path,
            and the keys of the corrupted entries; ``None`` when stopped.
        """
        entries, corrupted = {}, []
        if not self._lmdb_env or not self._metadata_db:
            return entries, corrupted
        with self._transaction(db=self._metadata_db, write=False) as txn:
            for key, value in txn.cursor():
                if stop_check and stop_check():
                    return None
                try:
                    entries[bytes(key)] = self._metadata_entry_path(value)
                except Exception:
                    corrupted.append(bytes(key))
        return entries, corrupted

    def _remove_stale_metadata(self, collected, checked):
        """Delete the metadata entries whose file is gone, and corrupted ones.

        Args:
            collected (tuple): As returned by _collect_metadata_entries.
            checked (PathCheck): The check of their paths.

        Returns:
            int: Number of removed entries.
        """
        entries, corrupted = collected
        doomed = [key for key, path in entries.items() if checked.is_gone(path)]
        removed = 0
        if (doomed or corrupted) and self._lmdb_env and self._metadata_db:
            with self._transaction(db=self._metadata_db, write=True) as txn:
                for key in corrupted:
                    removed += bool(txn.delete(key))
                for key in doomed:
                    value = txn.get(key)
                    if value is not None and self._same_entry_path(
                            value, entries[key], self._metadata_entry_path):
                        removed += bool(txn.delete(key))
        if removed:
            logger.info(f"Cleaned up {removed} stale metadata entries.")
        return removed

    def clean_stale_metadata(self, stop_check=None):
        """
        Removes metadata entries from the database for files that no longer exist.

        The entries of files in folders that are not available (e.g. an
        unmounted drive) are kept.

        Args:
            stop_check (Callable[[], bool] | None): Nothing is removed once
                it returns True.

        Returns:
            int: Number of removed entries.
        """
        collected = self._collect_metadata_entries(stop_check)
        if collected is None:
            return 0
        checked = check_paths(collected[0].values(), stop_check)
        if checked is None:
            return 0
        return self._remove_stale_metadata(collected, checked)

    def _collect_directory_entries(self, stop_check=None):
        """Read the directory cache entries to check.

        Returns:
            tuple[dict[bytes, str], list[bytes]] | None: Entry key to folder
            path, and the keys of the corrupted entries; ``None`` when
            stopped.
        """
        entries, corrupted = {}, []
        if not self._lmdb_env or not self._directory_db:
            return entries, corrupted
        with self._transaction(db=self._directory_db, write=False) as txn:
            for key, value in txn.cursor():
                if stop_check and stop_check():
                    return None
                if len(value) < 8:
                    corrupted.append(bytes(key))
                else:
                    entries[bytes(key)] = _path_text(key)
        return entries, corrupted

    def _remove_stale_directories(self, collected, checked):
        """Delete the entries of folders that are gone, and corrupted ones.

        A path that is now a file is gone too.

        Args:
            collected (tuple): As returned by _collect_directory_entries.
            checked (PathCheck): The check of their paths.

        Returns:
            int: Number of removed entries.
        """
        entries, corrupted = collected
        doomed = [key for key, path in entries.items()
                  if checked.is_gone(path)
                  or (checked.exists(path) and not checked.is_dir(path))]
        removed = 0
        if (doomed or corrupted) and self._lmdb_env and self._directory_db:
            with self._transaction(db=self._directory_db, write=True) as txn:
                for key in corrupted + doomed:
                    removed += bool(txn.delete(key))
        if removed:
            logger.info(f"Cleaned up {removed} stale directory cache entries.")
        return removed

    def clean_stale_directories(self, stop_check=None):
        """
        Removes directory cache entries for directories that no longer exist.

        The entries of folders whose parent is not available (e.g. an
        unmounted drive) are kept.

        Args:
            stop_check (Callable[[], bool] | None): Nothing is removed once
                it returns True.

        Returns:
            int: Number of removed entries.
        """
        collected = self._collect_directory_entries(stop_check)
        if collected is None:
            return 0
        checked = check_paths(collected[0].values(), stop_check)
        if checked is None:
            return 0
        return self._remove_stale_directories(collected, checked)

    def _get_tier_for_size(self, requested_size):
        """Determines the ideal thumbnail tier based on the requested size."""
        if requested_size <= 128:
            return 128
        if requested_size <= 256:
            return 256
        return 512

    def mark_broken(self, path, size, mtime, inode, dev_id, error_msg):
        """Marks a thumbnail load as failed with a message."""
        key = (dev_id, struct.pack('Q', inode) if inode is not None else None, size)
        with self._write_lock():
            self._broken_cache[key] = (mtime, error_msg)

    def get_broken_info(self, path, size, mtime, inode, dev_id):
        """Returns the error message if a thumbnail is known to have failed, else
        None."""
        key = (dev_id, struct.pack('Q', inode) if inode is not None else None, size)
        with self._read_lock():
            info = self._broken_cache.get(key)
            if info and info[0] == mtime:
                return info[1]
            return None

    def _resolve_file_identity(self, path, curr_mtime, inode, device_id):
        """Helper to resolve file mtime, device, and inode."""
        mtime = curr_mtime
        dev_id = device_id if device_id is not None else 0
        inode_key = struct.pack('Q', inode) if inode is not None else None

        if mtime is None or dev_id == 0 or not inode_key:
            try:
                stat_res = os.stat(path)
                mtime = stat_res.st_mtime
                dev_id = stat_res.st_dev
                inode_key = struct.pack('Q', stat_res.st_ino)
            except OSError:
                return None, 0, None

        return mtime, dev_id, inode_key

    def _queue_async_load(self, path, size, mtime, dev_id, inode_key):
        """Helper to queue async load."""
        with self._write_lock():
            if (path, size) in self._loading_set:
                # If already queued, promote to process sooner (LIFO)
                if self._cache_loader:
                    self._cache_loader.promote(path, size)
                return

            if not self._cache_loader:
                return

            inode_int = struct.unpack('Q', inode_key)[0] if inode_key else 0

            # Optimistically add to set
            self._loading_set.add((path, size))
            success, dropped = self._cache_loader.enqueue(
                (path, size, mtime, inode_int, dev_id))

            if dropped:
                self._loading_set.discard(dropped)
            elif not success:
                self._loading_set.discard((path, size))

    def preload(self, items):
        """Load thumbnails into memory once those asked for are loaded.

        Args:
            items (list[tuple]): The ``(path, size, mtime, inode, device)``
                of each one, the most useful first. They replace those of
                the previous call still to be loaded.
        """
        if self._cache_loader:
            self._cache_loader.preload(items)

    def stored_thumbnails(self, files, size, stop_check=None):
        """Return which files have a valid thumbnail stored on disk.

        It costs a hundredth of reading the thumbnails, or the files, to
        find it out.

        Args:
            files (Iterable[tuple]): The ``(path, mtime, inode, device)`` of
                each file.
            size (int): Tier of the thumbnails.
            stop_check (Callable[[], bool] | None): Whether to give up.

        Returns:
            set[str]: The paths of the files with a valid thumbnail.
        """
        stored = set()
        if not self._lmdb_env:
            return stored
        databases = {}
        try:
            with self._transaction(buffers=True) as txn:
                for path, mtime, inode, device in files:
                    if stop_check is not None and stop_check():
                        break
                    if not inode or not device or mtime is None:
                        continue
                    if device not in databases:
                        databases[device] = self._get_device_db(
                            device, size, write=False, txn=txn)
                    db = databases[device]
                    value = txn.get(struct.pack('Q', inode), db=db) \
                        if db else None
                    if value is not None and self._is_valid_entry(
                            value, path, mtime):
                        stored.add(path)
        except lmdb.Error as error:
            logger.debug("Could not check the stored thumbnails: %s", error)
        return stored

    @staticmethod
    def _is_valid_entry(value, path, mtime):
        """Return whether a stored thumbnail is that of the file as it is."""
        if len(value) <= 8 or \
                abs(struct.unpack_from('d', value)[0] - mtime) > 0.001:
            return False
        # Old thumbnails for these formats may lack EXIF orientation.
        return value[8:8 + len(THUMBNAIL_CACHE_HEADER)] == \
            THUMBNAIL_CACHE_HEADER or os.path.splitext(path)[1].lower() \
            not in ORIENTATION_SENSITIVE_EXTENSIONS

    def _check_disk_cache(self, path, search_order, mtime, dev_id, inode_key):
        """Helper to check LMDB synchronously."""
        # Only the LMDB read is serialized with invalidate_path; the
        # decoding, the slow part, runs outside the lock.
        self._disk_cache_lock.lock()
        try:
            found = self._read_disk_cache_locked(
                path, search_order, mtime, dev_id, inode_key)
            gen = self._invalidation_gen
        finally:
            self._disk_cache_lock.unlock()
        if found is None:
            return EMPTY_THUMBNAIL

        size, img_data = found
        img = decode_thumbnail(img_data)
        if img.isNull():
            return EMPTY_THUMBNAIL
        with self._write_lock():
            if gen == self._invalidation_gen:
                if path not in self._thumbnail_cache:
                    self._ensure_cache_limit()
                    self._thumbnail_cache[path] = {}
                self._keep_image(path, size, img, mtime)
                self._path_to_inode[path] = (dev_id, inode_key)
        return ThumbnailResult(img, mtime, size)

    def _keep_image(self, path, size, img, mtime):
        """Keep a thumbnail in memory in place of the one it had, if any.

        Must be called with the write lock held.
        """
        sizes = self._thumbnail_cache[path]
        replaced = sizes.get(size)
        if replaced and replaced[0]:
            self._cache_bytes_size -= replaced[0].sizeInBytes()
        sizes[size] = (img, mtime)
        self._cache_bytes_size += img.sizeInBytes()

    def _read_disk_cache_locked(self, path, search_order, mtime, dev_id,
                                inode_key):
        """Returns (size, image bytes) of the first valid tier, or None."""
        if not self._lmdb_env or not inode_key or dev_id == 0:
            return None

        try:
            with self._transaction(write=False) as txn:
                for size in search_order:
                    db = self._get_device_db(dev_id, size, write=False, txn=txn)
                    if not db:
                        continue

                    value_bytes = txn.get(inode_key, db=db)
                    if value_bytes and self._is_valid_entry(
                            value_bytes, path, mtime):
                        payload = value_bytes[8:]
                        if len(payload) >= 8 and payload[:4] in (
                                THUMBNAIL_CACHE_HEADER, LEGACY_THUMBNAIL_CACHE_HEADER):
                            path_len = struct.unpack('I', payload[4:8])[0]
                            img_data = payload[8 + path_len:]
                        else:
                            img_data = payload
                        # bytes() copies out of the LMDB page before txn ends
                        return size, bytes(img_data)
        except Exception as e:
            logger.debug(f"Cache lookup error for {path}: {e}")

        return None

    def get_available_tier(self, path, requested_size, mtime):
        """Returns the best available tier in memory for the given path."""
        target_tier = self._get_tier_for_size(requested_size)
        with self._read_lock():
            cached_sizes = self._thumbnail_cache.get(path)
            if not cached_sizes:
                return 0
            if target_tier in cached_sizes:
                img, cached_mtime = cached_sizes[target_tier]
                if img and not img.isNull() and cached_mtime == mtime:
                    return target_tier
            for size in THUMBNAIL_SIZES:
                if size in cached_sizes:
                    img, cached_mtime = cached_sizes[size]
                    if img and not img.isNull() and cached_mtime == mtime:
                        return size
        return 0

    def get_thumbnail(self, path, requested_size, curr_mtime=None,
                      inode=None, device_id=None, async_load=False,
                      force_refresh=False):
        """
        Safely retrieve a thumbnail from cache, finding the best available size.
        Returns: ThumbnailResult object.
        """
        target_tier = self._get_tier_for_size(requested_size)
        search_order = [target_tier] + \
            sorted([s for s in THUMBNAIL_SIZES if s > target_tier]) + \
            sorted([s for s in THUMBNAIL_SIZES if s < target_tier], reverse=True)

        mtime, dev_id, inode_key = self._resolve_file_identity(
            path, curr_mtime, inode, device_id)

        if mtime is None:
            return EMPTY_THUMBNAIL

        # If force_refresh is True, invalidate existing cache entries for this path
        # and force regeneration.
        if force_refresh:
            logger.debug(f"Forcing refresh for {path}: invalidating cache entries.")
            self.invalidate_path(path)
            return EMPTY_THUMBNAIL  # Signal that it's not in cache, forcing generation

        # Check if known to be broken
        broken_msg = self.get_broken_info(path, target_tier, mtime, inode, device_id)
        if broken_msg:
            return ThumbnailResult(
                self._broken_images.get(target_tier), mtime, target_tier)

        best_img, best_mtime, best_tier = None, 0, 0

        with self._read_lock():
            cached_sizes = self._thumbnail_cache.get(path)
            if cached_sizes:
                for size in search_order:
                    if size in cached_sizes:
                        img, cached_mtime = cached_sizes[size]
                        if img and not img.isNull() and abs(cached_mtime - mtime) < 0.001:
                            if size == target_tier:
                                self._recent_hits.append(path)
                                return ThumbnailResult(img, mtime, size)
                            if not best_img:
                                best_img, best_mtime, best_tier = img, mtime, size
                if best_img:
                    self._recent_hits.append(path)

        if async_load:
            self._queue_async_load(path, target_tier, mtime, dev_id, inode_key)
            return ThumbnailResult(best_img, best_mtime, best_tier)

        res = self._check_disk_cache(path, [target_tier], mtime, dev_id, inode_key)
        if res.image:
            return res
        if best_img:
            return ThumbnailResult(best_img, best_mtime, best_tier)
        other_tiers = [s for s in search_order if s != target_tier]
        return self._check_disk_cache(path, other_tiers, mtime, dev_id, inode_key)

    def _mark_load_complete(self, path, size):
        """Remove item from pending loading set."""
        with self._write_lock():
            # Uncomment to trace individual completions:
            # logger.debug(f"Load complete: {path}")
            self._loading_set.discard((path, size))

    def set_thumbnail(self, path, img, mtime, size, inode=None, device_id=None,
                      block=False):
        """Safely store a thumbnail of a specific size in cache.

        Args:
            path (str): Image path.
            img (QImage): The thumbnail.
            mtime (float): ``st_mtime`` of the image.
            size (int): Thumbnail tier.
            inode (int | None): Inode number; read from the file when None.
            device_id (int | None): Device id; read from the file when None.
            block (bool): Wait for room in the write queue. Only the
                scanner workers pass True, and they also encode the image
                here, in parallel: the single writer thread then only
                writes.

        Returns:
            bool: Whether the thumbnail was stored.
        """
        if not img or img.isNull() or size not in THUMBNAIL_SIZES:
            return False

        if inode is not None and device_id is not None:
            dev_id = device_id
            inode_key = struct.pack('Q', inode)
        else:
            dev_id = self._get_device_id(path)
            inode_key = self._get_inode_key(path)

        if not inode_key or dev_id == 0:
            return False

        with self._write_lock():
            if path not in self._thumbnail_cache:
                self._ensure_cache_limit()
                self._thumbnail_cache[path] = {}
            else:
                # Mark as recently used (LRU behavior).
                self._thumbnail_cache.move_to_end(path)

            self._keep_image(path, size, img, mtime)
            self._path_to_inode[path] = (dev_id, inode_key)

        # Enqueue asynchronous write to LMDB
        if self._cache_writer:
            data = self._image_to_bytes(img) if block else None
            self._cache_writer.enqueue(
                (dev_id, inode_key, img, mtime, size, path, data), block=block)
        self.thumbnail_loaded.emit(path, size)
        return True

    def invalidate_path(self, path):
        """Removes all cached data for a specific path from memory and disk."""
        self._disk_cache_lock.lock()
        try:
            device_id = self._get_device_id(path)
            inode_key = self._get_inode_key(path)
            with self._write_lock():
                self._invalidation_gen += 1
                cached_sizes = self._thumbnail_cache.pop(path, {})
                for img, _ in cached_sizes.values():
                    if img:
                        self._cache_bytes_size -= img.sizeInBytes()
                inode_info = self._path_to_inode.pop(path, None)
                if inode_info:
                    device_id, inode_key = inode_info
                for size in THUMBNAIL_SIZES:
                    self._broken_cache.pop((device_id, inode_key, size), None)

            if self._cache_writer:
                self._cache_writer.invalidate_thumbnail(path, device_id, inode_key)
            else:
                self._delete_from_lmdb(path, device_id, inode_key)
        finally:
            self._disk_cache_lock.unlock()

    def forget_files(self, files):
        """Remove everything cached about files that were deleted.

        The memory copies are dropped at once. The thumbnails, metadata,
        region lists and region thumbnails on disk are removed by the writer
        thread, after the writes already queued, so this does not block.

        Args:
            files (Mapping[str, tuple | None]): Deleted path to its
                ``(st_dev, st_ino)`` identity (the inode as an integer or as
                its packed bytes), or ``None`` when unknown.
        """
        identities = {}
        with self._write_lock():
            self._invalidation_gen += 1
            for path, identity in files.items():
                for img, _ in self._thumbnail_cache.pop(path, {}).values():
                    if img:
                        self._cache_bytes_size -= img.sizeInBytes()
                cached_identity = self._path_to_inode.pop(path, None)
                if not identity or not identity[0] or identity[1] is None:
                    identity = cached_identity
                if identity and identity[0] and identity[1] is not None:
                    device_id, inode = identity
                    if isinstance(inode, int):
                        inode = struct.pack('Q', inode)
                    identity = (int(device_id), bytes(inode))
                    for size in THUMBNAIL_SIZES:
                        self._broken_cache.pop((*identity, size), None)
                else:
                    identity = None
                identities[path] = identity
        if identities and self._cache_writer:
            # The second field is a unique key: the writer keeps only the
            # last item of each key.
            self._cache_writer.enqueue(
                (0, object(), None, 0, CACHE_FORGET_FILES_MARKER, None,
                 identities), block=False)

    def _find_stored_identities(self, txn, paths):
        """Find the identities under which some paths are stored.

        Args:
            txn (lmdb.Transaction): A transaction with buffers.
            paths (set[str]): The paths.

        Returns:
            set[tuple[str, int, bytes]]: ``(path, device, inode key)``.
        """
        found = set()
        for db, entry_path in ((self._metadata_db, self._metadata_entry_path),
                               (self._regions_db, self._record_path)):
            for key, value in txn.cursor(db=db):
                try:
                    path = entry_path(value)
                    if path in paths:
                        dev, inode_hex = bytes(key).decode('ascii').split('-')
                        found.add((path, int(dev), bytes.fromhex(inode_hex)))
                except (ValueError, struct.error):
                    continue  # Corrupted: left to the cache maintenance.
        return found

    def _remove_forgotten_files(self, files):
        """Delete from disk the entries of deleted files (see forget_files).

        Runs in the writer thread. An entry that names another path is kept
        when that path is still the same file: the inode was reused, or the
        file has another hard link.

        Args:
            files (dict[str, tuple[int, bytes] | None]): Path to identity.
        """
        if not self._lmdb_env:
            return
        doomed = []  # (database, key)
        others = []  # (database, key, stored path, identity)
        with self._transaction(buffers=True) as txn:
            targets = {(path, *identity) for path, identity in files.items()
                       if identity}
            unknown = {path for path, identity in files.items()
                       if not identity}
            if unknown:
                targets |= self._find_stored_identities(txn, unknown)

            def collect(db, key, value, entry_path, target):
                path, device_id, inode_key = target
                try:
                    stored = entry_path(value)
                except (ValueError, struct.error):
                    stored = None
                if stored and stored != path:
                    others.append((db, bytes(key), stored,
                                   (device_id, inode_key)))
                else:
                    doomed.append((db, bytes(key)))

            crops = txn.cursor(db=self._region_crops_db)
            for target in targets:
                _path, device_id, inode_key = target
                file_key = f"{device_id}-{inode_key.hex()}".encode('ascii')
                entries = [
                    (self._metadata_db, file_key, self._metadata_entry_path),
                    (self._regions_db, file_key, self._record_path)]
                entries.extend(
                    (self._get_device_db(device_id, size), inode_key,
                     self._thumbnail_entry_path) for size in THUMBNAIL_SIZES)
                for db, key, entry_path in entries:
                    value = txn.get(key, db=db) if db is not None else None
                    if value is not None:
                        collect(db, key, value, entry_path, target)
                prefix = file_key + b'-'
                found = crops.set_range(prefix)
                while found and bytes(crops.key()).startswith(prefix):
                    collect(self._region_crops_db, crops.key(), crops.value(),
                            self._record_path, target)
                    found = crops.next()

        # The files are checked with no transaction open.
        in_use = {}
        for db, key, stored, identity in others:
            if (stored, identity) not in in_use:
                try:
                    st = os.stat(stored)
                    in_use[stored, identity] = identity == (
                        st.st_dev, struct.pack('Q', st.st_ino))
                except (OSError, ValueError):
                    in_use[stored, identity] = False
            if not in_use[stored, identity]:
                doomed.append((db, key))
        if doomed:
            with self._transaction(write=True) as txn:
                for db, key in doomed:
                    txn.delete(key, db=db)

    def remove_if_missing(self, paths_to_check, checked=None):
        """Remove cache entries for files that no longer exist on disk.

        The files in folders that are not available (e.g. an unmounted
        drive) are kept.

        Args:
            paths_to_check: Unused: every file in the memory cache is
                checked.
            checked (PathCheck | None): A check made in advance (see
                CacheCleaner); the files are checked now when ``None``.

        Returns:
            int: Number of removed entries.
        """
        with self._read_lock():
            cached_paths = list(self._thumbnail_cache.keys())
        if checked is None:
            checked = check_paths(cached_paths)
        to_remove = [path for path in cached_paths if checked.is_gone(path)]

        if to_remove:
            entries_to_delete = []
            with self._write_lock():
                for path in to_remove:
                    if path in self._thumbnail_cache:
                        cached_sizes = self._thumbnail_cache.pop(path)
                        for img, _ in cached_sizes.values():
                            if img:
                                self._cache_bytes_size -= img.sizeInBytes()
                    inode_info = self._path_to_inode.pop(path, None)
                    entries_to_delete.append((path, inode_info))
            # Delete from LMDB outside the lock
            self._delete_thumbnails([info for _path, info in entries_to_delete
                                     if info])
            logger.info(f"Removed {len(to_remove)} missing entries from cache")

        return len(to_remove)

    @staticmethod
    def _thumbnail_entry_path(value):
        """Return the path stored in a raw thumbnail entry, or ``None``."""
        if len(value) < 16 or bytes(value[8:12]) not in (
                THUMBNAIL_CACHE_HEADER, LEGACY_THUMBNAIL_CACHE_HEADER):
            return None
        path_len = struct.unpack('I', value[12:16])[0]
        if not path_len:
            return None
        return _path_text(value[16:16 + path_len])

    def _collect_thumbnail_entries(self, stop_check=None):
        """Read the thumbnail entries to check.

        Returns:
            dict | None: Database name to ``(device id, entries)``, where each
            entry is ``(key, path, inode)``; ``None`` when stopped.
        """
        collected = {}
        if not self._lmdb_env:
            return collected
        # Named databases, one per device and size: "dev_{id}_{size}".
        for db_name in [name for name in list(self._db_handles)
                        if name.startswith(b'dev_')]:
            if stop_check and stop_check():
                return None
            try:
                parts = db_name.decode('utf-8').split('_')
                db_dev = int(parts[1]) if len(parts) >= 3 else 0
                db = self._get_db(db_name)
                entries = []
                # Buffers: only the header of each thumbnail is copied.
                with self._transaction(db=db, write=False,
                                       buffers=True) as txn:
                    for key, value in txn.cursor():
                        if stop_check and stop_check():
                            return None
                        if len(key) != 8:
                            continue
                        path = self._thumbnail_entry_path(value)
                        if path:
                            entries.append((bytes(key), path,
                                            struct.unpack('Q', key)[0]))
                collected[db_name] = (db_dev, entries)
            except Exception as e:
                logger.error(f"Error reading DB {db_name}: {e}")
        return collected

    def _remove_stale_thumbnails(self, collected, checked, stop_check=None):
        """Delete the thumbnails whose file is gone or is now another file.

        Args:
            collected (dict): As returned by _collect_thumbnail_entries.
            checked (PathCheck): The check of their paths.
            stop_check (Callable[[], bool] | None): Polled between databases.

        Returns:
            int: Number of removed entries.
        """
        removed = 0
        for db_name, (db_dev, entries) in collected.items():
            if stop_check and stop_check():
                break
            doomed = []
            for key, path, inode in entries:
                identity = checked.identity(path)
                if identity is not None:
                    if identity != (db_dev, inode):
                        doomed.append((key, path))
                elif checked.is_gone(path):
                    doomed.append((key, path))
            if not doomed:
                continue
            try:
                with self._transaction(db=self._get_db(db_name),
                                       write=True) as txn:
                    for key, path in doomed:
                        value = txn.get(key)
                        if value is not None and \
                                self._thumbnail_entry_path(value) == path:
                            removed += bool(txn.delete(key))
            except Exception as e:
                logger.error(f"Error cleaning DB {db_name}: {e}")
        return removed

    def clean_orphans(self, stop_check=None):
        """
        Scans the LMDB database for entries where the original file no longer exists.

        Thumbnails, region lists and region thumbnails of files that are gone
        or are now another file are removed. The entries of files in folders
        that are not available (e.g. an unmounted drive) are kept. This is a
        heavy operation and should be run in a background thread.

        Args:
            stop_check (Callable[[], bool] | None): Nothing more is removed
                once it returns True.

        Returns:
            int: Number of removed entries.
        """
        thumbnails = self._collect_thumbnail_entries(stop_check)
        regions = (self._collect_region_entries(stop_check)
                   if thumbnails is not None else None)
        if regions is None:
            return 0
        paths = {entry[1] for _dev, entries in thumbnails.values()
                 for entry in entries}
        paths.update(regions.paths())
        checked = check_paths(paths, stop_check)
        if checked is None:
            return 0
        removed = self._remove_stale_thumbnails(thumbnails, checked, stop_check)
        if not (stop_check and stop_check()):
            removed += self._remove_stale_regions(regions, checked)
        return removed

    def _collect_region_entries(self, stop_check=None):
        """Read the region lists and region thumbnails to check.

        Returns:
            _RegionEntries | None: The entries; ``None`` when stopped.
        """
        collected = _RegionEntries()
        if not self._lmdb_env or not self._regions_db or not self._region_crops_db:
            return collected
        from .regionutils import regions_from_json

        try:
            # Buffers: the image of each region thumbnail is not copied.
            with self._transaction(write=False, buffers=True) as txn:
                for key, value in txn.cursor(db=self._regions_db):
                    if stop_check and stop_check():
                        return None
                    record = self._unpack_path_record(value)
                    if record is None:
                        collected.corrupted_regions.append(bytes(key))
                        continue
                    try:
                        geoms = {region.geom
                                 for region in regions_from_json(record[2])}
                    except Exception:
                        geoms = None  # Unreadable: removed below.
                    collected.regions.append((
                        bytes(key), bytes(key).decode('utf-8', errors='replace'),
                        record[1], geoms))
                for key, value in txn.cursor(db=self._region_crops_db):
                    if stop_check and stop_check():
                        return None
                    # Key: "<dev>-<inode hex>-<geometry>-m<margin>"
                    parts = bytes(key).decode('utf-8', errors='replace').split('-')
                    path = self._record_path(value)
                    if path is None or len(parts) < 4:
                        collected.corrupted_crops.append(bytes(key))
                        continue
                    collected.crops.append(
                        (bytes(key), "-".join(parts[:2]), path, parts[2]))
        except Exception as e:
            logger.error(f"Error reading region cache: {e}")
            return _RegionEntries()
        return collected

    def _remove_stale_regions(self, collected, checked):
        """Delete the region lists and region thumbnails no longer used.

        A region list is stale when it cannot be read, or when its file is
        gone or is now another file. A region thumbnail is stale in the same
        cases and also when the region list of its file no longer has a
        region with its geometry (the region was moved or deleted). Entries
        of files that could not be checked (e.g. on an unmounted drive) are
        kept.

        Args:
            collected (_RegionEntries): As returned by
                _collect_region_entries.
            checked (PathCheck): The check of their paths.

        Returns:
            int: Number of removed entries.
        """
        def same_file(path, file_key):
            """True for the same file, False when gone or replaced, else None."""
            identity = checked.identity(path)
            if identity is not None:
                return file_key == \
                    f"{identity[0]}-{struct.pack('Q', identity[1]).hex()}"
            return False if checked.is_gone(path) else None

        stale_regions = [(key, None) for key in collected.corrupted_regions]
        live_geoms = {}  # file key -> geometry keys of its indexed regions
        for key, file_key, path, geoms in collected.regions:
            if geoms is None or same_file(path, file_key) is False:
                stale_regions.append((key, path))
            else:
                live_geoms[file_key] = geoms
        stale_crops = [(key, None) for key in collected.corrupted_crops]
        for key, file_key, path, geom in collected.crops:
            geoms = live_geoms.get(file_key)
            if same_file(path, file_key) is False or \
                    (geoms is not None and geom not in geoms):
                stale_crops.append((key, path))
        if not stale_regions and not stale_crops:
            return 0

        removed = 0
        try:
            with self._transaction(write=True) as txn:
                for db, stale in ((self._regions_db, stale_regions),
                                  (self._region_crops_db, stale_crops)):
                    for key, path in stale:
                        value = txn.get(key, db=db)
                        if value is None:
                            continue
                        # Rewritten for another file since it was read.
                        record = self._unpack_path_record(value)
                        if path is not None and record is not None and \
                                record[1] != path:
                            continue
                        removed += bool(txn.delete(key, db=db))
        except Exception as e:
            logger.error(f"Error cleaning region cache: {e}")
        return removed

    def _clean_region_orphans(self, stop_check=None):
        """Remove region lists and region thumbnails that are no longer used.

        See _remove_stale_regions. The entries of files in folders that are
        not available (e.g. an unmounted drive) are kept.

        Returns:
            int: The number of entries removed.
        """
        collected = self._collect_region_entries(stop_check)
        if collected is None:
            return 0
        checked = check_paths(collected.paths(), stop_check)
        if checked is None:
            return 0
        return self._remove_stale_regions(collected, checked)

    def collect_maintenance_entries(self, stop_check=None):
        """Read every entry the cache maintenance checks.

        Only the caches are read: the files are checked afterwards (see
        CacheCleaner and apply_maintenance).

        Returns:
            CacheMaintenanceEntries | None: The entries; ``None`` when
            stopped.
        """
        metadata = self._collect_metadata_entries(stop_check)
        directories = (self._collect_directory_entries(stop_check)
                       if metadata is not None else None)
        thumbnails = (self._collect_thumbnail_entries(stop_check)
                      if directories is not None else None)
        regions = (self._collect_region_entries(stop_check)
                   if thumbnails is not None else None)
        if regions is None:
            return None
        with self._read_lock():
            memory = list(self._thumbnail_cache.keys())
        return CacheMaintenanceEntries(metadata, directories, memory,
                                       thumbnails, regions)

    def apply_maintenance(self, entries, checked, stop_check=None):
        """Remove the stale entries found by checking ``entries.paths()``.

        Args:
            entries (CacheMaintenanceEntries): As returned by
                collect_maintenance_entries.
            checked (PathCheck): The check of their paths.
            stop_check (Callable[[], bool] | None): Nothing more is removed
                once it returns True.

        Returns:
            int: Number of removed entries.
        """
        removed = self._remove_stale_directories(entries.directories, checked)
        removed += self._remove_stale_metadata(entries.metadata, checked)
        removed += self.remove_if_missing([], checked)
        if not (stop_check and stop_check()):
            removed += self._remove_stale_thumbnails(entries.thumbnails,
                                                     checked, stop_check)
        if not (stop_check and stop_check()):
            removed += self._remove_stale_regions(entries.regions, checked)
        return removed

    def clear_cache(self):
        """Clear the in-memory cache and delete the file of the disk cache.

        The environment is closed, its file deleted and a new one created,
        which takes the same time whatever the size of the cache and gives
        the disk space back at once. When the cache is being used, nothing
        is cleared.

        Raises:
            CacheBusyError: Another thread, or another running instance of
                the application, is using the cache.
            OSError: The file could not be deleted.
        """
        if self._lmdb_env is not None:
            writer = self._cache_writer
            with writer.suspended(_CACHE_BUSY_WAIT_MS) if writer \
                    else nullcontext():
                with self._disconnected(_CACHE_BUSY_WAIT_MS):
                    self._delete_cache_file()
            logger.info("LMDB cache cleared.")
        with self._write_lock():
            # A thumbnail read from the old file is not kept in memory.
            self._invalidation_gen += 1
            self._thumbnail_cache.clear()
            self._path_to_inode.clear()
            self._cache_bytes_size = 0
            self._broken_cache.clear()

    @staticmethod
    def _delete_cache_file():
        """Delete the data file of the closed environment.

        Every process with the environment open keeps a shared lock on the
        first byte of its lock file, so an exclusive one is only granted when
        there is no other. The lock file is not deleted: a process that is
        opening the environment waits for that lock, and it must share the
        lock file with those that come later.

        Raises:
            CacheBusyError: Another process has the environment open.
            OSError: The file could not be deleted.
        """
        with open(os.path.join(CACHE_PATH, "lock.mdb"), "ab") as lock_file:
            try:
                fcntl.lockf(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, 0)
            except (BlockingIOError, PermissionError) as e:
                raise CacheBusyError(
                    "Another process is using the thumbnail cache") from e
            Path(CACHE_PATH, "data.mdb").unlink(missing_ok=True)

    @staticmethod
    def _remove_cleared_cache_files():
        """Delete the files of a cache cleared by a previous version.

        Until 2.0 the cache was emptied when clearing it, and its files were
        deleted on the next start.
        """
        marker = _cache_removal_marker()
        if not os.path.exists(marker):
            return
        try:
            if os.path.isdir(CACHE_PATH):
                shutil.rmtree(CACHE_PATH)
            os.remove(marker)
            logger.info("Removed the files of the cleared thumbnail cache.")
        except OSError as e:
            logger.warning(f"Cannot remove the cleared cache files: {e}")

    def _pack_item(self, item):
        """Return where and what to write for a queued item.

        Args:
            item (tuple): See CacheWriter.enqueue.

        Returns:
            tuple[bytes, bytes, bytes] | None: The name of the database, the
            key and the value; None when there is nothing to write.
        """
        marker = item[4]
        if marker == CACHE_WRITE_REGIONS_MARKER:
            dev_id, inode_key, _, stamp, _, path, payload = item
            return (REGIONS_DB_NAME, f"{dev_id}-{inode_key.hex()}".encode('utf-8'),
                    self._pack_path_record(stamp, path, payload))
        if marker == CACHE_WRITE_REGION_CROP_MARKER:
            _, crop_key, _, mtime, _, path, image_bytes = item
            return (REGION_CROPS_DB_NAME, crop_key,
                    self._pack_path_record(mtime, path, image_bytes))
        if marker == -1:  # Metadata
            dev_id, inode_key, _, ctime, _, _, (tags, rating, path) = item
            path_bytes = _path_bytes(path)
            try:
                rating_byte = min(max(int(rating or 0), 0), 255)
            except (TypeError, ValueError):
                rating_byte = 0
            return (METADATA_DB_NAME, f"{dev_id}-{inode_key.hex()}".encode('utf-8'),
                    struct.pack('d', ctime) + bytes([rating_byte])
                    + struct.pack('I', len(path_bytes)) + path_bytes
                    + "\0".join(tags).encode('utf-8'))

        device_id, inode_key, img, mtime, size = item[:5]
        path = item[5] if len(item) > 5 else None
        # The scanner workers queue the image already encoded (see
        # set_thumbnail); the other producers leave it to this thread.
        img_data = item[6] if len(item) > 6 else None
        if not img_data:
            img_data = (self._image_to_bytes(img)
                        if img and not img.isNull() else None)
        if not img_data:
            return None
        path_bytes = _path_bytes(path)
        return (self._device_db_name(device_id, size), inode_key,
                struct.pack('d', mtime) + THUMBNAIL_CACHE_HEADER
                + struct.pack('I', len(path_bytes)) + path_bytes + img_data)

    def _batch_write_to_lmdb(self, batch):
        """Apply a batch of queued items to LMDB, in order.

        The items are written in a single transaction, or in one before and
        another after each removal of deleted files.
        """
        pending = []
        for item in batch:
            if item[4] != CACHE_FORGET_FILES_MARKER:
                pending.append(item)
                continue
            self._write_items(pending)
            pending = []
            try:
                self._remove_forgotten_files(item[6])
            except lmdb.Error as e:
                logger.error(f"Error removing deleted files from LMDB: {e}")
        self._write_items(pending)

    def _write_items(self, batch):
        """Write some queued items to LMDB in a single transaction."""
        if not self._lmdb_env or not batch:
            return

        # The data is prepared out of the transaction.
        entries = []
        for item in batch:
            try:
                entry = self._pack_item(item)
            except Exception:  # One item must not lose the whole batch.
                logger.exception("Error preparing an entry of the LMDB cache")
                continue
            if entry is not None:
                entries.append(entry)
        if not entries:
            return

        try:
            size = sum(len(value) for _name, _key, value in entries)
            self._make_room(size)
            try:
                self._write_entries(entries)
            except lmdb.MapFullError:
                self._make_room(size, force=True)
                self._write_entries(entries)
        except lmdb.Error as e:
            logger.error(f"Error committing batch to LMDB: {e}")

    def _write_entries(self, entries):
        """Write (database name, key, value) entries in one transaction."""
        with self._write_transaction() as txn:
            for name, key, value in entries:
                txn.put(key, value, db=self._get_db(name, txn))

    def _database_pages(self):
        """Return the number of pages each database of the cache uses."""
        pages = {}
        with self._transaction() as txn:
            for name, db in list(self._db_handles.items()):
                stat = txn.stat(db)
                pages[name] = (stat['branch_pages'] + stat['leaf_pages']
                               + stat['overflow_pages'])
        return pages

    def _make_room(self, size, force=False):
        """Discard images when the disk cache is almost full.

        LMDB has a maximum size and writes nothing more once it is reached,
        not even metadata. The images discarded, thumbnails or regions, are
        generated again when they are shown. Nobody knows which ones are
        used less (reading them is not recorded), so they are runs of keys
        from random places of the largest databases. The space of a
        transaction is only free after it ends, and deleting needs some too:
        they are small, and start before the cache is full.

        Args:
            size (int): Bytes about to be written.
            force (bool): Discard images in any case.

        Raises:
            lmdb.Error: There is not even room to delete.
        """
        page_size = self._lmdb_env.stat()['psize']
        capacity = DISK_CACHE_MAX_BYTES // page_size
        pages = self._database_pages()
        used = sum(pages.values())
        needed = size // page_size
        limit = int(capacity * _DISK_CACHE_HIGH) - needed
        if not force and used < limit:
            return
        # Each image needs its pages together: free more than its size.
        target = min(used, limit) - max(int(capacity * _DISK_CACHE_FREED),
                                        2 * needed)
        images = {name: count for name, count in pages.items()
                  if name == REGION_CROPS_DB_NAME or name.startswith(b'dev_')}
        logger.info("The thumbnail cache is full: discarding %d MB",
                    (used - target) * page_size >> 20)
        while used > target:
            name = max(images, key=images.get, default=None)
            if name is None or not images[name]:
                return
            with self._transaction(write=True) as txn:
                db = self._db_handles[name]
                cursor = txn.cursor(db)
                _move_to_random_key(cursor)
                for _ in range(_DISCARDED_RUN):
                    if not cursor.delete():
                        break
                stat = txn.stat(db)
            left = (stat['branch_pages'] + stat['leaf_pages']
                    + stat['overflow_pages'])
            used -= images[name] - left
            images[name] = left

    def _delete_thumbnails(self, identities):
        """Delete the thumbnails of some files, in one transaction.

        Args:
            identities (list[tuple[int, bytes]]): Device and inode key of
                each file.
        """
        if not self._lmdb_env or not identities:
            return
        try:
            with self._transaction(write=True) as txn:
                for device_id, inode_key in identities:
                    for size in THUMBNAIL_SIZES:
                        db = self._get_device_db(device_id, size)
                        if db is not None:
                            txn.delete(inode_key, db=db)
        except lmdb.Error as e:
            logger.error(f"Error deleting from LMDB: {e}")

    def _delete_from_lmdb(self, path, device_id=None, inode_key=None):
        """Delete all thumbnail sizes for a path from LMDB."""
        if device_id is None or inode_key is None:
            device_id = self._get_device_id(path)
            inode_key = self._get_inode_key(path)
        if inode_key and device_id:
            self._delete_thumbnails([(device_id, inode_key)])

    @staticmethod
    def _image_to_bytes(img):
        """Encode a thumbnail: JPEG if it is opaque, PNG otherwise.

        A JPEG of this quality cannot be told from the thumbnail, takes less
        than half the space of the PNG and is written and read several times
        faster.
        """
        modes = _JPEG_FORMATS.get(img.format())
        if modes is not None and sys.byteorder == "little":
            try:
                mode, raw_mode = modes
                output = BytesIO()
                Image.frombuffer(
                    mode, (img.width(), img.height()), img.constBits(), "raw",
                    raw_mode, img.bytesPerLine(), 1).save(
                        output, "JPEG", quality=_THUMBNAIL_JPEG_QUALITY,
                        subsampling=0)
                return output.getvalue()
            except Exception as e:
                logger.warning(f"Could not encode a thumbnail as JPEG: {e}")
        buf = None
        try:
            ba = QByteArray()
            buf = QBuffer(ba)
            if not buf.open(QIODevice.WriteOnly):
                logger.error("Failed to open buffer for image conversion")
                return None

            # For PNG, Qt maps quality to zlib level (100 = none, -1 = 6).
            # 80 gives level ~1: much faster encoding, slightly bigger files.
            if not img.save(buf, "PNG", _THUMBNAIL_PNG_QUALITY):
                logger.warning(f"Failed to save QImage to buffer for {img.size()} (first attempt). Retrying with ARGB32.")
                # libpng errors (like "Incorrect data in iCCP") can cause save() topi
                # fail.
                # Converting to a standard format strips problematic metadata/profiles.
                ba.clear()
                buf.seek(0)
                if not img.convertToFormat(QImage.Format_ARGB32).save(
                        buf, "PNG", _THUMBNAIL_PNG_QUALITY):
                    logger.error(f"Failed to save QImage to buffer for {img.size()} (second attempt).")
                    logger.error("Failed to save image to buffer")
                    return None
            return ba.data()
        except Exception as e:
            logger.error(f"Error converting image to bytes: {e}")
            return None
        finally:
            if buf:
                buf.close()

    def get_cache_stats(self):
        """Get current cache statistics."""
        with self._read_lock():
            # Count all thumbnails, including different sizes of the same image.
            count = sum(len(sizes) for sizes in self._thumbnail_cache.values())
            size = self._cache_bytes_size
        return count, size

    def rename_entry(self, old_path, new_path):
        """Move a cache entry from one path to another."""
        # Get new identity to check for cross-filesystem moves
        try:
            stat_info = os.stat(new_path)
            new_dev = stat_info.st_dev
            new_inode_key = struct.pack('Q', stat_info.st_ino)
        except OSError:
            return False

        entries_to_rewrite = []
        old_inode_info = None

        with self._write_lock():
            if old_path not in self._thumbnail_cache:
                return False

            if new_path != old_path:
                # The file that had the new name, if any, is gone.
                for img, _ in self._thumbnail_cache.pop(new_path, {}).values():
                    if img:
                        self._cache_bytes_size -= img.sizeInBytes()
            self._thumbnail_cache[new_path] = self._thumbnail_cache.pop(old_path)
            old_inode_info = self._path_to_inode.pop(old_path, None)

            if old_inode_info:
                self._path_to_inode[new_path] = (new_dev, new_inode_key)
                # Always prepare data to persist to update the embedded path in LMDB
                for size, (img, mtime) in self._thumbnail_cache[new_path].items():
                    entries_to_rewrite.append((size, img, mtime))

        # Perform LMDB operations outside the lock
        if not old_inode_info:
            return False

        old_dev, old_inode = old_inode_info

        # Only delete old key if physical identity changed (cross-filesystem moves)
        if old_inode_info != (new_dev, new_inode_key):
            self._delete_from_lmdb(old_path, device_id=old_dev, inode_key=old_inode)

        if self._cache_writer:
            for size, img, mtime in entries_to_rewrite:
                self._cache_writer.enqueue(
                    (new_dev, new_inode_key, img, mtime, size, new_path),
                    block=False)

        return True

    @contextmanager
    def generation_lock(self, path, size, curr_mtime=None, inode=None,
                        device_id=None):
        """
        Context manager to coordinate thumbnail generation between threads.
        Prevents double work: if one thread is generating, others wait.

        Yields:
            bool: True if the caller should generate the thumbnail.
                  False if the caller waited and should check cache again.
        """
        # Resolve identity for locking key
        _, dev_id, inode_key = self._resolve_file_identity(
            path, curr_mtime, inode, device_id)

        if not inode_key or dev_id == 0:
            # Cannot lock reliably without stable ID, allow generation
            yield True
            return

        key = (dev_id, inode_key, size)
        future = None
        owner = False

        self._futures_lock.lock()
        if key in self._futures:
            future = self._futures[key]
        else:
            future = GenerationFuture()
            self._futures[key] = future
            owner = True
        self._futures_lock.unlock()

        if owner:
            try:
                yield True
            finally:
                future.complete()
                self._futures_lock.lock()
                if key in self._futures and self._futures[key] is future:
                    del self._futures[key]
                self._futures_lock.unlock()
        else:
            # Another thread is generating, wait for it
            future.wait()
            yield False


@dataclass
class _RegionEntries:
    """Region lists and region thumbnails read by the cache maintenance.

    Attributes:
        regions (list): ``(key, file key, path, geometry keys)`` of each
            region list; the geometry keys are ``None`` when unreadable.
        crops (list): ``(key, file key, path, geometry key)`` of each region
            thumbnail.
        corrupted_regions (list[bytes]): Keys of unreadable region lists.
        corrupted_crops (list[bytes]): Keys of unreadable region thumbnails.
    """
    regions: list = field(default_factory=list)
    crops: list = field(default_factory=list)
    corrupted_regions: list = field(default_factory=list)
    corrupted_crops: list = field(default_factory=list)

    def paths(self):
        """Return the paths of the files the entries belong to."""
        return {entry[2] for entry in self.regions} | \
            {entry[2] for entry in self.crops}


@dataclass
class CacheMaintenanceEntries:
    """Every entry read by the cache maintenance (see ThumbnailCache).

    Attributes:
        metadata (tuple): Metadata entries and corrupted keys.
        directories (tuple): Folder entries and corrupted keys.
        memory (list[str]): Paths in the memory cache.
        thumbnails (dict): Thumbnail entries per database.
        regions (_RegionEntries): Region lists and region thumbnails.
    """
    metadata: tuple
    directories: tuple
    memory: list
    thumbnails: dict
    regions: _RegionEntries

    def paths(self):
        """Return every file and folder path the maintenance checks."""
        paths = set(self.metadata[0].values())
        paths.update(self.directories[0].values())
        paths.update(self.memory)
        for _dev, entries in self.thumbnails.values():
            paths.update(entry[1] for entry in entries)
        paths.update(self.regions.paths())
        return paths

    def devices(self):
        """Return the devices in which the files and folders were.

        Returns:
            dict[str, set[int]]: Path to its devices. A folder has those of
            the files in it.
        """
        devices = collections.defaultdict(set)
        # Keys: "<dev>-<inode hex>"
        for key, path in self.metadata[0].items():
            devices[path].add(key.split(b'-', 1)[0])
        for entry in (*self.regions.regions, *self.regions.crops):
            devices[entry[2]].add(entry[1].split('-', 1)[0])
        for dev, entries in self.thumbnails.values():
            for entry in entries:
                devices[entry[1]].add(dev)
        result = {}
        for path, values in devices.items():
            numbers = set()
            for value in values:
                try:
                    numbers.add(int(value))
                except ValueError:
                    continue  # A damaged key.
            numbers.discard(0)
            result[path] = numbers
        folders = collections.defaultdict(set)
        for path, numbers in result.items():
            folders[os.path.dirname(path)] |= numbers
        for folder in self.directories[0].values():
            if folder in folders:
                result[folder] = folders[folder]
        return result


class CacheCleaner(QThread):
    """Background thread removing the cache entries of deleted files.

    It cleans the folder, metadata, thumbnail and region caches. The entries
    of files in folders that are not available (e.g. an unmounted drive) are
    kept (see utils.check_paths). The files are checked by an abandonable
    daemon thread with no cache transaction open (see
    utils.call_abandonable), so stop() returns at once even while a slow or
    disconnected mount is being checked.

    Signals:
        finished_clean (int): Number of removed entries. Not emitted when
            stopped.
        progress (int, int): Paths checked so far and total.
        clean_failed (str): Error message.
    """
    finished_clean = Signal(int)
    progress = Signal(int, int)
    clean_failed = Signal(str)

    def __init__(self, cache):
        super().__init__()
        self.setObjectName("CacheCleanerThread")
        self.cache = cache
        self._is_running = True

    def request_stop(self):
        """Ask the thread to stop, without waiting for it."""
        self._is_running = False

    def stop(self):
        """Signals the thread to stop and waits for it, for a bounded time."""
        stop_thread(self)

    def _stopped(self):
        return not self._is_running

    def run(self):
        self.setPriority(QThread.LowPriority)
        if not self._is_running:
            return
        try:
            entries = self.cache.collect_maintenance_entries(self._stopped)
            if entries is None:
                return
            done, checked = call_abandonable(
                lambda stopped, progress: check_paths(
                    entries.paths(), stopped, progress,
                    devices=entries.devices()),
                self._stopped, self.progress.emit, name="CacheCheck")
            if not done or checked is None or self._stopped():
                return
            removed_count = self.cache.apply_maintenance(entries, checked,
                                                         self._stopped)
        except Exception as exc:  # noqa: BLE001 - reported to the user
            logger.exception("Cache maintenance failed")
            self.clean_failed.emit(str(exc))
            return
        if self._is_running:
            self.finished_clean.emit(removed_count)


class ThumbnailGenerator(QThread):
    """
    Background thread to generate thumbnails for a specific size for a list of
    already discovered files.
    """
    generation_complete = Signal()
    progress = Signal(int, int)  # processed, total

    class SignalEmitter(QObject):
        """Helper to emit signals from runnables to the main thread."""
        progress_tick = Signal()

        def emit_progress(self):
            self.progress_tick.emit()

    def __init__(self, cache, paths, size, thread_pool_manager,
                 force_thumbnail_refresh=False, known_files=()):
        """
        Args:
            cache (ThumbnailCache): Where the thumbnails are stored.
            paths (list[str]): The files.
            size (int): Tier of the thumbnails.
            thread_pool_manager (ThreadPoolManager): Gives the thread pool.
            force_thumbnail_refresh (bool): Generate them all again.
            known_files (Iterable[tuple]): The ``(path, mtime, inode,
                device)`` of files just scanned. Those with a thumbnail
                stored are left out at once, without opening the file.
        """
        super().__init__()
        self._known_files = () if force_thumbnail_refresh else known_files
        self._added = set()  # Files of add_paths(), never left out.
        self.cache = cache
        self.paths = paths
        self.size = size
        self.force_thumbnail_refresh = force_thumbnail_refresh
        self._abort = False
        self.thread_pool_manager = thread_pool_manager
        self._workers = []
        self._workers_mutex = QMutex()
        self._pending = set(paths)
        self._queue = collections.deque(paths)
        self._priority_queue = collections.deque()
        self._queue_mutex = QMutex()
        self._accepting = True
        self._total = len(self._pending)
        self.generated_count = 0

    def add_paths(self, paths):
        """Queue new or changed files while the generator is running."""
        self._queue_mutex.lock()
        try:
            if not self._accepting:
                return False
            self._added.update(paths)
            for path in paths:
                if path not in self._pending:
                    self._pending.add(path)
                    self._queue.append(path)
                    self._total += 1
            return True
        finally:
            self._queue_mutex.unlock()

    def prioritize(self, paths):
        """Replace queued priorities with the currently visible paths."""
        self._queue_mutex.lock()
        try:
            self._priority_queue = collections.deque(
                dict.fromkeys(path for path in paths if path in self._pending))
        finally:
            self._queue_mutex.unlock()

    def _leave_out_stored(self):
        """Forget the files that have their thumbnail already."""
        files, self._known_files = self._known_files, ()
        if not files:
            return
        stored = self.cache.stored_thumbnails(
            files, self.size, lambda: self._abort)
        self._queue_mutex.lock()
        try:
            # The queues may keep them: only the pending files are taken.
            self._pending -= stored - self._added
            self._total = len(self._pending)
        finally:
            self._queue_mutex.unlock()

    def _take_batch(self, size, close_if_empty=True):
        self._queue_mutex.lock()
        try:
            paths = []
            for queue in (self._priority_queue, self._queue):
                while queue and len(paths) < size:
                    path = queue.popleft()
                    if path in self._pending:
                        self._pending.remove(path)
                        paths.append(path)
            if not paths and close_if_empty:
                self._accepting = False
            return paths
        finally:
            self._queue_mutex.unlock()

    def request_stop(self):
        """Ask the generation to stop, without waiting for it."""
        self._abort = True
        self._queue_mutex.lock()
        self._accepting = False
        self._queue_mutex.unlock()
        self._workers_mutex.lock()
        for worker in self._workers:
            worker.shutdown()
        self._workers_mutex.unlock()

    def stop(self, timeout_ms=None):
        """Stop the generation and wait for it, for a bounded time."""
        if timeout_ms is None:
            stop_thread(self)
        else:
            stop_thread(self, timeout_ms=timeout_ms)

    def run(self):
        """
        Main execution loop. Uses a thread pool to process paths in parallel.
        """
        self._leave_out_stored()
        pool = self.thread_pool_manager.get_pool()

        emitter = self.SignalEmitter()
        processed_count = 0
        sem = QSemaphore(0)

        # Note: the emitter lives in this thread, which has no event loop,
        # so a queued slot connected to it would never run. Progress is
        # emitted from this loop instead, as each worker releases `sem`.
        def report_progress():
            total = self._total
            if processed_count % 5 == 0 or processed_count == total:
                # Signal remains int, format in receiver
                self.progress.emit(processed_count, total)

        # Keep a bounded window of in-flight workers (one per pool thread)
        # and start the next path as soon as any worker finishes, instead of
        # waiting for the slowest one of each chunk. The bound keeps the pool
        # queue short, so stop() and prioritize() take effect quickly.
        window = max(1, pool.maxThreadCount())
        in_flight = 0
        grace = _STOP_GRACE_POLLS
        while True:
            if not self._abort and in_flight < window:
                # Only close the queue when nothing is running anymore, so
                # paths added meanwhile are still accepted.
                batch_slice = self._take_batch(
                    window - in_flight, close_if_empty=(in_flight == 0))
                for path in batch_slice:
                    if self._abort:
                        break
                    runnable = ScannerWorker(
                        self.cache, path, target_sizes=[self.size],
                        load_metadata=False, signal_emitter=emitter,
                        semaphore=sem,
                        force_thumbnail_refresh=self.force_thumbnail_refresh)
                    runnable.setAutoDelete(False)

                    self._workers_mutex.lock()
                    self._workers.append(runnable)
                    self._workers_mutex.unlock()

                    pool.start(runnable)
                    in_flight += 1
            if in_flight == 0:
                break

            # Stay responsive to stop(): a worker reading a file on a slow
            # or disconnected mount may not return for minutes.
            if not sem.tryAcquire(1, _WORKER_POLL_MS):
                if self._abort:
                    grace -= 1
                    if grace <= 0:
                        self._workers_mutex.lock()
                        stuck = list(self._workers)
                        self._workers_mutex.unlock()
                        _abandon_workers(pool, stuck)
                        break
                continue
            in_flight -= 1
            processed_count += 1
            report_progress()
            # Collect finished workers (at most `window` are tracked)
            self._workers_mutex.lock()
            finished = [w for w in self._workers if w.done]
            self._workers = [w for w in self._workers if not w.done]
            self._workers_mutex.unlock()
            self.generated_count += sum(w.thumbnail_generated for w in finished)

        self._workers_mutex.lock()
        self._workers.clear()
        self._workers_mutex.unlock()

        if not self._abort:
            self.generation_complete.emit()


def _report_search_error(scanner, message):
    """Emit search_failed of a scanner (stand-ins of tests may lack it)."""
    signal = getattr(scanner, "search_failed", None)
    if signal is not None:
        signal.emit(message)


def show_hidden_folders():
    """Return whether the folder navigation shows the hidden folders."""
    return APP_CONFIG.get(
        "show_hidden_dirs",
        APP_CONFIG.get("scan_hidden_dirs",
                       SCANNER_SETTINGS_DEFAULTS.get("scan_hidden_dirs", False)))


def is_scanned(path, folders, max_level):
    """Return whether the scan of some folders shows an image.

    A file that another program creates later follows the same rules as those
    that were there (see ImageScanner).

    Args:
        path (str): The path of the image.
        folders (Iterable[str]): The scanned folders. They and the path are
            absolute.
        max_level (int): How many levels of subfolders are scanned.
    """
    folder, name = os.path.split(path)
    if name.startswith(".") and not APP_CONFIG.get(
            "scan_hidden_files", SCANNER_SETTINGS_DEFAULTS["scan_hidden_files"]):
        return False
    hidden_folders = APP_CONFIG.get(
        "scan_hidden_dirs", SCANNER_SETTINGS_DEFAULTS["scan_hidden_dirs"])
    for scanned in folders:
        relative = os.path.relpath(folder, scanned)
        levels = [] if relative == "." else relative.split(os.sep)
        if len(levels) <= max_level and ".." not in levels and (
                hidden_folders
                or not any(level.startswith(".") for level in levels)):
            return True
    return False


class ImageScanner(QThread):
    """
    Background thread for scanning directories and loading images.
    """
    # List of tuples (path, QImage_thumb, mtime, tags, rating)
    # Updated tuple: (path, QImage_thumb, mtime, tags, rating, inode, device_id)
    images_found = Signal(list)
    directories_found = Signal(str, list)
    progress_msg = Signal(str)
    progress_percent = Signal(int)
    finished_scan = Signal(int)  # Total images found
    more_files_available = Signal(int, int)  # Last loaded index, remainder
    # A search could not be run: the reason (a syntax error, NOT in the
    # part sent to Baloo...), to show to the user.
    search_failed = Signal(str)

    def __init__(self, cache, paths, is_file_list=False, viewers=None,
                 thread_pool_manager=None, target_sizes=None,
                 force_thumbnail_refresh=False,
                 scan_max_level=None, directory_navigation=False):
        if not paths or not isinstance(paths, (list, tuple)):
            logger.warning("ImageScanner initialized with empty or invalid paths")
            paths = []
        super().__init__()
        self.cache = cache
        self.target_sizes = target_sizes
        self.all_files = []
        # all_files sorted by name, and how many of its paths are in it
        # (see _update_viewers).
        self._sorted_files = []
        self._sorted_count = 0
        self.thread_pool_manager = thread_pool_manager
        self._viewers = viewers
        self._seen_files = set()
        # The files and folders left out (see _can_be_shown).
        self.unshown_paths = set()
        self._is_file_list = is_file_list
        self._scan_max_level = scan_max_level
        self._directory_navigation = directory_navigation
        if self._is_file_list:
            self.paths = []
            for p in paths:
                if os.path.isfile(p):
                    p_str = str(p)
                    if p_str not in self._seen_files and \
                            self._can_be_shown(p_str):
                        self.all_files.append(p_str)
                        self._seen_files.add(p_str)
                    path = os.path.dirname(p)
                    if path not in self.paths:
                        self.paths.append(path)
                else:
                    self.paths.append(p)
        else:
            self.paths = paths
        self._is_running = True
        self._auto_load_enabled = False
        self.count = 0
        self.index = 0
        self._paused = False
        self.mutex = QMutex()
        self.condition = QWaitCondition()
        self.pending_tasks = []
        self._priority_queue = collections.deque()
        self._processed_paths = set()
        self.force_thumbnail_refresh = force_thumbnail_refresh
        self._current_workers = []
        self._current_workers_mutex = QMutex()
        self._scan_hidden_dirs = APP_CONFIG.get(
            "scan_hidden_dirs", SCANNER_SETTINGS_DEFAULTS.get("scan_hidden_dirs", False))
        self._scan_hidden_files = APP_CONFIG.get(
            "scan_hidden_files", SCANNER_SETTINGS_DEFAULTS.get("scan_hidden_files", False))

        # Initial load
        self.pending_tasks.append((0, 0))
        self._last_update_time = 0

        if self.thread_pool_manager:
            self.pool = self.thread_pool_manager.get_pool()
        else:
            self.pool = QThreadPool()
            max_threads = APP_CONFIG.get(
                "generation_threads",
                SCANNER_SETTINGS_DEFAULTS.get("generation_threads", 4))
            self.pool.setMaxThreadCount(max_threads)

        logger.info(f"ImageScanner initialized with {len(paths)} paths")

    def _can_be_shown(self, path):
        """Return whether the window can show a file or a folder.

        Qt replaces the characters that are not UTF-8, as those of a name
        from an old disk may be: the window would have the path of a file
        that does not exist. They are remembered, to tell the user.

        Args:
            path (str): The path of the file or of the folder.
        """
        if is_encodable(path):
            return True
        self.unshown_paths.add(path)
        return False

    def set_auto_load(self, enabled):
        """Enable or disable automatic loading of all subsequent images."""
        self._auto_load_enabled = enabled

    def set_paused(self, paused):
        """Pauses or resumes the scanning process."""
        self._paused = paused

    def prioritize(self, paths):
        """Adds paths to the priority queue for immediate processing."""
        self.mutex.lock()
        for p in paths:
            self._priority_queue.append(p)
        self.mutex.unlock()

    def run(self):
        # Not IdlePriority, which stops the scan while other programs use
        # every core (see CacheWriter.run).
        self.setPriority(QThread.LowPriority)
        try:
            if self._directory_navigation:
                self._scan_navigation_directory()
            else:
                self.progress_msg.emit(
                    i18nc("@info:status", "Scanning directories..."))
                self.scan_files()
        except Exception:
            # The files found until now are still shown.
            logger.exception("Could not list every file to show")
        if self.unshown_paths:
            logger.warning(
                "%d files or folders are not shown, as their names are not "
                "UTF-8: %r...", len(self.unshown_paths), min(self.unshown_paths))

        while self._is_running:
            self.mutex.lock()
            while not self.pending_tasks and self._is_running:
                self.condition.wait(self.mutex)

            if not self._is_running:
                self.mutex.unlock()
                break

            i, to_load = self.pending_tasks.pop(0)
            self.mutex.unlock()

            try:
                self._process_images(i, to_load)
            except Exception:
                # The window waits for the end of the scan to be usable.
                logger.exception("The scan of the images failed")
                workers = self._cancel_workers()
                _abandon_workers(self.pool, workers)
                self._forget_chunk((None, workers))
                self.finished_scan.emit(self.count)

    def _scan_navigation_directory(self):
        """List child directories and scan images in the current directory only."""
        for raw_path in self.paths:
            if not self._is_running:
                return
            if raw_path.startswith("file://"):
                raw_path = QUrl(raw_path).toLocalFile()
            elif raw_path.startswith("file:/"):
                raw_path = raw_path[6:]
            directory = os.path.abspath(os.path.expanduser(raw_path))
            if os.path.isfile(directory):
                directory = os.path.dirname(directory)
            if not os.path.isdir(directory):
                continue
            directories = []
            include_hidden = show_hidden_folders()
            # The entries know their type, and only the links must be
            # resolved one by one: a folder of 10,000 images is listed in
            # 30 ms instead of 500.
            real_directory = os.path.realpath(directory)
            try:
                with os.scandir(directory) as entries:
                    for child in entries:
                        if not self._is_running:
                            return
                        hidden = child.name.startswith(".")
                        if child.is_dir():
                            if (include_hidden or not hidden) and \
                                    self._can_be_shown(child.path):
                                directories.append(child.path)
                            continue
                        if (hidden and not self._scan_hidden_files
                                or os.path.splitext(child.name)[1].lower()
                                not in IMAGE_EXTENSIONS
                                or not child.is_file()):
                            continue
                        if child.is_symlink():
                            path = os.path.realpath(child.path)
                        else:
                            path = os.path.join(real_directory, child.name)
                        if path not in self._seen_files and \
                                self._can_be_shown(path):
                            self.all_files.append(path)
                            self._seen_files.add(path)
            except OSError as exc:
                logger.warning("Could not list subdirectories of %s: %s",
                               directory, exc)
            self.directories_found.emit(directory, directories)
            self._update_viewers(force=True)
            return

    def _update_viewers(self, force=False):
        if not self._viewers:
            return

        current_time = time.time()
        # Throttle updates to avoid saturating the event loop (max 5 times/sec)
        if not force and (current_time - self._last_update_time < 0.2):
            return
        self._last_update_time = current_time

        # all_files only grows: the new paths are sorted and merged with
        # those sorted by the previous update, instead of sorting every path
        # up to five times per second. The viewers get their own copy, which
        # they may change (a rename).
        new_paths = sorted(self.all_files[self._sorted_count:])
        self._sorted_count += len(new_paths)
        if new_paths:
            self._sorted_files = list(heapq.merge(self._sorted_files,
                                                  new_paths))
        all_files_sorted_by_name_ascending = list(self._sorted_files)
        # Iterate over a copy to avoid runtime errors if list changes in main thread
        for w in list(self._viewers):
            try:
                if isinstance(w, ImageViewer):
                    QTimer.singleShot(
                        0, w, lambda viewer=w, files=all_files_sorted_by_name_ascending:
                        viewer.update_image_list(files))
            except (RuntimeError, Exception):
                # Handle cases where viewer might be closing/deleted (RuntimeError) or
                # other issues
                pass

    def scan_files(self):
        for path in self.paths:
            if not self._is_running:
                return
            try:
                if path.startswith("file://"):
                    url, path = path, path[7:]
                    if not os.path.exists(path):
                        path = QUrl(url).toLocalFile()  # "%20"...
                elif path.startswith("file:/"):
                    path = path[6:]

                # Check if path exists before resolving absolute path to avoid
                # creating fake paths for search queries.
                expanded_path = os.path.expanduser(path)
                if os.path.exists(expanded_path):
                    p = Path(os.path.abspath(expanded_path))
                    if p.is_file() and (self._scan_hidden_files or not p.name.startswith(".")):
                        p_str = str(p)
                        if p_str not in self._seen_files and \
                                self._can_be_shown(p_str):
                            self.all_files.append(p_str)
                            self._seen_files.add(p_str)
                    elif p.is_dir() and (self._scan_hidden_dirs or not p.name.startswith(".")):
                        self._scan_directory(p, 0)
                        self._update_viewers()
                else:
                    self._search(path)
                    self._update_viewers()
                    # logger.warning(f"Path not found: {p}")
            except Exception as e:
                logger.error(f"Error scanning path {path}: {e}")

        # Ensure final update reaches viewers
        self._update_viewers(force=True)

    def _scan_directory(self, dir_path, current_depth):
        if self._scan_max_level is None:
            max_level = APP_CONFIG.get(
                "scan_max_level", SCANNER_SETTINGS_DEFAULTS["scan_max_level"])
        else:
            max_level = self._scan_max_level

        if not self._is_running or current_depth > max_level:
            return

        # Try to retrieve results from cache
        dir_stat = None
        try:
            dir_stat = os.stat(str(dir_path))
            cached_mtime, cached_files = self.cache.get_directory_cache(str(dir_path))
            # mtime > 0 means there is a cache entry (even if empty of images)
            if cached_mtime > 0 and abs(cached_mtime - dir_stat.st_mtime) < 0.001:
                for p in cached_files:
                    if (p and (self._scan_hidden_files
                               or not os.path.basename(p).startswith("."))
                            and p not in self._seen_files
                            and self._can_be_shown(p)):
                        self.all_files.append(p)
                        self._seen_files.add(p)

                # IMPORTANT: Even if using cache for THIS folder's images,
                # subdirectories must be explored if max depth isn't reached.
                if current_depth < max_level:
                    try:
                        # os.scandir: DirEntry knows the entry type, no stat
                        with os.scandir(dir_path) as entries:
                            for item in entries:
                                if not self._is_running:
                                    return
                                if item.is_dir() and (
                                        self._scan_hidden_dirs
                                        or not item.name.startswith(".")) \
                                        and self._can_be_shown(item.path):
                                    self._scan_directory(
                                        Path(item.path), current_depth + 1)
                    except (PermissionError, OSError):
                        pass
                return  # FIX: There is a severe problem here because new files not cached are not found
        except OSError:
            pass

        files_in_dir = []
        try:
            with os.scandir(dir_path) as entries:
                items = list(entries)
            for item in items:
                if not self._is_running:
                    return
                if os.path.splitext(item.name)[1].lower() in IMAGE_EXTENSIONS \
                        and item.is_file():
                    p = os.path.abspath(item.path)
                    if (self._scan_hidden_files
                            or not item.name.startswith(".")) \
                            and p not in self._seen_files \
                            and self._can_be_shown(p):
                        self.all_files.append(p)
                        self._seen_files.add(p)
                        self._update_viewers()
                    # Keep hidden images cached so changing this option can
                    # reuse the directory listing without hiding them forever.
                    files_in_dir.append(p)
                elif item.is_dir() and (
                        self._scan_hidden_dirs or not item.name.startswith(".")) \
                        and self._can_be_shown(item.path):
                    self._scan_directory(Path(item.path), current_depth + 1)

            # Cache findings for this directory
            if dir_stat:
                self.cache.set_directory_cache(
                    str(dir_path), dir_stat.st_mtime, sorted(files_in_dir))

        except (PermissionError, OSError):
            pass

    def _parse_query(self, query):
        parser = SearchArgumentParser(prog="bagheera-search", add_help=False)

        parser.add_argument("query", nargs="?", default="")
        parser.add_argument("-d", "--directory")
        parser.add_argument("-l", "--limit", type=int)
        parser.add_argument("-o", "--offset", type=int)
        parser.add_argument("-s", "--sort")
        parser.add_argument("-t", "--type")

        parser.add_argument("--day", type=int)
        parser.add_argument("--month", type=int)
        parser.add_argument("--year", type=int)

        args, unknown_args = parse_search_arguments(parser, split_search_query(query))
        if args.sort is None and args.limit is None and args.offset is None:
            # The view sorts the images itself: Baloo sorting them by date
            # first took a sixth of the search. With a limit or an offset
            # its order still chooses which images are shown.
            args.sort = "none"
        return build_search_request(parser, args, unknown_args)

    def _search(self, query):
        if uses_bagheera_engine():
            try:
                query_text, main_options, other_options = self._parse_query(query)
            except ValueError as e:
                logger.error("Arguments error: %s", e)
                _report_search_error(self, str(e))
                return
            try:
                # People are found by any of their names. The store keeps its
                # LMDB environment open and LMDB does not allow opening it
                # twice in a process, so the aliases come from the store.
                # The entities are read from that open store too, and only
                # for a query with person terms, as the names harvest.
                aliases = stored_alias_index()
                entity_index, entity_catalog = entity_loaders(aliases)
                searcher = BagheeraSearcher(
                    alias_index=aliases, entity_index=entity_index,
                    entity_catalog=entity_catalog)
                # Stopped at its next query or file: a search with HAVING or
                # SUBQUERY reads many before the first result.
                other_options["cancelled"] = lambda: not self._is_running
                for item in searcher.search(query_text, main_options, other_options):
                    if not self._is_running:
                        break
                    # No check that the file exists: a stat per result
                    # took long on slow mounts, and could block the search
                    # on a disconnected one. The scanner opens each file
                    # anyway, and skips the ones that are gone. The path is
                    # used as is: a name can start or end with a space.
                    p = item["path"]
                    if p and p not in self._seen_files:
                        self.all_files.append(p)
                        self._seen_files.add(p)
                        self._update_viewers()
            except Exception as e:
                logger.error("Error during bagheerasearch library call: %s", e)
                _report_search_error(self, str(e))

        elif SEARCH_CMD:
            try:
                cmd = SEARCH_CMD + baloo_search_arguments(query)
                out = subprocess.check_output(cmd, text=True).splitlines()
                for p in out:
                    if not self._is_running:
                        break
                    p = p.strip()
                    if p.startswith("file://"):
                        p = p[7:]
                    # Not checked to exist either (see above).
                    if p and p not in self._seen_files:
                        self.all_files.append(p)
                        self._seen_files.add(p)
                        self._update_viewers()
            except Exception as e:
                logger.error("Error during %s subprocess call: %s", SEARCH_CMD, e)
                _report_search_error(self, str(e))

    def load_images(self, i, to_load):
        if i < 0:
            i = 0
        if i >= len(self.all_files):
            return
        self.mutex.lock()
        self.pending_tasks.append((i, to_load))
        self.condition.wakeAll()
        self.mutex.unlock()

    def _take_chunk(self, i, chunk_size, in_flight):
        """Choose the next files to process: prioritized ones first.

        Args:
            i (int): Index of the next file in sequence.
            chunk_size (int): Most files to take.
            in_flight (set[str]): Files queued by the chunk still running.

        Returns:
            tuple[list[str], int]: The files, and the index of the next file
            in sequence after them.
        """
        tasks = []
        # A path may be prioritized several times, or be both prioritized
        # and next in sequence, or be in the chunk still running: queue it
        # only once, or it would be processed (and counted) twice.
        queued = set(in_flight)

        # 1. Drain priority queue up to chunk size
        self.mutex.lock()
        while len(tasks) < chunk_size and self._priority_queue:
            p = self._priority_queue.popleft()
            if p not in self._processed_paths and p in self._seen_files \
                    and p not in queued:
                tasks.append(p)
                queued.add(p)
        self.mutex.unlock()

        # 2. Fill remaining chunk space with sequential files
        while len(tasks) < chunk_size and i < len(self.all_files):
            p = self.all_files[i]
            # Skip if already processed (e.g. via priority earlier)
            if p not in self._processed_paths and p not in queued \
               and os.path.splitext(p)[1].lower() in IMAGE_EXTENSIONS:
                tasks.append(p)
                queued.add(p)
            i += 1
        return tasks, i

    def _read_cached(self, paths, opener):
        """Read by itself the files whose metadata is in the cache.

        A worker per file costs several times more than the work, when no
        thumbnail is wanted and the metadata is cached: both the thread
        switches and one read transaction per file.

        Args:
            paths (list[str]): The files of a chunk.
            opener (_OpenAhead): Opens the files of the scan.

        Returns:
            dict[str, tuple | None]: The result of each file that needs no
            worker, None for those that cannot be read.
        """
        ready = opener.peek(paths, lambda: not self._is_running)
        results = {}
        files = []
        for path, stat_res in ready.items():
            if isinstance(stat_res, OSError):
                logger.debug("Skipping %s due to access issue: %s",
                             path, stat_res)
                results[path] = None
            else:
                files.append((path, stat_res))
        found = self.cache.get_metadata_many(
            [(st.st_dev, st.st_ino, st.st_ctime) for _path, st in files])
        for (path, st), metadata in zip(files, found):
            if metadata is not None:
                results[path] = (path, None, st.st_mtime, *metadata,
                                 st.st_ino, st.st_dev)
        opener.drop(results)
        return results

    def _submit_chunk(self, paths, opener=None, cached=None):
        """Start the workers of a chunk.

        Args:
            paths (list[str]): The files of the chunk.
            opener (_OpenAhead | None): Opens the files of the scan.
            cached (dict[str, tuple | None] | None): The results of the
                files that need no worker (see _read_cached).

        Returns:
            tuple | None: ``(semaphore, workers, entries)``, or None when
            the scan was stopped. The entries are, in the order of the
            files, what will have the result of each one.
        """
        cached = cached or {}
        entries = []
        sem = QSemaphore(0)
        runnables = []
        self._current_workers_mutex.lock()
        try:
            if not self._is_running:
                return None
            for f_path in paths:
                if f_path in cached:
                    entries.append(_ScannedFile(f_path, cached[f_path]))
                    continue
                r = ScannerWorker(
                    self.cache, f_path, semaphore=sem, target_sizes=self.target_sizes,
                    force_thumbnail_refresh=self.force_thumbnail_refresh,
                    opened_ahead=opener)
                r.setAutoDelete(False)
                runnables.append(r)
                entries.append(r)
                self._current_workers.append(r)
                self.pool.start(r)
        finally:
            self._current_workers_mutex.unlock()
        return sem, runnables, entries

    def _wait_chunk(self, chunk):
        """Wait for the workers of a chunk, still listening to stop requests.

        A worker reading a file on a slow or disconnected mount may not
        return for minutes, and the interface waits for stop().

        Returns:
            bool: True when every worker finished; False when the scan was
            stopped (the workers are abandoned, see _abandon_workers).
        """
        sem, runnables = chunk[:2]
        pending = len(runnables)
        grace = _STOP_GRACE_POLLS
        while pending:
            if sem.tryAcquire(1, _WORKER_POLL_MS):
                pending -= 1
            elif not self._is_running:
                grace -= 1
                if grace <= 0:
                    _abandon_workers(self.pool, runnables)
                    return False
        return True

    def _forget_chunk(self, chunk):
        """Stop tracking the workers of a finished or abandoned chunk."""
        done = set(map(id, chunk[1]))
        self._current_workers_mutex.lock()
        self._current_workers = [w for w in self._current_workers
                                 if id(w) not in done]
        self._current_workers_mutex.unlock()

    def _process_images(self, i, to_load):
        """Process files from index ``i`` until ``to_load`` images are loaded.

        The files are processed in chunks by the thread pool. The next chunk
        is queued in the pool while the current one runs, so the threads
        that finish early start on it instead of waiting for the slowest
        file of their chunk; the results are still handled in order.

        Args:
            i (int): Index of the first file in ``all_files``.
            to_load (int): Images to load before stopping (0: all).
        """
        if i >= len(self.all_files):
            self.finished_scan.emit(self.count)
            return
        opener = [None]
        try:
            self._process_chunks(i, to_load, opener)
        finally:
            if opener[0] is not None:
                opener[0].close()

    def _process_chunks(self, i, to_load, opener_holder):
        """The loop of _process_images; sets ``opener_holder[0]``."""
        if self.thread_pool_manager:
            max_threads = self.thread_pool_manager.default_thread_count
        else:
            max_threads = APP_CONFIG.get(
                "generation_threads",
                SCANNER_SETTINGS_DEFAULTS.get("generation_threads", 4))
            self.pool.setMaxThreadCount(max_threads)
        min_chunk_size = chunk_size = max_threads * 2
        # Without thumbnails to check, only the files with no metadata in
        # the cache need a worker. The chunks grow while there are none.
        bulk = self.target_sizes is not None and not self.target_sizes
        opener = opener_holder[0] = _OpenAhead(
            self.all_files, i,
            depth=max(_OPEN_AHEAD_BULK_DEPTH if bulk
                      else _OPEN_AHEAD_MIN_DEPTH, chunk_size * 8))

        images_loaded = 0
        batch = []
        last_percent = -1
        current = None  # The chunk waited for (see _submit_chunk)
        current_paths = set()
        current_end = ahead_end = i  # Index after the files in sequence
        while True:
            if not self._is_running:
                if current is not None:
                    _abandon_workers(self.pool, current[1])
                    self._forget_chunk(current)
                return

            while self._paused and self._is_running:
                self.msleep(100)

            # Queue the next chunk before waiting for the current one.
            ahead, ahead_paths = None, set()
            limit_reached = to_load > 0 and images_loaded >= to_load
            if i < len(self.all_files) and not limit_reached:
                wanted = chunk_size
                if to_load > 0:  # Do not load many more than asked for.
                    wanted = min(wanted, max(min_chunk_size,
                                             to_load - images_loaded))
                tasks, i = self._take_chunk(i, wanted, current_paths)
                ahead_end = i
                opener.advance(i)
                if tasks:
                    cached = self._read_cached(tasks, opener) if bulk else None
                    if cached and len(cached) == len(tasks):
                        chunk_size = max(chunk_size, min(
                            chunk_size * 2, _BULK_CHUNK_MAX))
                    else:
                        chunk_size = min_chunk_size
                    ahead = self._submit_chunk(tasks, opener, cached)
                    if ahead is None:
                        continue  # Stopped: handled at the top.
                    ahead_paths = set(tasks)
            if current is None:
                if ahead is None:
                    if i < len(self.all_files) and not limit_reached:
                        continue  # A range of skipped files only.
                    break
                current, current_paths = ahead, ahead_paths
                current_end = ahead_end
                continue

            finished = self._wait_chunk(current)
            self._forget_chunk(current)
            if not finished or not self._is_running:
                if ahead is not None:
                    _abandon_workers(self.pool, ahead[1])
                    self._forget_chunk(ahead)
                return

            # Process results
            for r in current[2]:
                if r.result:
                    self._processed_paths.add(r.path)
                    batch.append(r.result)
                    self.count += 1
                    images_loaded += 1
                    if len(self.all_files) > 0:
                        percent = int((self.count / len(self.all_files)) * 100)
                        if percent != last_percent:
                            self.progress_percent.emit(percent)
                            last_percent = percent
            opener.release_before(current_end)
            current, current_paths = ahead, ahead_paths
            current_end = ahead_end

            # Emit batch if size is enough (responsiveness optimization)
            batch_size = APP_CONFIG.get(
                "scan_batch_size", SCANNER_SETTINGS_DEFAULTS["scan_batch_size"])
            target_batch_size = min(20, batch_size) if self.count <= 100 else batch_size

            if len(batch) >= target_batch_size:
                self.images_found.emit(batch)
                batch = []
                self.msleep(1)  # Yield to UI

            # Check if loading limit reached (the chunk queued ahead is
            # handled first, so its files are not processed twice).
            if current is None and images_loaded >= to_load and to_load > 0 \
                    and i < len(self.all_files):
                if batch:  # Emit remaining items
                    self.images_found.emit(batch)

                next_index = i
                total_files = len(self.all_files)
                self.index = next_index
                self.progress_msg.emit(i18nc("@label", "Loaded %1 / %2", self.count, total_files - next_index))

                if total_files > 0:
                    percent = int((self.count / total_files) * 100)
                    self.progress_percent.emit(percent)

                self.more_files_available.emit(next_index, total_files)
                # This loads all images continuously without pausing only if
                # explicitly requested
                if self._auto_load_enabled:
                    self.load_images(
                        next_index,
                        APP_CONFIG.get("scan_batch_size",
                                       SCANNER_SETTINGS_DEFAULTS[
                                           "scan_batch_size"]))
                return

            # Emit progress message less frequently, e.g., every 50 images or at batch
            # end
            if self.count % 50 == 0 or images_loaded >= to_load:
                self.progress_msg.emit(i18nc("@info:status", "Loading... %1 / %2", self.count, len(self.all_files)))

        self.index = len(self.all_files)
        if batch:
            self.images_found.emit(batch)
        self.progress_percent.emit(100)
        self.finished_scan.emit(self.count)

    def stop(self):
        """Stop the scan and wait for the thread, for a bounded time."""
        stop_thread(self)

    def _cancel_workers(self):
        """Cancel the workers queued or running, and return them."""
        self._current_workers_mutex.lock()
        workers = list(self._current_workers)
        self._current_workers_mutex.unlock()
        for worker in workers:
            worker.shutdown()
        return workers

    def request_stop(self):
        """Ask the scan to stop, without waiting for the thread.

        The thread may still be listing a folder of a slow mount; callers
        that replace the scanner keep it referenced until it finishes.
        """
        logger.info("ImageScanner stop requested")
        self._is_running = False
        self._cancel_workers()

        # Wake up the condition variable
        self.mutex.lock()
        self.condition.wakeAll()
        self.mutex.unlock()
