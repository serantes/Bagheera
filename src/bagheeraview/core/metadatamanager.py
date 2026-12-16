"""
Metadata Manager Module for Bagheera.

This module provides a dedicated class for handling various metadata formats
like EXIF, IPTC, and XMP, using the exiv2 library.

Classes:
    MetadataManager: A class with static methods to read metadata from files.
    XattrManager: Reading and writing of extended attributes.

Functions:
    load_common_metadata: The tags and the rating of a file.
    change_file_tags: Change the tags of a file from the ones it has now.
"""
import errno
import os
import re
import shutil
import tempfile
import threading
import time
import collections
import logging
from contextlib import contextmanager
from datetime import datetime
from PySide6.QtDBus import QDBusConnection, QDBusMessage, QDBusInterface
from .i18n import i18nc
try:
    import exiv2
    HAVE_EXIV2 = True
except ImportError:
    exiv2 = None
    HAVE_EXIV2 = False


def _is_jpeg_segment_too_large(error):
    """True if an exiv2 error is the JPEG metadata segment size limit."""
    if exiv2 is None:
        return False
    code = getattr(error, "code", None)
    return code == exiv2.ErrorCode.kerTooLargeJpegSegment


from .utils import preserve_mtime
from .constants import RATING_XATTR_NAME, XATTR_NAME


logger = logging.getLogger(__name__)

_app_modified_callback = None

MetadataResult = collections.namedtuple('MetadataResult', ['tags', 'rating'])
EMPTY_METADATA = MetadataResult([], 0)

_metadata_write_locks = tuple(threading.RLock() for _ in range(64))


def _file_version(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


@contextmanager
def _staged_metadata_write(path, exiv2_module):
    """Prepare an exiv2 write on a copy, then update the original inode.

    The final in-place copy is not atomic; an I/O failure during that step
    can leave the original partially written.
    """
    with open(path, "r+b", buffering=0) as original:
        identity = os.fstat(original.fileno())
        lock = _metadata_write_locks[hash((identity.st_dev, identity.st_ino))
                                     % len(_metadata_write_locks)]
        with lock:
            initial = os.fstat(original.fileno())
            temporary = None
            committing = False
            try:
                try:
                    fd, temporary = tempfile.mkstemp(
                        prefix="bagheera-metadata-", suffix=os.path.splitext(path)[1])
                    with os.fdopen(fd, "wb") as copy:
                        original.seek(0)
                        shutil.copyfileobj(original, copy)
                    yield temporary

                    validation = exiv2_module.ImageFactory.open(temporary)
                    validation.readMetadata()
                    if (_file_version(os.fstat(original.fileno())) != _file_version(initial)
                            or _file_version(os.stat(path)) != _file_version(initial)):
                        raise OSError(i18nc(
                            "@info", "The original file changed during metadata editing: %1",
                            path))

                    with open(temporary, "rb") as copy:
                        original.seek(0)
                        committing = True
                        while chunk := copy.read(1024 * 1024):
                            remaining = memoryview(chunk)
                            while remaining:
                                written = os.write(original.fileno(), remaining)
                                if not written:
                                    raise OSError("Could not write image data")
                                remaining = remaining[written:]
                        os.ftruncate(original.fileno(), original.tell())
                finally:
                    try:
                        current = os.fstat(original.fileno())
                        if committing or _file_version(current) == _file_version(initial):
                            os.utime(original.fileno(),
                                     ns=(initial.st_atime_ns, initial.st_mtime_ns))
                    finally:
                        if temporary is not None:
                            os.unlink(temporary)
            except OSError as exc:
                if committing:
                    raise OSError(i18nc(
                        "@info",
                        "Metadata update failed; the original file may be partially modified: %1 (%2)",
                        path, str(exc))) from exc
                raise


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


class MetadataManager:
    """Manages reading EXIF, IPTC, and XMP metadata."""

    @staticmethod
    def read_all_metadata(path):
        """
        Reads all available EXIF, IPTC, and XMP metadata from a file.

        Args:
            path (str): The path to the image file.

        Returns:
            dict: A dictionary containing all found metadata key-value pairs.
                  Returns an empty dictionary if exiv2 is not available.
        """
        if not HAVE_EXIV2:
            return {}

        all_metadata = {}
        try:
            image = exiv2.ImageFactory.open(path)
            image.readMetadata()

            # EXIF
            for datum in image.exifData():
                if datum.toString():
                    all_metadata[datum.key()] = datum.toString()

            # IPTC
            for datum in image.iptcData():
                if datum.toString():
                    all_metadata[datum.key()] = datum.toString()

            # XMP
            for datum in image.xmpData():
                if datum.toString():
                    all_metadata[datum.key()] = datum.toString()

        except Exception:
            logger.exception("Error reading metadata for %s", path)
            raise

        return all_metadata

    @staticmethod
    def _erase_key(container, key_class, key, occurrences):
        """Erase the first ``occurrences`` data of ``key`` (repeatable IPTC
        datasets appear several times)."""
        for _ in range(occurrences):
            it = container.findKey(key_class(key))
            if it == container.end():
                return
            container.erase(it)

    @staticmethod
    def _xmp_value(type_name, text):
        """Build the XMP value for edited text, keeping its array type.

        Assigning text to an existing XMP array appends one item instead of
        replacing the array, so arrays are rebuilt from the text as shown by
        read_all_metadata: items joined by ", " and, for language
        alternatives, each item starting with lang="...".
        """
        if type_name == "LangAlt":
            value = exiv2.LangAltValue()
            for item in re.split(r', (?=lang=")', text):
                value.read(item)
            return value
        type_id = {"XmpBag": exiv2.TypeId.xmpBag,
                   "XmpSeq": exiv2.TypeId.xmpSeq,
                   "XmpAlt": exiv2.TypeId.xmpAlt}.get(type_name)
        if type_id is None:
            return text
        value = exiv2.XmpArrayValue(type_id)
        for item in text.split(", ") if text else []:
            value.read(item)
        return value

    @staticmethod
    def write_metadata(path, metadata_dict, original=None):
        """
        Writes the edited EXIF, IPTC, and XMP metadata back to a file.

        Only the keys whose value differs from ``original`` are written, and
        only the keys of ``original`` missing from ``metadata_dict`` are
        removed. Everything else is left as it is in the file: the text
        shown for a value does not always rebuild it exactly (XMP arrays,
        binary data), and read_all_metadata does not list empty values.

        Args:
            path (str): The path to the image file.
            metadata_dict (dict): The edited metadata keys and values.
            original (dict | None): The values the edit started from, as
                returned by read_all_metadata. Defaults to the values
                currently in the file.
        """
        if not HAVE_EXIV2:
            raise RuntimeError("exiv2 library not available")

        try:
            with _staged_metadata_write(path, exiv2) as temporary:
                image = exiv2.ImageFactory.open(temporary)
                image.readMetadata()

                containers = {
                    "Exif.": (image.exifData(), exiv2.ExifKey),
                    "Iptc.": (image.iptcData(), exiv2.IptcKey),
                    "Xmp.": (image.xmpData(), exiv2.XmpKey),
                }

                occurrences = collections.Counter()
                current = {}
                type_names = {}
                for prefix, (container, _key_class) in containers.items():
                    for datum in container:
                        key = datum.key()
                        if not key.startswith(prefix):
                            continue
                        occurrences[key] += 1
                        if prefix == "Xmp.":
                            type_names[key] = datum.typeName()
                        if original is None and datum.toString():
                            current[key] = datum.toString()
                if original is None:
                    original = current

                for key in original:
                    if key not in metadata_dict:
                        container, key_class = containers.get(
                            key[:key.find(".") + 1], (None, None))
                        if container is not None:
                            MetadataManager._erase_key(
                                container, key_class, key, occurrences[key])

                for key, value in metadata_dict.items():
                    value = str(value)
                    if key in original and str(original[key]) == value:
                        continue
                    container, key_class = containers.get(
                        key[:key.find(".") + 1], (None, None))
                    if container is None:
                        continue
                    MetadataManager._erase_key(
                        container, key_class, key, occurrences[key])
                    if key.startswith("Xmp."):
                        container[key] = MetadataManager._xmp_value(
                            type_names.get(key), value)
                    else:
                        container[key] = value

                image.writeMetadata()
            warn_without_baloo()
            mark_app_modified(path)
        except Exception as e:
            if _is_jpeg_segment_too_large(e):
                msg = i18nc(
                    "@info",
                    "Metadata size limit exceeded for '%1'. This JPEG file has too much existing metadata (XMP) to save more.",
                    os.path.basename(path))
                logger.error(msg)
                raise IOError(msg) from e
            logger.error(f"Error writing metadata for {path}: {e}")
            raise

    # ------------------------------------------------------------------ #
    #  GPS helpers                                                         #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _decimal_to_dms_rational(decimal_degrees):
        """Converts a decimal-degree value to (deg, min, sec) integer tuples
        suitable for EXIF rational encoding as 'numerator/denominator'.

        Returns a list of three (num, denom) pairs.
        """
        abs_val = abs(decimal_degrees)
        degrees = int(abs_val)
        minutes_float = (abs_val - degrees) * 60
        minutes = int(minutes_float)
        seconds_float = (minutes_float - minutes) * 60
        # Use 100 as denominator for seconds to preserve 2 decimal places
        seconds_num = round(seconds_float * 100)
        return [(degrees, 1), (minutes, 1), (seconds_num, 100)]

    @staticmethod
    def _dms_rational_to_decimal(dms_str):
        """Parses an exiv2 rational DMS string such as '48/1 15/1 3000/100'
        into a decimal-degree float.

        Returns None on parse failure.
        """
        try:
            parts = dms_str.strip().split()
            if len(parts) != 3:
                return None
            values = []
            for part in parts:
                if '/' in part:
                    num, denom = part.split('/')
                    values.append(float(num) / float(denom))
                else:
                    values.append(float(part))
            return values[0] + values[1] / 60.0 + values[2] / 3600.0
        except Exception:
            return None

    @staticmethod
    def read_gps(path):
        """Reads GPS coordinates from a file's EXIF data.

        Args:
            path (str): The path to the image file.

        Returns:
            tuple[float, float] | None: (latitude, longitude) in decimal degrees,
            or None if no GPS data is available or on error.
        """
        if not HAVE_EXIV2:
            return None
        try:
            image = exiv2.ImageFactory.open(path)
            image.readMetadata()
            return MetadataManager._gps_from_exif(image.exifData())
        except Exception as e:
            logger.debug(f"read_gps error for {path}: {e}")
            return None

    @staticmethod
    def _gps_from_exif(exif):
        """(lat, lon) from parsed EXIF data, or None."""
        lat_key = exiv2.ExifKey("Exif.GPSInfo.GPSLatitude")
        lat_ref_key = exiv2.ExifKey("Exif.GPSInfo.GPSLatitudeRef")
        lon_key = exiv2.ExifKey("Exif.GPSInfo.GPSLongitude")
        lon_ref_key = exiv2.ExifKey("Exif.GPSInfo.GPSLongitudeRef")

        lat_it = exif.findKey(lat_key)
        lat_ref_it = exif.findKey(lat_ref_key)
        lon_it = exif.findKey(lon_key)
        lon_ref_it = exif.findKey(lon_ref_key)

        if (lat_it == exif.end() or lon_it == exif.end()):
            return None

        lat = MetadataManager._dms_rational_to_decimal(lat_it.toString())
        lon = MetadataManager._dms_rational_to_decimal(lon_it.toString())

        if lat is None or lon is None:
            return None

        if lat_ref_it != exif.end() and lat_ref_it.toString().strip() == 'S':
            lat = -lat
        if lon_ref_it != exif.end() and lon_ref_it.toString().strip() == 'W':
            lon = -lon

        return (lat, lon)

    @staticmethod
    def read_gps_and_datetime(path):
        """read_gps() and read_datetime() opening and parsing the file once.

        Returns:
            tuple: ``(coords or None, datetime str or None)``.
        """
        if not HAVE_EXIV2:
            return None, None
        try:
            image = exiv2.ImageFactory.open(path)
            image.readMetadata()
            exif = image.exifData()
        except Exception as e:
            logger.debug(f"read_gps_and_datetime error for {path}: {e}")
            return None, None
        coords = dt = None
        try:
            coords = MetadataManager._gps_from_exif(exif)
        except Exception as e:
            logger.debug(f"read_gps error for {path}: {e}")
        try:
            dt = MetadataManager._datetime_from_exif(exif)
        except Exception as e:
            logger.debug(f"read_datetime error for {path}: {e}")
        return coords, dt

    @staticmethod
    def read_datetime(path):
        """Reads an image's capture date and time from EXIF metadata.

        The original capture timestamp is preferred, followed by the digitized
        timestamp and the generic image timestamp.

        Args:
            path (str): The path to the image file.

        Returns:
            str | None: The timestamp formatted as ``YYYY-MM-DD HH:MM:SS``,
            or None when no usable EXIF timestamp is available.
        """
        if not HAVE_EXIV2:
            return None
        try:
            image = exiv2.ImageFactory.open(path)
            image.readMetadata()
            return MetadataManager._datetime_from_exif(image.exifData())
        except Exception as e:
            logger.debug(f"read_datetime error for {path}: {e}")
        return None

    @staticmethod
    def _datetime_from_exif(exif):
        """Capture timestamp from parsed EXIF data, or None."""
        values = {}
        for datum in exif:
            key = datum.key()
            if key in (
                    "Exif.Photo.DateTimeOriginal",
                    "Exif.Photo.DateTimeDigitized",
                    "Exif.Image.DateTime"):
                values[key] = datum.toString().strip()

        return MetadataManager.parse_datetime(values)

    @staticmethod
    def parse_datetime(metadata):
        """Parses a capture timestamp from an EXIF metadata dictionary."""
        for key in (
                "Exif.Photo.DateTimeOriginal",
                "Exif.Photo.DateTimeDigitized",
                "Exif.Image.DateTime"):
            value = metadata.get(key)
            if not value:
                continue
            try:
                return datetime.strptime(
                    value[:19], "%Y:%m:%d %H:%M:%S").strftime(
                        "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
        return None

    @staticmethod
    def write_gps(path, lat: float, lon: float) -> None:
        """Writes GPS EXIF tags (latitude and longitude) to an image file.

        Uses rational DMS encoding as required by the EXIF specification.

        Args:
            path (str): The path to the image file.
            lat (float): Latitude in decimal degrees (negative = South).
            lon (float): Longitude in decimal degrees (negative = West).

        Raises:
            RuntimeError: If exiv2 is not available.
            Exception: On write failure.
        """
        if not HAVE_EXIV2:
            raise RuntimeError("exiv2 library not available")

        with _staged_metadata_write(path, exiv2) as temporary:
            image = exiv2.ImageFactory.open(temporary)
            image.readMetadata()
            exif = image.exifData()

            lat_ref = 'N' if lat >= 0 else 'S'
            lon_ref = 'E' if lon >= 0 else 'W'
            lat_dms = MetadataManager._decimal_to_dms_rational(lat)
            lon_dms = MetadataManager._decimal_to_dms_rational(lon)

            def _fmt_rational(dms):
                return ' '.join(f"{n}/{d}" for n, d in dms)

            exif["Exif.GPSInfo.GPSLatitude"] = _fmt_rational(lat_dms)
            exif["Exif.GPSInfo.GPSLatitudeRef"] = lat_ref
            exif["Exif.GPSInfo.GPSLongitude"] = _fmt_rational(lon_dms)
            exif["Exif.GPSInfo.GPSLongitudeRef"] = lon_ref
            exif["Exif.GPSInfo.GPSMapDatum"] = "WGS-84"
            image.writeMetadata()
        warn_without_baloo()
        mark_app_modified(path)

    @staticmethod
    def clear_gps(path) -> None:
        """Removes all GPS EXIF tags from an image file.

        Args:
            path (str): The path to the image file.
        """
        if not HAVE_EXIV2:
            raise RuntimeError("exiv2 library not available")
        try:
            with _staged_metadata_write(path, exiv2) as temporary:
                image = exiv2.ImageFactory.open(temporary)
                image.readMetadata()
                exif = image.exifData()

                gps_keys = [
                    "Exif.GPSInfo.GPSLatitude",
                    "Exif.GPSInfo.GPSLatitudeRef",
                    "Exif.GPSInfo.GPSLongitude",
                    "Exif.GPSInfo.GPSLongitudeRef",
                    "Exif.GPSInfo.GPSMapDatum",
                    "Exif.GPSInfo.GPSAltitude",
                    "Exif.GPSInfo.GPSAltitudeRef",
                    "Exif.GPSInfo.GPSTimeStamp",
                    "Exif.GPSInfo.GPSDateStamp",
                    "Exif.GPSInfo.GPSVersionID",
                ]
                for key_str in gps_keys:
                    key = exiv2.ExifKey(key_str)
                    it = exif.findKey(key)
                    if it != exif.end():
                        exif.erase(it)

                image.writeMetadata()
            warn_without_baloo()
            mark_app_modified(path)
        except Exception as e:
            logger.error(f"clear_gps error for {path}: {e}")
            raise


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
            return os.getxattr(path_or_fd, attr_name).decode('utf-8')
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
            dict: A dictionary mapping attribute names to values.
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
                        val_str = val.decode('utf-8')
                    except UnicodeDecodeError:
                        val_str = str(val)
                    attributes[key] = val_str
                except (OSError, AttributeError):
                    pass
        except (OSError, AttributeError):
            pass
        return attributes
