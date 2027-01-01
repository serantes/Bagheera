"""
Tags and Extended Attributes Module for Bagheera.

What the tag editor needs of the metadata of a file, apart from
metadatamanager so that Bagheera Tags starts without loading exiv2.

Classes:
    XattrManager: Reading and writing of extended attributes.

Functions:
    load_common_metadata: The tags and the rating of a file.
    change_file_tags: Change the tags of a file from the ones it has now.
    warn_without_baloo: Warn that Baloo will not see a change yet.
"""
import collections
import errno
import logging
import os
import re
import time

from PySide6.QtDBus import QDBusConnection, QDBusMessage, QDBusInterface

from .constants import RATING_XATTR_NAME, XATTR_NAME
from .utils import preserve_mtime

logger = logging.getLogger(__name__)

_app_modified_callback = None

# Those that are not in a text: all but the tab and the ends of line.
_CONTROL_CHARACTER = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

MetadataResult = collections.namedtuple('MetadataResult', ['tags', 'rating'])
EMPTY_METADATA = MetadataResult([], 0)


def set_app_modified_callback(callback):
    global _app_modified_callback
    _app_modified_callback = callback


def mark_app_modified(path):
    """Triggers the application-modified callback for a path."""
    if _app_modified_callback:
        _app_modified_callback(path)


def is_baloo_available() -> bool:
    """
    Checks if the 'org.kde.baloo' service is registered on the DBus Session Bus.

    Queries the core freedesktop DBus interface via QDBus to prevent blocking.

    Returns:
        bool: True if Baloo is available, False otherwise.
    """
    # Connect to the session bus
    bus = QDBusConnection.sessionBus()
    if not bus.isConnected():
        return False

    # Create an interface to the central freedesktop DBus management service
    dbus_service = QDBusInterface(
        "org.freedesktop.DBus",
        "/org/freedesktop/DBus",
        "org.freedesktop.DBus",
        bus
    )

    # if dbus_service.isValid():
    #     # Synchronously call NameHasOwner to see if Baloo is alive
    #     reply = dbus_service.call("NameHasOwner", "org.kde.baloo")
    #     if reply.isValid():
    #         # QDBusReply parses the variant directly into a Python boolean
    #         return bool(reply.arguments()[0])
    # else:
    #     print("Error D-Bus:", dbus_service.lastError().message())

    # Synchronously call NameHasOwner to see if Baloo is alive
    reply = dbus_service.call("NameHasOwner", "org.kde.baloo")
    if reply.type() == QDBusMessage.MessageType.ReplyMessage:
        # QDBusReply parses the variant directly into a Python boolean
        return bool(reply.arguments()[0])
    else:
        print("Error D-Bus:", reply.errorMessage())

    return False


_BALOO_CHECK_TTL = 30.0  # seconds
_baloo_check = [None, 0.0]  # [available, checked_at]
# Whether warn_without_baloo already warned that Baloo is not available.
_baloo_warned = [False]


def _baloo_available_cached() -> bool:
    """is_baloo_available(), cached for a few seconds.

    Bulk edits ask once per file; without the cache each call makes a
    blocking NameHasOwner round trip on the bus.
    """
    now = time.monotonic()
    if _baloo_check[0] is None or now - _baloo_check[1] > _BALOO_CHECK_TTL:
        _baloo_check[0] = is_baloo_available()
        _baloo_check[1] = now
    return _baloo_check[0]


def warn_without_baloo() -> None:
    """
    Warns that a file was changed while Baloo is not running.

    Called after every change of a file. Baloo does not have to be told
    about it: it watches its folders and indexes the file by itself, or the
    next time it starts. The warning is logged once, not for every file of
    a bulk edit, until Baloo is back.
    """
    if _baloo_available_cached():
        _baloo_warned[0] = False
    elif not _baloo_warned[0]:
        _baloo_warned[0] = True
        logger.warning("Baloo is not running: the changes of the files will "
                       "not be found by the searches until it starts.")


def split_tags(raw_tags):
    """Return the set of tags of a tag attribute value.

    Args:
        raw_tags (str | None): Comma-separated tags, as saved in the file.

    Returns:
        set[str]: The tags, without blanks or empty ones.
    """
    return {tag.strip() for tag in (raw_tags or "").split(",") if tag.strip()}


def change_file_tags(path, change):
    """Change the tags of a file, starting from the ones it has now.

    The tags are read again just before writing, so the ones that another
    window or program saved meanwhile are kept. A file whose tags do not
    change is not written: writing it would change its ctime, which
    invalidates its metadata cache and makes Baloo index it again.

    Args:
        path (str): The file.
        change (Callable[[set[str]], Iterable[str]]): Receives the tags of
            the file and returns the new ones.

    Returns:
        list[str]: The tags of the file after the change, sorted.

    Raises:
        OSError: The tags could not be read or written. An unreadable
            attribute is never taken for an empty one.
    """
    try:
        current = split_tags(XattrManager.read_attribute(path, XATTR_NAME))
    except UnicodeDecodeError as error:
        raise OSError(f"The tags of {path} are not readable: {error}") from error
    tags = {tag.strip() for tag in change(set(current)) if tag.strip()}
    new_tags = sorted(tags)
    if tags != current:
        XattrManager.set_attribute(path, XATTR_NAME, ",".join(new_tags) or None)
    return new_tags


def load_common_metadata(path):
    """
    Loads tag and rating data for a path using extended attributes.
    """
    tags = sorted(split_tags(XattrManager.get_attribute(path, XATTR_NAME)))

    raw_rating = XattrManager.get_attribute(path, RATING_XATTR_NAME, "0")
    try:
        rating = int(raw_rating)
    except (ValueError, TypeError):
        rating = 0
    return MetadataResult(tags, rating)


class XattrManager:
    """A manager class to handle reading and writing extended attributes (xattrs)."""
    @staticmethod
    def get_attribute(path_or_fd, attr_name, default_value=""):
        """
        Gets a string value from a file's extended attribute. This is a disk read.

        Args:
            path_or_fd (str or int): The path to the file or a file descriptor.
            attr_name (str): The name of the extended attribute.
            default_value (any): The value to return if the attribute is not found.

        Returns:
            str: The attribute value or the default value.
        """
        if path_or_fd is None or path_or_fd == "":
            return default_value
        try:
            # Only to be shown: what is written starts from read_attribute().
            return os.getxattr(path_or_fd, attr_name).decode('utf-8', 'replace')
        except (OSError, AttributeError):
            return default_value

    @staticmethod
    def read_attribute(path_or_fd, attr_name):
        """Read a string attribute, telling a missing one from a failed read.

        get_attribute() returns its default in both cases; a caller that
        writes back what it read must not take an unreadable attribute for
        an empty one.

        Args:
            path_or_fd (str or int): The path to the file or a file descriptor.
            attr_name (str): The name of the extended attribute.

        Returns:
            str | None: The value, or None when the file has no such
            attribute.

        Raises:
            OSError: The attribute could not be read (missing file, no
                extended attributes on its file system, I/O error...).
            UnicodeDecodeError: The value is not UTF-8.
        """
        try:
            return os.getxattr(path_or_fd, attr_name).decode('utf-8')
        except OSError as error:
            if error.errno == errno.ENODATA:
                return None
            raise

    @staticmethod
    def set_attribute(file_path, attr_name, value):
        """
        Sets a string value for a file's extended attribute.

        If the value is None or an empty string, the attribute is removed.

        Args:
            file_path (str): The path to the file.
            attr_name (str): The name of the extended attribute.
            value (str or None): The value to set.

        Raises:
            IOError: If the attribute could not be saved.
        """
        if not file_path:
            return
        try:
            with preserve_mtime(file_path):
                if value:
                    os.setxattr(file_path, attr_name, str(value).encode('utf-8'))
                else:
                    try:
                        os.removexattr(file_path, attr_name)
                    except OSError as error:
                        if error.errno != errno.ENODATA:
                            raise
            mark_app_modified(file_path)
            warn_without_baloo()
        except Exception as e:
            raise IOError(f"Could not save xattr '{attr_name}' "
                          f"for {file_path}: {e}") from e

    @staticmethod
    def get_all_attributes(path):
        """
        Gets all extended attributes for a file as a dictionary.

        Args:
            path (str): The path to the file.

        Returns:
            dict: A dictionary mapping attribute names to values: a str, or
            the bytes of those that are not plain text, which a text editor
            would change.
        """
        attributes = {}
        if not path:
            return attributes
        try:
            keys = os.listxattr(path)
            for key in keys:
                try:
                    val = os.getxattr(path, key)
                    try:
                        text = val.decode('utf-8')
                    except UnicodeDecodeError:
                        text = None
                    attributes[key] = (
                        val if text is None or _CONTROL_CHARACTER.search(text)
                        else text)
                except (OSError, AttributeError):
                    pass
        except (OSError, AttributeError):
            pass
        return attributes
