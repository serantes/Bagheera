"""
Reading of the names, albums and tags of the Baloo index.

Bagheera Manager shows the people, groups and albums found in the metadata
of the files. Baloo keeps the metadata of each file as a JSON object in its
"documentdatadb" database; reading all of it takes seconds (about 8 s for
half a million files), so the result is kept as a bagheerainfo Harvest and
read again only when the index changes.

The index is opened read-only and without locking, like the rest of
baloo_tools: Baloo may be writing, and a reading only has to be consistent
enough to show names.

Functions:
    baloo_index_mtime: Modification time of the Baloo index.
    harvest_is_current: Whether a harvest was read from the current index.
    harvest_baloo: Read the index.
    file_paths: The paths of the files of a harvest (and of some tags).
"""
import json
import logging
import os
import time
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
_NEEDLES = tuple(f'"{key}":'.encode() for key in (*_ROLE_KEYS, _ALBUM_KEY))
_TAG_PREFIX = b"TAG-"
# Bytes of one document identifier in a posting list.
_POSTING_ITEM = 8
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


def harvest_baloo(tools=None, should_stop=None):
    """Read the person values, albums and tag counts of the Baloo index.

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
    with env.begin() as txn:
        documents = env.open_db(b"documentdatadb", txn=txn)
        try:
            idfilename = env.open_db(b"idfilename", txn=txn)
        except Exception:  # noqa: BLE001 - only used to group some albums
            idfilename = None
        for count, (key, raw) in enumerate(txn.cursor(documents)):
            if should_stop is not None and count % 1000 == 0 and should_stop():
                raise HarvestCancelled()
            if not any(needle in raw for needle in _NEEDLES):
                continue
            try:
                data = json.loads(bytes(raw))
            except ValueError:
                continue
            doc_id = int.from_bytes(bytes(key), "little")
            for prop, role in _ROLE_KEYS.items():
                for value in _values(data.get(prop)):
                    values[role][value].append(doc_id)
            titles = _values(data.get(_ALBUM_KEY))
            if titles:
                album_artist = next(iter(_values(data.get(_ALBUM_ARTIST_KEY))),
                                    None)
                year = next(iter(_values(data.get(_YEAR_KEY))), None)
                tracks.append((titles[0], album_artist,
                               _values(data.get(_ARTIST_KEY)), year, doc_id,
                               bytes(key)))
        albums = _albums(tracks, txn, idfilename)
        try:
            postings = env.open_db(b"postingdb", txn=txn)
        except Exception:  # noqa: BLE001 - tag counts are optional
            postings = None
        if postings is not None:
            cursor = txn.cursor(postings)
            if cursor.set_range(_TAG_PREFIX):
                for key, value in cursor:
                    if not bytes(key).startswith(_TAG_PREFIX):
                        break
                    tag = bytes(key[len(_TAG_PREFIX):]).decode("utf-8",
                                                               "replace")
                    tags[tag] = len(value) // _POSTING_ITEM
    return Harvest(
        values={role: dict(found) for role, found in values.items() if found},
        albums=albums, tags=tags, index_mtime=mtime, created=time.time())


def file_paths(file_ids, tags=(), tools=None, limit=None, should_stop=None):
    """Return the paths of some files of the index and of the files of tags.

    The files of a name are known by their identifiers in the harvest; they
    are listed as they are, without looking for the name, which Baloo does
    not always find (names with symbols, like "◀꼬깔이").

    Args:
        file_ids (Iterable[int]): Identifiers of files (as in a Harvest).
        tags (Iterable[str]): Tags whose files are added.
        tools (BalooTools | None): Access to the index; the default one when
            None.
        limit (int | None): Most paths returned.
        should_stop (Callable[[], bool] | None): Checked every thousand
            files; the reading stops when it returns True.

    Returns:
        tuple[list[str], bool]: The paths of the files still in the index,
        and whether there were more than the limit.

    Raises:
        HarvestCancelled: When should_stop returned True.
        lmdb.Error: When the index cannot be read.
    """
    tools = tools or BalooTools()
    env = tools.env
    ids = set(file_ids)
    paths = []
    with env.begin() as txn:
        if tags:
            postings = env.open_db(b"postingdb", txn=txn)
            for tag in tags:
                value = txn.get(_TAG_PREFIX + tag.encode("utf-8"), db=postings)
                if value:
                    value = bytes(value)
                    ids.update(int.from_bytes(value[start:start + _POSTING_ITEM], "little")
                               for start in range(0, len(value), _POSTING_ITEM))
        idfilename = env.open_db(b"idfilename", txn=txn)
        folders = {}
        for count, file_id in enumerate(sorted(ids)):
            if should_stop is not None and count % 1000 == 0 and should_stop():
                raise HarvestCancelled()
            value = txn.get(file_id.to_bytes(8, "little"), db=idfilename)
            if not value or len(value) <= 8:
                continue  # Not in the index any more.
            folder = _folder(txn, idfilename, bytes(value[:8]), folders)
            if folder is None:
                continue
            name = bytes(value[8:]).decode("utf-8", "replace")
            paths.append(f"{folder.rstrip('/')}/{name}")
            if limit is not None and len(paths) > limit:
                return paths[:limit], True
    return paths, False
