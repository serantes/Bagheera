#!/usr/bin/env python3

"""
Baloo Tools Library
Helper functions to interact directly with the Baloo LMDB index.
"""

import bisect
import functools
import json
import lmdb
import os
import re
import sys
import threading
import time
import unicodedata
from datetime import datetime


INTERNAL_PROPERTY_MAP = {
    'content': '',
    'filename': 'F',
    'mimetype': 'M',
    'rating': 'R',
    'tag': 'TAG-',
    'tags': 'TA',
    'usercomment': 'C'
}

MIME_TYPE_MAP = {
    b'T0': 'Empty',
    b'T1': 'Archive',
    b'T2': 'Audio',
    b'T3': 'Video',
    b'T4': 'Image',
    b'T5': 'Document',
    b'T6': 'Spreadsheet',
    b'T7': 'Presentation',
    b'T8': 'Text',
    b'T9': 'Folder',
}

# The types a search can ask for, in the order of the manual.
FILE_TYPES = tuple(MIME_TYPE_MAP[term].lower() for term in (
    b'T1', b'T9', b'T2', b'T3', b'T4', b'T5', b'T6', b'T7', b'T8'))

PROPERTIES_ID_MAP = {
    '0': 'Empty',
    '1': 'BitRate',
    '2': 'Channels',
    '3': 'Duration',
    '4': 'Genre',
    '5': 'SampleRate',
    '6': 'TrackNumber',
    '7': 'ReleaseYear',
    '8': 'Comment',
    '9': 'Artist',
    '10': 'Album',
    '11': 'AlbumArtist',
    '12': 'Composer',
    '13': 'Lyricist',
    '14': 'Author',
    '15': 'Title',
    '16': 'Subject',
    '17': 'Generator',
    '18': 'PageCount',
    '19': 'WordCount',
    '20': 'LineCount',
    '21': 'Language',
    '22': 'Copyright',
    '23': 'Publisher',
    '24': 'CreationDate',
    '25': 'Keywords',
    '26': 'Width',
    '27': 'Height',
    '28': 'AspectRatio',
    '29': 'FrameRate',
    '30': 'Manufacturer',
    '31': 'Model',
    '32': 'ImageDateTime',
    '33': 'ImageOrientation',
    '34': 'PhotoFlash',
    '35': 'PhotoPixelXDimension',
    '36': 'PhotoPixelYDimension',
    '37': 'PhotoDateTimeOriginal',
    '38': 'PhotoFocalLength',
    '39': 'PhotoFocalLengthIn35mmFilm',
    '40': 'PhotoExposureTime',
    '41': 'PhotoFNumber',
    '42': 'PhotoApertureValue',
    '43': 'PhotoExposureBiasValue',
    '44': 'PhotoWhiteBalance',
    '45': 'PhotoMeteringMode',
    '46': 'PhotoISOSpeedRatings',
    '47': 'PhotoSaturation',
    '48': 'PhotoSharpness',
    '49': 'PhotoGpsLatitude',
    '50': 'PhotoGpsLongitude',
    '51': 'PhotoGpsAltitude',
    '52': 'TranslationUnitsTotal',
    '53': 'TranslationUnitsWithTranslation',
    '54': 'TranslationUnitsWithDraftTranslation',
    '55': 'TranslationLastAuthor',
    '56': 'TranslationLastUpDate',
    '57': 'TranslationTemplateDate',
    '58': 'OriginUrl',
    '59': 'OriginEmailSubject',
    '60': 'OriginEmailSender',
    '61': 'OriginEmailMessageId',
    '62': 'DiscNumber',
    '63': 'Location',
    '64': 'Performer',
    '65': 'Ensemble',
    '66': 'Arranger',
    '67': 'Conductor',
    '68': 'Opus',
    '69': 'Label',
    '70': 'Compilation',
    '71': 'License',
    '72': 'Rating',
    '73': 'Lyrics',
    '74': 'ReplayGainAlbumPeak',
    '75': 'ReplayGainAlbumGain',
    '76': 'ReplayGainTrackPeak',
    '77': 'ReplayGainTrackGain',
    '78': 'Description',
    '79': 'VideoCodec',
    '80': 'AudioCodec',
    '81': 'PixelFormat',
    '82': 'ColorSpace',
    '83': 'AssistiveDescription'
}


# Lowercase property names by Baloo property number, and the reverse.
PROPERTY_NAMES_LOWER = {key: name.lower() for key, name in PROPERTIES_ID_MAP.items()}
PROPERTY_IDS_BY_LOWER = {name: key for key, name in PROPERTY_NAMES_LOWER.items()}
_raw_decode = json.JSONDecoder().raw_decode


def property_keys(names) -> tuple:
    """Return the documentdatadb keys of some lowercase property names, for
    BalooTools.get_properties.

    A name made of digits is a key too: get_info keeps a property number it
    does not know as its name. Other names are left out.

    Returns:
        tuple: (name, '"key":') pairs.
    """
    keys = []
    for name in sorted(set(names)):
        key = PROPERTY_IDS_BY_LOWER.get(name)
        if key is None and name.isdigit() and name not in PROPERTIES_ID_MAP:
            key = name
        if key is not None:
            keys.append((name, f'"{key}":'))
    return tuple(keys)


# A text or a list of the JSON objects of documentdatadb, which have no other
# objects or lists inside.
_JSON_TEXT_OR_LIST = re.compile(
    rb'''"[^"\\]*(?:\\.[^"\\]*)*"|'''
    rb'''\[(?:"[^"\\]*(?:\\.[^"\\]*)*"|[^"\[\]{}])*\]''', re.DOTALL)


def _properties_part(value: bytes, needles: list) -> bytes:
    """Return the part of a documentdatadb value with some properties, as
    it is written there: '"26":1920,"27":1080'.

    Args:
        value: The compact JSON object of the properties of a file.
        needles: The '"key":' of each property (see property_keys).
    """
    parts = []
    for needle in needles:
        start = value.find(needle)
        if start < 0:
            continue
        position = start + len(needle)
        if value[position:position + 1] in (b'"', b"[", b"{"):
            match = _JSON_TEXT_OR_LIST.match(value, position)
            end = match.end() if match else len(value)
        else:
            end = value.find(b",", position)
        # The last one is followed by the end of the object.
        parts.append(value[start:end])
    return b",".join(parts)


def _xattr_part(value: bytes, tags: bool, comments: bool) -> bytes:
    """Return the part of a docxatrrterms value with the rating and maybe
    the tags and the user comment words, which are sorted the other way
    round (see _parse_xattr_terms)."""
    if comments:
        return value
    start = _first_full_term(value, b'R')
    if not tags:
        return b"" if start < 0 else \
            value[start:_full_term_end(value, start)]
    if start < 0:
        start = _first_full_term(value, b'TAG-')
    return b"" if start < 0 else value[start:]


def _days_part(value: bytes, changed: bool, modified: bool):
    """Return the local days of a documenttimedb value: the change day, the
    modification day or both; None when it cannot be read."""
    if len(value) != 8:
        return None
    try:
        if not changed:
            return local_day(int.from_bytes(value[:4], 'little'))
        day = local_day(int.from_bytes(value[4:], 'little'))
        if not modified:
            return day
        return day, local_day(int.from_bytes(value[:4], 'little'))
    except (ValueError, OverflowError, OSError):
        return None


# The longest value that is kept as it is to tell the files that have it.
_LONGEST_KEY = 64


def _short_keys(values: list) -> list:
    """Return some values (or None) with a digest instead of the long ones:
    the words of the comments of 36,000 different values took 35 MB."""
    if max(map(len, filter(None, values)), default=0) <= _LONGEST_KEY:
        return values
    from hashlib import blake2b
    return [value if value is None or len(value) <= _LONGEST_KEY
            else blake2b(value, digest_size=16).digest() for value in values]


# Files are seldom modified within the same quarter of an hour, but every
# time zone offset and change of offset since 1972 is a multiple of 15
# minutes: the local day of every instant of an aligned quarter is the same.
_DATE_BUCKET = 900


@functools.lru_cache(maxsize=65536)
def _local_day(bucket: int) -> str:
    """Return the local yyyy-MM-dd day of a quarter of an hour."""
    return datetime.fromtimestamp(bucket * _DATE_BUCKET).date().isoformat()


def local_day(timestamp: int) -> str:
    """Return the local yyyy-MM-dd day of a Unix time."""
    return _local_day(timestamp // _DATE_BUCKET)


# A read transaction is shared by the reads of a thread (see
# BalooTools._read_txn): beginning one took two thirds of the time of a
# lookup. The environment is opened without locks, so Baloo does not know
# about the transaction and may reuse its pages: it is replaced after a few
# reads or milliseconds, keeping the window close to that of a transaction
# per read.
_READ_TXN_MAX_READS = 256
_READ_TXN_MAX_AGE = 0.005
_thread_state = threading.local()

# Size of the memory map of the index, as Baloo opens it (Database::open).
# With the default one, the size the index has when it is opened, an index
# that grows can no longer be read (MDB_MAP_RESIZED) until the application
# is restarted. It takes address space, not memory.
_MAP_SIZE = (256 if sys.maxsize > 2**32 else 1) * 1024**3


# How many pairs of files Baloo compares to find a whole mime type (see
# BalooTools.has_slow_mime_type): about 0.4 ns each, 40 ms and 2 s.
_SLOW_PAIRS = 10**8
_TOO_MANY_PAIRS = 5 * 10**9


def iter_baloo_terms(raw):
    """
    Yields the terms of a Baloo term list (docterms, docxatrrterms...).

    Baloo's DocTermsCodec ends each term with \x00. A term that starts with
    the previous one is stored as the suffix only, ended with \x01:
    b'TAG-AI\x00/AIg\x01' holds b'TAG-AI' and b'TAG-AI/AIg'.

    Works on bytes or on the decoded text (UTF-8 never uses those two bytes
    inside a character) and yields terms of the same type. Terms come in
    sorted order: a caller may stop early.
    """
    nul, soh = ("\x00", "\x01") if isinstance(raw, str) else (b"\x00", b"\x01")
    previous = raw[:0]
    chunks = raw.split(nul)
    # After the last \x00 there can only be suffixes ended by \x01.
    tail = chunks.pop()
    for chunk in chunks:
        if soh in chunk:
            # Suffixes ended by \x01, then the term ended by this \x00.
            *suffixes, chunk = chunk.split(soh)
            for suffix in suffixes:
                previous += suffix
                yield previous
        previous = chunk
        yield chunk
    if tail:
        for suffix in tail.split(soh)[:-1]:
            previous += suffix
            yield previous


# Baloo gives up on deeper paths: the index may be corrupted.
MAX_DEPTH = 512


def devid_and_inode_to_id(device: int, inode: int) -> int:
    """Return the Baloo document id of a device id and an inode.

    The device id is in the low 32 bits and the inode in the high ones;
    both are truncated to 32 bits, as Baloo does.
    """
    return (device & 0xFFFFFFFF) | ((inode & 0xFFFFFFFF) << 32)


def file_path_to_id(path: str) -> int:
    """Return the Baloo document id of a file, or 0 if it cannot be read.

    As Baloo does, links are not followed, and the device id is the
    identifier of the file system when it has one (folded into 32 bits).
    """
    try:
        status = os.lstat(path)
    except OSError:
        return 0
    device = status.st_dev
    try:
        fsid = os.statvfs(path).f_fsid
    except OSError:
        fsid = 0
    if fsid:
        device = (fsid ^ (fsid >> 32)) & 0xFFFFFFFF
    return devid_and_inode_to_id(device, status.st_ino)


def split_baloo_terms(raw) -> list:
    """Returns the terms of a Baloo term list; see iter_baloo_terms."""
    return list(iter_baloo_terms(raw))


def decode_baloo_terms(raw_bytes: bytes) -> list[str]:
    """Decodes a Baloo term list as text; see split_baloo_terms."""
    return split_baloo_terms(raw_bytes.decode("utf-8", errors="ignore"))


def get_kfile_metadata_types(mime_type: str) -> list[str]:
    """
    Translates a MIME type into KFileMetaData categories.

    This function mirrors the C++ KFileMetaData::typesForMimeType logic,
    returning a list of general categories (Audio, Video, Image, etc.)
    based on the provided MIME type string.

    Args:
        mime_type (str): The full MIME type string.

    Returns:
        list[str]: A list of detected KFileMetaData types.
    """
    types = []

    # Basic types - startsWith checks
    if mime_type.startswith("audio/"):
        types.append("Audio")
    if mime_type.startswith("video/"):
        types.append("Video")
    if mime_type.startswith("image/"):
        types.append("Image")
    if mime_type.startswith("text/"):
        types.append("Text")

    # Generic document check
    if "document" in mime_type:
        types.append("Document")

    # PowerPoint specific rules
    if "powerpoint" in mime_type:
        types.append("Presentation")
        if "Document" not in types:
            types.append("Document")

    # Excel specific rules
    if "excel" in mime_type:
        types.append("Spreadsheet")
        if "Document" not in types:
            types.append("Document")

    # Compressed tar archives: "application/x-<compression>-compressed-tar"
    if mime_type.startswith("application/x-") and \
       mime_type.endswith("-compressed-tar"):
        types.append("Archive")

    # Static Multi-Hash mapping
    # Note: In Python, we use a dictionary of lists to simulate QMultiHash
    type_mapper = {
        "text/plain": ["Document"],
        "application/msword": ["Document"],
        "application/x-scribus": ["Document"],
        "application/vnd.openxmlformats-officedocument."
        "presentationml.presentation": ["Presentation"],
        "application/vnd.openxmlformats-officedocument."
        "presentationml.slideshow": ["Presentation"],
        "application/vnd.openxmlformats-officedocument."
        "presentationml.template": ["Presentation"],
        "application/vnd.openxmlformats-officedocument."
        "spreadsheetml.sheet": ["Spreadsheet"],
        "application/vnd.oasis.opendocument.presentation": ["Presentation"],
        "application/vnd.oasis.opendocument.spreadsheet": ["Spreadsheet"],
        "application/pdf": ["Document"],
        "application/postscript": ["Document"],
        "application/x-dvi": ["Document"],
        "application/rtf": ["Document"],
        "application/epub+zip": ["Document"],
        "application/vnd.amazon.mobi8-ebook": ["Document"],
        "application/x-mobipocket-ebook": ["Document"],
        "application/vnd.comicbook-rar": ["Document"],
        "application/vnd.comicbook+zip": ["Document"],
        "application/x-cb7": ["Document"],
        "application/x-cbt": ["Document"],
        # Archive formats
        "application/gzip": ["Archive"],
        "application/x-tar": ["Archive"],
        "application/x-tarz": ["Archive"],
        "application/x-arc": ["Archive"],
        "application/x-archive": ["Archive"],
        "application/x-bzip": ["Archive"],
        "application/x-cpio": ["Archive"],
        "application/x-lha": ["Archive"],
        "application/x-lhz": ["Archive"],
        "application/x-lrzip": ["Archive"],
        "application/x-lz4": ["Archive"],
        "application/x-lzip": ["Archive"],
        "application/x-lzma": ["Archive"],
        "application/x-lzop": ["Archive"],
        "application/x-7z-compressed": ["Archive"],
        "application/x-ace": ["Archive"],
        "application/x-astrotite-afa": ["Archive"],
        "application/x-alz": ["Archive"],
        "application/vnd.android.package-archive": ["Archive"],
        "application/x-arj": ["Archive"],
        "application/vnd.ms-cab-compressed": ["Archive"],
        "application/x-cfs-compressed": ["Archive"],
        "application/x-dar": ["Archive"],
        "application/x-lzh": ["Archive"],
        "application/x-lzx": ["Archive"],
        "application/vnd.rar": ["Archive"],
        "application/x-stuffit": ["Archive"],
        "application/x-stuffitx": ["Archive"],
        "application/x-tzo": ["Archive"],
        "application/x-ustar": ["Archive"],
        "application/x-xar": ["Archive"],
        "application/x-xz": ["Archive"],
        "application/x-zoo": ["Archive"],
        "application/zip": ["Archive"],
        "application/zlib": ["Archive"],
        "application/zstd": ["Archive"],
        # WPS Office
        "application/wps-office.doc": ["Document"],
        "application/wps-office.xls": ["Document", "Spreadsheet"],
        "application/wps-office.pot": ["Document", "Presentation"],
        "application/wps-office.wps": ["Document"],
        "application/wps-office.docx": ["Document"],
        "application/wps-office.xlsx": ["Document", "Spreadsheet"],
        "application/wps-office.pptx": ["Document", "Presentation"],
        # Others
        "text/markdown": ["Document"],
        "image/vnd.djvu+multipage": ["Document"],
        "application/x-lyx": ["Document"],
    }

    # Append mapped values if exact match is found
    if mime_type in type_mapper:
        for mapped_type in type_mapper[mime_type]:
            # Avoid duplicates if already added by prefix/contains checks
            if mapped_type not in types:
                types.append(mapped_type)

    return types


def _mime_type_part(bstr: bytes) -> bytes:
    """Return the document terms of a file up to those of its type (T).

    Terms are sorted: the mime type words (M) come before the T terms, which
    are together. Only that part of the (long) document terms matters, and
    it repeats from file to file.
    """
    position = _first_full_term(bstr, b'T') if bstr else -1
    if position < 0:
        return bytes(bstr)
    end = _full_term_end(bstr, position)
    while bstr[end + 1:end + 2] == b'T' and \
            (following := _full_term_end(bstr, end + 1)) >= 0:
        end = following
    return bytes(bstr[:end + 1])


def get_mime_type_baloo_name(bstr: bytes) -> dict:
    """
    Parses a raw string to extract and translate its type tag.

    The function looks for a pattern starting with 'T' followed by
    a digit (e.g., T4) and returns the corresponding value from
    MIME_TYPE_MAP, with the words of the mime type ('M' terms).

    Args:
        bstr (bytes): The document terms of the file in the Baloo index.

    Returns:
        dict: 'type', the first type name or 'Unknown' if not found;
        'types', every type name (a spreadsheet is a Document and a
        Spreadsheet), and 'mimetype', the mime type words or 'Unknown'.
    """
    types, words = _mime_type_terms(_mime_type_part(bstr))
    return {'type': types[0] if types else "Unknown",
            'types': list(types) or ["Unknown"],
            'mimetype': list(words) or "Unknown"}


@functools.lru_cache(maxsize=4096)
def _mime_type_terms(bstr: bytes) -> tuple:
    """Return the type names and the mime type words of document terms."""
    type_names = []
    mime_words = []
    for field in iter_baloo_terms(bstr):
        if field.startswith(b'M'):
            mime_words.append(
                field.removeprefix(b'M').decode('utf-8', errors='ignore'))
        elif field.startswith(b'T'):
            type_names.append(MIME_TYPE_MAP.get(field, "Unknown"))
    return tuple(type_names), tuple(mime_words)


@functools.lru_cache(maxsize=65536)
def normalize_text(text):
    """
    Remove accents/diacritics for string comparison.

    The words of the tags repeat from file to file: results are cached.
    """
    if not text:
        return ""
    if text.isascii():  # Most of the names: there is nothing to remove.
        return text.strip()
    text = unicodedata.normalize('NFD', text)
    text = "".join(c for c in text if unicodedata.category(c) != 'Mn')
    # return text.lower().strip()
    return text.strip()


def fold_text(value) -> str:
    """Return the text of a value as Baloo compares it: in lowercase, without
    accents, and with the other ways to write a character ("ﬁ", "Ａ") as the
    plain one (see TermGenerator::termList)."""
    text = str(value)
    if text.isascii():
        return text.lower()
    # The files of a folder share most of their paths: folding the whole path
    # of each one took as long as reading them.
    folder, slash, name = text.rpartition("/")
    if slash:
        return _folded(folder) + slash + fold_text(name)
    return _folded(text)


@functools.lru_cache(maxsize=4096)
def _folded(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    if not text.isascii():
        text = "".join([char for char in text
                        if unicodedata.category(char)[0] != "M"])
    # In this order: some symbols have an uppercase plain form.
    return unicodedata.normalize("NFKC", text.lower())


_TAG_WORD_SEPARATORS = re.compile(r'[ /\n\t]+')


@functools.lru_cache(maxsize=65536)
def _tag_terms(tag: str) -> frozenset:
    """Return the terms a tag is compared by in HAVING clauses.

    The full tag and each of its levels, both also with underscores instead
    of spaces (as written in Baloo queries: 'tags:Science_Fiction'), and each
    of its words with and without accents.
    """
    terms = {tag, tag.replace(" ", "_")}
    # A level of one word is one of the words.
    for level in map(str.strip, tag.split("/")):
        if " " in level:
            terms.update((level, level.replace(" ", "_")))
    for part in _TAG_WORD_SEPARATORS.split(tag):
        if part:
            terms.add(part)
            normalize_part = normalize_text(part)
            if normalize_part:
                terms.add(normalize_part)
    return frozenset(terms)


def _full_term_end(value: bytes, start: int) -> int:
    """Return where the term at start ends if it is a full term, else -1.

    A full term ends with \x00; a suffix of the previous term ends with
    \x01 (see split_baloo_terms).
    """
    end = value.find(b"\x00", start)
    if end < 0 or value.find(b"\x01", start, end) >= 0:
        return -1
    return end


def _first_full_term(value: bytes, prefix: bytes) -> int:
    """Return where the first full term that starts with prefix begins, or
    -1. Literal searches, much faster than a regular expression here."""
    if value.startswith(prefix) and _full_term_end(value, 0) >= 0:
        return 0
    first = -1
    for separator in (b"\x00", b"\x01"):
        needle = separator + prefix
        # Only a term before the one already found is of interest.
        end = len(value) if first < 0 else first
        index = value.find(needle, 0, end)
        while index >= 0:
            if _full_term_end(value, index + 1) >= 0:
                first = index + 1
                break
            index = value.find(needle, index + 1, end)
    return first


def _prefixed_terms(terms: list, prefix: str) -> list:
    """Return the terms of a decoded term list that start with prefix.

    Baloo keeps the terms sorted (see iter_baloo_terms), so those terms are
    together: found by bisection instead of looking at every term.
    """
    start = bisect.bisect_left(terms, prefix)
    end = bisect.bisect_left(terms, prefix[:-1] + chr(ord(prefix[-1]) + 1),
                             start)
    return terms[start:end]


@functools.lru_cache(maxsize=16384)
def _parse_xattr_terms(value: bytes, comments: bool = True) -> tuple:
    """Return the original tags, the rating and the user comment words of
    a docxatrrterms value.

    Files with the same tags and rating share the same value: results are
    cached by value.

    Args:
        value: The raw docxatrrterms value.
        comments: Also return the user comment words, which takes longer.

    Returns:
        tuple: (tags, rating or None, comments), tags and comments as
        tuples; comments is empty when not asked for.
    """
    tag_prefix = INTERNAL_PROPERTY_MAP['tag']
    comment_prefix = INTERNAL_PROPERTY_MAP['usercomment']
    rating = None  # None: the file has no rating term
    # The rating and the first original tag are full terms, found without
    # splitting the user comment words, which sort before them and are most
    # of the value.
    position = _first_full_term(value, b'R')
    if position >= 0:
        try:
            rating = int(value[position + 1:_full_term_end(value, position)])
        except ValueError:
            rating = 0
    # 'TA' elements are tags normalized to lowercase and stripped of
    # accents/diacritics, while 'TAG' elements are the original tags as
    # they were added by the user. We only add original tags (TAG- prefix).
    if comments:
        terms = decode_baloo_terms(value)
    else:
        position = _first_full_term(value, tag_prefix.encode())
        terms = (decode_baloo_terms(value[position:]) if position >= 0
                 else ())
    tag_start = len(tag_prefix)
    tags = [tag for tag in (t[tag_start:].strip()
                            for t in _prefixed_terms(terms, tag_prefix)) if tag]
    user_comment = []
    if comments:
        comment_start = len(comment_prefix)
        user_comment = [t[comment_start:]
                        for t in _prefixed_terms(terms, comment_prefix)
                        if len(t) > comment_start]
    return tuple(tags), rating, tuple(user_comment)


@functools.lru_cache(maxsize=16384)
def _expanded_tags_cached(tags: tuple) -> tuple:
    return tuple(sorted(set().union(*map(_tag_terms, tags))))


def _expanded_tags(tags: tuple) -> list:
    """Return BalooTools._expand_tags of some tags, computed once per set
    of tags (the list returned can be changed)."""
    return list(_expanded_tags_cached(tags))


class BalooTools:
    """Class to interact directly with the Baloo LMDB index."""
    _shared_env: lmdb.Environment | None = None
    _shared_dbs: dict = {}
    _shared_lock = threading.RLock()
    # Changes when a database is opened: a transaction begun before cannot
    # read it (mdb_get fails with EINVAL), so the shared one is replaced.
    _dbs_generation = 0

    def __init__(self) -> None:
        """Initializes the connection path and opens the Baloo LMDB environment."""
        self.baloo_db_path = os.path.join(
            os.path.expanduser("~"), ".local/share/baloo/index"
        )

    @property
    def env(self) -> lmdb.Environment:
        """Lazy-load and cache the LMDB environment (opened once)."""
        env = BalooTools._shared_env
        if env is not None:
            return env
        with BalooTools._shared_lock:
            if BalooTools._shared_env is None:
                try:
                    BalooTools._shared_env = lmdb.Environment(
                        self.baloo_db_path,
                        subdir=os.path.isdir(self.baloo_db_path),
                        readonly=True,
                        lock=False,
                        max_dbs=20,
                        map_size=_MAP_SIZE
                    )
                except lmdb.Error as e:
                    print(f"Warning: Failed to open Baloo LMDB environment: "
                          f"{e}", file=sys.stderr)
                    raise
            return BalooTools._shared_env

    def _open_db(self, name: bytes):
        """Cache opened database handles to avoid repeated open_db calls."""
        db = BalooTools._shared_dbs.get(name)
        if db is not None:
            return db
        with BalooTools._shared_lock:
            if name not in BalooTools._shared_dbs:
                BalooTools._shared_dbs[name] = self.env.open_db(name)
                BalooTools._dbs_generation += 1
            return BalooTools._shared_dbs[name]

    def list_tags(self) -> list[str]:
        """List indexed tags using the shared Baloo environment."""
        postingdb = self._open_db(b"postingdb")
        tags = []
        with self.env.begin() as txn:
            cursor = txn.cursor(postingdb)
            if cursor.set_range(b"TAG-"):
                for key, _ in cursor:
                    if not key.startswith(b"TAG-"):
                        break
                    tags.append(key[4:].decode("utf-8"))
        return tags

    def _read_txn(self) -> lmdb.Transaction:
        """Return the read transaction of this thread (see _READ_TXN_MAX_READS)."""
        state = _thread_state
        txn = getattr(state, "txn", None)
        env = self.env
        now = time.monotonic()
        generation = BalooTools._dbs_generation
        if txn is not None:
            if state.env is env and state.reads < _READ_TXN_MAX_READS \
                    and now - state.started < _READ_TXN_MAX_AGE \
                    and state.generation == generation:
                state.reads += 1
                return txn
            self._drop_read_txn()
        state.txn = txn = env.begin()
        state.env = env
        state.generation = generation
        state.reads = 1
        state.started = now
        return txn

    @staticmethod
    def _drop_read_txn() -> None:
        """End the read transaction of this thread, if any."""
        state = _thread_state
        txn = getattr(state, "txn", None)
        state.txn = state.env = None
        if txn is not None:
            try:
                txn.abort()
            except lmdb.Error:
                pass

    def _read_single_value(self, db_name: bytes, file_id: int):
        """
        Generic helper to read a single value for a given file_id from a
        specific LMDB database. Returns the raw value or None.
        """
        key = file_id.to_bytes(8, 'little')
        try:
            db = self._open_db(db_name)
            # One key per document: a lookup, not a cursor walk.
            try:
                return self._read_txn().get(key, db=db)
            except lmdb.Error:
                # Once more in a new transaction: the shared one may be
                # older than the database handle (another thread opened it).
                self._drop_read_txn()
                return self._read_txn().get(key, db=db)
        except lmdb.Error as e:
            self._drop_read_txn()
            print(f"Warning: Failed to access Baloo LMDB index: "
                  f"{e}", file=sys.stderr)
        return None

    def has_folder_id(self, path: str) -> bool:
        """Whether the index has a folder by the document id it has now.

        It is how Baloo looks for the files inside a folder. It finds none
        in a link, nor in a folder of a disk whose identifier changed since
        it was indexed, whatever the paths in the index say.

        Args:
            path: The absolute path of the folder, without a final "/".
        """
        file_id = file_path_to_id(path)
        names = []
        while file_id and len(names) < MAX_DEPTH:
            entry = self._read_single_value(b"idfilename", file_id)
            if entry is None or len(entry) < 8:
                return False
            file_id = int.from_bytes(entry[:8], "little")
            names.append(entry[8:])
        return bool(names) and not file_id and \
            b"/" + b"/".join(reversed(names)) == os.fsencode(path)

    def get_dates(self, file_id: int, changed: bool = True,
                  modified: bool = True) -> dict:
        """
        Retrieves file dates metadata from the Baloo index.

        Args:
            file_id: The integer ID of the file.
            changed: Return the change day (ctime: contents, name,
                permissions or tags).
            modified: Return the modification day.

        Returns:
            A dict with 'changed' and 'modified', as yyyy-MM-dd local days.
        """
        value = self._read_single_value(b'documenttimedb', file_id)
        if value is None or len(value) != 8:
            return {}
        result = {}
        try:
            if changed:
                result['changed'] = local_day(int.from_bytes(value[4:], 'little'))
            if modified:
                result['modified'] = local_day(int.from_bytes(value[:4], 'little'))
        except (ValueError, OverflowError, OSError):
            return {}
        return result

    def get_mtimes(self, file_ids: list[int]) -> list[int]:
        """
        Retrieves the modification times of files from the Baloo index:
        Baloo sorts the results of a search by them, newest first.

        All of them in one transaction: a read per file took a third of a
        combined search with many results.

        Args:
            file_ids: The integer IDs of the files.

        Returns:
            The seconds since the epoch of each file, in the same order, or
            0 when the index has no time for it (Baloo sorts those last
            too).
        """
        try:
            db = self._open_db(b'documenttimedb')
            with self.env.begin(db=db) as txn:
                get = txn.get
                values = [get(file_id.to_bytes(8, 'little'))
                          for file_id in file_ids]
        except lmdb.Error as e:
            print(f"Warning: Failed to access Baloo LMDB index: "
                  f"{e}", file=sys.stderr)
            return [0] * len(file_ids)
        return [int.from_bytes(value[:4], 'little')
                if value is not None and len(value) == 8 else 0
                for value in values]

    def get_newest_day(self, files: int, most: int) -> str | None:
        """
        Looks for a recent day since which some files have been modified.

        Args:
            files: How many files have to be modified since that day, at
                least.
            most: How many of them there can be, at most: many files may
                have been modified on the same day.

        Returns:
            The local day, as yyyy-MM-dd; None when there is none or the
            index cannot be read.
        """
        day = None
        start = count = 0
        try:
            db = self._open_db(b'mtimedb')
            with self.env.begin(db=db) as txn:
                cursor = txn.cursor()
                found = cursor.last()  # By time, with the files of each one.
                while found:
                    timestamp = int.from_bytes(cursor.key(), 'little')
                    if timestamp < start:
                        return day
                    count += cursor.count()
                    if count > most:
                        return None
                    if day is None and count >= files:
                        # The rest of this day is counted too.
                        day = local_day(timestamp)
                        start = datetime.fromisoformat(day).timestamp()
                    found = cursor.prev_nodup()
        except (lmdb.Error, ValueError, OverflowError, OSError) as e:
            print(f"Warning: Failed to access Baloo LMDB index: "
                  f"{e}", file=sys.stderr)
        return None

    def get_range_counts(self, name: str, accepts) -> tuple[int, int, int] | None:
        """
        Counts the files of the Baloo index with some values of a property.

        Args:
            name: The lowercase name of a property with integer values.
            accepts: Function telling whether a value is one of them.

        Returns:
            How many different values are accepted, how many files have them
            and how many files have any value; None if the index cannot be
            read. A file is counted once for each of its values.
        """
        prefix = f"X{PROPERTY_IDS_BY_LOWER[name]}-".encode()
        values = files = every = 0
        try:
            db = self._open_db(b'postingdb')
            with self.env.begin(db=db, buffers=True) as txn:
                cursor = txn.cursor()
                found = cursor.set_range(prefix)
                while found:
                    key = bytes(cursor.key())
                    if not key.startswith(prefix):
                        break
                    # A document id of 8 bytes for each file.
                    count = len(cursor.value()) // 8
                    every += count
                    if accepts(int(key[len(prefix):])):
                        values += 1
                        files += count
                    found = cursor.next()
        except (lmdb.Error, ValueError) as e:
            print(f"Warning: Failed to access Baloo LMDB index: "
                  f"{e}", file=sys.stderr)
            return None
        return values, files, every

    def has_slow_mime_type(self, words: list) -> bool:
        """
        Whether a whole mime type is better looked for by its words.

        Baloo compares each file with a word of the type with each file that
        has all of them: "image/jpeg" takes minutes with 460,000 images, and
        no other search of the process runs meanwhile. The words alone take
        a second at most, but they also find the types that have more:
        "application/epub+zip" has those of "application/zip".

        Args:
            words: The words of the type, in lowercase.

        Returns:
            True when Baloo would take too long, or takes a while and no
            file of the index has those words and others.
        """
        try:
            db = self._open_db(b'postingdb')
            with self.env.begin(db=db, buffers=True) as txn:
                # A document id of 8 bytes for each file.
                files = [txn.get(f"M{word}".encode()) for word in words]
                if None in files:
                    return False
                files = sorted((value.cast("Q") for value in files), key=len)
                pairs = sum(map(len, files)) * len(files[0])
                if not _SLOW_PAIRS < pairs < _TOO_MANY_PAIRS:
                    return pairs >= _TOO_MANY_PAIRS
                found = set(files[0])
                for value in files[1:]:
                    found.intersection_update(value)
                known = {f"M{word}".encode() for word in words} | {b"M+"}
                cursor = txn.cursor()
                more = cursor.set_range(b"M")
                while more:
                    key = bytes(cursor.key())
                    if not key.startswith(b"M"):
                        break
                    if key not in known and \
                            not found.isdisjoint(cursor.value().cast("Q")):
                        return False
                    more = cursor.next()
        except (lmdb.Error, TypeError) as e:
            print(f"Warning: Failed to access Baloo LMDB index: "
                  f"{e}", file=sys.stderr)
            return False
        return True

    def get_docterms(self, file_id: int) -> bytes:
        """
        Retrieves raw metadata from the Baloo index.

        Args:
            file_id: The integer ID of the file.

        Returns:
            A binary string with all data read from LMDB.
        """
        value = self._read_single_value(b'docterms', file_id)
        return value if value is not None else b''

    def get_info(self, file_id: int) -> dict:
        """
        Retrieves file metadata from the Baloo index.

        Args:
            file_id: The integer ID of the file.

        Returns:
            A dict with all file metadata fields.
        """
        value = self._read_single_value(b'documentdatadb', file_id)
        if value is None:
            return {}
        try:
            jvalue = json.loads(value.decode())
            return {PROPERTIES_ID_MAP.get(k, k): v for k, v in jvalue.items()}
        except (json.JSONDecodeError, KeyError):
            return {}

    def get_properties(self, file_id: int, keys: tuple | None = None) -> dict:
        """
        Retrieves file metadata from the Baloo index with lowercase names.

        Args:
            file_id: The integer ID of the file.
            keys: Only these properties, as property_keys returns them; all
                of them when None.

        Returns:
            A dict of the properties of the file, by lowercase name.
        """
        if keys is not None and not keys:
            return {}
        value = self._read_single_value(b'documentdatadb', file_id)
        if value is None:
            return {}
        try:
            if keys is None:
                names = PROPERTY_NAMES_LOWER
                return {names.get(k, k.lower()): v
                        for k, v in json.loads(value).items()}
            # Parsing the whole value was most of the time of a HAVING on a
            # property. Baloo writes compact JSON objects with the property
            # numbers as keys and no nested objects; a quote inside a text
            # is escaped, so "26": can only be the key 26.
            text = value.decode()
            result = {}
            for name, needle in keys:
                position = text.find(needle)
                if position >= 0:
                    result[name] = _raw_decode(text, position + len(needle))[0]
            return result
        except (ValueError, AttributeError):
            return {}

    def get_mime_type(self, file_id: int) -> dict:
        """
        Retrieves the MIME type of a file from the Baloo index.

        Args:
            file_id: The integer ID of the file.

        Returns:
            The MIME type as a dict, or 'Unknown' if not found.
        """
        try:
            return get_mime_type_baloo_name(self.get_docterms(file_id))
        except Exception:
            return {'type': "Unknown", 'types': ["Unknown"],
                    'mimetype': "Unknown"}

    @staticmethod
    def _expand_tags(tags: list) -> list:
        """
        Expands a list of tag strings by adding individual word parts and
        their normalized (accent-stripped) forms. Returns a sorted list.
        """
        return sorted(set().union(*map(_tag_terms, tags)))

    def get_rating(self, file_id: int) -> int:
        """
        Retrieves the file rating from the Baloo index.

        Args:
            file_id: The integer ID of the file.

        Returns:
            An integer value. Returns 0 if not found.
        """
        # TODO: This method is currently implemented in a naive way,
        return 0

    def get_resolution(self, file_id: int, sep: str = 'x') -> tuple[int, int]:
        """
        Retrieves the width and height of an image/video from the Baloo index.

        Args:
            file_id: The integer ID of the file.
            sep: Separator used (unused currently, kept for compatibility).

        Returns:
            A tuple of (width, height) integers. Returns (-1, -1) if not found.
        """
        file_info = self.get_info(file_id)
        try:
            return file_info.get('Width', -1), file_info.get('Height', -1)
        except (json.JSONDecodeError, KeyError):
            return -1, -1

    def get_xattr_value(self, file_id: int) -> bytes | None:
        """Reads the raw xattr value from the shared environment: the files
        with the same tags, rating and comment have the same one, and those
        with none of them have None."""
        return self._read_single_value(b'docxatrrterms', file_id)

    def get_value_keys(self, file_ids: list[int], needs: dict) -> list:
        """Tell which files have the same values, without decoding them.

        Everything is read in one transaction: one by one, reading the
        values and making a dict with them was most of the time of a HAVING
        expression.

        Args:
            file_ids: The integer IDs of the files.
            needs: The values that matter, as _having_filter gives them:
                "properties" (see property_keys), "xattr" (the rating, and
                those of "tags" and "usercomment"), "mimetype", "changed"
                and "modified".

        Returns:
            A hashable key per file, in the same order: two files with the
            same key have the same values. None of them if the index cannot
            be read.
        """
        needles = [needle.encode() for _name, needle in needs['properties']]
        changed, modified = needs['changed'], needs['modified']
        sources = []
        if needles:
            sources.append((b'documentdatadb',
                            lambda value: _properties_part(value, needles)))
        if needs['xattr']:
            sources.append((b'docxatrrterms', lambda value: _xattr_part(
                value, needs['tags'], needs['usercomment'])))
        if needs['mimetype']:
            sources.append((b'docterms', _mime_type_part))
        if changed or modified:
            sources.append((b'documenttimedb', lambda value: _days_part(
                value, changed, modified)))
        numbers = [file_id.to_bytes(8, 'little') for file_id in file_ids]
        columns = []
        try:
            # Before the transaction, which does not see those opened later.
            sources = [(self._open_db(name), part) for name, part in sources]
            with self.env.begin() as txn:
                get = txn.get
                for db, part in sources:
                    values = [get(number, None, db) for number in numbers]
                    columns.append(_short_keys([
                        None if value is None else part(value)
                        for value in values]))
        except lmdb.Error as e:
            print(f"Warning: Failed to access Baloo LMDB index: "
                  f"{e}", file=sys.stderr)
            return []
        if len(columns) == 1:
            return columns[0]
        return list(zip(*columns)) if columns else [None] * len(numbers)

    def get_tags(self, file_id: int) -> dict:
        """
        Retrieves a string with all file tags from the Baloo index.

        Args:
            file_id: The integer ID of the file.

        Returns:
            A dict with a field called tags with all tags comma separated.
        """
        value = self.get_xattr_value(file_id)
        if value is None:
            return {}
        tags = _parse_xattr_terms(value, False)[0]
        return {'tags': _expanded_tags(tags)} if tags else {}

    def get_original_tags(self, file_id: int) -> tuple:
        """
        Retrieves the tags of a file as the user wrote them, without the
        words and levels that HAVING clauses compare (see _expand_tags).

        Args:
            file_id: The integer ID of the file.

        Returns:
            A tuple with the full tags.
        """
        value = self.get_xattr_value(file_id)
        return () if value is None else _parse_xattr_terms(value, False)[0]

    def get_user_comment(self, file_id: int) -> str:
        """
        Retrieves the file user comment from the Baloo index.

        Args:
            file_id: The integer ID of the file.

        Returns:
            An string value. Returns '' if not found.
        """
        # TODO: This method is currently implemented in a naive way,
        return ''

    def get_xattr_terms(self, file_id: int, comments: bool = True) -> dict:
        """
        Retrieves a dict with all available file xattr terms from the Baloo
        index.

        Args:
            file_id: The integer ID of the file.
            comments: Also read the user comment words, which takes longer.

        Returns:
            A dict with all available file xattr terms from the Baloo index.
        """
        value = self.get_xattr_value(file_id)
        if value is None:
            return {}

        tags, rating, user_comment = _parse_xattr_terms(value, comments)
        result = {}
        if tags:
            result['tags'] = _expanded_tags(tags)
        if rating is not None:
            result['rating'] = rating
        if user_comment:
            result['userComment'] = list(user_comment)

        return result


if __name__ == '__main__':
    # CLI execution support for testing
    if len(sys.argv) > 1:
        try:
            target_id = int(sys.argv[1], 16)
            bt = BalooTools()
            print('--- XATRR TERMS ---')
            print(bt.get_xattr_terms(target_id))
            print('--- TAGS ---')
            print(bt.get_tags(target_id))
        except ValueError:
            print("Error: Please provide a valid hexadecimal file ID.",
                  file=sys.stderr)
            sys.exit(1)
