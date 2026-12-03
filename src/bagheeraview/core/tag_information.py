"""LMDB storage for tag information, tag aliases and Markdown templates.

Besides the Markdown information of the tags, the store keeps the aliases of
each tag (other names of what it stands for) and the name marked as its real name, in
the format of bagheerasearch.tools.alias_tools, which Bagheera Search reads
too. Aliases are kept by tag, not by information document: a document can
be shared by different tags (see associate).
"""

import logging
import os
import threading
import uuid

import lmdb

from bagheerasearch.tools.alias_tools import (
    ALIASES_DB_NAME, AliasIndex, clean_aliases, decode_aliases,
    encode_aliases, normalize_name, resolve_real_name, tag_name)

from .constants import TAG_INFO_DB_PATH

logger = logging.getLogger(__name__)

_TEMPLATES_DB = b"templates"
_INFORMATION_DB = b"information"
_TAGS_DB = b"tags"
_MIGRATION_FILE_PREFIX = b"migration:legacy_file:"
_MIGRATION_TEMPLATE_MARKER = b"migration:legacy_template_v1"
_MAP_SIZE = 256 * 1024 * 1024
_STORES = {}
_STORES_LOCK = threading.Lock()

# Separator between two documents joined by merge_tag.
_MERGED_DOCUMENTS_SEPARATOR = "\n\n---\n\n"

# Marks "keep the stored real name" in set_aliases.
_KEEP = object()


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


class TagInformationStore:
    """Store tag-to-information associations and templates in named databases."""

    def __init__(self, path=TAG_INFO_DB_PATH):
        self.path = os.path.abspath(path)
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.env = lmdb.open(
            self.path,
            map_size=_MAP_SIZE,
            max_dbs=4,
            readonly=False,
            create=True,
        )
        self.templates_db = self.env.open_db(_TEMPLATES_DB, create=True)
        self.information_db = self.env.open_db(_INFORMATION_DB, create=True)
        self.tags_db = self.env.open_db(_TAGS_DB, create=True)
        self.aliases_db = self.env.open_db(ALIASES_DB_NAME, create=True)
        # Bumped after every committed change of the aliases, so the index
        # built by alias_index() is reused until then.
        self._aliases_generation = 0
        self._alias_index_cache = None

    @staticmethod
    def _encode(value):
        return value.encode("utf-8")

    @staticmethod
    def _decode(value):
        return value.decode("utf-8") if value is not None else None

    def get_info_key(self, tag):
        with self.env.begin(db=self.tags_db) as txn:
            return self._decode(txn.get(self._encode(tag)))

    def get_info(self, tag):
        with self.env.begin() as txn:
            info_key = txn.get(self._encode(tag), db=self.tags_db)
            if info_key is None:
                return None
            return self._decode(txn.get(info_key, db=self.information_db))

    def has_info(self, tag):
        return self.get_info_key(tag) is not None

    def save_info(self, tag, markdown):
        tag_key = self._encode(tag)
        with self.env.begin(write=True) as txn:
            info_key = txn.get(tag_key, db=self.tags_db)
            if info_key is None:
                info_key = self._encode(str(uuid.uuid4()))
                txn.put(tag_key, info_key, db=self.tags_db, overwrite=False)
            txn.put(info_key, self._encode(markdown), db=self.information_db)
        return self._decode(info_key)

    def delete_tag(self, tag):
        tag_key = self._encode(tag)
        with self.env.begin(write=True) as txn:
            info_key = txn.get(tag_key, db=self.tags_db)
            if info_key is None:
                return False
            txn.delete(tag_key, db=self.tags_db)
            cursor = txn.cursor(self.tags_db)
            referenced = any(value == info_key for _, value in cursor)
            if not referenced:
                txn.delete(info_key, db=self.information_db)
            return True

    def associate(self, tag, source_tag):
        tag_key = self._encode(tag)
        source_key = self._encode(source_tag)
        with self.env.begin(write=True) as txn:
            new_info_key = txn.get(source_key, db=self.tags_db)
            if new_info_key is None:
                raise KeyError(source_tag)
            old_info_key = txn.get(tag_key, db=self.tags_db)
            if old_info_key == new_info_key:
                return False
            txn.put(tag_key, new_info_key, db=self.tags_db)
            if old_info_key is not None:
                cursor = txn.cursor(self.tags_db)
                if not any(value == old_info_key for _, value in cursor):
                    txn.delete(old_info_key, db=self.information_db)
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

    def _put_aliases_locked(self, txn, tag, aliases, real_name):
        key = self._encode(tag)
        if aliases or real_name:
            txn.put(key, encode_aliases(aliases, real_name), db=self.aliases_db)
        else:
            txn.delete(key, db=self.aliases_db)

    def rename_tag_prefix(self, old_tag, new_tag, keep_old_name=False):
        """Rename a tag and its descendants in the information and aliases.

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
        with self.env.begin(write=True) as txn:
            renamed = self._rename_information_locked(txn, old_prefix,
                                                      new_prefix)
            self._rename_aliases_locked(txn, old_tag, new_tag, keep_old_name)
        self._aliases_generation += 1
        return renamed

    def _drop_orphan_information_locked(self, txn, info_key):
        """Delete an information document no tag refers to any more."""
        if not any(value == info_key for _, value in txn.cursor(self.tags_db)):
            txn.delete(info_key, db=self.information_db)

    def merge_tag(self, source, destination, information=None,
                  keep_source_name=True):
        """Merge a tag into another one, whose alias its name becomes.

        The information documents follow these rules: when both tags share
        the same document, or only the destination has one, the source's
        association is removed; when only the source has one, it moves to
        the destination; when they have different documents, ``information``
        decides. The aliases of both tags are joined, plus the source's own
        name; the destination's real name wins. The descendants of the
        source are renamed below the destination.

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
        with self.env.begin(write=True) as txn:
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
            self._merge_aliases_locked(txn, destination, source_aliases,
                                       source_real)
            self._rename_aliases_locked(txn, source, destination,
                                        keep_old_name=False,
                                        include_self=False)
        self._aliases_generation += 1

    def get_aliases(self, tag):
        """Return the aliases of a tag, in their order."""
        with self.env.begin(db=self.aliases_db) as txn:
            return decode_aliases(txn.get(self._encode(tag)))[0]

    def get_real_name(self, tag):
        """Return the name marked as the real name of a tag, or ``None``."""
        with self.env.begin(db=self.aliases_db) as txn:
            return decode_aliases(txn.get(self._encode(tag)))[1]

    def set_aliases(self, tag, aliases, real_name=_KEEP):
        """Store the aliases of a tag and, optionally, its real name.

        The aliases are tidied (see alias_tools.clean_aliases). When the real
        name is not given, the stored one is kept while it is still one of
        the names of the tag; deleting the alias marked as the real name
        clears the mark.

        Args:
            tag (str): The full tag.
            aliases (Iterable[str]): Its aliases, in order.
            real_name (str | None): The tag's own name or one of the
                aliases; ``None`` clears the mark.

        Returns:
            list[str]: The stored aliases.

        Raises:
            AliasError: When an alias contains a separator.
            ValueError: When ``real_name`` is not one of the names of the tag.
        """
        aliases = clean_aliases(tag, aliases)
        with self.env.begin(write=True) as txn:
            if real_name is _KEEP:
                real = resolve_real_name(tag, aliases, decode_aliases(
                    txn.get(self._encode(tag), db=self.aliases_db))[1])
            else:
                real = resolve_real_name(tag, aliases, real_name)
                if real_name and real is None:
                    raise ValueError(
                        f"{real_name!r} is not one of the names of {tag}")
            self._put_aliases_locked(txn, tag, aliases, real)
        self._aliases_generation += 1
        return aliases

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
        """Delete the aliases and the real name of a tag."""
        with self.env.begin(write=True, db=self.aliases_db) as txn:
            deleted = txn.delete(self._encode(tag))
        self._aliases_generation += 1
        return deleted

    def all_aliases(self):
        """Return the aliases and real name of every tag that has them.

        Returns:
            dict[str, tuple[list[str], str | None]]: Tag to its aliases and
            real name.
        """
        with self.env.begin(db=self.aliases_db) as txn:
            return {self._decode(bytes(key)): decode_aliases(value)
                    for key, value in txn.cursor()}

    def alias_index(self):
        """Return an AliasIndex with the aliases of every tag.

        The index is kept until the aliases change: the tag tree and the
        region tree ask for it on every refresh (up to once a second while
        regions are read). An AliasIndex is never modified, so it is shared.
        """
        generation = self._aliases_generation
        cached = self._alias_index_cache
        if cached is not None and cached[0] == generation:
            return cached[1]
        index = AliasIndex(self.all_aliases())
        self._alias_index_cache = (generation, index)
        return index

    def templates(self):
        with self.env.begin(db=self.templates_db) as txn:
            return sorted(
                self._decode(key)
                for key, _ in txn.cursor()
            )

    def get_template(self, name):
        with self.env.begin(db=self.templates_db) as txn:
            return self._decode(txn.get(self._encode(name)))

    def save_template(self, name, markdown):
        if not name.strip():
            raise ValueError("Template name cannot be empty")
        with self.env.begin(write=True, db=self.templates_db) as txn:
            txn.put(self._encode(name.strip()), self._encode(markdown))

    def delete_template(self, name):
        with self.env.begin(write=True, db=self.templates_db) as txn:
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
        with self.env.begin() as txn:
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

    def migrate_legacy(self, directory, template_path, known_tags):
        """Import unambiguous legacy Markdown files without deleting originals."""
        try:
            entries = list(os.scandir(directory))
        except FileNotFoundError:
            entries = []

        candidates_by_filename = {}
        for tag in set(known_tags):
            filename = tag.replace("/", "_") + ".md"
            candidates_by_filename.setdefault(filename, []).append(tag)

        imported = []
        ambiguous = []
        with self.env.begin(write=True) as txn:
            for entry in entries:
                if not entry.is_file(follow_symlinks=True):
                    continue
                migration_key = _MIGRATION_FILE_PREFIX + self._encode(
                    entry.name
                )
                if txn.get(migration_key) is not None:
                    continue
                candidates = candidates_by_filename.get(entry.name, [])
                if len(candidates) != 1:
                    ambiguous.append(entry.path)
                    continue
                tag = candidates[0]
                tag_key = self._encode(tag)
                if txn.get(tag_key, db=self.tags_db) is not None:
                    txn.put(migration_key, b"1")
                    continue
                try:
                    with open(entry.path, "r", encoding="utf-8") as file_obj:
                        markdown = file_obj.read()
                except (OSError, UnicodeDecodeError):
                    logger.exception(
                        "Could not import legacy tag information from %s",
                        entry.path,
                    )
                    continue
                info_key = self._encode(str(uuid.uuid4()))
                txn.put(info_key, self._encode(markdown),
                        db=self.information_db)
                txn.put(tag_key, info_key, db=self.tags_db)
                txn.put(migration_key, b"1")
                imported.append(tag)

            if (
                txn.get(_MIGRATION_TEMPLATE_MARKER) is None
                and os.path.isfile(template_path)
            ):
                template_name = os.path.splitext(
                    os.path.basename(template_path)
                )[0]
                template_key = self._encode(template_name)
                try:
                    with open(template_path, "r", encoding="utf-8") as file_obj:
                        content = self._encode(file_obj.read())
                    if txn.get(template_key, db=self.templates_db) is None:
                        txn.put(
                            template_key,
                            content,
                            db=self.templates_db,
                        )
                    txn.put(_MIGRATION_TEMPLATE_MARKER, b"1")
                except (OSError, UnicodeDecodeError):
                    logger.exception(
                        "Could not import legacy tag template from %s",
                        template_path,
                    )

        if ambiguous:
            logger.warning(
                "Legacy tag information files could not be migrated "
                "unambiguously and were preserved: %s",
                ", ".join(sorted(ambiguous)),
            )
        return imported, ambiguous


def get_tag_information_store(path=None):
    """Return one shared LMDB environment per resolved path.

    It is also called from worker threads (the image scanner reads the
    aliases), and LMDB does not allow opening an environment twice in one
    process, so the store is created under a lock.
    """
    resolved_path = os.path.abspath(path or TAG_INFO_DB_PATH)
    store = _STORES.get(resolved_path)
    if store is None:
        with _STORES_LOCK:
            store = _STORES.get(resolved_path)
            if store is None:
                store = TagInformationStore(resolved_path)
                _STORES[resolved_path] = store
    return store
