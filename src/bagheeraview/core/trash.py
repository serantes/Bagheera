"""
Restore files from the freedesktop.org trash.

Bagheera moves files to the trash with ``gio trash``, which follows the
freedesktop.org Trash specification: the file goes to ``files/`` of a trash
directory and a ``.trashinfo`` file with the same name in ``info/`` records
its original path and the deletion date. The home trash
(``$XDG_DATA_HOME/Trash``) stores absolute paths; the trash at the top of
another mount (``$topdir/.Trash/$uid`` or ``$topdir/.Trash-$uid``) stores
them relative to that top directory.

Functions:
    is_trashed: Tells whether a path is in a trash directory.
    restore_from_trash: Moves the last trashed copy of a path back.
"""
import logging
import os
import shutil
from urllib.parse import unquote

logger = logging.getLogger(__name__)

_INFO_SUFFIX = ".trashinfo"


def _home_trash_dir():
    """Returns the home trash directory."""
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share")
    return os.path.join(data_home, "Trash")


def is_trashed(path):
    """
    Returns whether a path is in a trash directory.

    Args:
        path (str): The absolute path, which may not exist.
    """
    return path.startswith(_home_trash_dir() + os.sep) or any(
        name == ".Trash" or name.startswith(".Trash-")
        for name in path.split(os.sep))


def _mount_top(path):
    """Returns the mount point holding a path."""
    path = os.path.dirname(os.path.abspath(path))
    while not os.path.ismount(path):
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    return path


def _candidate_trash_dirs(path):
    """
    Returns the trash directories that may hold a trashed copy of a path.

    Args:
        path (str): The original absolute path of the file.

    Returns:
        list[tuple[str, str | None]]: ``(trash_dir, top_dir)`` pairs. The top
        directory is the base of relative paths, and None for the home trash.
    """
    candidates = [(_home_trash_dir(), None)]
    top = _mount_top(path)
    uid = str(os.getuid())
    for trash_dir in (os.path.join(top, ".Trash", uid),
                      os.path.join(top, ".Trash-" + uid)):
        candidates.append((trash_dir, top))
    return candidates


def _read_trashinfo(info_path):
    """
    Reads the original path and deletion date of a ``.trashinfo`` file.

    Returns:
        tuple[str, str] | None: The URL-decoded ``Path`` value and the
        ``DeletionDate`` value, or None when the file cannot be read.
    """
    orig = None
    date = ""
    in_section = False
    try:
        with open(info_path, encoding="utf-8", errors="replace") as info:
            for line in info:
                line = line.strip()
                if line.startswith("["):
                    in_section = line == "[Trash Info]"
                elif in_section and line.startswith("Path="):
                    orig = unquote(line[len("Path="):])
                elif in_section and line.startswith("DeletionDate="):
                    date = line[len("DeletionDate="):]
    except OSError:
        return None
    if orig is None:
        return None
    return orig, date


def find_trashed(path):
    """
    Finds the most recently trashed copy of a path.

    Args:
        path (str): The original absolute path of the file.

    Returns:
        tuple[str, str] | None: The paths of the trashed file and of its
        ``.trashinfo`` file, or None when no copy is found.
    """
    path = os.path.abspath(path)
    # Trash names start with the original name, maybe with a suffix added to
    # avoid collisions ("a.png.2", "a (2).png"): skip the other info files.
    stem = os.path.splitext(os.path.basename(path))[0]
    best = None
    for trash_dir, top in _candidate_trash_dirs(path):
        info_dir = os.path.join(trash_dir, "info")
        try:
            names = os.listdir(info_dir)
        except OSError:
            continue
        for name in names:
            if not name.endswith(_INFO_SUFFIX) or not name.startswith(stem):
                continue
            info_path = os.path.join(info_dir, name)
            info = _read_trashinfo(info_path)
            if info is None:
                continue
            orig, date = info
            if top is not None and not os.path.isabs(orig):
                orig = os.path.join(top, orig)
            if os.path.normpath(orig) != path:
                continue
            trashed = os.path.join(trash_dir, "files",
                                   name[:-len(_INFO_SUFFIX)])
            if not os.path.lexists(trashed):
                continue
            # The deletion date has a one second resolution: the time the
            # info file was written breaks the ties.
            try:
                written = os.stat(info_path).st_mtime_ns
            except OSError:
                written = 0
            if best is None or (date, written) > best[0]:
                best = ((date, written), trashed, info_path)
    return best[1:] if best else None


def restore_from_trash(path):
    """
    Moves the last trashed copy of a file back to its original path.

    Args:
        path (str): The original absolute path of the file.

    Raises:
        FileExistsError: When a file already exists at the original path.
        FileNotFoundError: When the trash holds no copy of the file.
        OSError: When the file cannot be moved back.
    """
    path = os.path.abspath(path)
    if os.path.lexists(path):
        raise FileExistsError(path)
    found = find_trashed(path)
    if found is None:
        raise FileNotFoundError(path)
    trashed, info_path = found
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        os.rename(trashed, path)
    except OSError:
        # The home trash may be on another file system.
        shutil.move(trashed, path)
    try:
        os.remove(info_path)
    except OSError as exc:
        logger.warning("Cannot remove trash info %s: %s", info_path, exc)
