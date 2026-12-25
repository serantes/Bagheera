"""
Reading of the names, albums and tags of the Baloo index.

Bagheera Manager shows the people, groups and albums found in the metadata
of the files. Baloo keeps the metadata of each file as a JSON object in its
"documentdatadb" database, and the files with each word of a property in
"postingdb". Reading the metadata of all the files takes seconds (5.5 s for
half a million), so only those with a word of these properties are read
(half a second for 30,000). The result is kept as a bagheerainfo Harvest and
read again only when the index changes.

The index is opened read-only and without locking, like the rest of
baloo_tools: Baloo may be writing, and a reading only has to be consistent
enough to show names.

Functions:
    baloo_index_mtime: Modification time of the Baloo index.
    harvest_is_current: Whether a harvest was read from the current index.
    harvest_baloo: Read the index.
"""
import json
import logging
import os
import time
from array import array
from collections import defaultdict

from bagheerainfo.core.catalog import AlbumOccurrence, Harvest
from bagheerainfo.core.names import (
    ALBUM_ARTIST_PROPERTY, ALBUM_PROPERTY, ARTIST_PROPERTY, PERSON_ROLES,
    YEAR_PROPERTY, name_key)

from ..baloo_tools.baloo_tools import BalooTools, PROPERTY_IDS_BY_LOWER

logger = logging.getLogger(__name__)

# Baloo property numbers (as JSON keys) of the properties read.
_ROLE_KEYS = {PROPERTY_IDS_BY_LOWER[role.lower()]: role for role in PERSON_ROLES}
_ALBUM_KEY = PROPERTY_IDS_BY_LOWER[ALBUM_PROPERTY.lower()]
_ALBUM_ARTIST_KEY = PROPERTY_IDS_BY_LOWER[ALBUM_ARTIST_PROPERTY.lower()]
_ARTIST_KEY = PROPERTY_IDS_BY_LOWER[ARTIST_PROPERTY.lower()]
_YEAR_KEY = PROPERTY_IDS_BY_LOWER[YEAR_PROPERTY.lower()]
# Prefixes of the Baloo terms of the words of those properties.
_WORD_PREFIXES = tuple(f"X{key}-".encode() for key in (*_ROLE_KEYS, _ALBUM_KEY))
_TAG_PREFIX = b"TAG-"
# Baloo terms of the types of file (KFileMetaData::Type) of each kind of
# bagheerainfo.core.catalog.FILE_KINDS: texts, spreadsheets and
# presentations are documents too.
_KIND_TERMS = {
    "video": (b"T3",),
    "audio": (b"T2",),
    "document": (b"T5", b"T6", b"T7", b"T8"),
}
# Files read even without a word in those properties: Baloo has no words of a
# name like "!!!", which is that of a band.
_AUDIO_TERM = b"T2"
_ROOT = b"\0" * 8


class HarvestCancelled(Exception):
    """The reading was stopped."""


def baloo_index_mtime(tools=None):
    """Return the modification time of the Baloo index (0 if missing)."""
    tools = tools or BalooTools()
    path = tools.baloo_db_path
    if os.path.isdir(path):
        path = os.path.join(path, "data.mdb")
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def harvest_is_current(harvest, tools=None):
    """Return whether a harvest was read from the index as it is now."""
    return (harvest is not None
            and harvest.index_mtime == baloo_index_mtime(tools))


def _values(value):
    items = value if isinstance(value, list) else [value]
    return [str(item) for item in items
            if item is not None and str(item).strip()]


def _folder(txn, idfilename, parent, cache):
    """Return the path of a folder of the index, from its identifier."""
    if parent in cache:
        return cache[parent]
    parts = []
    current = parent
    for _depth in range(256):
        value = txn.get(current, db=idfilename)
        if not value:
            break
        parts.append(bytes(value[8:]).decode("utf-8", "replace"))
        current = bytes(value[:8])
        if current == _ROOT:
            break
    path = "/" + "/".join(reversed(parts)) if parts else None
    cache[parent] = path
    return path


def _albums(tracks, txn, idfilename):
    """Group the album files: by album artist, else by folder."""
    folders = {}
    albums = []
    by_owner = defaultdict(list)
    for track in tracks:
        title, album_artist, artists, year, doc_id, key = track
        if album_artist:
            owner = ("artist", name_key(title), name_key(album_artist))
        else:
            value = txn.get(key, db=idfilename) if idfilename else None
            parent = bytes(value[:8]) if value else None
            owner = ("folder", name_key(title), parent)
        by_owner[owner].append(track)
    for owner, group in by_owner.items():
        title = group[0][0]
        year = next((track[3] for track in group if track[3]), None)
        files = [track[4] for track in group]
        if owner[0] == "artist":
            albums.append(AlbumOccurrence(
                title=title, artist=group[0][1],
                artist_role=ALBUM_ARTIST_PROPERTY, year=year, files=files))
            continue
        artists = {name_key(artist) for track in group for artist in track[2]}
        if len(artists) == 1 and group[0][2]:
            albums.append(AlbumOccurrence(
                title=title, artist=group[0][2][0],
                artist_role=ARTIST_PROPERTY, year=year, files=files))
            continue
        folder = _folder(txn, idfilename, owner[2], folders) \
            if owner[2] else None
        albums.append(AlbumOccurrence(title=title, folder=folder, year=year,
                                      files=files))
    return albums


def _posting_list(value):
    """Return the file identifiers of a posting list, in its order."""
    # As Baloo writes them: whole integers of 8 bytes of this machine.
    return array("Q", bytes(value or b""))


def _terms(txn, postings, prefix):
    """Yield the terms that start with a prefix, with their posting lists."""
    cursor = txn.cursor(postings)
    if cursor.set_range(prefix):
        for term, value in cursor:
            if not term.startswith(prefix):
                return
            yield term, _posting_list(value)


def _files_with_names(txn, postings):
    """Return the identifiers of the files that may have names, sorted."""
    found = set(_posting_list(txn.get(_AUDIO_TERM, db=postings)))
    for prefix in _WORD_PREFIXES:
        for _term, files in _terms(txn, postings, prefix):
            found.update(files)
    return sorted(found)


def harvest_baloo(tools=None, should_stop=None):
    """Read the person values, albums, files of the tags and file kinds of Baloo.

    Args:
        tools (BalooTools | None): Access to the index; the default one when
            None.
        should_stop (Callable[[], bool] | None): Checked every thousand
            documents; the reading stops when it returns True.

    Returns:
        Harvest: What was found.

    Raises:
        HarvestCancelled: When should_stop returned True.
        lmdb.Error: When the index cannot be read.
    """
    tools = tools or BalooTools()
    mtime = baloo_index_mtime(tools)
    env = tools.env
    values = {role: defaultdict(list) for role in PERSON_ROLES}
    tracks = []
    tags = {}
    kinds = {}
    with env.begin() as txn:
        documents = env.open_db(b"documentdatadb", txn=txn)
        postings = env.open_db(b"postingdb", txn=txn)
        try:
            idfilename = env.open_db(b"idfilename", txn=txn)
        except Exception:  # noqa: BLE001 - only used to group some albums
            idfilename = None
        # In the order of the identifiers, as the documents are stored.
        for count, doc_id in enumerate(_files_with_names(txn, postings)):
            if should_stop is not None and count % 1000 == 0 and should_stop():
                raise HarvestCancelled()
            key = doc_id.to_bytes(8, "little")
            raw = txn.get(key, db=documents)
            if raw is None:
                continue
            try:
                data = json.loads(raw)
            except ValueError:
                continue
            for prop, role in _ROLE_KEYS.items():
                if prop in data:
                    for value in _values(data[prop]):
                        values[role][value].append(doc_id)
            titles = _values(data.get(_ALBUM_KEY))
            if titles:
                album_artist = next(iter(_values(data.get(_ALBUM_ARTIST_KEY))),
                                    None)
                year = next(iter(_values(data.get(_YEAR_KEY))), None)
                tracks.append((titles[0], album_artist,
                               _values(data.get(_ARTIST_KEY)), year, doc_id,
                               key))
        albums = _albums(tracks, txn, idfilename)
        harvested = {doc_id for found in values.values()
                     for files in found.values() for doc_id in files}
        harvested.update(track[4] for track in tracks)
        for kind, terms in _KIND_TERMS.items():
            files = set()
            for term in terms:
                files |= harvested.intersection(
                    _posting_list(txn.get(term, db=postings)))
            kinds[kind] = sorted(files)
        for term, files in _terms(txn, postings, _TAG_PREFIX):
            tag = term[len(_TAG_PREFIX):].decode("utf-8", "replace")
            tags[tag] = files.tolist()
    return Harvest(
        values={role: dict(found) for role, found in values.items() if found},
        albums=albums, tags=tags, kinds=kinds, index_mtime=mtime,
        created=time.time())
