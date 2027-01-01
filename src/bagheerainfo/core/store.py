"""LMDB storage for tag information, aliases, entities and templates.

Besides the Markdown information of the tags, the store keeps:

* the aliases of each tag (other names of what it stands for) and the name
  marked as its real name, in the format of aliases.encode_aliases. They are
  kept by tag, not by information document: a document can be shared by
  different tags (see associate);
* the entities found in the metadata of the files (people, groups, albums;
  see entities) that the user gave something to, and the credit records
  that replace how a value is split into names;
* a change counter, raised by every write: the applications keep indexes in
  memory (aliases, entities) and rebuild them when another process changed
  the store.

Every application of the suite reads and writes the same store; in one
process it is opened once (see get_store), since LMDB does not allow
opening an environment twice in a process.
"""

import contextlib
import logging
import os
import threading
import uuid

import lmdb

from .aliases import (
    ALIASES_DB_NAME, AliasIndex, clean_aliases, decode_aliases, encode_aliases,
    normalize_name, resolve_real_name, tag_name)
from .entities import (
    Entity, credit_db_key, credit_key, decode_credit, decode_entity,
    encode_credit)
from .names import clean_name, clean_names, name_key
from .paths import tag_info_path
from .sharednames import share_names, with_tag_names, without_imported
from .store_lock import STORE_LOCK

logger = logging.getLogger(__name__)

#: The store opened when no other path is given (it follows
#: BAGHEERA_DATA_DIR, see paths).
TAG_INFO_DB_PATH = tag_info_path()

_TEMPLATES_DB = b"templates"
_INFORMATION_DB = b"information"
_TAGS_DB = b"tags"
_META_DB = b"meta"
_ENTITIES_DB = b"entities"
_CREDITS_DB = b"credits"
_GENERATION_KEY = b"generation"
_MIGRATION_FILE_PREFIX = b"migration:legacy_file:"
_MIGRATION_TEMPLATE_MARKER = b"migration:legacy_template_v1"
_MIGRATION_SHARED_NAMES = b"migration:shared_names"
_MAP_SIZE = 256 * 1024 * 1024
_MAX_DBS = 8
_STORES = {}

# Separator between two documents joined by merge_tag.
_MERGED_DOCUMENTS_SEPARATOR = "\n\n---\n\n"

# Marks "keep the stored real name" in set_aliases.
_KEEP = object()


class EntitiesChangedError(ValueError):
    """The records an action changed have been changed again since."""


class TagInformationConflict(ValueError):
    """Two tags being merged have different information documents.

    Attributes:
        source (str): The tag that becomes an alias.
        destination (str): The tag it is merged into.
    """

    def __init__(self, source, destination):
        super().__init__(f"{source} and {destination} have different information")
        self.source = source
        self.destination = destination


def entity_changes(before, after):
    """Return what differs between two snapshots of the entities.

    Args:
        before (dict): See TagInformationStore.snapshot_entities.
        after (dict): A later one.

    Returns:
        dict[str, dict[bytes, tuple]]: The records changed in each database,
        by their key: the old and the new one, None where there was none.
        Empty when nothing changed.
    """
    changes = {}
    for name, old in before.items():
        new = after[name]
        changed = {key: (old.get(key), new.get(key))
                   for key in old.keys() | new.keys()
                   if old.get(key) != new.get(key)}
        if changed:
            changes[name] = changed
    return changes


class _Batch(threading.local):
    """The transaction of the batch of writes of each thread, if any."""

    txn = None


class TagInformationStore:
    """Store tag information, aliases, entities and templates in LMDB."""

    def __init__(self, path=None):
        self.path = os.path.abspath(path or TAG_INFO_DB_PATH)
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.env = lmdb.open(
            self.path,
            map_size=_MAP_SIZE,
            max_dbs=_MAX_DBS,
            readonly=False,
            create=True,
        )
        self.templates_db = self.env.open_db(_TEMPLATES_DB, create=True)
        self.information_db = self.env.open_db(_INFORMATION_DB, create=True)
        self.tags_db = self.env.open_db(_TAGS_DB, create=True)
        self.aliases_db = self.env.open_db(ALIASES_DB_NAME, create=True)
        self.meta_db = self.env.open_db(_META_DB, create=True)
        self.entities_db = self.env.open_db(_ENTITIES_DB, create=True)
        self.credits_db = self.env.open_db(_CREDITS_DB, create=True)
        # Indexes built from the store, with the change counter they were
        # built at (see generation).
        self._alias_index_cache = None
        self._entities_cache = None
        self._batch = _Batch()
        try:
            self._share_names_once()
        except lmdb.Error:  # A full disk: what is stored can be read.
            logger.warning("Could not share the names of the linked tags",
                           exc_info=True)

    @contextlib.contextmanager
    def batch(self):
        """Make several writes one: all of them are kept, or none.

        What this thread writes and reads until the end goes through a
        single transaction. An error undoes everything, not only the write
        that failed. The other processes wait to write meanwhile, so nothing
        should be asked to the user inside.
        """
        if self._batch.txn is not None:
            yield
            return
        with self.env.begin(write=True) as txn:
            self._batch.txn = txn
            try:
                yield
            finally:
                self._batch.txn = None

    @contextlib.contextmanager
    def _read(self, db=None):
        """Open a transaction to read what is stored, batch included."""
        with self.env.begin(db=db, parent=self._batch.txn,
                            write=self._batch.txn is not None) as txn:
            yield txn

    @contextlib.contextmanager
    def _write(self, db=None):
        """Open a write transaction that raises the change counter.

        The counter is raised in the same transaction, so it changes only
        when the transaction is committed.
        """
        with self.env.begin(write=True, db=db,
                            parent=self._batch.txn) as txn:
            yield txn
            self._raise_generation_locked(txn)

    def _raise_generation_locked(self, txn):
        value = txn.get(_GENERATION_KEY, db=self.meta_db)
        txn.put(_GENERATION_KEY, str(int(value or 0) + 1).encode(),
                db=self.meta_db)

    def generation(self):
        """Return the change counter of the store.

        Every committed write raises it, whichever process made it.
        """
        with self._read(db=self.meta_db) as txn:
            value = txn.get(_GENERATION_KEY)
        return int(value or 0)

    @staticmethod
    def _encode(value):
        return value.encode("utf-8")

    @staticmethod
    def _decode(value):
        return value.decode("utf-8") if value is not None else None

    def get_info_key(self, tag):
        with self._read(db=self.tags_db) as txn:
            return self._decode(txn.get(self._encode(tag)))

    def get_info(self, tag):
        with self._read() as txn:
            info_key = txn.get(self._encode(tag), db=self.tags_db)
            if info_key is None:
                return None
            return self._decode(txn.get(info_key, db=self.information_db))

    def has_info(self, tag):
        return self.get_info_key(tag) is not None

    def documented_tags(self):
        """Return the set of tags for which has_info() is true, in one read."""
        with self._read(db=self.tags_db) as txn:
            return {self._decode(bytes(key))
                    for key in txn.cursor().iternext(keys=True, values=False)}

    def save_info(self, tag, markdown):
        tag_key = self._encode(tag)
        with self._write() as txn:
            info_key = txn.get(tag_key, db=self.tags_db)
            if info_key is None:
                info_key = self._encode(str(uuid.uuid4()))
                txn.put(tag_key, info_key, db=self.tags_db, overwrite=False)
                self._share_with_entities_locked(txn, tag, info_key)
            txn.put(info_key, self._encode(markdown), db=self.information_db)
        return self._decode(info_key)

    def delete_tag(self, tag):
        tag_key = self._encode(tag)
        with self._write() as txn:
            info_key = txn.get(tag_key, db=self.tags_db)
            if info_key is None:
                return False
            txn.delete(tag_key, db=self.tags_db)
            self._drop_orphan_information_locked(txn, info_key)
            return True

    def associate(self, tag, source_tag):
        tag_key = self._encode(tag)
        source_key = self._encode(source_tag)
        with self._write() as txn:
            new_info_key = txn.get(source_key, db=self.tags_db)
            if new_info_key is None:
                raise KeyError(source_tag)
            old_info_key = txn.get(tag_key, db=self.tags_db)
            if old_info_key == new_info_key:
                return False
            txn.put(tag_key, new_info_key, db=self.tags_db)
            self._share_with_entities_locked(txn, tag, new_info_key,
                                             old_info_key)
            if old_info_key is not None:
                self._drop_orphan_information_locked(txn, old_info_key)
            return True

    @staticmethod
    def _under(key, prefix, include_self=True):
        """Return whether a raw tag key is a prefix tag or one below it."""
        return (include_self and key == prefix) or key.startswith(prefix + b"/")

    def _check_rename(self, old_tag, new_tag):
        old_prefix = self._encode(old_tag)
        new_prefix = self._encode(new_tag)
        if (new_prefix == old_prefix
                or new_prefix.startswith(old_prefix + b"/")
                or old_prefix.startswith(new_prefix + b"/")):
            raise ValueError("A tag cannot be renamed into its own path")
        return old_prefix, new_prefix

    def _rename_information_locked(self, txn, old_prefix, new_prefix,
                                   include_self=True):
        """Move the information associations of a tag and its descendants.

        Raises:
            ValueError: When a moved tag would replace the information of an
                existing tag.
        """
        moves = [
            (key, new_prefix + key[len(old_prefix):], value)
            for key, value in txn.cursor(self.tags_db)
            if self._under(key, old_prefix, include_self)
        ]
        old_keys = {key for key, _, _ in moves}
        for _, destination, _ in moves:
            if destination not in old_keys and txn.get(
                destination, db=self.tags_db
            ) is not None:
                raise ValueError(
                    f"Tag information already exists for "
                    f"{self._decode(destination)}"
                )
        for source, _, _ in moves:
            txn.delete(source, db=self.tags_db)
        for _, destination, value in moves:
            txn.put(destination, value, db=self.tags_db)
        return len(moves)

    def _rename_aliases_locked(self, txn, old_tag, new_tag, keep_old_name,
                               include_self=True):
        """Move the aliases of a tag and its descendants to their new tags.

        The aliases of a destination that already has some are joined. The
        real name follows the renamed tag: when it was the old name and the
        old name is not kept as an alias, the new name becomes the real one.
        """
        old_prefix = self._encode(old_tag)
        entries = {
            bytes(key): decode_aliases(value)
            for key, value in txn.cursor(self.aliases_db)
            if self._under(key, old_prefix, include_self)
        }
        if keep_old_name and include_self and old_prefix not in entries:
            entries[old_prefix] = ([], None)
        for key in entries:
            txn.delete(key, db=self.aliases_db)
        for key, (aliases, real_name) in entries.items():
            destination = new_tag + self._decode(key)[len(old_tag):]
            if key == old_prefix:
                old_name = tag_name(old_tag)
                if keep_old_name:
                    aliases = [*aliases, old_name]
                elif normalize_name(real_name) == normalize_name(old_name):
                    real_name = tag_name(new_tag)
            self._merge_aliases_locked(txn, destination, aliases, real_name)

    def _merge_aliases_locked(self, txn, tag, aliases, real_name):
        """Join aliases and a real name into those already stored for a tag.

        The stored real name wins over the given one.
        """
        key = self._encode(tag)
        stored_aliases, stored_real = decode_aliases(
            txn.get(key, db=self.aliases_db))
        merged = clean_aliases(tag, [*stored_aliases, *aliases])
        real = resolve_real_name(tag, merged, stored_real) or \
            resolve_real_name(tag, merged, real_name)
        self._put_aliases_locked(txn, tag, merged, real)

    def _aliases_locked(self, txn, tag):
        """Return the aliases and the real name stored for a tag."""
        return decode_aliases(txn.get(self._encode(tag), db=self.aliases_db))

    def _put_aliases_locked(self, txn, tag, aliases, real_name):
        key = self._encode(tag)
        if aliases or real_name:
            txn.put(key, encode_aliases(aliases, real_name), db=self.aliases_db)
        else:
            txn.delete(key, db=self.aliases_db)

    def rename_tag_prefix(self, old_tag, new_tag, keep_old_name=False):
        """Rename a tag and its descendants in the information and aliases.

        The people linked to them take the names that change.

        Args:
            old_tag (str): The tag renamed.
            new_tag (str): Its new name.
            keep_old_name (bool): Keep the old name of the renamed tag as one
                of its aliases.

        Returns:
            int: Number of renamed information associations.

        Raises:
            ValueError: When the tag would be renamed into its own path, or
                a renamed tag would replace the information of another tag.
        """
        old_prefix, new_prefix = self._check_rename(old_tag, new_tag)
        with self._write() as txn:
            renamed = self._rename_information_locked(txn, old_prefix,
                                                      new_prefix)
            before = self._aliases_locked(txn, old_tag)
            self._rename_aliases_locked(txn, old_tag, new_tag, keep_old_name)
            self._rename_linked_tags_locked(txn, old_tag, new_tag)
            self._share_renamed_names_locked(txn, new_tag, before)
        return renamed

    def _information_referenced_locked(self, txn, info_key):
        """Return whether a tag or an entity refers to a document."""
        if any(value == info_key for _, value in txn.cursor(self.tags_db)):
            return True
        text = self._decode(bytes(info_key))
        for key, value in txn.cursor(self.entities_db):
            entity = decode_entity(self._decode(bytes(key)), value)
            if entity is not None and entity.info == text:
                return True
        return False

    def _drop_orphan_information_locked(self, txn, info_key):
        """Delete an information document no tag nor entity refers to."""
        if not self._information_referenced_locked(txn, info_key):
            txn.delete(info_key, db=self.information_db)

    def merge_tag(self, source, destination, information=None,
                  keep_source_name=True):
        """Merge a tag into another one, whose alias its name becomes.

        The information documents follow these rules: when both tags share
        the same document, or only the destination has one, the source's
        association is removed; when only the source has one, it moves to
        the destination; when they have different documents, ``information``
        decides. The aliases of both tags are joined, plus the source's own
        name; the destination's real name wins, unless it is linked to a
        person with another one. The descendants of the source are renamed
        below the destination.

        Args:
            source (str): The tag that becomes an alias.
            destination (str): The tag it is merged into.
            information (str | None): For different documents,
                ``"destination"`` keeps the destination's, ``"source"``
                keeps the source's and ``"join"`` appends the source's to
                the destination's.
            keep_source_name (bool): Add the source's name to the aliases.

        Raises:
            TagInformationConflict: When the tags have different documents
                and ``information`` is None.
            ValueError: When a tag would be merged into its own path, a
                descendant would replace the information of another tag, or
                ``information`` is not valid.
        """
        if information not in (None, "destination", "source", "join"):
            raise ValueError(f"Unknown information choice {information!r}")
        source_key, destination_key = self._check_rename(source, destination)
        with self._write() as txn:
            source_info = txn.get(source_key, db=self.tags_db)
            destination_info = txn.get(destination_key, db=self.tags_db)
            if source_info is not None:
                if destination_info is None:
                    txn.put(destination_key, source_info, db=self.tags_db)
                elif destination_info != source_info:
                    if information is None:
                        raise TagInformationConflict(source, destination)
                    if information == "source":
                        txn.put(destination_key, source_info,
                                db=self.tags_db)
                        destination_info, source_info = source_info, \
                            destination_info
                    elif information == "join":
                        text = self._decode(txn.get(
                            destination_info, db=self.information_db)) or ""
                        extra = self._decode(txn.get(
                            source_info, db=self.information_db)) or ""
                        joined = _MERGED_DOCUMENTS_SEPARATOR.join(
                            part for part in (text, extra) if part)
                        txn.put(destination_info, self._encode(joined),
                                db=self.information_db)
                txn.delete(source_key, db=self.tags_db)
                if source_info != destination_info:
                    self._drop_orphan_information_locked(txn, source_info)
            self._rename_information_locked(txn, source_key, destination_key,
                                            include_self=False)

            source_aliases, source_real = decode_aliases(
                txn.get(source_key, db=self.aliases_db))
            txn.delete(source_key, db=self.aliases_db)
            if keep_source_name:
                source_aliases.append(tag_name(source))
            before = self._aliases_locked(txn, destination)
            self._merge_aliases_locked(txn, destination, source_aliases,
                                       source_real)
            self._rename_aliases_locked(txn, source, destination,
                                        keep_old_name=False,
                                        include_self=False)
            self._rename_linked_tags_locked(txn, source, destination)
            self._share_renamed_names_locked(txn, destination, before)

    def get_aliases(self, tag):
        """Return the aliases of a tag, in their order."""
        with self._read(db=self.aliases_db) as txn:
            return decode_aliases(txn.get(self._encode(tag)))[0]

    def get_real_name(self, tag):
        """Return the name marked as the real name of a tag, or ``None``."""
        with self._read(db=self.aliases_db) as txn:
            return decode_aliases(txn.get(self._encode(tag)))[1]

    def set_aliases(self, tag, aliases, real_name=_KEEP, known=None):
        """Store the aliases of a tag and, optionally, its real name.

        The aliases are tidied (see alias_tools.clean_aliases). When the real
        name is not given, the stored one is kept while it is still one of
        the names of the tag; deleting the alias marked as the real name
        clears the mark. The person linked to the tag gets the same changes
        (see sharednames).

        Args:
            tag (str): The full tag.
            aliases (Iterable[str]): Its aliases, in order.
            real_name (str | None): The tag's own name or one of the
                aliases; ``None`` clears the mark.
            known (tuple[list[str], str | None] | None): The aliases and the
                real name when the editing began: what was changed elsewhere
                meanwhile stays as stored. None replaces what is stored.

        Returns:
            list[str]: The stored aliases.

        Raises:
            AliasError: When an alias contains a separator.
            ValueError: When ``real_name`` is not one of the names of the tag.
        """
        aliases = clean_aliases(tag, aliases)
        with self._write() as txn:
            before = self._aliases_locked(txn, tag)
            if real_name is not _KEEP and real_name and \
                    resolve_real_name(tag, aliases, real_name) is None:
                raise ValueError(
                    f"{real_name!r} is not one of the names of {tag}")
            if known is not None:
                aliases = clean_aliases(tag, self._edited_names(
                    aliases, known[0], before[0], normalize_name))
                if real_name == known[1]:
                    real_name = _KEEP
            real = resolve_real_name(
                tag, aliases, before[1] if real_name is _KEEP else real_name)
            self._put_aliases_locked(txn, tag, aliases, real)
            self._share_tag_names_locked(txn, tag, before)
            return self._aliases_locked(txn, tag)[0]

    @staticmethod
    def _edited_names(names, known, stored, key):
        """Return the names edited by the user, on what is stored now.

        Args:
            names (Iterable[str]): The names now, for the user.
            known (Iterable[str]): Those there were when the editing began.
            stored (Iterable[str]): Those stored: the ones added or removed
                elsewhere meanwhile stay so.
            key (Callable[[str], str]): The form that the names are compared
                with.
        """
        known = set(map(key, known))
        removed = known - set(map(key, stored))
        return [*(name for name in names if key(name) not in removed),
                *(name for name in stored if key(name) not in known)]

    def set_real_name(self, tag, name):
        """Mark one of the names of a tag as its real name.

        Args:
            tag (str): The full tag.
            name (str | None): The tag's own name or one of its aliases;
                ``None`` clears the mark.

        Raises:
            ValueError: When ``name`` is not one of the names of the tag.
        """
        self.set_aliases(tag, self.get_aliases(tag), real_name=name)

    def delete_aliases(self, tag):
        """Delete the aliases and the real name of a tag.

        The person linked to the tag loses them too.
        """
        with self._write() as txn:
            before = self._aliases_locked(txn, tag)
            deleted = txn.delete(self._encode(tag), db=self.aliases_db)
            self._share_tag_names_locked(txn, tag, before)
        return deleted

    def all_aliases(self):
        """Return the aliases and real name of every tag that has them.

        Returns:
            dict[str, tuple[list[str], str | None]]: Tag to its aliases and
            real name.
        """
        with self._read(db=self.aliases_db) as txn:
            return {self._decode(bytes(key)): decode_aliases(value)
                    for key, value in txn.cursor()}

    def alias_index(self):
        """Return an AliasIndex with the aliases of every tag.

        The index is kept until the store changes, in this process or in
        another one (see generation): the tag tree and the region tree ask
        for it on every refresh (up to once a second while regions are
        read). An AliasIndex is never modified, so it is shared.
        """
        generation = self.generation()
        cached = self._alias_index_cache
        if cached is not None and cached[0] == generation:
            return cached[1]
        index = AliasIndex(self.all_aliases())
        if self._batch.txn is None:  # It may still be undone.
            self._alias_index_cache = (generation, index)
        return index

    def templates(self):
        with self._read(db=self.templates_db) as txn:
            return sorted(
                self._decode(key)
                for key, _ in txn.cursor()
            )

    def get_template(self, name):
        with self._read(db=self.templates_db) as txn:
            return self._decode(txn.get(self._encode(name)))

    def save_template(self, name, markdown):
        if not name.strip():
            raise ValueError("Template name cannot be empty")
        with self._write(db=self.templates_db) as txn:
            txn.put(self._encode(name.strip()), self._encode(markdown))

    def delete_template(self, name):
        with self._write(db=self.templates_db) as txn:
            return txn.delete(self._encode(name))

    def tags_with_info(self, filter_text=""):
        """Return the tags with information whose name or an alias matches.

        Args:
            filter_text (str): Text looked for in the tag (ignoring case) or
                in its aliases (see alias_tools.normalize_name).

        Returns:
            list[str]: The matching tags.
        """
        needle = filter_text.casefold()
        aliases = self.alias_index() if needle else AliasIndex()
        with self._read() as txn:
            result = []
            cursor = txn.cursor(self.tags_db)
            for tag_key, info_key in cursor:
                if txn.get(info_key, db=self.information_db) is None:
                    continue
                tag = self._decode(tag_key)
                if needle in tag.casefold() or \
                        aliases.matching_aliases(tag, filter_text):
                    result.append(tag)
            return result

    # --- Entities -------------------------------------------------------

    def _share_with_tags_locked(self, txn, entity, replaced=None):
        """Give the card of an entity to its linked tags.

        Only the tags without a card, or with the replaced one, take it: a
        different card of a tag is kept.

        Args:
            txn (lmdb.Transaction): The write transaction.
            entity (Entity): The entity.
            replaced (str | None): The document the card takes the place of.
        """
        if not entity.info:
            return
        info_key = self._encode(entity.info)
        replaced_key = self._encode(replaced) if replaced else None
        for tag in entity.tags:
            tag_key = self._encode(tag)
            current = txn.get(tag_key, db=self.tags_db)
            if current is None or current == replaced_key:
                txn.put(tag_key, info_key, db=self.tags_db)

    def _share_with_entities_locked(self, txn, tag, info_key,
                                    replaced_key=None):
        """Give the card of a tag to the entities it is linked to.

        Only the entities without a card, or with the replaced one, take it.

        Args:
            txn (lmdb.Transaction): The write transaction.
            tag (str): The full tag.
            info_key (bytes): The document of the tag.
            replaced_key (bytes | None): The document it takes the place of.
        """
        info = self._decode(bytes(info_key))
        replaced = self._decode(bytes(replaced_key)) if replaced_key else None
        for key, value in list(txn.cursor(self.entities_db)):
            entity = decode_entity(self._decode(bytes(key)), value)
            if entity is None or tag not in entity.tags:
                continue
            if not entity.info or entity.info == replaced:
                entity.info = info
                txn.put(bytes(key), entity.encode(), db=self.entities_db)

    def _tag_owners_locked(self, txn):
        """Return the entities linked to each tag, by the tag.

        The tags of an album are not names of anybody.
        """
        owners = {}
        for key, value in txn.cursor(self.entities_db):
            # Few entities have tags: the others are not decoded.
            if b'"tags"' not in value:
                continue
            entity = decode_entity(self._decode(bytes(key)), value)
            if entity is None or entity.is_album:
                continue
            for tag in entity.tags:
                owners.setdefault(tag, []).append(entity)
        return owners

    def _share_names_locked(self, txn, entity, old, owners=None):
        """Share the names of an entity with its tags (see sharednames).

        A tag linked to several people shares nothing: it would give the
        names of one to the others.

        Args:
            txn (lmdb.Transaction): The write transaction.
            entity (Entity): The entity, which the caller stores afterwards.
            old (Entity | None): The entity as it is stored (see
                sharednames.share_names).
            owners (dict[str, list[Entity]] | None): See _tag_owners_locked;
                they are read when they are needed and not given.

        Returns:
            Entity: The entity to store.
        """
        if not entity.tags or entity.is_album:
            return entity
        longest = self.env.max_key_size()
        records = {tag: self._aliases_locked(txn, tag) for tag in entity.tags
                   if len(self._encode(tag)) <= longest}
        shared, changed = share_names(entity, old, records)
        if shared == entity and changed == records:
            return entity
        if owners is None:
            owners = self._tag_owners_locked(txn)
        own = {tag: record for tag, record in records.items()
               if all(owner.id == entity.id for owner in owners.get(tag, ()))}
        if len(own) < len(records):
            shared, changed = share_names(entity, old, own)
        for tag, record in changed.items():
            if record != own[tag]:
                self._put_aliases_locked(txn, tag, *record)
        return self._cleaned_entity(shared)

    def _withdraw_imported_locked(self, txn, entity, tags):
        """Take the names that an entity imported from some of its tags.

        For the tags that stop being linked: what was imported is about the
        entity, and the user did not write it.
        """
        if entity.is_album or not entity.imported_names():
            return
        for tag in tags:
            if len(self._encode(tag)) > self.env.max_key_size():
                continue
            record = self._aliases_locked(txn, tag)
            kept = without_imported(entity, tag, record)
            if kept != record:
                self._put_aliases_locked(txn, tag, *kept)

    def _share_tag_names_locked(self, txn, tag, before, owners=None):
        """Give the person linked to a tag what changed in its names.

        Args:
            txn (lmdb.Transaction): The write transaction.
            tag (str): The full tag.
            before (tuple[list[str], str | None]): The aliases and the real
                name it had.
            owners (dict[str, list[Entity]] | None): See _tag_owners_locked.
        """
        if owners is None:
            owners = self._tag_owners_locked(txn)
        linked = owners.get(tag, ())
        if len(linked) != 1:
            return
        # Another of their tags may have just changed the person.
        entity = self._stored_locked(txn, linked[0])
        self._put_entity_locked(txn, with_tag_names(
            entity, tag, before, self._aliases_locked(txn, tag)))

    def _share_renamed_names_locked(self, txn, new_tag, before):
        """Share the names of a renamed tag and of its descendants.

        Args:
            txn (lmdb.Transaction): The write transaction.
            new_tag (str): The tag they have been moved to.
            before (tuple[list[str], str | None]): The aliases and the real
                name of the tag before.
        """
        owners = self._tag_owners_locked(txn)
        for tag in owners:
            if tag == new_tag:
                self._share_tag_names_locked(txn, tag, before, owners)
            elif tag.startswith(new_tag + "/"):
                self._share_tag_names_locked(
                    txn, tag, self._aliases_locked(txn, tag), owners)

    def _share_all_names_locked(self, txn, just_linked):
        owners = self._tag_owners_locked(txn)
        changed = False
        for entity in {entity.id: entity for linked in owners.values()
                       for entity in linked}.values():
            before = {tag: self._aliases_locked(txn, tag)
                      for tag in entity.tags
                      if len(self._encode(tag)) <= self.env.max_key_size()}
            shared = self._share_names_locked(
                txn, entity, None if just_linked else entity, owners)
            if shared != entity:
                txn.put(self._encode(shared.id), shared.encode(),
                        db=self.entities_db)
            changed = changed or shared != entity or any(
                self._aliases_locked(txn, tag) != record
                for tag, record in before.items())
        return changed

    def share_all_names(self):
        """Join the names of the linked tags and people.

        For those written on their own, as a backup has them (see
        save_entity and put_tag): nothing is removed from either.
        """
        with self._write() as txn:
            self._share_all_names_locked(txn, just_linked=False)

    def _share_names_once(self):
        """Share the names of what was linked before the links did it.

        Only the first time: afterwards every change is shared when made.
        """
        with self.env.begin() as txn:
            if txn.get(_MIGRATION_SHARED_NAMES) is not None:
                return
        with self.env.begin(write=True) as txn:
            if txn.get(_MIGRATION_SHARED_NAMES) is not None:
                return  # Another application has just done it.
            if self._share_all_names_locked(txn, just_linked=True):
                self._raise_generation_locked(txn)
            txn.put(_MIGRATION_SHARED_NAMES, b"1")

    def _rename_linked_tags_locked(self, txn, old_tag, new_tag):
        """Rename the tags linked to entities when a tag is renamed."""
        prefix = old_tag + "/"
        for key, value in list(txn.cursor(self.entities_db)):
            entity = decode_entity(self._decode(bytes(key)), value)
            if entity is None or not entity.tags:
                continue
            tags = [new_tag + tag[len(old_tag):]
                    if tag == old_tag or tag.startswith(prefix) else tag
                    for tag in entity.tags]
            if tags != entity.tags:
                entity.tags = list(dict.fromkeys(tags))
                txn.put(bytes(key), entity.encode(), db=self.entities_db)

    def _read_entities(self):
        with self._read() as txn:
            entities = []
            for key, value in txn.cursor(self.entities_db):
                entity = decode_entity(self._decode(bytes(key)), value)
                if entity is not None:
                    entities.append(entity)
            credits = {}
            for key, value in txn.cursor(self.credits_db):
                record = decode_credit(value)
                if record is not None:
                    credits[credit_key(bytes(key), record)] = record
        return entities, credits

    def entity_records(self):
        """Return the stored entities and credit records.

        They are read again only when the store has changed (see
        generation); the lists are shared, so callers must not modify them.

        Returns:
            tuple[list[Entity], dict[str, tuple[str, list[str]]]]: The
            entities, and the credit records by the name_key of their value.
        """
        generation = self.generation()
        cached = self._entities_cache
        if cached is not None and cached[0] == generation:
            return cached[1], cached[2]
        entities, credits = self._read_entities()
        if self._batch.txn is None:  # It may still be undone.
            self._entities_cache = (generation, entities, credits)
        return entities, credits

    def check_records(self):
        """Return the state of the records, to look for damaged ones.

        The unreadable records are ignored everywhere else, and a document
        that no tag nor entity refers to is not shown anywhere.

        Returns:
            dict: ``"unreadable"``, the database and key of each unreadable
            record; ``"cards"``, the first line of each document by its key;
            and ``"tag_cards"``, the document of each tag.
        """
        entities, credits = self.entity_records()
        readable = {self._encode(entity.id) for entity in entities}
        readable_credits = set(map(credit_db_key, credits))
        unreadable = []
        with self._read() as txn:
            for name, db, known in (
                    ("entities", self.entities_db, readable),
                    ("credits", self.credits_db, readable_credits)):
                for key in txn.cursor(db).iternext(values=False):
                    if bytes(key) not in known:
                        unreadable.append(
                            (name, bytes(key).decode("utf-8", "replace")))
            for key, value in txn.cursor(self.aliases_db):
                # A record is only stored with aliases or a real name.
                if decode_aliases(value) == ([], None):
                    unreadable.append(
                        ("aliases", bytes(key).decode("utf-8", "replace")))
            cards = {}
            for key, value in txn.cursor(self.information_db):
                text = bytes(value).decode("utf-8", "replace").strip()
                cards[bytes(key).decode("utf-8", "replace")] = \
                    text.partition("\n")[0].strip("# ")
            tag_cards = {
                bytes(key).decode("utf-8", "replace"):
                    bytes(value).decode("utf-8", "replace")
                for key, value in txn.cursor(self.tags_db)}
        return {"unreadable": unreadable, "cards": cards,
                "tag_cards": tag_cards}

    def get_entity(self, entity_id):
        """Return a stored entity, or None."""
        with self._read(db=self.entities_db) as txn:
            value = txn.get(self._encode(entity_id))
        return decode_entity(entity_id, value) if value is not None else None

    @staticmethod
    def _cleaned_entity(entity):
        """Return a copy of an entity ready to be stored.

        Raises:
            ValueError: When it has no name.
        """
        name = clean_name(entity.name)
        if not name:
            raise ValueError("An entity needs a name")
        aliases = clean_names(entity.aliases, exclude=[name])
        real = None
        if entity.real:
            key = name_key(entity.real)
            real = next((candidate for candidate in (name, *aliases)
                         if name_key(candidate) == key), None)
        entity_id = entity.id if entity.stored else uuid.uuid4().hex
        return Entity(
            id=entity_id, name=name, kind=entity.kind, real=real,
            aliases=aliases,
            imported={source: clean_names(names)
                      for source, names in entity.imported.items()},
            ids=dict(entity.ids), info=entity.info,
            tags=list(dict.fromkeys(entity.tags)),
            roles=list(entity.roles) if entity.roles else None,
            artist=entity.artist, folder=entity.folder,
            description=entity.description)

    def _stored_locked(self, txn, entity):
        """Return an entity as it is stored now.

        Another window may have changed it since the caller read it: what
        is not being changed is taken from the store.

        Returns:
            Entity: The stored entity, or the one given when it is implicit
            or is not stored any more.
        """
        value = txn.get(self._encode(entity.id), db=self.entities_db) \
            if entity.stored else None
        return (decode_entity(entity.id, value) if value is not None
                else None) or entity

    def _put_entity_locked(self, txn, entity, shared=True):
        entity = self._cleaned_entity(entity)
        key = self._encode(entity.id)
        value = txn.get(key, db=self.entities_db)
        old = decode_entity(entity.id, value) if value is not None else None
        if old is not None:
            # What is put back may have been identified as somebody else.
            self._withdraw_imported_locked(txn, old, [
                tag for tag in old.tags
                if not shared or tag not in entity.tags])
        if shared:
            entity = self._share_names_locked(txn, entity, old)
        txn.put(key, entity.encode(), db=self.entities_db)
        return entity

    def save_entity(self, entity, shared=True):
        """Store an entity; an implicit one gets an identifier.

        The aliases are tidied (see names.clean_names) and the real name
        must be one of the names, or it is cleared. The tags linked to the
        entity get the same changes (see sharednames).

        Args:
            entity (Entity): The entity.
            shared (bool): False leaves the names of its tags alone, to put
                back what was written elsewhere: call share_all_names after
                the last one.

        Returns:
            Entity: The stored entity.

        Raises:
            ValueError: When it has no name.
        """
        with self._write() as txn:
            return self._put_entity_locked(txn, entity, shared)

    def set_entity_aliases(self, entity, aliases, real_name):
        """Save the aliases and the real name of an entity, as edited.

        Only what was edited is written: the rest of the entity, and the
        aliases added or removed elsewhere meanwhile, stay as stored.

        Args:
            entity (Entity): The entity as it was when the editing began.
            aliases (Iterable[str]): Its aliases now.
            real_name (str | None): Its real name now.

        Returns:
            Entity: The stored entity.
        """
        with self._write() as txn:
            stored = self._stored_locked(txn, entity)
            stored.aliases = self._edited_names(
                aliases, entity.aliases, stored.aliases, name_key)
            if real_name != entity.real:
                stored.real = real_name
            return self._put_entity_locked(txn, stored)

    def delete_entity(self, entity_id):
        """Delete a stored entity; its card goes if nothing else uses it.

        Its tags keep the aliases, but not the imported names.
        """
        key = self._encode(entity_id)
        with self._write() as txn:
            value = txn.get(key, db=self.entities_db)
            if value is None:
                return False
            entity = decode_entity(entity_id, value)
            txn.delete(key, db=self.entities_db)
            if entity is not None:
                self._withdraw_imported_locked(txn, entity, entity.tags)
                if entity.info:
                    self._drop_orphan_information_locked(
                        txn, self._encode(entity.info))
            return True

    def merge_entities(self, target, sources):
        """Join entities into one; their names become its aliases.

        The tags, identifiers and imported names of the sources are added to
        the target, which also takes the real name and the description of a
        source when it has none. A card of a source moves to a target without one; when
        both have different cards, the source's text is appended.

        Args:
            target (Entity): The entity kept (implicit or stored).
            sources (Iterable[Entity]): The entities joined into it.

        Returns:
            Entity: The stored target.
        """
        target = self._cleaned_entity(target) if not target.stored \
            else target
        with self._write() as txn:
            target = self._stored_locked(txn, target)
            aliases = list(target.aliases)
            for source in sources:
                if source.id == target.id:
                    continue
                if source.stored:
                    source = self._stored_locked(txn, source)
                    txn.delete(self._encode(source.id), db=self.entities_db)
                    # The target takes them as imported, not from the tags.
                    self._withdraw_imported_locked(txn, source, source.tags)
                aliases.extend(source.names(imported=False))
                for origin, names in source.imported.items():
                    target.imported.setdefault(origin, []).extend(names)
                for key, value in source.ids.items():
                    target.ids.setdefault(key, value)
                target.tags.extend(source.tags)
                target.kind = target.kind or source.kind
                target.real = target.real or source.real
                target.description = target.description or source.description
                if source.info and source.info != target.info:
                    if not target.info:
                        target.info = source.info
                    else:
                        self._share_with_tags_locked(txn, target, source.info)
                        self._join_information_locked(txn, target.info,
                                                      source.info)
            target.aliases = aliases
            self._share_with_tags_locked(txn, target)
            return self._put_entity_locked(txn, target)

    def _join_information_locked(self, txn, info, extra_info):
        """Append a document to another and drop it if nothing uses it."""
        info_key, extra_key = self._encode(info), self._encode(extra_info)
        text = self._decode(txn.get(info_key, db=self.information_db)) or ""
        extra = self._decode(txn.get(extra_key, db=self.information_db)) or ""
        joined = _MERGED_DOCUMENTS_SEPARATOR.join(
            part for part in (text, extra) if part)
        txn.put(info_key, self._encode(joined), db=self.information_db)
        self._drop_orphan_information_locked(txn, extra_key)

    def move_credit(self, key, value, names):
        """Store a credit record under the key of its value.

        Args:
            key (str): The wrong key it is stored under.
            value (str): The value, as found in the files.
            names (list[str]): The names it credits.
        """
        with self._write(db=self.credits_db) as txn:
            txn.delete(credit_db_key(key))
            txn.put(credit_db_key(name_key(value)),
                    encode_credit(clean_name(value), clean_names(names)),
                    overwrite=False)

    def set_credit(self, value, names):
        """Replace how a value is split into names, or restore the default.

        Args:
            value (str): The value, as found in the files.
            names (list[str] | None): The names it credits (empty ignores
                the value); None deletes the record.
        """
        key = credit_db_key(name_key(value))
        with self._write(db=self.credits_db) as txn:
            if names is None:
                txn.delete(key)
            else:
                txn.put(key, encode_credit(clean_name(value),
                                           clean_names(names)))

    def get_entity_info(self, entity):
        """Return the Markdown card of an entity, or None."""
        if not entity.info:
            return None
        with self._read(db=self.information_db) as txn:
            return self._decode(txn.get(self._encode(entity.info)))

    def save_entity_info(self, entity, markdown):
        """Save the card of an entity, storing the entity if needed.

        Returns:
            Entity: The stored entity, with its card.
        """
        with self._write() as txn:
            entity = self._stored_locked(txn, entity)
            if not entity.info:
                entity.info = str(uuid.uuid4())
            txn.put(self._encode(entity.info), self._encode(markdown),
                    db=self.information_db)
            self._share_with_tags_locked(txn, entity)
            return self._put_entity_locked(txn, entity)

    def delete_entity_info(self, entity):
        """Remove the card of an entity; the document goes if unused.

        Returns:
            Entity: The entity without card (stored if it was).
        """
        if not entity.stored or not entity.info:
            entity.info = None
            return entity
        with self._write() as txn:
            entity = self._stored_locked(txn, entity)
            info = entity.info
            if not info:  # Removed elsewhere.
                return entity
            entity.info = None
            stored = self._put_entity_locked(txn, entity)
            self._drop_orphan_information_locked(txn, self._encode(info))
            return stored

    def associate_entity_info(self, entity, source_tag):
        """Share the card of a tag with an entity.

        Returns:
            Entity: The stored entity.

        Raises:
            KeyError: When the tag has no card.
        """
        with self._write() as txn:
            info_key = txn.get(self._encode(source_tag), db=self.tags_db)
            if info_key is None:
                raise KeyError(source_tag)
            entity = self._stored_locked(txn, entity)
            old_info = entity.info
            entity.info = self._decode(bytes(info_key))
            stored = self._put_entity_locked(txn, entity)
            self._share_with_tags_locked(txn, stored, old_info)
            if old_info and old_info != entity.info:
                self._drop_orphan_information_locked(
                    txn, self._encode(old_info))
            return stored

    def link_tag(self, entity, tag, information=None):
        """Link a tag to an entity: they share their card and their names.

        The aliases of both are joined (see sharednames). When only one of them has a card, the other uses it too. When they
        have different cards, ``information`` decides: ``"tag"`` keeps the
        tag's, ``"entity"`` the entity's and ``"join"`` appends the entity's
        text to the tag's.

        Args:
            entity (Entity): The entity (implicit or stored).
            tag (str): The full tag.
            information (str | None): The choice for different cards.

        Returns:
            Entity: The stored entity.

        Raises:
            TagInformationConflict: When both have different cards and
                ``information`` is None.
            ValueError: When ``information`` is not valid.
        """
        if information not in (None, "tag", "entity", "join"):
            raise ValueError(f"Unknown information choice {information!r}")
        tag_key = self._encode(tag)
        with self._write() as txn:
            entity = self._stored_locked(txn, entity)
            tag_info = txn.get(tag_key, db=self.tags_db)
            tag_info = self._decode(bytes(tag_info)) if tag_info else None
            entity_info = entity.info
            if entity_info and not tag_info:
                txn.put(tag_key, self._encode(entity_info), db=self.tags_db)
            elif tag_info and entity_info != tag_info:
                if entity_info:
                    if information is None:
                        raise TagInformationConflict(tag, entity.name)
                    if information == "entity":
                        txn.put(tag_key, self._encode(entity_info),
                                db=self.tags_db)
                        self._drop_orphan_information_locked(
                            txn, self._encode(tag_info))
                        tag_info = entity_info
                    elif information == "join":
                        entity.info = tag_info
                        self._put_entity_locked(txn, entity)
                        self._join_information_locked(txn, tag_info,
                                                      entity_info)
                entity.info = tag_info
            if tag not in entity.tags:
                entity.tags = [*entity.tags, tag]
            stored = self._put_entity_locked(txn, entity)
            if entity_info and entity_info != stored.info:
                self._drop_orphan_information_locked(
                    txn, self._encode(entity_info))
            return stored

    def unlink_tag(self, entity, tag):
        """Unlink a tag from an entity.

        Both keep the card and the aliases they share, except the imported
        names, which only the entity keeps; from now on, each alias is
        changed in one of them.

        Returns:
            Entity: The stored entity.
        """
        with self._write() as txn:
            entity = self._stored_locked(txn, entity)
            entity.tags = [linked for linked in entity.tags if linked != tag]
            return self._put_entity_locked(txn, entity)

    def snapshot_entities(self):
        """Return what the actions on the entities write, to undo them.

        The raw records of the entities, the credits and the aliases of the
        tags, which the entities share.
        """
        with self._read() as txn:
            return {name: {bytes(key): bytes(value)
                           for key, value in txn.cursor(db)}
                    for name, db in self._undoable_databases().items()}

    def _undoable_databases(self):
        return {"entities": self.entities_db, "credits": self.credits_db,
                "aliases": self.aliases_db}

    def put_entity_changes(self, changes, undo=False):
        """Do again what an action on the entities changed, or undo it.

        Only those records are written: the others may have been changed
        elsewhere since.

        Args:
            changes (dict): The records (see entity_changes).
            undo (bool): Put back the old ones.

        Raises:
            EntitiesChangedError: When one of them is not as the changes
                left it; nothing is written then.
        """
        databases = self._undoable_databases()
        with self._write() as txn:
            for name, records in changes.items():
                db = databases[name]
                for key, (old, new) in records.items():
                    if undo:
                        old, new = new, old
                    if txn.get(key, db=db) != old:
                        raise EntitiesChangedError(
                            key.decode("utf-8", "replace"))
                    if new is None:
                        txn.delete(key, db=db)
                    else:
                        txn.put(key, new, db=db)

    # --- Backup ---------------------------------------------------------

    def read_all(self):
        """Return everything the user added, read at one moment.

        Returns:
            dict: ``"entities"`` (list[Entity]), ``"credits"`` (see
            entity_records), ``"aliases"`` (see all_aliases), ``"tag_cards"``
            (tag to the key of its document), ``"cards"`` (key to document),
            ``"templates"`` (name to text) and ``"unreadable"`` (the
            databases and keys of the damaged records, see check_records).
        """
        with self._read() as txn:
            def texts(db):
                return {bytes(key).decode("utf-8", "replace"):
                        bytes(value).decode("utf-8", "replace")
                        for key, value in txn.cursor(db)}

            result = {"entities": [], "credits": {}, "aliases": {},
                      "tag_cards": texts(self.tags_db),
                      "cards": texts(self.information_db),
                      "templates": texts(self.templates_db),
                      "unreadable": []}
            for key, value in txn.cursor(self.entities_db):
                key = bytes(key).decode("utf-8", "replace")
                entity = decode_entity(key, value)
                if entity is None:
                    result["unreadable"].append(("entities", key))
                else:
                    result["entities"].append(entity)
            for key, value in txn.cursor(self.credits_db):
                record = decode_credit(value)
                if record is None:
                    result["unreadable"].append(
                        ("credits", bytes(key).decode("utf-8", "replace")))
                else:
                    result["credits"][credit_key(bytes(key), record)] = record
            for key, value in txn.cursor(self.aliases_db):
                key = bytes(key).decode("utf-8", "replace")
                record = decode_aliases(value)
                if record == ([], None):
                    result["unreadable"].append(("aliases", key))
                else:
                    result["aliases"][key] = record
        return result

    def put_card(self, info, markdown):
        """Store a document under a given key, replacing the one it has."""
        with self._write(db=self.information_db) as txn:
            txn.put(self._encode(info), self._encode(markdown))

    def put_tag(self, tag, aliases=(), real_name=None, info=None):
        """Replace everything a tag has; without anything, it is forgotten.

        Unlike set_aliases and associate, the linked entities do not change
        (see share_all_names) and the previous document is kept even if
        nothing uses it (see delete_cards).

        Args:
            tag (str): The full tag.
            aliases (Iterable[str]): Its aliases.
            real_name (str | None): The name marked as the real one.
            info (str | None): The key of its document.

        Returns:
            tuple[list[str], str | None]: The aliases and the real name
            stored, tidied (see aliases.clean_aliases).

        Raises:
            AliasError: When an alias contains a separator.
        """
        key = self._encode(tag)
        aliases = clean_aliases(tag, aliases)
        real = resolve_real_name(tag, aliases, real_name)
        with self._write() as txn:
            self._put_aliases_locked(txn, tag, aliases, real)
            if info is None:
                txn.delete(key, db=self.tags_db)
            else:
                txn.put(key, self._encode(info), db=self.tags_db)
        return aliases, real

    def delete_cards(self, infos):
        """Delete some documents, which nothing should refer to."""
        with self._write(db=self.information_db) as txn:
            for info in infos:
                txn.delete(self._encode(info))

    def migrate_legacy(self, directory, template_path, known_tags):
        """Import unambiguous legacy Markdown files without deleting originals.

        Nothing is written when there is nothing to import, the usual case:
        every application with the tag tree calls it when it starts, and a
        write raises the change counter, which makes Bagheera Manager forget
        its undo history and the searches make the names table again.
        """
        try:
            entries = [entry for entry in os.scandir(directory)
                       if entry.is_file(follow_symlinks=True)]
        except FileNotFoundError:
            entries = []

        candidates_by_filename = {}
        if entries:
            for tag in set(known_tags):
                filename = tag.replace("/", "_") + ".md"
                candidates_by_filename.setdefault(filename, []).append(tag)

        ambiguous = []
        # (key of the file, tag, its text or None if the tag already has one)
        files = []
        with self._read() as txn:
            for entry in entries:
                key = _MIGRATION_FILE_PREFIX + self._encode(entry.name)
                if txn.get(key) is not None:
                    continue
                candidates = candidates_by_filename.get(entry.name, [])
                if len(candidates) != 1:
                    ambiguous.append(entry.path)
                    continue
                markdown = None
                if txn.get(self._encode(candidates[0]), db=self.tags_db) is None:
                    markdown = self._read_legacy(
                        entry.path, "Could not import legacy tag information from %s")
                    if markdown is None:
                        continue
                files.append((key, candidates[0], markdown))
            template = None
            if (txn.get(_MIGRATION_TEMPLATE_MARKER) is None
                    and os.path.isfile(template_path)):
                template = self._read_legacy(
                    template_path, "Could not import legacy tag template from %s")

        imported = []
        if files or template is not None:
            with self._write() as txn:
                for key, tag, markdown in files:
                    # Another application may have done it since they were read.
                    if txn.get(key) is not None:
                        continue
                    tag_key = self._encode(tag)
                    if (markdown is not None
                            and txn.get(tag_key, db=self.tags_db) is None):
                        info_key = self._encode(str(uuid.uuid4()))
                        txn.put(info_key, self._encode(markdown),
                                db=self.information_db)
                        txn.put(tag_key, info_key, db=self.tags_db)
                        imported.append(tag)
                    txn.put(key, b"1")
                if (template is not None
                        and txn.get(_MIGRATION_TEMPLATE_MARKER) is None):
                    # A template with that name is kept.
                    name = os.path.splitext(os.path.basename(template_path))[0]
                    txn.put(self._encode(name), self._encode(template),
                            db=self.templates_db, overwrite=False)
                    txn.put(_MIGRATION_TEMPLATE_MARKER, b"1")

        if ambiguous:
            logger.warning(
                "Legacy tag information files could not be migrated "
                "unambiguously and were preserved: %s",
                ", ".join(sorted(ambiguous)),
            )
        return imported, ambiguous

    @staticmethod
    def _read_legacy(path, message):
        """Return the text of a legacy file, or None (logged) if unreadable."""
        try:
            with open(path, "r", encoding="utf-8") as file_obj:
                return file_obj.read()
        except (OSError, UnicodeDecodeError):
            logger.exception(message, path)
            return None


def opened_store(path=None):
    """Return the store already opened in this process for a path, or None."""
    return _STORES.get(os.path.abspath(path or TAG_INFO_DB_PATH))


def get_tag_information_store(path=None):
    """Return one shared LMDB environment per resolved path.

    It is also called from worker threads (the image scanner reads the
    aliases), and LMDB does not allow opening an environment twice in one
    process, so the store is created under a lock, which the searches that
    read it without a store also hold (see store_lock).
    """
    resolved_path = os.path.abspath(path or TAG_INFO_DB_PATH)
    store = _STORES.get(resolved_path)
    if store is None:
        with STORE_LOCK:
            store = _STORES.get(resolved_path)
            if store is None:
                store = TagInformationStore(resolved_path)
                _STORES[resolved_path] = store
    return store


#: Shorter name of get_tag_information_store.
get_store = get_tag_information_store
