"""
Correct the regions that Bagheera wrote without following the MWG standard.

Up to version 2.1, Bagheera wrote the regions of the photos in a way that other
programs (digiKam, Lightroom...) do not understand, and did not touch the copy
of the faces that digiKam keeps. This program finds those photos and corrects
them:

* unreadable: the XMP data of a JPEG photo uses the prefix of the faces of
  digiKam without declaring it. No program that uses exiv2, as Bagheera and
  digiKam do, can read any of it. The declaration is added, and then the
  regions are corrected too.
* position: in a photo shown turned by its EXIF orientation, the regions were
  relative to the image shown instead of the stored one.
* types: the standard does not allow bodies, objects nor landmarks, and digiKam
  takes them for faces. They are moved to the regions of the IPTC standard.
* names: the name of a region was the whole tag ("Person/Ana") instead of its
  last level.
* copy: the copy of the faces of digiKam (MP:RegionInfo), which digiKam reads
  first, has other names or places. The regions of Bagheera win, because they
  are the newer ones.
* size: the size of the image, which the standard requires, is missing or wrong.

It only tells what it finds unless it is run with ``--apply``. The XMP data that
each photo had is kept in ``region-fixes.db``, in the data folder, and ``--undo``
puts it back. The dates, the tags and the rest of the metadata do not change.

Correcting a photo changes its size and the digest of its contents. What
Bagheera stored with them is changed too, so that the ignored pairs of
duplicates are kept and the photos are not analyzed again.

It can be stopped with Ctrl+C: it finishes the photo that it is writing, and the
next run goes on with the others. If it ends in another way, run it again before
opening Bagheera, to update its data. Bagheera and digiKam must be closed.

Usage::

    python -m bagheeraview.fixregions [--apply | --undo] [PATH...]

Functions:
    find_problems: What is wrong in the regions of a file.
    fix_file: Correct the regions of a file.
    undo_file: Put back the XMP data that a file had.
    update_bagheera: Keep valid what Bagheera knows of the written files.
    main: The command.
"""
import argparse
import collections
import contextlib
import hashlib
import multiprocessing
import os
import signal
import sqlite3
import struct
import sys
import time
import zlib
from concurrent.futures import ProcessPoolExecutor
from xml.parsers import expat

from .paths import apply_dir_options
from .core.i18n import i18nc

PROBLEMS = ("unreadable", "position", "types", "names", "copy", "size")

# What the segment of a JPEG file with its XMP data starts with.
_XMP_HEADER = b"http://ns.adobe.com/xap/1.0/\0"

# The prefixes that may be missing: those of the faces of digiKam.
_NAMESPACES = {
    "MP": "http://ns.microsoft.com/photo/1.2/",
    "MPRI": "http://ns.microsoft.com/photo/1.2/t/RegionInfo#",
    "MPReg": "http://ns.microsoft.com/photo/1.2/t/Region#",
}

# Files given to each reading process at once.
_CHUNK = 16

# Photos written before updating the data of Bagheera. Each time, some records
# of 9 MB are written again in a library of 150,000 photos.
_UPDATE_EVERY = 1000

# Seconds between two updates of the progress.
_PROGRESS_SECONDS = 0.5

# Parts of the TIFF structure that change when the metadata is written. They
# are not data of the photo.
_LAYOUT_KEYS = ("Offset", "ExifTag", "GPSTag", "XMLPacket", "SubIFDs",
                "InteroperabilityTag", "JPEGInterchangeFormat", "NextIFD")


def _problem_text(problem):
    return {
        "unreadable": i18nc("@info:shell", "XMP metadata that cannot be read"),
        "position": i18nc("@info:shell", "Regions placed for the turned image"),
        "types": i18nc("@info:shell", "Types that the MWG standard does not allow"),
        "names": i18nc("@info:shell", "Names with the whole tag"),
        "copy": i18nc("@info:shell", "Copy of digiKam out of date"),
        "size": i18nc("@info:shell", "Size of the image missing or wrong"),
    }[problem]


def _short_names(regions):
    """Return the regions with the last level of their names, without repeats."""
    result, seen = [], set()
    for region in regions:
        region = dict(region)
        if region.get("name"):
            region["name"] = region["name"].split("/")[-1]
        key = tuple(region.get(field) for field in ("x", "y", "w", "h", "name", "type"))
        if key not in seen:
            seen.add(key)
            result.append(region)
    return result


def _copy_is_old(xmpmanager, mp_items, regions):
    """True if the copy of digiKam is not the one of these regions."""
    def faces(items):
        return [(fields.get(xmpmanager._MP_NAME, (None, ""))[1], box)
                for fields in items
                if (box := xmpmanager._mp_box(fields)) is not None]

    wanted = faces(
        {suffix: value for suffix, *value in fields}
        for fields in xmpmanager._copied_faces(mp_items, regions, regions, True))
    current = faces(mp_items)
    for name, box in wanted:
        match = next((item for item in current if item[0] == name
                      and xmpmanager._same_box(item[1], box)), None)
        if match is None:
            return True
        current.remove(match)
    return bool(current)


def _undeclared_prefixes(packet):
    """Return the prefixes that some XML data uses without declaring them.

    Raises:
        ValueError: The data has other errors.
    """
    parser = expat.ParserCreate()
    declared, missing = [{"xml", "xmlns"}], set()

    def start(name, attributes):
        declared.append(declared[-1] | {
            attribute.removeprefix("xmlns:") for attribute in attributes
            if attribute.startswith("xmlns:")})
        missing.update(
            prefix for prefix, colon, _name in (
                text.partition(":") for text in (name, *attributes))
            if colon and prefix not in declared[-1])

    parser.StartElementHandler = start
    parser.EndElementHandler = lambda _name: declared.pop()
    try:
        parser.Parse(packet, True)
    except expat.ExpatError as error:
        raise ValueError(str(error)) from error
    return missing


def _readable_packet(packet):
    """Return some XMP data with the declarations that it lacks.

    Args:
        packet (str): XMP data that exiv2 cannot decode.

    Returns:
        str | None: None when that is not what is wrong in it.
    """
    try:
        missing = _undeclared_prefixes(packet)
    except ValueError:
        return None
    if not missing or not missing <= _NAMESPACES.keys():
        return None
    before, root, after = packet.partition("<rdf:RDF")
    if not root:
        return None
    return before + root + "".join(
        f' xmlns:{prefix}="{_NAMESPACES[prefix]}"' for prefix in sorted(missing)) + after


def _make_readable(path):
    """Add to the XMP data of a JPEG file the declarations that it lacks.

    Args:
        path (str): The path to the copy of an image.
    """
    from .core import xmpmanager
    # These are the data of the file. Those that exiv2 can decode are written
    # again by xmpPacket(), with another order.
    packet = xmpmanager.open_metadata(path, xmpmanager.exiv2).xmpPacket()
    _write_jpeg_packet(path, _readable_packet(packet))


def find_problems(path):
    """Return what is wrong in the regions of a file.

    Args:
        path (str): The path to the image file.

    Returns:
        frozenset[str]: Some of PROBLEMS, none for a file without regions. When
        they cannot be read it is the only one, until that is corrected.

    Raises:
        Exception: The metadata cannot be read.
    """
    from .core import metadatamanager, xmpmanager
    image = xmpmanager.open_metadata(path, xmpmanager.exiv2)
    if metadatamanager._has_lost_xmp(image):
        if (image.mimeType() == "image/jpeg"
                and _readable_packet(image.xmpPacket()) is not None):
            return frozenset(("unreadable",))
        image = xmpmanager.open_metadata(path, xmpmanager.exiv2, need_xmp=True)
    xmp = image.xmpData()
    regions, _others, _incomplete = xmpmanager._stored_regions(image, path)
    if not regions:
        return frozenset()
    problems = set()
    has_mwg = bool(xmpmanager._xmp_fields(xmp, xmpmanager._REGION_LIST_KEY))
    if xmpmanager._has_types_out_of_standard(xmp):
        problems.add("types")
    if has_mwg and xmpmanager._shown_orientation(image, path) != 1 and \
            xmpmanager._xmp_text(xmp, xmpmanager._FRAME_KEY) != \
            xmpmanager._STORED_FRAME:
        problems.add("position")
    if any("/" in (region.get("name") or "") for region in regions):
        problems.add("names")
    size = xmpmanager._image_size(image)
    if has_mwg and size and xmpmanager._applied_dimensions(xmp) != size:
        problems.add("size")
    mp_items = list(xmpmanager._xmp_fields(xmp, xmpmanager._MP_LIST_KEY).values())
    if mp_items and _copy_is_old(xmpmanager, mp_items, _short_names(regions)):
        problems.add("copy")
    return frozenset(problems)


def _jpeg_segments(data):
    """Yield ``(marker, start, end)`` of the segments of a JPEG file.

    The last one is the image data, up to the end of the file.
    """
    position = 2
    while position + 4 <= len(data) and data[position] == 0xff:
        marker = data[position + 1]
        if marker == 0xff:
            position += 1
            continue
        if marker == 0xda:
            yield marker, position, len(data)
            return
        end = position + 2 + struct.unpack(">H", data[position + 2:position + 4])[0]
        yield marker, position, end
        position = end


def _jpeg_pixels(path):
    """Return a digest of the compressed pixels of a JPEG file, or None."""
    with open(path, "rb") as file:
        data = file.read()
    if data[:2] != b"\xff\xd8":
        return None
    for marker, start, end in _jpeg_segments(data):
        if marker == 0xda:
            return hashlib.sha256(memoryview(data)[start:end]).digest()
    raise ValueError("The image data was not found")


def _write_jpeg_packet(path, packet):
    """Replace the XMP data of a JPEG file, without changing anything else.

    exiv2 does not write data that it cannot decode, as those of a photo whose
    correction is undone.

    Args:
        path (str): The path to the copy of an image that has XMP data.
        packet (str): The new data.
    """
    with open(path, "rb") as file:
        data = file.read()
    content = _XMP_HEADER + packet.encode("utf-8", "surrogateescape")
    for marker, start, end in _jpeg_segments(data):
        if marker == 0xe1 and data.startswith(_XMP_HEADER, start + 4):
            # The size takes two bytes, and counts them.
            header = b"\xff\xe1" + struct.pack(">H", len(content) + 2)
            with open(path, "wb") as file:
                file.write(data[:start] + header + content + data[end:])
            return
    raise ValueError("The XMP data was not found")


def _untouched(image, xmpmanager):
    """Return the metadata that correcting the regions must not change."""
    ours = (xmpmanager._REGIONS_KEY, xmpmanager._MP_KEY, xmpmanager._FRAME_KEY,
            xmpmanager._IPTC_LIST_KEY)
    return {
        "Regions": xmpmanager._iptc_regions(image)[1],
        "Xmp": [(datum.key(), datum.toString()) for datum in image.xmpData()
                if not datum.key().startswith(ours)],
        "Iptc": [(datum.key(), datum.toString()) for datum in image.iptcData()],
        "Exif": sorted((datum.key(), datum.toString()) for datum in image.exifData()
                       if not any(name in datum.key() for name in _LAYOUT_KEYS)),
    }


def _boxes(regions):
    """Return what must not change of some regions, in the order of a file."""
    from .core import xmpmanager
    return [(region.get("name"), region.get("type"),
             *(round(region[side], 6) for side in "xywh"))
            for region in xmpmanager._in_file_order(regions)]


def _digest(packet):
    return hashlib.sha256(packet.encode("utf-8", "surrogateescape")).digest()


@contextlib.contextmanager
def _noted_write(path, journal, need_xmp=True):
    """Give a copy of a photo to change, and note what changes in the photo.

    Args:
        path (str): The path to the image file.
        journal (Journal): Where it is noted, before changing the photo.
        need_xmp (bool): False when the XMP data may be left unreadable.
    """
    from .core import filerewrites, xmpmanager
    # The ignored pairs are updated by update_bagheera, many at once.
    with xmpmanager._staged_metadata_write(
            path, xmpmanager.exiv2, keep_pairs=False,
            need_xmp=need_xmp) as temporary:
        before = filerewrites.FileState.of(os.stat(path))
        old_digest = filerewrites.file_digest(temporary)
        yield temporary
        new_digest = filerewrites.file_digest(temporary)
        journal.note_write(path, before.stamp, old_digest, new_digest)


def fix_file(path, journal):
    """Correct the regions of a file, as Bagheera shows them.

    The result is checked in a copy before changing the file: the regions are
    the same ones, and so are the pixels and the rest of the metadata.

    Args:
        path (str): The path to the image file.
        journal (Journal): Keeps the XMP data that the file had.

    Returns:
        bool: False when there was nothing to correct: it was done meanwhile,
        with another name of the same file.

    Raises:
        Exception: The file could not be corrected.
    """
    from .core import xmpmanager
    from .core.metadatamanager import read_xmp_packet
    exiv2 = xmpmanager.exiv2
    problems = find_problems(path)
    if not problems:
        return False
    with _noted_write(path, journal) as temporary:
        packet = read_xmp_packet(temporary, exiv2)
        pixels = _jpeg_pixels(temporary)
        if "unreadable" in problems:
            _make_readable(temporary)
            problems = find_problems(temporary)
        before = xmpmanager.open_metadata(temporary, exiv2, need_xmp=True)
        kept = _untouched(before, xmpmanager)
        regions = xmpmanager.XmpManager.load_regions(temporary, strict=True)
        if problems:
            regions = _short_names(regions)
            xmpmanager.XmpManager.write_regions(
                temporary, regions, replace_copy=True)
        after = xmpmanager.open_metadata(temporary, exiv2, need_xmp=True)
        written = xmpmanager.XmpManager.load_regions(temporary, strict=True)
        if _untouched(after, xmpmanager) != kept or \
                _jpeg_pixels(temporary) != pixels or \
                _boxes(written) != _boxes(regions) or find_problems(temporary):
            raise ValueError(i18nc(
                "@info:shell", "The corrected copy is not right; the file was not changed"))
        journal.add(path, packet, _digest(read_xmp_packet(temporary, exiv2)))
    return True


def undo_file(path, packet, digest, journal):
    """Put back the XMP data that a file had before correcting it.

    Args:
        path (str): The path to the image file.
        packet (str): The XMP data.
        digest (bytes): Digest of the XMP data written by fix_file.
        journal (Journal): Where the change is noted.

    Returns:
        bool: Whether it was put back. It is not when something else has
        changed the XMP data of the file since.
    """
    from .core import xmpmanager
    from .core.metadatamanager import read_xmp_packet
    exiv2 = xmpmanager.exiv2
    current = read_xmp_packet(path, exiv2)
    if current == packet:
        return True
    if _digest(current) != digest:
        return False
    with _noted_write(path, journal, need_xmp=False) as temporary:
        if _readable_packet(packet) is not None:
            _write_jpeg_packet(temporary, packet)  # It was unreadable.
        else:
            image = xmpmanager.open_metadata(temporary, exiv2)
            image.setXmpPacket(packet)
            image.writeXmpFromPacket(True)
            xmpmanager.save_metadata(image)
        if read_xmp_packet(temporary, exiv2) != packet:
            raise ValueError(i18nc(
                "@info:shell", "The corrected copy is not right; the file was not changed"))
    return True


def update_bagheera(journal):
    """Keep valid what Bagheera knows of the files that were written.

    The files that have changed again since then are left as they are: what is
    stored of them is not valid.

    Args:
        journal (Journal): It has the files, which are then forgotten. Those
            that cannot be read, as in a disk that is not connected, wait for
            another time.

    Raises:
        lmdb.Error, sqlite3.Error: The data cannot be changed. The next time
            it goes on from there.
    """
    from .core import constants, embeddingcache
    from .core.filerewrites import FileRewrite, FileState, file_digest
    rewrites, read = [], []
    for path, before, old_digest, new_digest in journal.writes():
        try:
            # In this order, a change between both is not taken for ours.
            after = FileState.of(os.stat(path))
            digest = file_digest(path)
        except OSError:
            continue
        read.append(path)
        if digest == new_digest:
            rewrites.append(FileRewrite(
                path, FileState.from_stamp(before), old_digest, after, new_digest))
    if rewrites:
        if os.path.exists(os.path.join(constants.DUPLICATE_CACHE_PATH, "data.mdb")):
            from .core.duplicatecache import DuplicateCache
            cache = DuplicateCache()
            try:
                cache.keep_rewritten_files(rewrites)
            finally:
                cache.lmdb_close()
        embeddingcache.keep_rewritten_embeddings(rewrites)
        _update_viewer_cache(constants.CACHE_PATH, rewrites)
    journal.forget_writes(read)


def _update_viewer_cache(cache_path, rewrites):
    """Keep the tags that the viewer has of some files, and their new regions.

    Args:
        cache_path (str): Folder of its thumbnail cache.
        rewrites (list[FileRewrite]): The files.
    """
    import lmdb
    from .core import constants
    from .core.regionutils import (
        file_cache_key, regions_from_dicts, regions_to_json)
    from .core.xmpmanager import XmpManager
    if not os.path.exists(os.path.join(cache_path, "data.mdb")):
        return
    regions = {rewrite.path: regions_to_json(regions_from_dicts(
        XmpManager.load_regions(rewrite.path))) for rewrite in rewrites}
    size = constants.DISK_CACHE_MAX_BYTES + constants.DISK_CACHE_MAX_BYTES // 16
    with lmdb.open(cache_path, map_size=size, max_dbs=600) as env:
        for name in (constants.METADATA_DB_NAME, constants.REGIONS_DB_NAME):
            try:
                db = env.open_db(name, create=False)
            except lmdb.NotFoundError:
                continue
            with env.begin(write=True, db=db) as txn:
                for path, before, _old, after, _new in rewrites:
                    key = file_cache_key(before.dev, before.inode).encode()
                    record = txn.get(key)
                    # They start with the change time of the file.
                    if not record or abs(struct.unpack_from("d", record)[0]
                                         - before.ctime_ns / 1e9) >= 0.001:
                        continue
                    record = struct.pack("d", after.ctime_ns / 1e9) + record[8:]
                    if name == constants.REGIONS_DB_NAME:
                        length = struct.unpack_from("I", record, 8)[0]
                        record = record[:12 + length] + regions[path]
                    txn.put(key, record)


class Journal:
    """The XMP data that the corrected files had, in an SQLite database.

    It also has the files written since the data of Bagheera was updated.
    """

    def __init__(self, path):
        """Open the journal, creating it if it does not exist.

        Args:
            path (str): The path to the database.
        """
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self._db = sqlite3.connect(path)
        # It waits for the disk once for each photo, instead of several times.
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS fixes (id INTEGER PRIMARY KEY, "
            "path BLOB NOT NULL, time REAL NOT NULL, packet BLOB NOT NULL, "
            "digest BLOB NOT NULL)")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS writes (path BLOB PRIMARY KEY, "
            "state TEXT NOT NULL, old_digest TEXT NOT NULL, "
            "new_digest TEXT NOT NULL)")

    def add(self, path, packet, digest):
        """Keep the XMP data of a file that is about to be corrected.

        It is stored by note_write, which comes after it.
        """
        self._db.execute(
            "INSERT INTO fixes (path, time, packet, digest) VALUES (?, ?, ?, ?)",
            (os.fsencode(path), time.time(),
             zlib.compress(packet.encode("utf-8", "surrogateescape")), digest))

    def note_write(self, path, state, old_digest, new_digest):
        """Note a file that is about to be written (see update_bagheera).

        Args:
            path (str): Its path.
            state (str): The stamp of its state (see filerewrites.FileState).
            old_digest (str): The digest of its contents.
            new_digest (str): The one of what is written.
        """
        with self._db:
            self._db.execute("INSERT OR REPLACE INTO writes VALUES (?, ?, ?, ?)",
                             (os.fsencode(path), state, old_digest, new_digest))

    def writes(self):
        """Return ``(path, state, old digest, new digest)`` of those files."""
        return [(os.fsdecode(path), *values) for path, *values in self._db.execute(
            "SELECT path, state, old_digest, new_digest FROM writes")]

    def is_written(self, path):
        """Return whether a file is among them."""
        return self._db.execute("SELECT 1 FROM writes WHERE path = ?",
                                (os.fsencode(path),)).fetchone() is not None

    def forget_writes(self, paths):
        """Forget some of them."""
        with self._db:
            self._db.executemany("DELETE FROM writes WHERE path = ?",
                                 [(os.fsencode(path),) for path in paths])

    def __len__(self):
        return self._db.execute("SELECT count(*) FROM fixes").fetchone()[0]

    def entries(self):
        """Yield ``(id, path, packet, digest)``, the last corrections first."""
        ids = [row[0] for row in self._db.execute(
            "SELECT id FROM fixes ORDER BY id DESC")]
        for number in ids:
            path, packet, digest = self._db.execute(
                "SELECT path, packet, digest FROM fixes WHERE id = ?",
                (number,)).fetchone()
            yield (number, os.fsdecode(path), zlib.decompress(packet).decode(
                "utf-8", "surrogateescape"), digest)

    def remove(self, number):
        """Forget a correction that was undone."""
        # Stored with the next change: undoing it twice does no harm.
        self._db.execute("DELETE FROM fixes WHERE id = ?", (number,))

    def close(self):
        """Store the last changes and close the database."""
        self._db.commit()
        self._db.close()


def known_files(cache_path):
    """Return the images that Bagheera Image Viewer has read.

    Also those without regions: it finds none when they cannot be read.

    Args:
        cache_path (str): Folder of its thumbnail cache, which is only read.

    Returns:
        list[str]: Their paths.
    """
    import lmdb
    paths = []
    try:
        env = lmdb.open(cache_path, readonly=True, lock=False, max_dbs=600)
    except lmdb.Error:
        return paths
    try:
        regions = env.open_db(b"regions", create=False)
        with env.begin() as txn:
            for _key, value in txn.cursor(regions):
                value = bytes(value)
                length = struct.unpack_from("I", value, 8)[0]
                paths.append(os.fsdecode(value[12:12 + length]))
    except (lmdb.Error, struct.error):
        pass
    finally:
        env.close()
    return paths


def _given_files(arguments):
    """Yield the images of the files and folders given in the command."""
    from .core.constants import IMAGE_EXTENSIONS
    for argument in arguments:
        argument = os.path.abspath(argument)
        if not os.path.isdir(argument):
            yield argument
            continue
        for folder, _folders, names in os.walk(argument):
            for name in names:
                if os.path.splitext(name)[1].lower() in IMAGE_EXTENSIONS:
                    yield os.path.join(folder, name)


def _start_reader():
    # Ctrl+C is for the main process, which stops the readers.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    _mute_exiv2()


def _mute_exiv2():
    """Keep the warnings of exiv2 about unusual files out of the output."""
    from .core.xmpmanager import exiv2
    exiv2.LogMsg.setLevel(exiv2.LogMsg.Level.mute)


def _examine(path):
    """Return ``(path, problems, error)`` for the main process."""
    try:
        return path, find_problems(path), None
    except FileNotFoundError:
        return path, None, None
    except Exception as error:  # noqa: BLE001 - exiv2 raises its own errors
        if not os.path.lexists(path):
            return path, None, None
        return path, frozenset(), str(error)


class _Progress:
    """Shows how many files are done, only in a terminal."""

    def __init__(self, text, total):
        self._text, self._total, self._done = text, total, 0
        self._shown = 0.0
        self._visible = sys.stderr.isatty()

    def step(self):
        """Count one more file."""
        self._done += 1
        now = time.monotonic()
        if self._visible and now - self._shown >= _PROGRESS_SECONDS:
            self._shown = now
            print(f"\r{self._text} {self._done}/{self._total}", end="",
                  file=sys.stderr, flush=True)

    def close(self):
        """Erase the line."""
        if self._visible and self._shown:
            print("\r\033[K", end="", file=sys.stderr, flush=True)


def _print_error(path, error):
    print(i18nc("@info:shell", "Error: %1", f"{path}: {error}"), file=sys.stderr)


def _examine_all(paths, jobs):
    """Return ``({path: problems}, missing, failed)`` for some files."""
    found, missing, failed = {}, 0, 0
    progress = _Progress(i18nc("@info:shell", "Reading:"), len(paths))
    executor = ProcessPoolExecutor(
        jobs, multiprocessing.get_context("spawn"), _start_reader)
    try:
        for path, problems, error in executor.map(
                _examine, paths, chunksize=_CHUNK):
            progress.step()
            if problems is None:
                missing += 1
            elif error is not None:
                failed += 1
                _print_error(path, error)
            elif problems:
                found[path] = problems
    finally:
        progress.close()
        executor.shutdown(cancel_futures=True)
    return found, missing, failed


@contextlib.contextmanager
def _writing(journal):
    """Update the data of Bagheera while some photos are written.

    A photo interrupted while it is written would be left incomplete, so the
    signals that end the program wait until it is finished.

    Args:
        journal (Journal): It has the written photos.

    Yields:
        Callable[[str], None]: To be called before writing each photo, with
        its path. It raises KeyboardInterrupt to stop.
    """
    stopped = []
    previous = {number: signal.signal(number, lambda *_: stopped.append(True))
                for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    written = 0

    def before_each(path):
        nonlocal written
        if stopped:
            raise KeyboardInterrupt
        if written == _UPDATE_EVERY or journal.is_written(path):
            update_bagheera(journal)
            written = 0
        written += 1

    try:
        update_bagheera(journal)  # What another run could not do.
        try:
            yield before_each
        finally:
            update_bagheera(journal)
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


def _fix_all(paths, journal):
    """Correct some files and return ``(corrected, failed)``."""
    done, failed = 0, 0
    progress = _Progress(i18nc("@info:shell", "Correcting:"), len(paths))
    try:
        with _writing(journal) as before_each:
            for path in paths:
                before_each(path)
                try:
                    done += fix_file(path, journal)
                except Exception as error:  # noqa: BLE001 - see _examine
                    failed += 1
                    _print_error(path, error)
                progress.step()
    finally:
        progress.close()
        print(i18nc("@info:shell", "Corrected photos: %1", done))
    return done, failed


def _undo_all(journal):
    """Undo every correction and return how many could not be undone."""
    done, failed = 0, 0
    progress = _Progress(i18nc("@info:shell", "Undoing:"), len(journal))
    try:
        with _writing(journal) as before_each:
            for number, path, packet, digest in journal.entries():
                before_each(path)
                try:
                    if undo_file(path, packet, digest, journal):
                        journal.remove(number)
                        done += 1
                    else:
                        failed += 1
                        _print_error(path, i18nc(
                            "@info:shell", "It has changed since it was corrected"))
                except Exception as error:  # noqa: BLE001 - see _examine
                    failed += 1
                    _print_error(path, error)
                progress.step()
    finally:
        progress.close()
        print(i18nc("@info:shell", "Photos as they were: %1", done))
    return failed


def _problem_list(text):
    names = [name.strip() for name in text.split(",") if name.strip()]
    unknown = sorted(set(names) - set(PROBLEMS))
    if unknown or not names:
        raise argparse.ArgumentTypeError(i18nc(
            "@info:shell", "use some of %1", ",".join(PROBLEMS)))
    return frozenset(names)


def _parser():
    parser = argparse.ArgumentParser(
        prog="python -m bagheeraview.fixregions",
        description=i18nc(
            "@info:shell",
            "Correct the regions that older versions of Bagheera wrote in a way that other programs do not understand."))
    parser.add_argument("paths", nargs="*", metavar="PATH", help=i18nc(
        "@info:shell",
        "photos or folders (default: the photos that Bagheera Image Viewer knows)"))
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--apply", action="store_true", help=i18nc(
        "@info:shell", "correct the photos (without it, only tell what is wrong)"))
    action.add_argument("--undo", action="store_true", help=i18nc(
        "@info:shell", "put back the metadata that the corrected photos had"))
    parser.add_argument(
        "--only", type=_problem_list, default=frozenset(PROBLEMS),
        metavar=",".join(PROBLEMS), help=i18nc(
            "@info:shell", "correct only the photos with these problems"))
    parser.add_argument("--list", action="store_true", help=i18nc(
        "@info:shell", "show the path and the problems of each photo"))
    parser.add_argument("--jobs", type=int, default=4, metavar="N", help=i18nc(
        "@info:shell", "photos read at the same time (default: 4)"))
    parser.add_argument("--data-dir", metavar="DIR", help=i18nc(
        "@info:shell", "data folder of Bagheera"))
    return parser


def main(arguments=None):
    """Run the command and return its exit code."""
    arguments = sys.argv[1:] if arguments is None else arguments
    try:
        options = _parser().parse_args(apply_dir_options(arguments))
    except ValueError as error:
        print(i18nc("@info:shell", "Error: %1", error), file=sys.stderr)
        return 2
    import lmdb
    # After the options: the folders are computed when it is imported.
    from .core import constants, xmpmanager
    if xmpmanager.exiv2 is None:
        print(i18nc("@info", "The exiv2 library is required to save regions."),
              file=sys.stderr)
        return 1
    _mute_exiv2()
    journal_path = os.path.join(constants.APP_DATA_DIR, "region-fixes.db")
    try:
        if options.undo:
            journal = Journal(journal_path)
            try:
                return 1 if _undo_all(journal) else 0
            finally:
                journal.close()

        paths = list(dict.fromkeys(
            _given_files(options.paths) if options.paths
            else known_files(constants.CACHE_PATH)))
        found, missing, failed = _examine_all(paths, max(1, options.jobs))
        print(i18nc("@info:shell", "Photos read: %1", len(paths) - missing))
        if missing:
            print(i18nc("@info:shell", "Photos that no longer exist: %1", missing))
        counts = collections.Counter(
            problem for problems in found.values() for problem in problems)
        for problem in PROBLEMS:
            print(f"  {_problem_text(problem)} ({problem}): {counts[problem]}")
        # The ones that are in the wrong place go first.
        chosen = sorted(
            (path for path, problems in found.items() if problems & options.only),
            key=lambda path: "position" not in found[path])
        print(i18nc("@info:shell", "Photos to correct: %1", len(chosen)))
        if options.list:
            for path in chosen:
                print(",".join(name for name in PROBLEMS if name in found[path]),
                      path, sep="\t")
        if options.apply and (chosen or os.path.exists(journal_path)):
            journal = Journal(journal_path)
            try:
                failed += _fix_all(chosen, journal)[1]
            finally:
                journal.close()
            print(i18nc("@info:shell", "To undo it, run it again with --undo"))
        elif chosen:
            print(i18nc("@info:shell",
                        "Nothing was changed. To correct them, run it again with --apply"))
        return 1 if failed else 0
    except (lmdb.Error, sqlite3.Error) as error:
        print(i18nc("@info:shell",
                    "The data of Bagheera could not be updated: %1. Run this again before opening Bagheera", error),
              file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(i18nc("@info:shell", "Stopped"), file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
