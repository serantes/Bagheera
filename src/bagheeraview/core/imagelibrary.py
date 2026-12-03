"""
Image library folders for Bagheera.

The library is made of the folders of its whitelist, minus those of its
blacklist (Settings > Library). Every feature that works on "all the images"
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

Library scopes: the full library ("library" in the configuration) can be
narrowed with named scopes ("library_scopes"), each one with its own
whitelist and blacklist. The active one ("library_scope") replaces the full
library in every feature, so the work can be limited to a part of the images
without walking or indexing the rest. The caches are kept by path, so they
are shared by all the scopes. The hidden folder and file settings are common
to all of them.

Each scope also decides the tags shown in the "All tags" tree of the tag
editor (regular expressions matched against the tag path): it uses those of
the full library, adds its own to them, or replaces them with its own (see
VISIBLE_TAGS_MODES).

Functions:
    parse_folder_list: Entries of a comma separated folder list.
    scope_names: Names of the library scopes.
    active_scope: Name of the active scope.
    scope_settings: Folders and visible tag filters of a scope.
    scope_lists: Whitelist and blacklist of a scope.
    set_active_scope: Choose the active scope.
    find_scope: Name of a scope given by the user.
    set_scopes: Replace the scopes and their settings.
    visible_tag_filters: Visible tag filters of the active scope.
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


#: Name of the full library.
FULL_LIBRARY = ""

#: Configuration key of the full library.
LIBRARY_KEY = "library"
#: Configuration key of the named scopes.
SCOPES_KEY = "library_scopes"
#: Configuration key of the active scope.
LIBRARY_SCOPE_KEY = "library_scope"

#: Visible tag modes of a named scope: use the filters of the full library,
#: add the scope's own filters to them, or use only the scope's own filters.
VISIBLE_TAGS_INHERIT = "inherit"
VISIBLE_TAGS_MERGE = "merge"
VISIBLE_TAGS_OVERRIDE = "override"
VISIBLE_TAGS_MODES = (VISIBLE_TAGS_INHERIT, VISIBLE_TAGS_MERGE,
                      VISIBLE_TAGS_OVERRIDE)


def _scopes(config):
    scopes = config.get(SCOPES_KEY)
    return scopes if isinstance(scopes, dict) else {}


def _patterns(value):
    """Return regular expressions as a list without blank entries."""
    if isinstance(value, str):
        value = value.splitlines()
    if not isinstance(value, (list, tuple)):
        return []
    return list(dict.fromkeys(pattern.strip() for pattern in value
                              if isinstance(pattern, str) and pattern.strip()))


def normalize_scope(data, named=True):
    """Return the settings of a scope in their stored form.

    Args:
        data (dict | None): Settings as stored or edited; missing values are
            empty, and the folder lists can be comma separated strings.
        named (bool): Whether the scope is a named one (the full library has
            no visible tag mode).

    Returns:
        dict: ``whitelist`` and ``blacklist`` (absolute folders),
        ``visible_tags_whitelist`` and ``visible_tags_blacklist`` (regular
        expressions) and, for a named scope, ``visible_tags_mode``.
    """
    data = data if isinstance(data, dict) else {}
    scope = {
        "whitelist": list(parse_folder_list(data.get("whitelist"))),
        "blacklist": list(parse_folder_list(data.get("blacklist"))),
        "visible_tags_whitelist": _patterns(data.get("visible_tags_whitelist")),
        "visible_tags_blacklist": _patterns(data.get("visible_tags_blacklist")),
    }
    if named:
        mode = data.get("visible_tags_mode")
        scope["visible_tags_mode"] = mode if mode in VISIBLE_TAGS_MODES \
            else VISIBLE_TAGS_INHERIT
    return scope


def scope_names(config=None):
    """Return the names of the library scopes, sorted without case.

    Args:
        config (dict | None): Configuration (APP_CONFIG by default).

    Returns:
        list[str]: The names; the full library is not included.
    """
    config = APP_CONFIG if config is None else config
    return sorted((name for name in _scopes(config) if name),
                  key=lambda name: (name.casefold(), name))


def active_scope(config=None):
    """Return the name of the active scope.

    Args:
        config (dict | None): Configuration (APP_CONFIG by default).

    Returns:
        str: The name, or FULL_LIBRARY when no existing scope is active.
    """
    config = APP_CONFIG if config is None else config
    name = config.get(LIBRARY_SCOPE_KEY) or FULL_LIBRARY
    return name if name in _scopes(config) else FULL_LIBRARY


def scope_settings(name, config=None):
    """Return the settings of a scope (see normalize_scope).

    Args:
        name (str): Scope name, or FULL_LIBRARY.
        config (dict | None): Configuration (APP_CONFIG by default).

    Returns:
        dict: A copy of the settings; an unknown scope has empty ones.
    """
    config = APP_CONFIG if config is None else config
    if name == FULL_LIBRARY:
        return normalize_scope(config.get(LIBRARY_KEY), named=False)
    return normalize_scope(_scopes(config).get(name))


def scope_lists(name, config=None):
    """Return the whitelist and blacklist of a scope.

    Args:
        name (str): Scope name, or FULL_LIBRARY.
        config (dict | None): Configuration (APP_CONFIG by default).

    Returns:
        tuple[tuple[str, ...], tuple[str, ...]]: Absolute folders of the
        whitelist and the blacklist. An unknown scope has empty lists.
    """
    scope = scope_settings(name, config)
    return tuple(scope["whitelist"]), tuple(scope["blacklist"])


def set_active_scope(name, config=None):
    """Make a scope the active one; an unknown name selects the full library.

    Args:
        name (str): Scope name, or FULL_LIBRARY.
        config (dict | None): Configuration (APP_CONFIG by default).
    """
    config = APP_CONFIG if config is None else config
    config[LIBRARY_SCOPE_KEY] = name if name in _scopes(config) \
        else FULL_LIBRARY


def find_scope(name, config=None):
    """Return the scope a user given name refers to.

    The name must match exactly or, failing that, ignoring case when that
    identifies a single scope. An empty name is the full library.

    Args:
        name (str): Name given by the user.
        config (dict | None): Configuration (APP_CONFIG by default).

    Returns:
        str | None: The scope name, FULL_LIBRARY, or None when no scope
        matches.
    """
    config = APP_CONFIG if config is None else config
    name = name.strip()
    if not name:
        return FULL_LIBRARY
    names = scope_names(config)
    if name in names:
        return name
    matches = [scope for scope in names
               if scope.casefold() == name.casefold()]
    return matches[0] if len(matches) == 1 else None


def set_scopes(scopes, config=None):
    """Replace the library scopes and the settings of the full library.

    Args:
        scopes (dict[str, dict]): Settings of each scope by name (see
            normalize_scope). The FULL_LIBRARY entry, if present, sets the
            full library; named scopes that are not given are removed.
        config (dict | None): Configuration (APP_CONFIG by default).
    """
    config = APP_CONFIG if config is None else config
    if FULL_LIBRARY in scopes:
        config[LIBRARY_KEY] = normalize_scope(scopes[FULL_LIBRARY], named=False)
    config[SCOPES_KEY] = {name: normalize_scope(data)
                          for name, data in scopes.items()
                          if name != FULL_LIBRARY}
    set_active_scope(config.get(LIBRARY_SCOPE_KEY) or FULL_LIBRARY, config)


def visible_tag_filters(config=None):
    """Return the visible tag filters of the active scope.

    Args:
        config (dict | None): Configuration (APP_CONFIG by default).

    Returns:
        tuple[tuple[str, ...], tuple[str, ...]]: Whitelist and blacklist
        regular expressions, after applying the scope's visible tag mode.
    """
    config = APP_CONFIG if config is None else config
    full = scope_settings(FULL_LIBRARY, config)
    name = active_scope(config)
    keys = ("visible_tags_whitelist", "visible_tags_blacklist")
    if name == FULL_LIBRARY:
        return tuple(tuple(full[key]) for key in keys)
    scope = scope_settings(name, config)
    mode = scope["visible_tags_mode"]
    if mode == VISIBLE_TAGS_INHERIT:
        return tuple(tuple(full[key]) for key in keys)
    if mode == VISIBLE_TAGS_OVERRIDE:
        return tuple(tuple(scope[key]) for key in keys)
    return tuple(tuple(dict.fromkeys(full[key] + scope[key])) for key in keys)


def library_settings(config=None):
    """Return the settings that decide which images form the library.

    The lists are those of the active scope (see active_scope).

    Args:
        config (dict | None): Configuration (APP_CONFIG by default).

    Returns:
        tuple: ``(whitelist, blacklist, scan_hidden_dirs,
        scan_hidden_files)``, with the lists as tuples of absolute paths.
        Two results can be compared to know whether the library changed.
    """
    config = APP_CONFIG if config is None else config
    whitelist, blacklist = scope_lists(active_scope(config), config)
    return (whitelist,
            blacklist,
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
