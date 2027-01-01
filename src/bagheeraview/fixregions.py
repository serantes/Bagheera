"""
Correct the regions that Bagheera wrote without following the MWG standard.

Up to version 2.1, Bagheera wrote the regions of the photos in a way that other
programs (digiKam, Lightroom...) do not understand, and did not touch the copy
of the faces that digiKam keeps. This program finds those photos and corrects
them:

* position: in a photo shown turned by its EXIF orientation, the regions were
  relative to the image shown instead of the stored one.
* names: the name of a region was the whole tag ("Person/Ana") instead of its
  last level.
* copy: the copy of the faces of digiKam (MP:RegionInfo), which digiKam reads
  first, has other names or places. The regions of Bagheera win, because they
  are the newer ones.
* size: the size of the image, which the standard requires, is missing or wrong.

It only tells what it finds unless it is run with ``--apply``. The XMP data that
each photo had is kept in ``region-fixes.db``, in the data folder, and ``--undo``
puts it back. The dates, the tags and the rest of the metadata do not change.
A corrected photo is right for the next run, so it can be stopped at any time.

Usage::

    python -m bagheeraview.fixregions [--apply | --undo] [PATH...]

Functions:
    find_problems: What is wrong in the regions of a file.
    fix_file: Correct the regions of a file.
    undo_file: Put back the XMP data that a file had.
    main: The command.
"""
import argparse
import collections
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

from .paths import apply_dir_options
from .core.i18n import i18nc

PROBLEMS = ("position", "names", "copy", "size")

# Files given to each reading process at once.
_CHUNK = 16

# Seconds between two updates of the progress.
_PROGRESS_SECONDS = 0.5

# Parts of the TIFF structure that change when the metadata is written. They
# are not data of the photo.
_LAYOUT_KEYS = ("Offset", "ExifTag", "GPSTag", "XMLPacket", "SubIFDs",
                "InteroperabilityTag", "JPEGInterchangeFormat", "NextIFD")


def _problem_text(problem):
    return {
        "position": i18nc("@info:shell", "Regions placed for the turned image"),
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


def find_problems(path):
    """Return what is wrong in the regions of a file.

    Args:
        path (str): The path to the image file.

    Returns:
        frozenset[str]: Some of PROBLEMS, none for a file without regions.

    Raises:
        Exception: The metadata cannot be read.
    """
    from .core import xmpmanager
    image = xmpmanager.open_metadata(path, xmpmanager.exiv2, need_xmp=True)
    xmp = image.xmpData()
    regions, _others, _incomplete = xmpmanager._stored_regions(image, path)
    if not regions:
        return frozenset()
    problems = set()
    if xmpmanager._shown_orientation(image, path) != 1 and \
            xmpmanager._xmp_text(xmp, xmpmanager._FRAME_KEY) != \
            xmpmanager._STORED_FRAME:
        problems.add("position")
    if any("/" in (region.get("name") or "") for region in regions):
        problems.add("names")
    size = xmpmanager._image_size(image)
    if size and xmpmanager._applied_dimensions(xmp) != size:
        problems.add("size")
    mp_items = list(xmpmanager._xmp_fields(xmp, xmpmanager._MP_LIST_KEY).values())
    if mp_items and _copy_is_old(xmpmanager, mp_items, _short_names(regions)):
        problems.add("copy")
    return frozenset(problems)


def _jpeg_pixels(path):
    """Return a digest of the compressed pixels of a JPEG file, or None."""
    with open(path, "rb") as file:
        data = file.read()
    if data[:2] != b"\xff\xd8":
        return None
    position = 2
    while position + 4 <= len(data) and data[position] == 0xff:
        marker = data[position + 1]
        if marker == 0xff:
            position += 1
            continue
        if marker == 0xda:
            return hashlib.sha256(memoryview(data)[position:]).digest()
        position += 2 + struct.unpack(">H", data[position + 2:position + 4])[0]
    raise ValueError("The image data was not found")


def _untouched(image, xmpmanager):
    """Return the metadata that correcting the regions must not change."""
    ours = (xmpmanager._REGIONS_KEY, xmpmanager._MP_KEY, xmpmanager._FRAME_KEY)
    return {
        "Xmp": [(datum.key(), datum.toString()) for datum in image.xmpData()
                if not datum.key().startswith(ours)],
        "Iptc": [(datum.key(), datum.toString()) for datum in image.iptcData()],
        "Exif": sorted((datum.key(), datum.toString()) for datum in image.exifData()
                       if not any(name in datum.key() for name in _LAYOUT_KEYS)),
    }


def _boxes(regions):
    return [(region.get("name"), region.get("type"),
             *(round(region[side], 6) for side in "xywh")) for region in regions]


def _digest(packet):
    return hashlib.sha256(packet.encode("utf-8", "surrogateescape")).digest()


def fix_file(path, journal):
    """Correct the regions of a file, as Bagheera shows them.

    The result is checked in a copy before changing the file: the regions are
    the same ones, and so are the pixels and the rest of the metadata.

    Args:
        path (str): The path to the image file.
        journal (Journal): Keeps the XMP data that the file had.

    Raises:
        Exception: The file could not be corrected.
    """
    from .core import xmpmanager
    exiv2 = xmpmanager.exiv2
    with xmpmanager._staged_metadata_write(path, exiv2) as temporary:
        before = xmpmanager.open_metadata(temporary, exiv2, need_xmp=True)
        packet = before.xmpPacket()
        kept = _untouched(before, xmpmanager)
        pixels = _jpeg_pixels(temporary)
        regions = _short_names(
            xmpmanager.XmpManager.load_regions(temporary, strict=True))
        xmpmanager.XmpManager.write_regions(temporary, regions, replace_copy=True)
        after = xmpmanager.open_metadata(temporary, exiv2, need_xmp=True)
        written = xmpmanager.XmpManager.load_regions(temporary, strict=True)
        if _untouched(after, xmpmanager) != kept or \
                _jpeg_pixels(temporary) != pixels or \
                _boxes(written) != _boxes(regions) or find_problems(temporary):
            raise ValueError(i18nc(
                "@info:shell", "The corrected copy is not right; the file was not changed"))
        journal.add(path, packet, _digest(after.xmpPacket()))


def undo_file(path, packet, digest):
    """Put back the XMP data that a file had before correcting it.

    Args:
        path (str): The path to the image file.
        packet (str): The XMP data.
        digest (bytes): Digest of the XMP data written by fix_file.

    Returns:
        bool: Whether it was put back. It is not when something else has
        changed the XMP data of the file since.
    """
    from .core import xmpmanager
    exiv2 = xmpmanager.exiv2
    current = xmpmanager.open_metadata(path, exiv2).xmpPacket()
    if current == packet:
        return True
    if _digest(current) != digest:
        return False
    with xmpmanager._staged_metadata_write(path, exiv2) as temporary:
        image = xmpmanager.open_metadata(temporary, exiv2)
        image.setXmpPacket(packet)
        image.writeXmpFromPacket(True)
        xmpmanager.save_metadata(image)
        if xmpmanager.open_metadata(temporary, exiv2).xmpPacket() != packet:
            raise ValueError(i18nc(
                "@info:shell", "The corrected copy is not right; the file was not changed"))
    return True


class Journal:
    """The XMP data that the corrected files had, in an SQLite database."""

    def __init__(self, path):
        """Open the journal, creating it if it does not exist.

        Args:
            path (str): The path to the database.
        """
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS fixes (id INTEGER PRIMARY KEY, "
            "path BLOB NOT NULL, time REAL NOT NULL, packet BLOB NOT NULL, "
            "digest BLOB NOT NULL)")

    def add(self, path, packet, digest):
        """Note a file that is about to be corrected (see fix_file)."""
        with self._db:
            self._db.execute(
                "INSERT INTO fixes (path, time, packet, digest) VALUES (?, ?, ?, ?)",
                (os.fsencode(path), time.time(),
                 zlib.compress(packet.encode("utf-8", "surrogateescape")), digest))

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
        with self._db:
            self._db.execute("DELETE FROM fixes WHERE id = ?", (number,))

    def close(self):
        """Close the database."""
        self._db.close()


def known_files(cache_path):
    """Return the images with regions that Bagheera Image Viewer has read.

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
                if value[12 + length:] != b"[]":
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


def _fix_all(paths, journal):
    """Correct some files and return ``(corrected, failed)``."""
    done, failed = 0, 0
    progress = _Progress(i18nc("@info:shell", "Correcting:"), len(paths))
    try:
        for path in paths:
            try:
                fix_file(path, journal)
                done += 1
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
        for number, path, packet, digest in journal.entries():
            try:
                if undo_file(path, packet, digest):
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
        "photos or folders (default: the photos with regions that Bagheera Image Viewer knows)"))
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
        if options.apply and chosen:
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
    except KeyboardInterrupt:
        print(i18nc("@info:shell", "Stopped"), file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
