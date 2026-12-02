"""
Image library folders for Bagheera.

The library is made of the folders of the duplicate detection whitelist,
minus those of its blacklist. Every feature that works on "all the images"
(duplicate detection, batch region detection, the similar image search, the
region browser and the image count of the settings dialog) lists the images
with this module, so they all follow the same rule.

Rule: the closest entry decides. Among the whitelist and blacklist entries
that contain a path (or are the path), the deepest one wins: the path is
included when it is a whitelist entry and excluded when it is a blacklist
entry. A path in neither list is excluded, and an entry present in both
lists counts as blacklisted. This allows, for example, excluding
``/photos`` while including ``/photos/best``.

Hidden folders and files (names starting with a dot) are skipped unless the
scanner settings include them. Whitelisted folders are walked even if they
are hidden (they were chosen explicitly); whitelisted image files follow the
hidden file setting.

Functions:
    parse_folder_list: Entries of a comma separated folder list.
    library_settings: Lists and hidden settings of the configuration.
    is_path_allowed: Whether the lists include a path.
    iter_library_images: Image paths of the library.
    iter_library_images_background: The same, listed in a daemon thread so
        that a stop request is honored at once.
"""
import os
import queue
import stat
import threading

from .constants import APP_CONFIG, IMAGE_EXTENSIONS, SCANNER_SETTINGS_DEFAULTS
from .utils import acquire_slot, filter_hidden_entries

# Longest time iter_library_images_background takes to notice a stop request.
_BACKGROUND_POLL_SECONDS = 0.1
_BACKGROUND_QUEUE_SIZE = 1024
_MAX_BACKGROUND_WALKS = 8
_background_walk_slots = threading.BoundedSemaphore(_MAX_BACKGROUND_WALKS)
_WALK_DONE = object()


def _normalize(path):
    return os.path.abspath(os.path.expanduser(path.strip()))


def parse_folder_list(value):
    """Return the entries of a comma separated folder list.

    Args:
        value (str | Iterable[str] | None): The list, as stored in the
            configuration or as separate entries.

    Returns:
        tuple[str, ...]: Absolute, normalized paths without repetitions,
        in their original order.
    """
    if not value:
        return ()
    parts = value.split(",") if isinstance(value, str) else value
    return tuple(dict.fromkeys(_normalize(part) for part in parts
                               if part and part.strip()))


def library_settings(config=None):
    """Return the settings that decide which images form the library.

    Args:
        config (dict | None): Configuration (APP_CONFIG by default).

    Returns:
        tuple: ``(whitelist, blacklist, scan_hidden_dirs,
        scan_hidden_files)``, with the lists as tuples of absolute paths.
        Two results can be compared to know whether the library changed.
    """
    config = APP_CONFIG if config is None else config
    return (parse_folder_list(config.get("duplicate_whitelist", "")),
            parse_folder_list(config.get("duplicate_blacklist", "")),
            bool(config.get("scan_hidden_dirs",
                            SCANNER_SETTINGS_DEFAULTS["scan_hidden_dirs"])),
            bool(config.get("scan_hidden_files",
                            SCANNER_SETTINGS_DEFAULTS["scan_hidden_files"])))


def _contains(entry, path):
    return path == entry or path.startswith(entry.rstrip(os.sep) + os.sep)


def is_path_allowed(path, whitelist, blacklist):
    """Return whether the lists include a path (the closest entry decides).

    Hidden names are not considered here (see iter_library_images).

    Args:
        path (str): The path.
        whitelist (Iterable[str]): Included folders or files.
        blacklist (Iterable[str]): Excluded folders or files.

    Returns:
        bool: True when the deepest entry containing the path is a
        whitelist entry that is not blacklisted too.
    """
    path = _normalize(path)
    depth, allowed = -1, False
    # Both kinds of entries containing the path are its ancestors, so the
    # longest one is the deepest. On a tie, the blacklist wins.
    for entry in parse_folder_list(whitelist):
        if len(entry) > depth and _contains(entry, path):
            depth, allowed = len(entry), True
    for entry in parse_folder_list(blacklist):
        if len(entry) >= depth and _contains(entry, path):
            depth, allowed = len(entry), False
    return allowed


def iter_library_images(settings, should_stop=None, extensions=None):
    """Yield the image paths of the library, each one once.

    Each whitelisted folder is walked on its own. A walk does not enter the
    blacklisted folders, nor the whitelisted ones (they have their own
    walk), so a folder whitelisted inside a blacklisted one is included,
    as the closest entry decides.

    Args:
        settings (tuple): ``(whitelist, blacklist, scan_hidden_dirs,
            scan_hidden_files)``, as returned by library_settings.
        should_stop (Callable[[], bool] | None): Polled between folders; the
            walk ends early when it returns True.
        extensions (Collection[str] | None): Lowercase extensions (with the
            dot) of the files to yield. Defaults to IMAGE_EXTENSIONS.

    Yields:
        str: Absolute image paths.
    """
    whitelist, blacklist, scan_hidden_dirs, scan_hidden_files = settings
    whitelist = parse_folder_list(whitelist)
    blacklist = parse_folder_list(blacklist)
    extensions = IMAGE_EXTENSIONS if extensions is None else extensions
    included = set(whitelist)
    excluded = set(blacklist)
    for root_path in whitelist:
        if should_stop is not None and should_stop():
            return
        if root_path in excluded:
            continue
        root_stat = os.stat(root_path)
        if stat.S_ISREG(root_stat.st_mode):
            hidden = os.path.basename(root_path).startswith(".")
            if os.path.splitext(root_path)[1].lower() in extensions and \
                    (scan_hidden_files or not hidden):
                yield root_path
            continue
        if not stat.S_ISDIR(root_stat.st_mode):
            raise OSError(f"Library path is not a file or directory: {root_path}")

        def raise_walk_error(error):
            raise error

        for root, dirs, files in os.walk(root_path, onerror=raise_walk_error):
            if should_stop is not None and should_stop():
                return
            filter_hidden_entries(dirs, files, scan_hidden_dirs,
                                  scan_hidden_files)
            dirs[:] = sorted(
                name for name in dirs
                if os.path.join(root, name) not in excluded and
                os.path.join(root, name) not in included)
            for name in sorted(files):
                if os.path.splitext(name)[1].lower() not in extensions:
                    continue
                path = os.path.join(root, name)
                if path not in excluded and path not in included:
                    yield path


class _WalkError:
    """Exception raised by the background walk, re-raised by the consumer."""

    def __init__(self, exc):
        self.exc = exc


def iter_library_images_background(settings, should_stop, extensions=None):
    """Yield the image paths of the library, listed in a daemon thread.

    iter_library_images notices a stop request only between folders, and
    listing one large folder of a slow network or cloud mount can take
    minutes. Here the folders are listed by a daemon thread, so this
    generator ends within a fraction of a second of ``should_stop``
    returning True, and a QThread consuming it can be waited for. The
    abandoned walk ends on its own when the folder listing returns.
    The number of outstanding walks is bounded; when the limit is reached,
    a background thread waits for a free slot until stopped, and the main
    thread gets an error instead of starting another walk.

    Args:
        settings (tuple): See iter_library_images.
        should_stop (Callable[[], bool]): Polled from both threads; the
            iteration ends soon after it returns True.
        extensions (Collection[str] | None): See iter_library_images.

    Yields:
        str: Absolute image paths, in the order of iter_library_images.

    Raises:
        RuntimeError: The limit is reached in the main thread.
        Exception: Any error raised by the walk.
    """
    # SimpleQueue is much cheaper per item than Queue. Its size is bounded
    # by send: once full, the walk waits until the consumer has taken half
    # of it, so the two threads do not hand over the GIL for every path.
    results = queue.SimpleQueue()
    room = threading.Event()
    slots = _background_walk_slots
    # Set when the consumer is done, even if it stopped iterating early.
    abandoned = threading.Event()

    def stopped():
        return abandoned.is_set() or should_stop()

    def send(item):
        while results.qsize() >= _BACKGROUND_QUEUE_SIZE:
            room.clear()
            if results.qsize() < _BACKGROUND_QUEUE_SIZE:
                break  # taken meanwhile
            if stopped():
                return
            room.wait(_BACKGROUND_POLL_SECONDS)
        if not stopped():
            results.put(item)

    def walk():
        try:
            try:
                for path in iter_library_images(settings, stopped, extensions):
                    if stopped():
                        break
                    send(path)
            except Exception as exc:  # noqa: BLE001 - re-raised by the consumer
                send(_WalkError(exc))
            finally:
                send(_WALK_DONE)
        finally:
            slots.release()

    if not acquire_slot(slots, should_stop,
                        "Too many library scans are waiting for storage",
                        poll_seconds=_BACKGROUND_POLL_SECONDS):
        return
    try:
        threading.Thread(target=walk, name="LibraryWalk", daemon=True).start()
    except BaseException:
        slots.release()
        raise
    try:
        while not should_stop():
            try:
                item = results.get(timeout=_BACKGROUND_POLL_SECONDS)
            except queue.Empty:
                continue
            if not room.is_set() and results.qsize() <= _BACKGROUND_QUEUE_SIZE // 2:
                room.set()
            if item is _WALK_DONE:
                return
            if isinstance(item, _WalkError):
                raise item.exc
            yield item
    finally:
        abandoned.set()
        room.set()
