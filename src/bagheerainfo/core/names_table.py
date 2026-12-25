"""
The names of the entities and of the harvest in a file, read one by one.

Bagheera Search looks for one name, and reading every entity and the whole
names harvest to find it took ten times longer than the search. The *table*
holds what the search asks an EntityIndex and a Catalog, already joined, in
an LMDB file: finding a name reads only its records.

It is a cache. Its *state* says what it was made of (see entity_tools), and a
table with another state is not used: it is made again. The file is never
changed, but replaced by a new one, so a search can go on with the one it has
open and no lock is needed.

The rules that find and compare the names are those of EntityLookups and
PersonLookups, but their result is in the table: a change in names.py,
aliases.normalize_name or in what is written here needs a new TABLE_VERSION.

Classes:
    NamesTable: The names of a table, as an index and a catalog.

Functions:
    write_table: Make the table of an index and a catalog.
    open_table: Open a table made with a state.
"""
import json
import os
import threading
import weakref

import lmdb

from .catalog import Harvest, PersonLookups, PersonRow
from .entities import EntityLookups, entity_of_record, implicit_person
from .names import name_key

TABLE_VERSION = 3

# What each record is, the first byte of its key.
_STATE = b"0"
_ENTITY = b"e"  # Identifier: the stored entity.
_CREDIT = b"c"  # Value: its credit record.
_NAME = b"n"  # Name: identifiers of the stored entities.
_VARIANT = b"v"  # Loose form of a name: the same.
_ALBUM = b"a"  # Title: identifiers of the stored albums.
_TAG = b"t"  # Tag: identifiers of the stored entities linked to it.
_TAGGED = b"g"  # Identifier: the names of an entity with linked tags.
_PERSON = b"p"  # Identifier: the row of the catalog.
_SPELLING = b"s"  # Name: identifiers of the rows.
_SPELLING_VARIANT = b"w"  # Loose form of a name: the same.

_MAP_SIZE = 256 * 1024 * 1024
# LMDB takes keys of up to 511 bytes, and a value may credit an orchestra.
_MOST_KEY_BYTES = 500

# The tables open in this process, by path: LMDB does not allow opening a file
# twice, and two searches may run at once.
_open_files = weakref.WeakValueDictionary()
_open_lock = threading.Lock()


def _key(kind, text):
    data = text.encode("utf-8", "surrogatepass")
    if len(data) > _MOST_KEY_BYTES:
        from hashlib import blake2b
        data = b"\0" + blake2b(data, digest_size=32).digest()
    return kind + data


# One for all: json.dumps makes another for each value.
_to_json = json.JSONEncoder(ensure_ascii=False, separators=(",", ":")).encode


def _encode(value):
    return _to_json(value).encode("utf-8", "surrogatepass")


def _decode(value):
    return json.loads(value.decode("utf-8", "surrogatepass"))


def _encode_ids(ids):
    # An identifier has no line breaks: a name with them has them as spaces.
    # As JSON they took half of the time of making the table.
    return "\n".join(sorted(ids)).encode("utf-8", "surrogatepass")


def _decode_ids(value):
    return set(value.decode("utf-8", "surrogatepass").split("\n"))


def _index_records(index):
    """Yield the key and the value of the records of an EntityIndex."""
    for entity in index.entities():
        yield _key(_ENTITY, entity.id), _encode(entity.to_record())
    for key, record in index.credits().items():
        yield _key(_CREDIT, key), _encode(record)
    for kind, names in ((_NAME, index._by_name), (_VARIANT, index._by_variant)):
        for name, ids in names.items():
            yield _key(kind, name), _encode_ids(ids)
    albums = {}
    for entity in index.entities():
        if entity.is_album:
            for name in entity.names():
                albums.setdefault(name_key(name), set()).add(entity.id)
    for title, ids in albums.items():
        yield _key(_ALBUM, title), _encode_ids(ids)
    tagged = set()
    for tag, ids in index.linked_tags().items():
        yield _key(_TAG, tag), _encode_ids(ids)
        tagged |= ids
    for entity_id in tagged:
        yield _key(_TAGGED, entity_id), _encode(
            index.person_names(index.get(entity_id)))


def _catalog_records(catalog):
    """Yield the key and the value of the records of a Catalog."""
    for entity_id, row in catalog.persons.items():
        yield _key(_PERSON, entity_id), _encode({
            "name": row.entity.name,
            "roles": {role: len(files) for role, files in row.role_files.items()},
            "spellings": row.spelling_counts(),
            "values": {role: sorted(values)
                       for role, values in row.values.items()},
        })
    for kind, names in ((_SPELLING, catalog._by_spelling),
                        (_SPELLING_VARIANT, catalog._by_variant)):
        for name, ids in names.items():
            yield _key(kind, name), _encode_ids(ids)


def write_table(path, state, index, catalog):
    """Make the table of an index and a catalog, replacing the one there is.

    Args:
        path (str): The file. Its folder must exist.
        state (object): What the index and the catalog were read from, in
            JSON types.
        index (EntityIndex): The stored entities.
        catalog (Catalog | None): The names harvest joined with them.

    Raises:
        OSError, lmdb.Error: It could not be written; the old one is kept.
    """
    import tempfile
    records = dict(_index_records(index))
    about = {"state": state, "index_mtime": None}
    if catalog is not None:
        records.update(_catalog_records(catalog))
        about["index_mtime"] = catalog.harvest.index_mtime
    records[_STATE] = _encode(about)
    with tempfile.TemporaryDirectory(
            dir=os.path.dirname(path), prefix=".names-table-") as folder:
        temporary = os.path.join(folder, "table")
        with lmdb.open(temporary, subdir=False, lock=False, mode=0o600,
                       map_size=_MAP_SIZE) as env:
            with env.begin(write=True) as txn:
                txn.cursor().putmulti(sorted(records.items()), append=True)
        os.replace(temporary, path)


class _File:
    """An open table."""

    def __init__(self, path):
        self._env = lmdb.open(path, subdir=False, lock=False, readonly=True,
                              create=False)
        about = self.read(_STATE)
        self.about = {} if about is None else _decode(about)

    def read(self, key):
        """Return the value of a key, or None."""
        with self._env.begin() as txn:
            return txn.get(key)


class _Records:
    """The records of a kind, by key, read the first time each is asked."""

    def __init__(self, file, kind, decode=_decode, make=None):
        """Args:
            file (_File): The table.
            kind (bytes): The kind of record.
            decode (Callable[[bytes], object]): Returns the value of a record.
            make (Callable[[str, object], object] | None): Returns what a
                key and its value stand for; the value when None.
        """
        self._file = file
        self._kind = kind
        self._decode = decode
        self._make = make
        self._known = {}

    def get(self, key, default=None):
        try:
            value = self._known[key]
        except KeyError:
            value = self._file.read(_key(self._kind, key))
            if value is not None:
                value = self._decode(value)
                if self._make is not None:
                    value = self._make(key, value)
            self._known[key] = value
        return default if value is None else value

    def __getitem__(self, key):
        value = self.get(key)
        if value is None:
            raise KeyError(key)
        return value

    def __contains__(self, key):
        return self.get(key) is not None


class _TableIndex(EntityLookups):
    """The stored entities of a table: what a search asks an EntityIndex."""

    def __init__(self, file):
        self._entities = _Records(file, _ENTITY, make=entity_of_record)
        self._credits = _Records(file, _CREDIT)
        self._by_name = _Records(file, _NAME, _decode_ids)
        self._by_variant = _Records(file, _VARIANT, _decode_ids)
        self._albums = _Records(file, _ALBUM, _decode_ids)
        self._by_tag = _Records(file, _TAG, _decode_ids)
        self._tagged = _Records(file, _TAGGED)

    def get(self, entity_id):
        """Return a stored entity, or None."""
        return self._entities.get(entity_id)

    def person_names(self, entity):
        """Return the names of an entity plus those of its linked tags."""
        names = self._tagged.get(entity.id) if entity.tags else None
        return entity.names() if names is None else list(names)

    def albums_for_title(self, title):
        """Return the stored albums with a title, whatever their owner."""
        return sorted((self._entities[entity_id] for entity_id
                       in self._albums.get(name_key(title), ())),
                      key=lambda entity: entity.name.casefold())


class _TableCatalog(PersonLookups):
    """The people of a table: what a search asks a Catalog.

    The rows have how many files each property and spelling has, as a range of
    that length, but not which ones, nor those of the tags.
    """

    def __init__(self, file, index, index_mtime):
        self.index = index
        self.harvest = Harvest(index_mtime=index_mtime)
        self.persons = _Records(file, _PERSON, make=self._row)
        self._by_spelling = _Records(file, _SPELLING, _decode_ids)
        self._by_variant = _Records(file, _SPELLING_VARIANT, _decode_ids)

    def _row(self, entity_id, record):
        return PersonRow(
            entity=self.index.get(entity_id) or implicit_person(record["name"]),
            role_files={role: range(count)
                        for role, count in record["roles"].items()},
            spellings={name: range(count)
                       for name, count in record["spellings"]},
            values=record["values"])


class NamesTable:
    """The names of a table.

    Attributes:
        index: The stored entities, with the lookups of EntityLookups,
            albums_for_title and get.
        catalog: The names harvest joined with them, with the lookups of
            PersonLookups; None when there was no harvest.
    """

    def __init__(self, file):
        self.index = _TableIndex(file)
        index_mtime = file.about["index_mtime"]
        self.catalog = None if index_mtime is None else \
            _TableCatalog(file, self.index, index_mtime)


def open_table(path, state):
    """Open the table made with a state.

    Args:
        path (str): The file.
        state (object): See write_table.

    Returns:
        NamesTable | None: The names; None when there is no table, it was
        made with another state or it cannot be read.
    """
    try:
        with _open_lock:
            file = _open_files.get(path)
            if file is None or file.about.get("state") != state:
                if not os.path.exists(path):
                    return None
                file = _File(path)
                _open_files[path] = file
        if file.about.get("state") != state:
            return None
        return NamesTable(file)
    except (lmdb.Error, OSError, ValueError, KeyError, AttributeError):
        return None
