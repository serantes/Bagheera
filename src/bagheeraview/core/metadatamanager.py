"""
Metadata Manager Module for Bagheera.

This module provides a dedicated class for handling various metadata formats
like EXIF, IPTC, and XMP, using the exiv2 library.

The tags and the extended attributes are in xattrmanager; their names can also
be imported from here.

Classes:
    MetadataManager: A class with static methods to read metadata from files.

Functions:
    open_metadata: Open an image with exiv2 and read its metadata.
    save_metadata: Write the metadata of an image opened with exiv2.
"""
import os
import re
import shutil
import tempfile
import threading
import collections
import logging
import xml.etree.ElementTree as ElementTree
from contextlib import contextmanager
from datetime import datetime
from .filerewrites import (
    FileRewrite, FileState, file_digest, ignored_pairs_of, keep_ignored_pairs)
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


from .xattrmanager import (  # noqa: E402,F401 - re-exported
    EMPTY_METADATA, MetadataResult, XattrManager, change_file_tags,
    is_baloo_available, load_common_metadata, mark_app_modified,
    set_app_modified_callback, split_tags, warn_without_baloo)


logger = logging.getLogger(__name__)

_metadata_write_locks = tuple(threading.RLock() for _ in range(64))

# The XMP toolkit inside exiv2 keeps global tables and is not thread-safe:
# with two threads reading at once, one image in ten came back without XMP
# data and without any error. Writing it then erased its XMP data.
_exiv2_lock = threading.RLock()

# What is read from a file before taking the lock, enough for the metadata of
# most images. A mount that does not answer then stops only its own thread.
_READ_AHEAD_BYTES = 128 * 1024

_RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"


def _has_lost_xmp(image):
    """True if an image has XMP data that exiv2 could not decode.

    exiv2 only logs it and gives no XMP data, as for an image without any.
    """
    read_packet = getattr(image, "xmpPacket", None)
    packet = read_packet() if read_packet is not None else ""
    if not packet.strip() or len(image.xmpData()):
        return False
    try:
        root = ElementTree.fromstring(packet)
    except (ElementTree.ParseError, ValueError):
        return True
    return any(
        len(description) or any(name not in (_RDF + "about", "about")
                                for name in description.keys())
        for description in root.iter(_RDF + "Description"))


def open_metadata(path, exiv2_module, need_xmp=False):
    """Open an image with exiv2 and read its metadata.

    Every read goes through here, because exiv2 cannot decode XMP data in two
    threads at once (see _exiv2_lock).

    Args:
        path (str): The path to the image file.
        exiv2_module (module): The exiv2 module of the caller.
        need_xmp (bool): Fail when the image has XMP data that cannot be
            decoded. Needed before writing: exiv2 would erase it.

    Returns:
        exiv2.Image: The image, with its metadata read.

    Raises:
        OSError: ``need_xmp`` is set and the XMP data cannot be decoded.
    """
    try:
        with open(path, "rb", buffering=0) as file:
            file.read(_READ_AHEAD_BYTES)
    except OSError:
        pass  # exiv2 reports it.
    with _exiv2_lock:
        image = exiv2_module.ImageFactory.open(path)
        image.readMetadata()
        if need_xmp and _has_lost_xmp(image):
            raise OSError(i18nc(
                "@info",
                "The XMP metadata of the file cannot be read, and writing would erase it: %1",
                path))
    return image


def save_metadata(image):
    """Write the metadata of an image opened with open_metadata()."""
    with _exiv2_lock:
        image.writeMetadata()


def _file_version(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


@contextmanager
def _staged_metadata_write(path, exiv2_module, keep_pairs=True):
    """Prepare an exiv2 write on a copy, then update the original inode.

    The final in-place copy is not atomic; an I/O failure during that step
    can leave the original partially written.

    The pairs of duplicates that the user ignored are kept: the image is the
    same one, although the contents of its file are not.

    Args:
        path (str): The path to the image file.
        exiv2_module (module): The exiv2 module of the caller.
        keep_pairs (bool): False when the caller updates the ignored pairs.

    Yields:
        str: The path of the copy.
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
                    state = FileState.of(initial)
                    pairs = ignored_pairs_of(path, state) if keep_pairs else {}
                    digests = [file_digest(temporary)] if pairs else []
                    yield temporary

                    open_metadata(temporary, exiv2_module, need_xmp=True)
                    if (_file_version(os.fstat(original.fileno())) != _file_version(initial)
                            or _file_version(os.stat(path)) != _file_version(initial)):
                        raise OSError(i18nc(
                            "@info", "The original file changed during metadata editing: %1",
                            path))

                    if pairs:
                        digests.append(file_digest(temporary))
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
            if pairs:
                keep_ignored_pairs(FileRewrite(
                    path, state, digests[0],
                    FileState.of(os.fstat(original.fileno())), digests[1]), pairs)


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
            image = open_metadata(path, exiv2)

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
                image = open_metadata(temporary, exiv2, need_xmp=True)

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

                save_metadata(image)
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
            image = open_metadata(path, exiv2)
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
            image = open_metadata(path, exiv2)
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
            image = open_metadata(path, exiv2)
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
            image = open_metadata(temporary, exiv2, need_xmp=True)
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
            save_metadata(image)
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
                image = open_metadata(temporary, exiv2, need_xmp=True)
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

                save_metadata(image)
            warn_without_baloo()
            mark_app_modified(path)
        except Exception as e:
            logger.error(f"clear_gps error for {path}: {e}")
            raise
