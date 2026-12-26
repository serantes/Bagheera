"""What balooshow -x shows about a file, read from the Baloo index.

balooshow is not run: the same databases of the index are read with
BalooTools. The texts are left to the caller, which shows them in its own
language.
"""

import json
import os
from dataclasses import dataclass, field
from datetime import datetime

import lmdb

from .baloo_tools import (  # noqa: F401 - some are re-exported
    MAX_DEPTH, BalooTools, devid_and_inode_to_id, file_path_to_id,
    _parse_xattr_terms, iter_baloo_terms)

# The databases of the index that balooshow reads.
_ID_TREE_DB = b"idtree"
_ID_FILENAME_DB = b"idfilename"
_TIME_DB = b"documenttimedb"
_DATA_DB = b"documentdatadb"
_TERMS_DB = b"docterms"
_FILENAME_TERMS_DB = b"docfilenameterms"
_XATTR_TERMS_DB = b"docxatrrterms"

# The term of the type Folder (KFileMetaData::Type::Folder, see MIME_TYPE_MAP).
_FOLDER_TYPE = "T9"


# The names of the KFileMetaData properties, by number (PropertyInfo::name).
PROPERTY_NAMES = {
    1: "bitRate",
    2: "channels",
    3: "duration",
    4: "genre",
    5: "sampleRate",
    6: "trackNumber",
    7: "releaseYear",
    8: "comment",
    9: "artist",
    10: "album",
    11: "albumArtist",
    12: "composer",
    13: "lyricist",
    14: "author",
    15: "title",
    16: "subject",
    17: "generator",
    18: "pageCount",
    19: "wordCount",
    20: "lineCount",
    21: "language",
    22: "copyright",
    23: "publisher",
    24: "creationDate",
    25: "keywords",
    26: "width",
    27: "height",
    28: "aspectRatio",
    29: "frameRate",
    30: "manufacturer",
    31: "model",
    32: "imageDateTime",
    33: "imageOrientation",
    34: "photoFlash",
    35: "photoPixelXDimension",
    36: "photoPixelYDimension",
    37: "photoDateTimeOriginal",
    38: "photoFocalLength",
    39: "photoFocalLengthIn35mmFilm",
    40: "photoExposureTime",
    41: "photoFNumber",
    42: "photoApertureValue",
    43: "photoExposureBiasValue",
    44: "photoWhiteBalance",
    45: "photoMeteringMode",
    46: "photoISOSpeedRatings",
    47: "photoSaturation",
    48: "photoSharpness",
    49: "photoGpsLatitude",
    50: "photoGpsLongitude",
    51: "photoGpsAltitude",
    52: "translationUnitsTotal",
    53: "translationUnitsWithTranslation",
    54: "translationUnitsWithDraftTranslation",
    55: "translationLastAuthor",
    56: "translationLastUpDate",
    57: "translationTemplateDate",
    58: "originUrl",
    59: "originEmailSubject",
    60: "originEmailSender",
    61: "originEmailMessageId",
    62: "discNumber",
    63: "location",
    64: "performer",
    65: "ensemble",
    66: "arranger",
    67: "conductor",
    68: "opus",
    69: "label",
    70: "compilation",
    71: "license",
    72: "embeddedRating",
    73: "lyrics",
    74: "replayGainAlbumPeak",
    75: "replayGainAlbumGain",
    76: "replayGainTrackPeak",
    77: "replayGainTrackGain",
    78: "description",
    79: "videoCodec",
    80: "audioCodec",
    81: "pixelFormat",
    82: "colorSpace",
    83: "assistiveDescription",
}


def id_to_device(file_id: int) -> int:
    """Return the device id of a Baloo document id."""
    return file_id & 0xFFFFFFFF


def id_to_inode(file_id: int) -> int:
    """Return the inode of a Baloo document id."""
    return file_id >> 32


def iso_time(timestamp: int) -> str:
    """Return a Unix time as a local ISO 8601 date and time, as Qt::ISODate."""
    try:
        return datetime.fromtimestamp(timestamp).isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return ""


def value_text(value) -> str:
    """Return a cached property value as text, as balooshow writes it."""
    if isinstance(value, list):
        return ", ".join(value_text(item) for item in value)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        text = repr(value)
        return text[:-2] if text.endswith(".0") else text
    if value is None:
        return ""
    return str(value)


def property_name(number: int) -> str:
    """Return the KFileMetaData name of a property, or its number as text."""
    return PROPERTY_NAMES.get(number, str(number))


@dataclass
class TermError:
    """A property term balooshow reports as an internal error.

    Attributes:
        kind: "short", "no data" or "bad index".
        term: The term as it is in the index.
    """
    kind: str
    term: str


@dataclass
class FileShow:
    """What the index knows about a file.

    Attributes:
        path: The path asked for.
        file_id: The document id of the file in the file system, 0 when the
            file cannot be read.
        db_id: The document id the index gives to the path, 0 when the path
            is not in it. It differs from file_id when the file was replaced
            and the index was not updated yet.
        indexed: Whether the index has a document with file_id.
        internal_path: The path the index has for file_id, when it is not
            the path asked for (a hard link, or a rename it missed).
        mtime, ctime: The modification and change times in the index.
        mimetype: The MIME type in the index, if any.
        properties: The cached properties, as (number, value) pairs sorted
            by number; a property with several values has a list.
        filename_terms, xattr_terms, plain_terms, property_terms: The terms
            of the file, in the order of the index.
        property_words: The words of each property, by property number.
        errors: The property terms that cannot be read.
    """
    path: str
    file_id: int = 0
    db_id: int = 0
    indexed: bool = False
    internal_path: str = ""
    mtime: int | None = None
    ctime: int | None = None
    mimetype: str | None = None
    properties: list = field(default_factory=list)
    filename_terms: list = field(default_factory=list)
    xattr_terms: list = field(default_factory=list)
    plain_terms: list = field(default_factory=list)
    property_terms: list = field(default_factory=list)
    property_words: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)

    @property
    def ids_differ(self) -> bool:
        """Whether the index has the path with another document id."""
        return bool(self.db_id) and self.db_id != self.file_id


_DATABASES = (_ID_TREE_DB, _ID_FILENAME_DB, _TIME_DB, _DATA_DB, _TERMS_DB,
              _FILENAME_TERMS_DB, _XATTR_TERMS_DB)


class _Reader:
    """Reads the databases of balooshow in one transaction."""

    def __init__(self, tools: BalooTools):
        # A transaction cannot read a database opened after it began.
        self.dbs = {}
        for name in _DATABASES:
            try:
                self.dbs[name] = tools._open_db(name)
            except lmdb.Error:
                # An index without that database (an older Baloo).
                pass
        self.txn = None

    def get(self, db_name: bytes, file_id: int):
        db = self.dbs.get(db_name)
        if db is None:
            return None
        value = self.txn.get(file_id.to_bytes(8, "little"), db=db)
        return bytes(value) if value is not None else None

    def file_path(self, file_id: int) -> tuple:
        """Return (parent id, name) of a document, or None."""
        value = self.get(_ID_FILENAME_DB, file_id)
        if value is None or len(value) < 8:
            return None
        return int.from_bytes(value[:8], "little"), value[8:]

    def document_url(self, file_id: int) -> str:
        """Return the path of a document in the index, or ""."""
        parts = []
        current = file_id
        for _depth in range(MAX_DEPTH + 1):
            entry = self.file_path(current)
            if entry is None:
                return ""
            current, name = entry
            parts.append(name)
            if not current:
                return os.fsdecode(b"/" + b"/".join(reversed(parts)))
        return ""

    def document_id(self, path: str) -> int:
        """Return the document id the index gives to a path, or 0."""
        parent = 0
        for name in os.fsencode(path).split(b"/"):
            if not name:
                continue
            children = self.get(_ID_TREE_DB, parent) or b""
            found = 0
            for start in range(0, len(children) - len(children) % 8, 8):
                child = int.from_bytes(children[start:start + 8], "little")
                entry = self.file_path(child)
                if entry is not None and entry[1] == name:
                    found = child
                    break
            if not found:
                return 0
            parent = found
        return parent

    def terms(self, db_name: bytes, file_id: int) -> list:
        value = self.get(db_name, file_id)
        if not value:
            return []
        return [term.decode("utf-8", "replace") for term in iter_baloo_terms(value)]


def _is_property_term(term: str) -> bool:
    return bool(term) and "A" <= term[0] <= "Z"


def _read_property_words(show: FileShow) -> None:
    """Fill property_words and errors from property_terms, as balooshow."""
    for term in show.property_terms:
        if not term.startswith("X"):
            continue
        if len(term) < 4:
            show.errors.append(TermError("short", term))
            continue
        dash = term.find("-", 2)
        if dash < 0 or dash + 1 == len(term):
            show.errors.append(TermError("no data", term))
            continue
        number = term[1:dash]
        if not number.lstrip("+-").isdigit():
            show.errors.append(TermError("bad index", term))
            continue
        show.property_words.setdefault(int(number), []).append(term[dash + 1:])
    show.property_words = dict(sorted(show.property_words.items()))


def folder_document_id(path: str, tools: BalooTools | None = None) -> int:
    """Return the document id of a folder of the index, or 0.

    A folder is a document when Baloo indexed it, with the type Folder: a
    search with --type Folder finds it. A folder that Baloo does not index
    but that holds indexed ones is in the index too (it keeps their paths),
    without a type, and so may be an indexed root folder.

    The id is the one Baloo gives to the folder (an lstat, as Baloo does
    to search inside it) when the index has the folder by that id. Else
    the path is looked for by its names in the index, which reads every
    folder at each level until the one of that name: 12 ms in a folder of
    4,700, against 0.06 ms by the id. A path through a link is not found.

    Args:
        path: The absolute path of the folder, without a final "/".
        tools: The reader of the index; a new one by default.

    Raises:
        lmdb.Error: The index cannot be opened.
    """
    tools = tools or BalooTools()
    reader = _Reader(tools)
    file_id = file_path_to_id(path)
    with tools.env.begin() as txn:
        reader.txn = txn
        if not file_id or reader.document_url(file_id) != path:
            file_id = reader.document_id(path)
        if file_id and _FOLDER_TYPE in reader.terms(_TERMS_DB, file_id):
            return file_id
    return 0


def is_indexed_path(path: str, tools: BalooTools | None = None) -> bool:
    """Whether the index has a path: a document, or a folder that holds one.

    Args:
        path: The absolute path.
        tools: The reader of the index; a new one by default.

    Raises:
        lmdb.Error: The index cannot be opened.
    """
    tools = tools or BalooTools()
    reader = _Reader(tools)
    file_id = file_path_to_id(path)
    with tools.env.begin() as txn:
        reader.txn = txn
        return bool(file_id and reader.document_url(file_id) == path
                    or reader.document_id(path))


def indexed_tags(paths, tools: BalooTools | None = None) -> dict:
    """Return the tags that the index has of some files.

    The files are not opened: only their ids are read, which the system
    usually has at hand after listing their folder. The tags are those of
    the last time Baloo indexed each file.

    Args:
        paths (Iterable[str]): Absolute paths.
        tools: The reader of the index; a new one by default.

    Returns:
        dict[str, set[str]]: The tags of each file that is in the index with
        that same path, without the others (links included): an id alone may
        be that of another file, when a file system is mounted again.

    Raises:
        lmdb.Error: The index cannot be opened.
    """
    tools = tools or BalooTools()
    reader = _Reader(tools)
    folders = {}
    tags = {}
    with tools.env.begin() as txn:
        reader.txn = txn
        for path in paths:
            file_id = file_path_to_id(path)
            entry = reader.file_path(file_id) if file_id else None
            if entry is None:
                continue
            parent, name = entry
            if parent not in folders:
                folders[parent] = reader.document_url(parent) if parent else ""
            if f"{folders[parent]}/{os.fsdecode(name)}" != path:
                continue
            value = reader.get(_XATTR_TERMS_DB, file_id)
            tags[path] = set(_parse_xattr_terms(value, False)[0]) if value else set()
    return tags


def show_file(path: str, tools: BalooTools | None = None) -> FileShow:
    """Return what the Baloo index knows about a file, as balooshow -x.

    Args:
        path: The absolute path of the file.
        tools: The reader of the index; a new one by default.

    Raises:
        lmdb.Error: The index cannot be opened.
    """
    tools = tools or BalooTools()
    show = FileShow(path=path, file_id=file_path_to_id(path))
    reader = _Reader(tools)
    with tools.env.begin() as txn:
        reader.txn = txn
        show.db_id = reader.document_id(path)
        file_id = show.file_id
        if not file_id:
            return show
        show.indexed = reader.file_path(file_id) is not None
        if not show.indexed:
            return show
        internal = reader.document_url(file_id)
        if internal and internal != path:
            show.internal_path = internal

        times = reader.get(_TIME_DB, file_id)
        if times is not None and len(times) >= 8:
            show.mtime = int.from_bytes(times[:4], "little")
            show.ctime = int.from_bytes(times[4:8], "little")

        data = reader.get(_DATA_DB, file_id)
        try:
            values = json.loads(data) if data else {}
        except ValueError:
            values = {}
        if not isinstance(values, dict):
            values = {}
        if values.get("M") is not None:
            show.mimetype = value_text(values["M"])
        show.properties = sorted(
            (int(key), value) for key, value in values.items()
            if key.lstrip("+-").isdigit())

        terms = reader.terms(_TERMS_DB, file_id)
        show.plain_terms = [term for term in terms if not _is_property_term(term)]
        show.property_terms = [term for term in terms if _is_property_term(term)]
        show.filename_terms = reader.terms(_FILENAME_TERMS_DB, file_id)
        show.xattr_terms = reader.terms(_XATTR_TERMS_DB, file_id)
    _read_property_words(show)
    return show
