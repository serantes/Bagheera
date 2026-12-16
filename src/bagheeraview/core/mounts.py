"""
Telling a deleted folder from one on a drive that is not mounted.

When a folder is missing or empty, its files may have been deleted with it
or be on a drive or network share that is not mounted now. They are only
taken as deleted when everything says so (see MountTable.folder_was_deleted):
the disk that held them is mounted and is the one that holds the place of the
folder, and no mount point known to be unused is in the way.

The mount points seen are remembered, because a drive mounted by hand in a
folder of the user is not declared anywhere once it is unmounted.

Classes:
    MountTable: The mount points at a given time.

Functions:
    remember_mount_points: Record the mount points in use.
"""
import json
import logging
import os
import re
import stat
import threading

from bagheerainfo.core.files import replace_file

from .constants import MOUNT_POINTS_PATH

logger = logging.getLogger(__name__)

_MOUNTS_FILE = "/proc/self/mountinfo"
_FSTAB_FILE = "/etc/fstab"
# Where drives are mounted on folders made for them, or with other folders
# beside: nothing is known of what is missing there outside a mounted drive.
_REMOVABLE_ROOTS = ("/media", "/mnt", "/run/media")
# The system mounts and unmounts here on its own; no images to remember.
_SYSTEM_ROOTS = ("/proc", "/sys", "/dev", "/run/user", "/run/credentials")
# File systems of local disks. In the others an empty folder proves nothing:
# the server may be the one that has lost its disk.
_LOCAL_TYPES = frozenset((
    "bcachefs", "btrfs", "exfat", "ext2", "ext3", "ext4", "f2fs", "fuseblk",
    "jfs", "ntfs", "ntfs3", "overlay", "reiserfs", "tmpfs", "vfat", "xfs",
    "zfs"))
_lock = threading.Lock()


def _unescape(text):
    """Decode the octal escapes of the mount tables (a space is ``\\040``)."""
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), text)


def _is_under(path, root):
    """Return whether a path is a folder or something inside it."""
    return path == root or path.startswith(root.rstrip("/") + "/")


def _read_mounts():
    """Return the mount points in use, with their type of file system.

    Raises:
        OSError: The table cannot be read.
    """
    mounts = {}
    with open(_MOUNTS_FILE, encoding="utf-8", errors="surrogateescape") as file:
        for line in file:
            fields = line.split()
            # "... <mount point> <options> [<tags>] - <type> <source> ..."
            mounts[_unescape(fields[4])] = fields[fields.index("-", 6) + 1]
    return mounts


def _read_fstab():
    """Return the mount points declared in the system configuration."""
    points = set()
    try:
        with open(_FSTAB_FILE, encoding="utf-8",
                  errors="surrogateescape") as file:
            for line in file:
                fields = line.split()
                if len(fields) > 1 and fields[1].startswith("/"):
                    points.add(os.path.normpath(_unescape(fields[1])))
    except FileNotFoundError:
        pass
    return points


def _read_remembered():
    """Return the mount points seen before.

    Raises:
        OSError: The file cannot be read.
        ValueError: The file is damaged.
    """
    try:
        with open(MOUNT_POINTS_PATH, encoding="utf-8") as file:
            return {str(point) for point in json.load(file)}
    except FileNotFoundError:
        return set()


def remember_mount_points(points=()):
    """Record the mount points in use, to know them when they are not.

    Args:
        points (Iterable[str]): Other mount points to record.

    Returns:
        tuple[dict[str, str], set[str]]: The mount points in use, with their
        type of file system, and all those known.

    Raises:
        OSError: A table or the record cannot be read or written.
        ValueError: The record is damaged.
    """
    mounts = _read_mounts()
    with _lock:
        known = _read_remembered()
        found = {point for point in (*mounts, *points)
                 if point != "/" and not any(
                     _is_under(point, root) for root in _SYSTEM_ROOTS)}
        if not found <= known:
            known |= found
            os.makedirs(os.path.dirname(MOUNT_POINTS_PATH), exist_ok=True)
            with replace_file(MOUNT_POINTS_PATH) as file:
                json.dump(sorted(known), file, indent=1)
    return mounts, known


class MountTable:
    """The mount points in use, and those known that are not."""

    def __init__(self):
        """Read the mount points. Without them no folder counts as deleted."""
        self._mounts = {}
        self._unused = set()
        try:
            mounts, known = remember_mount_points()
            known = known | _read_fstab()
        except (OSError, ValueError, IndexError) as exc:
            logger.warning("Cannot read the mount points: %s", exc)
            return
        # An "autofs" is a mount waiting for someone to look inside.
        self._mounts = {point: kind for point, kind in mounts.items()
                        if kind != "autofs"}
        self._unused = {point for point in known | set(mounts)
                        if point not in self._mounts}

    def _mount_of(self, path):
        """Return the mount point that holds a real path, or ``None``."""
        return max((point for point in self._mounts if _is_under(path, point)),
                   key=len, default=None)

    def folder_was_deleted(self, folder, devices):
        """Return whether the files of a missing or empty folder were deleted.

        Args:
            folder (str): The folder.
            devices (Collection[int]): The ``st_dev`` that its files had.

        Returns:
            bool: True only when the disk with those numbers is mounted there,
            so that the files would be found if they existed.
        """
        if not devices or not self._mounts or not os.path.isabs(folder):
            return False
        folder = os.path.normpath(folder)
        try:
            # The closest folder that still exists.
            parent = folder
            while True:
                try:
                    os.lstat(parent)
                    break
                except (FileNotFoundError, NotADirectoryError):
                    parent = os.path.dirname(parent)
            # A link to somewhere that is missing raises an error here.
            st = os.stat(parent)
            if not stat.S_ISDIR(st.st_mode) or st.st_dev not in devices:
                return False
            real_parent = os.path.realpath(parent)
            with os.scandir(parent) as entries:
                empty = next(entries, None) is None
        except (OSError, ValueError):
            return False

        real_folder = os.path.normpath(os.path.join(
            real_parent, os.path.relpath(folder, parent)))
        if any(_is_under(path, point) for point in self._unused
               for path in (folder, real_folder)):
            return False
        mount = self._mount_of(real_parent)
        if mount is None:
            return False
        if any(_is_under(real_folder, root) and
               (mount == root or not _is_under(mount, root))
               for root in _REMOVABLE_ROOTS):
            return False
        # An empty disk is more likely a failed one, or one lost by a server.
        return not empty or (real_parent != mount
                             and self._mounts[mount] in _LOCAL_TYPES)
