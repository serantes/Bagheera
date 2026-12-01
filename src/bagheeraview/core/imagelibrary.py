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
"""
import os

from .constants import APP_CONFIG, IMAGE_EXTENSIONS, SCANNER_SETTINGS_DEFAULTS
from .utils import filter_hidden_entries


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
        if os.path.isfile(root_path):
            hidden = os.path.basename(root_path).startswith(".")
            if os.path.splitext(root_path)[1].lower() in extensions and \
                    (scan_hidden_files or not hidden):
                yield root_path
            continue
        for root, dirs, files in os.walk(root_path):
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
