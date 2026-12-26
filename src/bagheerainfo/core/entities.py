"""
Entities: the people, groups, organizations and albums of the metadata.

Every distinct name found in a person property (Author, Artist,
Composer...) is an entity until the user says otherwise: an *implicit*
entity, identified by the name_key of the name, so "Richard Wagner" as
Author and as Composer is one entity without anybody joining them. An
entity is *stored* (in the "entities" database of the tag information
store, see store.InfoStore) once the user adds something to it: an alias,
an information card, a kind, a linked tag or a Wikidata identifier.

Albums are entities too, identified by their title and their album artist,
or by their folder when the files have no album artist ("Greatest Hits"
belongs to several artists).

A value may credit several names ("Arthur C. Clarke & Gentry Lee"), split
with names.split_credits. The user can replace how a value is split (or
ignore it) with a *credit* record, stored in the "credits" database.

Classes:
    Entity: An entity, implicit or stored.
    EntityLookups: The lookups by name of an index of entities.
    EntityIndex: The stored entities and credits, with lookups by name.

Functions:
    album_key: Identity of an album.
    decode_entity, entity_of_record: Entity of a stored record.
    encode_credit, decode_credit: Credit records.
    credit_db_key, credit_key: The keys the credit records are stored by.
"""
import json
from collections import defaultdict

from .aliases import tag_name
from .log import LazyLogger
from .names import (
    clean_name, clean_names, is_ignored_name, name_key, split_credits,
    variant_keys)
from .record import Record

logger = LazyLogger(__name__)

#: Kinds of the entities of people properties ("" is not known yet).
PERSON_KINDS = ("person", "group", "organization")
ALBUM_KIND = "album"

#: Prefixes of the identifiers of implicit entities.
IMPLICIT_PERSON_PREFIX = "n:"
IMPLICIT_ALBUM_PREFIX = "a:"

# The longest key of LMDB, and what a digest used instead starts with (no
# name_key has it).
_MOST_KEY_BYTES = 511
_DIGEST_PREFIX = "\0"


def album_key(title, artist=None, folder=None):
    """Return the identity of an album.

    Args:
        title (str): The album title.
        artist (str | None): The album artist.
        folder (str | None): The folder of the files, used when there is no
            artist.

    Returns:
        str: The key; title and artist are compared with names.name_key.
    """
    if artist:
        owner = name_key(artist)
    elif folder:
        owner = "dir:" + folder
    else:
        owner = ""
    return f"{name_key(title)}\x1f{owner}"


class Entity(Record):
    """An entity, implicit or stored.

    Attributes:
        id (str): A UUID (hexadecimal) for stored entities; for implicit ones,
            IMPLICIT_PERSON_PREFIX plus the name_key of the name, or
            IMPLICIT_ALBUM_PREFIX plus the album_key.
        name (str): The name it is shown with.
        kind (str): One of PERSON_KINDS, ALBUM_KIND or "" (not known).
        real (str | None): The name marked as the real name.
        aliases (list[str]): Other names given by the user.
        imported (dict[str, list[str]]): Other names by source ("wikidata"),
            kept apart so a refresh does not replace the user's aliases.
        ids (dict[str, str]): External identifiers ("wikidata", "isfdb"...).
        info (str | None): Key of the information card (the "information"
            database, shared with the tags).
        tags (list[str]): Tags linked to the entity.
        roles (list[str] | None): Properties the entity is limited to
            (homonyms); all of them when None.
        artist (str | None): Album artist, for albums.
        folder (str | None): Folder of the files, for albums without artist.
        description (str | None): Short description (from Wikidata).
    """

    def __init__(self, id, name, kind="", real=None, aliases=None,
                 imported=None, ids=None, info=None, tags=None, roles=None,
                 artist=None, folder=None, description=None):
        self.id = id
        self.name = name
        self.kind = kind
        self.real = real
        self.aliases = [] if aliases is None else aliases
        self.imported = {} if imported is None else imported
        self.ids = {} if ids is None else ids
        self.info = info
        self.tags = [] if tags is None else tags
        self.roles = roles
        self.artist = artist
        self.folder = folder
        self.description = description

    def copy(self):
        """Return a copy that can be modified without changing this one."""
        return Entity(
            self.id, self.name, self.kind, self.real, list(self.aliases),
            {source: list(names) for source, names in self.imported.items()},
            dict(self.ids), self.info, list(self.tags),
            None if self.roles is None else list(self.roles),
            self.artist, self.folder, self.description)

    @property
    def stored(self):
        """Whether the entity is stored (not implicit)."""
        return not self.id.startswith(
            (IMPLICIT_PERSON_PREFIX, IMPLICIT_ALBUM_PREFIX))

    @property
    def is_album(self):
        """Whether the entity is an album."""
        return (self.kind == ALBUM_KIND
                or self.id.startswith(IMPLICIT_ALBUM_PREFIX))

    def only_kind(self):
        """Return whether nothing but the kind was added to the name."""
        return not (self.real or self.aliases or self.imported_names()
                    or self.ids or self.info or self.tags or self.roles
                    or self.description)

    def imported_names(self):
        """Return the imported names, without repeating one."""
        return clean_names(
            name for names in self.imported.values() for name in names)

    def names(self, imported=True):
        """Return every name of the entity, without repeating one.

        Args:
            imported (bool): Include the imported names.

        Returns:
            list[str]: Its name, the real name, the aliases and the imported
            names, in that order.
        """
        if not (self.real or self.aliases or self.imported):
            # Most of the entities: the names found in the files.
            name = clean_name(self.name)
            return [name] if name_key(name) else []
        names = [self.name, self.real or "", *self.aliases]
        if imported:
            names += self.imported_names()
        return clean_names(names)

    def remove_name(self, name):
        """Take a name from the aliases and from the imported names."""
        key = name_key(name)
        self.aliases = [alias for alias in self.aliases
                        if name_key(alias) != key]
        self.imported = {source: [other for other in names
                                  if name_key(other) != key]
                         for source, names in self.imported.items()}

    def matches_role(self, role):
        """Return whether the entity can be credited in a property."""
        return role is None or not self.roles or role in self.roles

    def to_record(self):
        """Return the stored record (JSON object) of the entity."""
        record = {"name": self.name}
        for key in ("kind", "real", "info", "artist", "folder",
                    "description"):
            value = getattr(self, key)
            if value:
                record[key] = value
        if self.aliases:
            record["aliases"] = list(self.aliases)
        imported = {source: list(names)
                    for source, names in self.imported.items() if names}
        if imported:
            record["imported"] = imported
        if self.ids:
            record["ids"] = dict(self.ids)
        if self.tags:
            record["tags"] = list(self.tags)
        if self.roles:
            record["roles"] = list(self.roles)
        return record

    def encode(self):
        """Return the stored record as UTF-8 JSON."""
        return json.dumps(self.to_record(), ensure_ascii=False).encode("utf-8")


def _strings(value):
    return [item for item in value if isinstance(item, str) and item] \
        if isinstance(value, list) else []


def _string(value):
    return value if isinstance(value, str) and value else None


def decode_entity(entity_id, value):
    """Return the entity of a stored record.

    Args:
        entity_id (str): The identifier (the key of the record).
        value (bytes): The record.

    Returns:
        Entity | None: The entity; None for an unreadable record.
    """
    try:
        record = json.loads(bytes(value).decode("utf-8"))
    except (UnicodeDecodeError, ValueError, TypeError):
        logger.warning("Ignoring an unreadable entity record %s", entity_id)
        return None
    return entity_of_record(entity_id, record) \
        if isinstance(record, dict) else None


def entity_of_record(entity_id, record):
    """Return the entity of a record (see Entity.to_record)."""
    imported = record.get("imported")
    ids = record.get("ids")
    return Entity(
        id=entity_id,
        name=clean_name(record.get("name")) or entity_id,
        kind=_string(record.get("kind")) or "",
        real=_string(record.get("real")),
        aliases=_strings(record.get("aliases")),
        imported={source: _strings(names)
                  for source, names in imported.items()}
        if isinstance(imported, dict) else {},
        ids={key: value for key, value in ids.items()
             if isinstance(value, str) and value}
        if isinstance(ids, dict) else {},
        info=_string(record.get("info")),
        tags=_strings(record.get("tags")),
        roles=_strings(record.get("roles")) or None,
        artist=_string(record.get("artist")),
        folder=_string(record.get("folder")),
        description=_string(record.get("description")),
    )


def credit_db_key(key):
    """Return the database key of the credit record of a value.

    LMDB takes keys of up to 511 bytes, and a value may credit an orchestra:
    a longer key is replaced by its digest.

    Args:
        key (str): The name_key of the value.

    Returns:
        bytes: The key.
    """
    data = key.encode("utf-8")
    if len(data) <= _MOST_KEY_BYTES:
        return data
    from hashlib import blake2b  # Slow to load, as in names_table.
    digest = blake2b(data, digest_size=32).hexdigest()
    return (_DIGEST_PREFIX + digest).encode("ascii")


def credit_key(db_key, record):
    """Return the name_key that a credit record is stored by.

    Args:
        db_key (bytes): Its database key (see credit_db_key).
        record (tuple[str, list[str]]): The value and the names.

    Returns:
        str: The key of the record. When it is not the one of its value, the
        record is stored under a wrong key.
    """
    key = name_key(record[0])
    if credit_db_key(key) == db_key:
        return key
    return db_key.decode("utf-8", "replace")


def encode_credit(value, names):
    """Return the credit record of a value.

    Args:
        value (str): The value, as found in the files.
        names (list[str]): The names it credits; empty to ignore the value.

    Returns:
        bytes: UTF-8 JSON ``{"value": ..., "names": [...]}``.
    """
    return json.dumps({"value": value, "names": list(names)},
                      ensure_ascii=False).encode("utf-8")


def decode_credit(value):
    """Return the value and the names of a credit record, or None."""
    try:
        record = json.loads(bytes(value).decode("utf-8"))
        return str(record["value"]), _strings(record.get("names"))
    except (UnicodeDecodeError, ValueError, TypeError, KeyError):
        logger.warning("Ignoring an unreadable credit record")
        return None


def implicit_person(name):
    """Return the implicit entity of a name."""
    text = clean_name(name)
    return Entity(id=IMPLICIT_PERSON_PREFIX + name_key(text), name=text)


def implicit_album(title, artist=None, folder=None):
    """Return the implicit entity of an album."""
    return Entity(id=IMPLICIT_ALBUM_PREFIX + album_key(title, artist, folder),
                  name=clean_name(title), kind=ALBUM_KIND,
                  artist=artist or None, folder=None if artist else folder)


class EntityLookups:
    """The entities of the names, whatever keeps them: this process (see
    EntityIndex) or a file (see names_table).

    Attributes:
        _entities: The stored entities by identifier.
        _by_name: name_key of a name to the identifiers of its entities.
        _by_variant: Loose form of a name to the identifiers.
        _by_tag: Tag to the identifiers of the entities linked to it.
        _credits: name_key of a value to its credit record.
    """

    def credit_record(self, value):
        """Return the names a credit record gives a value, or None."""
        record = self._credits.get(name_key(value))
        return None if record is None else list(record[1])

    def credited_names(self, value, role):
        """Return the names credited by a value of a property.

        A credit record replaces the default split (names.split_credits);
        names that credit nobody ("AA. VV.") are left out.

        Args:
            value (object): The value, as found in the files.
            role (str): The property.

        Returns:
            list[str]: The names; empty when the value is ignored.
        """
        record = self.credit_record(str(value))
        if record is not None:
            return record
        return [name for name in split_credits(value, role)
                if not is_ignored_name(name)]

    def stored_for_name(self, name, role=None):
        """Return the stored entities having a name, sorted by name."""
        found = (self._entities[entity_id]
                 for entity_id in self._by_name.get(name_key(name), ()))
        return sorted((entity for entity in found
                       if entity.matches_role(role)),
                      key=lambda entity: entity.name.casefold())

    def stored_for_variant(self, name, role=None):
        """Return the stored entities sharing a loose form with a name."""
        ids = set()
        for key in variant_keys(name):
            ids.update(self._by_variant.get(key, ()))
        found = (self._entities[entity_id] for entity_id in ids)
        return sorted((entity for entity in found
                       if entity.matches_role(role)),
                      key=lambda entity: entity.name.casefold())

    def resolve_name(self, name, role=None):
        """Return the entities a credited name stands for.

        Args:
            name (str): One name (see credited_names).
            role (str | None): The property it was found in.

        Returns:
            list[Entity]: The stored entities with that name, or its
            implicit entity.
        """
        return self.stored_for_name(name, role) or [implicit_person(name)]

    def resolve_value(self, value, role):
        """Return the names credited by a value and their entities.

        Returns:
            list[tuple[str, Entity]]: Each credited name with each of its
            entities.
        """
        return [(name, entity)
                for name in self.credited_names(value, role)
                for entity in self.resolve_name(name, role)]

    def entities_for_tag(self, tag):
        """Return the stored entities linked to a tag."""
        return sorted((self._entities[entity_id]
                       for entity_id in self._by_tag.get(tag, ())),
                      key=lambda entity: entity.name.casefold())

    def person_names(self, entity):
        """Return the names of an entity plus those of its linked tags."""
        raise NotImplementedError


class EntityIndex(EntityLookups):
    """The stored entities and credits, with lookups by name.

    Names are compared with names.name_key. A name may belong to several
    entities (two people called "John Williams"); entities limited to some
    properties (Entity.roles) only answer for them. The names of the tags
    linked to an entity (their last level and their aliases) are names of
    the entity too.
    """

    def __init__(self, entities=(), credits=None, alias_index=None):
        """Build the index.

        Args:
            entities (Iterable[Entity]): The stored entities.
            credits (Mapping[str, tuple[str, list[str]]] | None): name_key of
                a value to the value and the names it credits.
            alias_index (aliases.AliasIndex | None): Aliases of the tags, for
                the names of the linked tags.
        """
        self._entities = {}
        self._by_name = defaultdict(set)
        self._by_variant = defaultdict(set)
        self._albums = defaultdict(set)
        self._by_tag = defaultdict(set)
        self._credits = dict(credits or {})
        self._alias_index = alias_index
        for entity in entities:
            self._entities[entity.id] = entity
            if entity.is_album:
                for name in entity.names():
                    self._albums[album_key(
                        name, entity.artist, entity.folder)].add(entity.id)
                continue
            for name in self.person_names(entity):
                self._by_name[name_key(name)].add(entity.id)
                for key in variant_keys(name):
                    self._by_variant[key].add(entity.id)
            for tag in entity.tags:
                self._by_tag[tag].add(entity.id)

    def person_names(self, entity):
        """Return the names of an entity plus those of its linked tags.

        The names of a tag are its last level and its aliases.
        """
        names = entity.names()
        if not entity.tags:
            return names
        for tag in entity.tags:
            names.append(tag_name(tag))
            if self._alias_index:
                names.extend(self._alias_index.aliases(tag))
        return clean_names(names)

    def __len__(self):
        return len(self._entities)

    def entities(self):
        """Return the stored entities."""
        return list(self._entities.values())

    def get(self, entity_id):
        """Return a stored entity, or None."""
        return self._entities.get(entity_id)

    def credits(self):
        """Return the credit records: name_key to (value, names)."""
        return dict(self._credits)

    def linked_tags(self):
        """Return every linked tag with its entities' identifiers."""
        return {tag: set(ids) for tag, ids in self._by_tag.items()}

    def shared_names(self):
        """Return the names of several entities: name_key to identifiers."""
        return {key: set(ids) for key, ids in self._by_name.items()
                if len(ids) > 1}

    def shared_albums(self):
        """Return the keys of several albums: album_key to identifiers."""
        return {key: set(ids) for key, ids in self._albums.items()
                if len(ids) > 1}

    def resolve_album(self, title, artist=None, folder=None):
        """Return the stored album with a title and owner, or its implicit one."""
        ids = self._albums.get(album_key(title, artist, folder), ())
        found = sorted((self._entities[entity_id] for entity_id in ids),
                       key=lambda entity: entity.name.casefold())
        return found[0] if found else implicit_album(title, artist, folder)

    def albums_for_title(self, title):
        """Return the stored albums with a title, whatever their owner."""
        prefix = name_key(title) + "\x1f"
        ids = {entity_id for key, entity_ids in self._albums.items()
               if key.startswith(prefix) for entity_id in entity_ids}
        return sorted((self._entities[entity_id] for entity_id in ids),
                      key=lambda entity: entity.name.casefold())
