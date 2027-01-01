"""
Metadata Manager Module for Bagheera.

This module provides a dedicated class for handling various metadata formats
like EXIF, IPTC, and XMP, using the exiv2 library.

The tags and the extended attributes are in xattrmanager; their names can also
be imported from here.

Classes:
    MetadataManager: A class with static methods to read metadata from files.

Functions:
    join_items: Show the items of a list as an editable text.
    split_items: Return the items of a text made by join_items().
    open_metadata: Open an image with exiv2 and read its metadata.
    read_xmp_packet: Return the XMP data of a file as a text.
    save_metadata: Write the metadata of an image opened with exiv2.
    describe_turned_pixels: Correct the metadata after turning the pixels.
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
from .gpsmetadata import (
    clear_place_names, clear_position, read_place_names, read_position,
    write_position)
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

_IPTC_STANDARD_PREFIX = "/Iptc4xmpExt:"

_XMP_ARRAYS = ("XmpBag", "XmpSeq", "XmpAlt")

# How IPTC declares that its texts are UTF-8. Without it other programs take
# them for Latin-1.
_IPTC_CHARSET_KEY = "Iptc.Envelope.CharacterSet"
_IPTC_UTF8 = "\x1b%G"

# An item in quotes, which has nothing else before the next comma, or without.
_LIST_ITEM = re.compile(r'\s*(?:"((?:[^"]|"")*)"\s*(?=,|\Z)|([^,]*))')


def join_items(items):
    """Show the items of a list as an editable text.

    They are separated by commas. An item that could not be told from its
    neighbours, such as one with a comma, goes in quotes, and the quotes inside
    it are doubled.
    """
    return ", ".join(
        '"' + item.replace('"', '""') + '"'
        if not item or "," in item or item[0] == '"' or item != item.strip()
        else item for item in items)


def split_items(text):
    """Return the items of a text made by join_items(), maybe edited."""
    items = []
    position = 0
    while position <= len(text):
        match = _LIST_ITEM.match(text, position)
        quoted, plain = match.groups()
        if quoted is not None:
            items.append(quoted.replace('""', '"'))
        elif plain.strip():
            items.append(plain.strip())
        position = match.end() + 1  # The comma.
    return items


def _readable_text(text):
    """Return a text of exiv2 without the bytes that are not UTF-8.

    Old programs wrote EXIF and IPTC in the encoding of Windows. exiv2 gives
    those bytes as lone surrogates, which Qt drops without any error.
    """
    if text.isascii():
        return text
    data = text.encode("utf-8", "surrogateescape")
    for encoding in ("utf-8", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    return data.decode("latin-1")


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


def _unify_iptc_prefix(image, exiv2_module):
    """Name the IPTC fields inside an XMP structure always in the same way.

    exiv2 calls that namespace iptcExt, but inside a structure it uses the
    prefix of each file. Most programs write Iptc4xmpExt, as the standard does,
    and the regions and places that they wrote were not found.
    """
    xmp = image.xmpData()
    if not any(_IPTC_STANDARD_PREFIX in datum.key() for datum in xmp):
        return
    unified = exiv2_module.XmpData()
    for datum in xmp:
        key = datum.key().replace(_IPTC_STANDARD_PREFIX, "/iptcExt:")
        unified.add(exiv2_module.XmpKey(key), datum.value())
    image.setXmpData(unified)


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
        _unify_iptc_prefix(image, exiv2_module)
    return image


def read_xmp_packet(path, exiv2_module):
    """Return the XMP data of a file with the prefixes that it has.

    Those of an image opened with open_metadata() may have another one. It is
    the same data, but not to compare it with the one kept from before.
    """
    with _exiv2_lock:
        image = exiv2_module.ImageFactory.open(path)
        image.readMetadata()
        return image.xmpPacket()


def save_metadata(image):
    """Write the metadata of an image opened with open_metadata()."""
    with _exiv2_lock:
        image.writeMetadata()


def describe_turned_pixels(image, width, height):
    """Correct the metadata of an image whose stored pixels were turned.

    Otherwise other programs turn it again, with the orientation that it had:
    some, such as digiKam, read the one of XMP before the one of EXIF. The size
    may also be another one, and the thumbnail is the one of the old image.

    Args:
        image (exiv2.Image): The image, opened with open_metadata().
        width (int): The width of the pixels now stored.
        height (int): Their height.
    """
    values = {
        "Exif.Image.Orientation": 1, "Xmp.tiff.Orientation": 1,
        "Exif.Image.ImageWidth": width, "Exif.Image.ImageLength": height,
        "Exif.Photo.PixelXDimension": width, "Exif.Photo.PixelYDimension": height,
        "Xmp.tiff.ImageWidth": width, "Xmp.tiff.ImageLength": height,
        "Xmp.exif.PixelXDimension": width, "Xmp.exif.PixelYDimension": height}
    exiv2.ExifThumb(image.exifData()).erase()
    for container in (image.exifData(), image.xmpData()):
        for datum in container:
            value = values.get(datum.key())
            if value is not None:
                datum.setValue(str(value))


def _file_version(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


@contextmanager
def _staged_metadata_write(path, exiv2_module, keep_pairs=True, need_xmp=True,
                           rewrites=None):
    """Prepare an exiv2 write on a copy, then update the original inode.

    The final in-place copy is not atomic; an I/O failure during that step
    can leave the original partially written.

    The pairs of duplicates that the user ignored are kept: the image is the
    same one, although the contents of its file are not.

    Args:
        path (str): The path to the image file.
        exiv2_module (module): The exiv2 module of the caller.
        keep_pairs (bool): False when the caller updates the ignored pairs.
        need_xmp (bool): False to accept a copy whose XMP data cannot be
            decoded (see open_metadata), when the caller checks it.
        rewrites (list[FileRewrite] | None): Gets what was written, for a
            caller that keeps more than the ignored pairs.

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
                    need_digests = pairs or rewrites is not None
                    digests = [file_digest(temporary)] if need_digests else []
                    yield temporary

                    open_metadata(temporary, exiv2_module, need_xmp=need_xmp)
                    if (_file_version(os.fstat(original.fileno())) != _file_version(initial)
                            or _file_version(os.stat(path)) != _file_version(initial)):
                        raise OSError(i18nc(
                            "@info", "The original file changed during metadata editing: %1",
                            path))

                    if need_digests:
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
            if need_digests:
                rewrite = FileRewrite(
                    path, state, digests[0],
                    FileState.of(os.fstat(original.fileno())), digests[1])
                if pairs:
                    keep_ignored_pairs(rewrite, pairs)
                if rewrites is not None:
                    rewrites.append(rewrite)


class MetadataManager:
    """Manages reading EXIF, IPTC, and XMP metadata."""

    @staticmethod
    def read_all_metadata(path):
        """
        Reads all available EXIF, IPTC, and XMP metadata from a file.

        Args:
            path (str): The path to the image file.

        Returns:
            dict: A dictionary containing all found metadata key-value pairs,
                  with the lists as join_items() shows them.
                  Returns an empty dictionary if exiv2 is not available.
        """
        if not HAVE_EXIV2:
            return {}

        try:
            return MetadataManager._texts(open_metadata(path, exiv2))
        except Exception:
            logger.exception("Error reading metadata for %s", path)
            raise

    @staticmethod
    def _texts(image):
        """Return the texts of the metadata of an image that are not empty."""
        texts = {}
        for datum in image.exifData():
            texts[datum.key()] = _readable_text(datum.toString())

        # A list, such as the keywords, is the same dataset several times.
        datasets = {}
        for datum in image.iptcData():
            datasets.setdefault(datum.key(), []).append(
                _readable_text(datum.toString()))
        for key, values in datasets.items():
            if any(values):
                texts[key] = (join_items(values) if MetadataManager.is_list(key)
                              else values[-1])

        for datum in image.xmpData():
            texts[datum.key()] = (
                join_items([datum.toString(n) for n in range(datum.count())])
                if datum.typeName() in _XMP_ARRAYS else datum.toString())
        return {key: text for key, text in texts.items() if text}

    @staticmethod
    def is_list(key):
        """True if the standard allows several values for an IPTC or XMP key.

        The text of those keys is the one of join_items().
        """
        try:
            if key.startswith("Iptc."):
                iptc_key = exiv2.IptcKey(key)
                return exiv2.IptcDataSets.dataSetRepeatable(
                    iptc_key.tag(), iptc_key.record())
            return (key.startswith("Xmp.")
                    and MetadataManager._xmp_type(key) in _XMP_ARRAYS)
        except Exception:
            return False  # Not a key that exiv2 knows.

    @staticmethod
    def _xmp_type(key):
        """Return the name of the type that the standard gives to an XMP key."""
        return exiv2.TypeInfo.typeName(
            exiv2.XmpProperties.propertyType(exiv2.XmpKey(key)))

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
        read_all_metadata: that of join_items() and, for language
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
        for item in split_items(text):
            value.read(item)
        return value

    @staticmethod
    def _add_iptc(iptc, key, text):
        """Add an IPTC key, once for each item when it is a list."""
        for item in (split_items(text) if MetadataManager.is_list(key)
                     else [text]):
            datum = exiv2.Iptcdatum(exiv2.IptcKey(key))
            datum.setValue(item)
            iptc.add(datum)

    @staticmethod
    def _declare_iptc_utf8(iptc):
        """Declare that the IPTC texts are UTF-8, and convert those that are not.

        The declaration is for all of them, so those that were in another
        encoding would be read wrong if they were left as they are.
        """
        declared = None
        for datum in iptc:
            if datum.key() == _IPTC_CHARSET_KEY:
                declared = datum.toString()
        if declared == _IPTC_UTF8:
            return
        for datum in iptc:
            if datum.typeName() == "String":
                text = datum.toString()
                readable = _readable_text(text)
                if readable != text:
                    datum.setValue(readable)
        iptc[_IPTC_CHARSET_KEY] = _IPTC_UTF8

    @staticmethod
    def write_metadata(path, metadata_dict, original=None):
        """
        Writes the edited EXIF, IPTC, and XMP metadata back to a file.

        Only the keys whose value differs from ``original`` are written, and
        only the keys of ``original`` missing from ``metadata_dict`` are
        removed. Everything else is left as it is in the file: the text
        shown for a value does not always rebuild it exactly (binary data),
        and read_all_metadata does not list empty values.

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

                if original is None:
                    original = MetadataManager._texts(image)
                occurrences = collections.Counter()
                type_names = {}
                for prefix, (container, _key_class) in containers.items():
                    for datum in container:
                        key = datum.key()
                        if not key.startswith(prefix):
                            continue
                        occurrences[key] += 1
                        if prefix == "Xmp.":
                            type_names[key] = datum.typeName()

                for key in original:
                    if key not in metadata_dict:
                        container, key_class = containers.get(
                            key[:key.find(".") + 1], (None, None))
                        if container is not None:
                            MetadataManager._erase_key(
                                container, key_class, key, occurrences[key])

                is_iptc_utf8 = False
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
                        # The type of the file, unless it has a plain text where
                        # the standard asks for a list. A text such as
                        # 'type="Bag"' stands for a list of structures.
                        type_name = type_names.get(key)
                        if (type_name not in (*_XMP_ARRAYS, "LangAlt")
                                and not value.startswith("type=")):
                            type_name = MetadataManager._xmp_type(key)
                        container[key] = MetadataManager._xmp_value(
                            type_name, value)
                    elif key.startswith("Iptc."):
                        MetadataManager._add_iptc(container, key, value)
                        is_iptc_utf8 |= not value.isascii()
                    else:
                        container[key] = value

                # An encoding chosen by the user is kept.
                if is_iptc_utf8 and (original.get(_IPTC_CHARSET_KEY)
                                     == metadata_dict.get(_IPTC_CHARSET_KEY)):
                    MetadataManager._declare_iptc_utf8(image.iptcData())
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
    def read_gps(path):
        """Reads GPS coordinates from a file's EXIF data, or from its XMP copy.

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
            return read_position(image.exifData(), image.xmpData())
        except Exception as e:
            logger.debug(f"read_gps error for {path}: {e}")
            return None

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
            coords = read_position(exif, image.xmpData())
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
        """Writes the latitude and longitude of an image file.

        The copy of the position in XMP is changed when there is one. When the
        photo moves to another place, the altitude and the other GPS tags about
        the old one are removed.

        Args:
            path (str): The path to the image file.
            lat (float): Latitude in decimal degrees (negative = South).
            lon (float): Longitude in decimal degrees (negative = West).

        Raises:
            RuntimeError: If exiv2 is not available.
            ValueError: If they are not coordinates.
            Exception: On write failure.
        """
        if not HAVE_EXIV2:
            raise RuntimeError("exiv2 library not available")

        with _staged_metadata_write(path, exiv2) as temporary:
            image = open_metadata(temporary, exiv2, need_xmp=True)
            write_position(exiv2, image.exifData(), image.xmpData(), lat, lon)
            save_metadata(image)
        warn_without_baloo()
        mark_app_modified(path)

    @staticmethod
    def read_place_names(path):
        """Returns the names of the place of an image, or [] on error."""
        if not HAVE_EXIV2:
            return []
        try:
            image = open_metadata(path, exiv2)
            return read_place_names(
                image.exifData(), image.iptcData(), image.xmpData())
        except Exception as e:
            logger.debug(f"read_place_names error for {path}: {e}")
            return []

    @staticmethod
    def clear_gps(path, place_names=False) -> None:
        """Removes all that tells the position of an image file.

        Args:
            path (str): The path to the image file.
            place_names (bool): Also remove the names of the place, such as the
                city and the country.
        """
        if not HAVE_EXIV2:
            raise RuntimeError("exiv2 library not available")
        try:
            with _staged_metadata_write(path, exiv2) as temporary:
                image = open_metadata(temporary, exiv2, need_xmp=True)
                clear_position(exiv2, image.exifData(), image.xmpData())
                if place_names:
                    clear_place_names(exiv2, image.exifData(), image.iptcData(),
                                      image.xmpData())
                save_metadata(image)
            warn_without_baloo()
            mark_app_modified(path)
        except Exception as e:
            logger.error(f"clear_gps error for {path}: {e}")
            raise
