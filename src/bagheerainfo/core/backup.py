"""
Backups of what reading the files again would not recover.

A backup is a .tar.gz file with text files that can be read and changed by
hand:

* ``manifest.json``: the format, its version and when it was written;
* ``entities.json``: the people, groups and albums, with their aliases,
  links and what Wikidata gave;
* ``credits.json``: the values split into names by hand;
* ``tags.json``: the aliases, the real name and the card of each tag;
* ``cards/*.md``: the information cards, in Markdown. The records name the
  file of their card, so several of them can share one;
* ``templates.json`` and ``templates/*.md``: the templates of the cards;
* ``dismissed_problems.json``: the problems of the names dismissed;
* what Bagheera Image Viewer adds, each part in its own file, and the
  plugins of the cards (see bagheeraview.core.userdata). This module only
  carries them.

Nothing that comes from the Baloo index is written (the files, their number,
the names nobody changed), nor any cache. The names, values and tags are
what joins a backup with the files: restore_backup stores everything that
can be read and tells what the current index does not have.

The texts of the report are not here: every result has codes, and Bagheera
Manager has their texts.

Classes:
    BackupError: A backup that cannot be read at all.
    Backup: The contents of a backup file.
    Result: What was done with one record.
    Report: What a restoration did.

Functions:
    json_text: Readable JSON text.
    write_backup: Write the contents of a store to a file.
    read_backup: Read a backup file.
    restore_backup: Put a backup in a store.
"""
import io
import json
import logging
import posixpath
import re
import tarfile
import time
import uuid
import zlib
from collections import Counter
from dataclasses import dataclass, field

import lmdb

from .aliases import AliasError, clean_alias, resolve_real_name
from .catalog import Catalog
from .entities import ALBUM_KIND, PERSON_KINDS, Entity, EntityIndex, album_key
from .files import replace_file
from .names import clean_names, name_key

logger = logging.getLogger(__name__)

FORMAT = "bagheera-backup"
VERSION = 1

_ROOT = "bagheera-backup"
_MANIFEST = "manifest.json"
_README = "README.txt"
_ENTITIES = "entities.json"
_CREDITS = "credits.json"
_TAGS = "tags.json"
_TEMPLATES = "templates.json"
_DISMISSED = "dismissed_problems.json"
_CARDS_DIR = "cards"
_TEMPLATES_DIR = "templates"
_NAMES_FILES = (_ENTITIES, _CREDITS, _TAGS, _TEMPLATES, _DISMISSED)

#: Most bytes read from a backup, which is kept in memory.
MAX_SIZE = 1024 * 1024 * 1024

# Longest name of a file of a card, in bytes, without its key.
_MAX_FILE_NAME = 120
_UNSAFE_CHARACTERS = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|\[\]]+')
_CARD_KEY = re.compile(
    r"\[([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\]\.md$")
# Makes the key of a card added to a backup by hand, always the same one.
_CARD_NAMESPACE = uuid.UUID("5f0c1c5e-2f0b-4c0e-9d3a-3a4e1b0f7c11")

# Types of the fields of each record: a text, a list of texts, texts by
# name or lists of texts by name.
TEXT, TEXTS, TEXT_MAP, TEXTS_MAP = range(4)
_ENTITY_FIELDS = {
    "id": TEXT, "name": TEXT, "kind": TEXT, "real": TEXT,
    "description": TEXT, "artist": TEXT, "folder": TEXT, "card": TEXT,
    "aliases": TEXTS, "tags": TEXTS, "roles": TEXTS, "ids": TEXT_MAP,
    "imported": TEXTS_MAP}
_CREDIT_FIELDS = {"value": TEXT, "names": TEXTS}
_TAG_FIELDS = {"tag": TEXT, "aliases": TEXTS, "real": TEXT, "card": TEXT}
_TEMPLATE_FIELDS = {"name": TEXT, "file": TEXT}

#: What was done with a record (Result.status).
ADDED = "added"
REPLACED = "replaced"
UNCHANGED = "unchanged"
REMOVED = "removed"
FAILED = "failed"


class BackupError(ValueError):
    """A backup that cannot be read: nothing of it can be restored.

    Attributes:
        code (str): ``"not_archive"``, ``"not_backup"``, ``"newer"`` (made
            by a later version), ``"too_big"``, ``"missing_file"`` or
            ``"bad_file"``.
        file (str): The file of the backup it is about, if any.
        detail (str): The error, if any.
    """

    def __init__(self, code, file="", detail=""):
        super().__init__(": ".join(part for part in (code, file, detail)
                                   if part))
        self.code = code
        self.file = file
        self.detail = detail


@dataclass
class Backup:
    """The contents of a backup file, as written in it.

    Attributes:
        created (str): When it was written.
        entities (list): Records of the entities.
        credits (list): Records of the split values.
        tags (list): Records of the tags.
        templates (list): Records of the templates.
        dismissed (list[str]): Keys of the dismissed problems.
        files (dict[str, bytes]): The other files by their path: the cards,
            the templates and those of the other parts.
        executables (set[str]): Which of them can be run.
        lists (dict[str, list]): The lists of the other parts, by file.
    """

    created: str = ""
    entities: list = field(default_factory=list)
    credits: list = field(default_factory=list)
    tags: list = field(default_factory=list)
    templates: list = field(default_factory=list)
    dismissed: list = field(default_factory=list)
    files: dict = field(default_factory=dict)
    executables: set = field(default_factory=set)
    lists: dict = field(default_factory=dict)

    def folder(self, name):
        """Return the paths of the files of a folder."""
        return sorted(path for path in self.files
                      if path.startswith(name + "/"))

    def text(self, path):
        """Return the text of a file; None if it is missing or unreadable."""
        try:
            # Some editors add a byte order mark.
            return self.files[path].decode("utf-8-sig")
        except (KeyError, UnicodeDecodeError):
            return None


@dataclass
class Result:
    """What was done with one record.

    Attributes:
        section (str): ``"entity"``, ``"credit"``, ``"tag"``, ``"card"``,
            ``"template"``, or one of those of bagheeraview.core.userdata.
        name (str): The name, the value, the tag or the file.
        status (str): ADDED, REPLACED, UNCHANGED, REMOVED or FAILED.
        notes (list[tuple[str, str]]): What could not be restored of it, as
            a code and a detail. See LOST_NOTES and INDEX_NOTES.
    """

    section: str
    name: str
    status: str
    notes: list = field(default_factory=list)

    @property
    def incomplete(self):
        """Whether the record, or a part of it, was not restored."""
        return self.status == FAILED or any(
            code in LOST_NOTES for code, _detail in self.notes)

    @property
    def unmatched(self):
        """Whether it was restored but the index does not have its files."""
        return not self.incomplete and any(
            code in INDEX_NOTES for code, _detail in self.notes)


#: Codes of the parts of a record that were not restored.
LOST_NOTES = frozenset((
    "not_record",  # The record is not an object.
    "missing_name",  # It does not say what it is about.
    "repeated",  # Another record has the same identifier, value or tag.
    "invalid_field",  # A field has not the type or the value it should.
    "unknown_field",  # A field that does not exist.
    "missing_card",  # Its card is not in the backup.
    "unreadable_text",  # The file is not UTF-8 text.
    "alias_separator",  # An alias with a character not allowed.
    "real_not_name",  # The real name is not one of the names.
    "store_error",  # It could not be written.
    "bad_json",  # The file is not valid JSON.
    "file_not_found",  # A file of the pair is not where it was.
    "file_changed",  # A file of the pair is not the same one.
    "cancelled",  # The user stopped the restoration.
))
#: Codes of what was restored and the index does not have.
INDEX_NOTES = frozenset((
    "no_files",  # No file has any of the names or linked tags.
    "missing_tag",  # No file has the tag.
    "missing_value",  # No file has the split value.
))


@dataclass
class Report:
    """What a restoration did.

    Attributes:
        results (list[Result]): One for each record.
        index_checked (bool): Whether they were compared with the index.
    """

    results: list = field(default_factory=list)
    index_checked: bool = False

    def counts(self):
        """Return how many records have each status."""
        return Counter(result.status for result in self.results)

    def failed(self):
        """Return the records not restored at all."""
        return [result for result in self.results if result.status == FAILED]

    def partial(self):
        """Return the records restored without a part of them."""
        return [result for result in self.results
                if result.incomplete and result.status != FAILED]

    def incomplete(self):
        """Return the records not restored, or only in part."""
        return [result for result in self.results if result.incomplete]

    def unmatched(self):
        """Return the records restored that match nothing of the index."""
        return [result for result in self.results if result.unmatched]


# --- Writing ------------------------------------------------------------

def _file_name(text, suffix):
    """Return a file name for a text, valid in any file system."""
    text = " ".join(_UNSAFE_CHARACTERS.sub(" ", text).split()).lstrip(".")
    text = text.encode("utf-8")[:_MAX_FILE_NAME].decode("utf-8", "ignore")
    return (text.strip() or "_") + suffix


def json_text(data, indent=None):
    """Return the JSON text of some data, readable if it can be.

    The name of a file may not be valid text: only then are the characters
    that are not ASCII escaped.
    """
    text = json.dumps(data, ensure_ascii=False, indent=indent)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = json.dumps(data, indent=indent)
    return text


def _json(data):
    return json_text(data, indent=2) + "\n"


def _backup_files(data, dismissed):
    """Return the files of a backup: path to text.

    Args:
        data (dict): The contents of the store (see store.read_all).
        dismissed (Iterable[str]): Keys of the dismissed problems.
    """
    owners = {}
    for entity in data["entities"]:
        if entity.info:
            owners.setdefault(entity.info, entity.name)
    for tag, info in data["tag_cards"].items():
        owners.setdefault(info, tag)
    files = {}
    card_paths = {}
    for info, text in data["cards"].items():
        owner = owners.get(info) or text.strip().partition("\n")[0]
        path = posixpath.join(
            _CARDS_DIR, _file_name(owner, f" [{info}].md"))
        card_paths[info] = path
        files[path] = text

    entities = []
    for entity in sorted(data["entities"], key=lambda entity: (
            entity.name.casefold(), entity.id)):
        record = {"id": entity.id, **entity.to_record()}
        info = record.pop("info", None)
        if info in card_paths:
            record["card"] = card_paths[info]
        entities.append(record)
    tags = []
    for tag in sorted({*data["aliases"], *data["tag_cards"]}):
        aliases, real = data["aliases"].get(tag, ([], None))
        record = {"tag": tag}
        if aliases:
            record["aliases"] = list(aliases)
        if real:
            record["real"] = real
        info = data["tag_cards"].get(tag)
        if info in card_paths:
            record["card"] = card_paths[info]
        if len(record) > 1:
            tags.append(record)
    templates = []
    for name, text in sorted(data["templates"].items()):
        path = posixpath.join(_TEMPLATES_DIR, _file_name(name, ".md"))
        number = 1
        while path in files:
            number += 1
            path = posixpath.join(
                _TEMPLATES_DIR, _file_name(name, f" ({number}).md"))
        templates.append({"name": name, "file": path})
        files[path] = text
    return {
        _ENTITIES: _json(entities),
        _CREDITS: _json([{"value": value, "names": list(names)}
                         for value, names in sorted(data["credits"].values())]),
        _TAGS: _json(tags),
        _TEMPLATES: _json(templates),
        _DISMISSED: _json(sorted(dismissed)),
        **files}


def write_backup(path, data, dismissed=(), extra=None, program_version="",
                 readme="", executables=()):
    """Write a backup file, replacing the one there only once complete.

    Args:
        path (str): The .tar.gz file.
        data (dict): The contents of the store (see store.read_all).
        dismissed (Iterable[str]): Keys of the dismissed problems.
        extra (dict[str, str | bytes] | None): The files of the other parts.
        program_version (str): Version of the application, for information.
        readme (str): Text for whoever opens the file.
        executables (Collection[str]): Which files of extra can be run.

    Raises:
        OSError: The file could not be written.
    """
    now = time.time()
    files = {_MANIFEST: _json({
        "format": FORMAT, "version": VERSION,
        "created": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
        "program_version": program_version})}
    if readme:
        files[_README] = readme
    files.update(_backup_files(data, dismissed))
    files.update(extra or {})
    with replace_file(path, binary=True) as target, \
            tarfile.open(fileobj=target, mode="w:gz") as archive:
        for name, content in files.items():
            if isinstance(content, str):
                content = content.encode("utf-8")
            member = tarfile.TarInfo(posixpath.join(_ROOT, name))
            member.size = len(content)
            member.mtime = int(now)
            if name in executables:
                member.mode = 0o755
            archive.addfile(member, io.BytesIO(content))


# --- Reading ------------------------------------------------------------

def _read_archive(path):
    """Return the regular files of an archive.

    Returns:
        tuple[dict[str, bytes], set[str]]: The contents of each file, by its
        path, and which of them can be run.
    """
    files = {}
    executables = set()
    size = 0
    try:
        with tarfile.open(path, "r:*") as archive:
            for member in archive:
                if not member.isfile():
                    continue
                size += member.size
                if size > MAX_SIZE:
                    raise BackupError("too_big")
                name = posixpath.normpath(member.name)
                files[name] = archive.extractfile(member).read()
                if member.mode & 0o100:
                    executables.add(name)
    except (tarfile.TarError, EOFError, zlib.error) as error:
        raise BackupError("not_archive", detail=str(error)) from error
    return files, executables


def _load_json(files, name, kind):
    """Return the contents of a JSON file of a backup."""
    if name not in files:
        raise BackupError("missing_file", name)
    try:
        data = json.loads(files[name].decode("utf-8-sig"))
    except (ValueError, RecursionError) as error:
        raise BackupError("bad_file", name, str(error)) from error
    if not isinstance(data, kind):
        raise BackupError("bad_file", name)
    return data


def read_backup(path):
    """Read a backup file, without restoring anything.

    The files may be in any folder of the archive, so one packed again by
    hand is read too.

    Args:
        path (str): The file.

    Returns:
        Backup: Its contents; its records are not checked yet.

    Raises:
        BackupError: It is not a backup, or one of its lists is missing or
            is not valid JSON.
        OSError: The file could not be read.
    """
    files, executables = _read_archive(path)
    roots = sorted((posixpath.dirname(name) for name in files
                    if posixpath.basename(name) == _MANIFEST), key=len)
    if not roots:
        raise BackupError("not_backup")
    prefix = roots[0] + "/" if roots[0] else ""
    files = {name[len(prefix):]: content for name, content in files.items()
             if name.startswith(prefix)}
    manifest = _load_json(files, _MANIFEST, dict)
    version = manifest.get("version")
    if manifest.get("format") != FORMAT or not isinstance(version, int):
        raise BackupError("not_backup")
    if version > VERSION:
        raise BackupError("newer")
    return Backup(
        created=str(manifest.get("created") or ""),
        entities=_load_json(files, _ENTITIES, list),
        credits=_load_json(files, _CREDITS, list),
        tags=_load_json(files, _TAGS, list),
        templates=_load_json(files, _TEMPLATES, list),
        dismissed=[key for key in _load_json(files, _DISMISSED, list)
                   if isinstance(key, str)],
        files={name: content for name, content in files.items()
               if "/" in name},
        executables={name for name in files if prefix + name in executables},
        lists={name: _load_json(files, name, list) for name in files
               if name.endswith(".json") and "/" not in name
               and name not in (_MANIFEST, *_NAMES_FILES)})


# --- Restoring ----------------------------------------------------------

def is_text(value):
    """Return whether a value is a text with something in it."""
    return isinstance(value, str) and bool(value.strip())


def _valid_value(value, kind):
    """Return the readable part of a field, and whether it is all of it."""
    if kind == TEXT:
        return (value, True) if is_text(value) else (None, False)
    if kind == TEXTS:
        if not isinstance(value, list):
            return None, False
        texts = [item for item in value if is_text(item)]
        return texts, len(texts) == len(value)
    if not isinstance(value, dict):
        return None, False
    item_kind = TEXT if kind == TEXT_MAP else TEXTS
    result = {}
    complete = True
    for key, item in value.items():
        item, valid = _valid_value(item, item_kind)
        complete = complete and valid
        if item is not None:
            result[key] = item
    return result, complete


def check_record(record, fields):
    """Return the valid fields of a record and the notes of the others.

    Args:
        record (object): The record, as read.
        fields (dict[str, int]): The type of each field: TEXT, TEXTS...

    Returns:
        tuple[dict, list[tuple[str, str]]]: The fields and the notes.
    """
    if not isinstance(record, dict):
        return {}, [("not_record", "")]
    values = {}
    notes = []
    for name, value in record.items():
        if name not in fields:
            notes.append(("unknown_field", name))
            continue
        if value is None or value == "":  # As if it was not there.
            continue
        value, valid = _valid_value(value, fields[name])
        if not valid:
            notes.append(("invalid_field", name))
        if value is not None:
            values[name] = value
    return values, notes


def change_status(before, after):
    """Return what storing a value does to the one there was, or None."""
    if before is None:
        return ADDED
    return UNCHANGED if before == after else REPLACED


def _owner_key(entity):
    """Return what tells an entity from the others, besides its identifier."""
    if entity.is_album:
        return "album", album_key(entity.name, entity.artist, entity.folder)
    return "person", name_key(entity.name), tuple(sorted(entity.roles or ()))


class _Restorer:
    """Put a backup in a store, record by record."""

    def __init__(self, store, backup):
        self.store = store
        self.backup = backup
        self.before = store.read_all()
        self.results = []
        # Path of each card to its key in the store.
        self.cards = {}
        # What the backup has: the rest is removed when asked to.
        self.kept = {"entities": set(), "credits": set(), "tags": set(),
                     "templates": set()}
        self.by_entity = {}
        self.by_credit = {}
        self.by_tag = {}

    def _add(self, section, name, status, notes=()):
        result = Result(section, name, status, list(notes))
        self.results.append(result)
        return result

    def _store(self, result, write):
        """Write a record; one the store refuses does not stop the others."""
        try:
            # Its own transaction: nothing of a refused record is left.
            return write()
        except (ValueError, lmdb.BadValsizeError) as error:
            logger.warning("Could not restore %s", result.name, exc_info=True)
            result.status = FAILED
            result.notes.append(("store_error", str(error)))
            return None

    def restore_cards(self):
        """Store the documents; the records refer to them by their path."""
        used = set()
        for path in self.backup.folder(_CARDS_DIR):
            name = posixpath.basename(path)
            if not name.endswith(".md"):  # A copy left by an editor.
                continue
            match = _CARD_KEY.search(name)
            info = match.group(1) if match else None
            if info is None or info in used:  # Added by hand, or a copy.
                info = str(uuid.uuid5(_CARD_NAMESPACE, path))
            text = self.backup.text(path)
            if text is None:
                self._add("card", name, FAILED, [("unreadable_text", "")])
                continue
            used.add(info)
            result = self._add("card", name, change_status(
                self.before["cards"].get(info), text))
            if result.status != UNCHANGED:
                self._store(result, lambda: self.store.put_card(info, text))
            if result.status != FAILED:
                self.cards[path] = info

    def _card(self, path, current, notes):
        """Return the key of the card of a record.

        When it is not in the backup, the record keeps the one it has now.
        """
        if path is None:
            return None
        path = posixpath.normpath(path)
        if path in self.cards:
            return self.cards[path]
        notes.append(("missing_card", path))
        return current

    def restore_entities(self):
        """Store the people, groups and albums."""
        stored = {entity.id: entity for entity in self.before["entities"]}
        in_backup = {record["id"] for record in self.backup.entities
                     if isinstance(record, dict)
                     and isinstance(record.get("id"), str)}
        # Entities made again by hand have another identifier.
        by_owner = {}
        for entity in stored.values():
            if entity.id not in in_backup:
                by_owner.setdefault(_owner_key(entity), []).append(entity)
        for record in self.backup.entities:
            values, notes = check_record(record, _ENTITY_FIELDS)
            name = values.get("name", "")
            entity_id = values.pop("id", None)
            if not name:
                if entity_id:
                    self.kept["entities"].add(entity_id)
                if not any(code == "not_record" for code, _detail in notes):
                    notes.append(("missing_name", ""))
                self._add("entity", entity_id or "", FAILED, notes)
                continue
            if entity_id in self.kept["entities"]:
                self._add("entity", name, FAILED,
                          [*notes, ("repeated", entity_id)])
                continue
            kind = values.get("kind")
            if kind and kind not in (*PERSON_KINDS, ALBUM_KIND):
                notes.append(("invalid_field", "kind"))
                del values["kind"]
            path = values.pop("card", None)
            entity = Entity(id=entity_id or uuid.uuid4().hex, **values)
            if not entity.stored:  # The identifier of a name of the files.
                entity.id = uuid.uuid4().hex
            current = stored.get(entity.id)
            if current is None:
                same = by_owner.get(_owner_key(entity), [])
                if len(same) == 1:
                    current = same.pop()
            entity.info = self._card(
                path, current.info if current else None, notes)
            if entity.real and name_key(entity.real) not in {
                    name_key(other) for other in (entity.name, *entity.aliases)}:
                notes.append(("real_not_name", entity.real))
            result = self._add("entity", name, ADDED, notes)
            # As the backup has it: the names are shared with the tags at the
            # end, when they are restored too.
            saved = self._store(
                result, lambda: self.store.save_entity(entity, shared=False))
            self.kept["entities"].add(entity.id)
            if saved is None:
                if current is not None:
                    self.kept["entities"].add(current.id)
                continue
            self.by_entity[saved.id] = result
            result.status = change_status(
                current and current.to_record(), saved.to_record())
            if current is not None and current.id != saved.id:
                self.store.delete_entity(current.id)

    def restore_credits(self):
        """Store how the values are split."""
        for record in self.backup.credits:
            values, notes = check_record(record, _CREDIT_FIELDS)
            value = values.get("value", "")
            key = name_key(value)
            names = values.get("names")
            problem = None
            if not key:
                problem = ("missing_name", "")
            elif key in self.kept["credits"]:
                problem = ("repeated", value)
            elif names is None:
                # Without names the value would credit nobody.
                problem = ("invalid_field", "names")
            if problem is not None:
                if key:
                    self.kept["credits"].add(key)
                if ("not_record", "") not in notes and problem not in notes:
                    notes.append(problem)
                self._add("credit", value, FAILED, notes)
                continue
            self.kept["credits"].add(key)
            current = self.before["credits"].get(key)
            after = clean_names(names)
            result = self._add("credit", value, change_status(
                current and list(current[1]), after), notes)
            if result.status != UNCHANGED:
                self._store(result, lambda: self.store.set_credit(value, names))
            if result.status != FAILED:
                self.by_credit[key] = result

    def restore_tags(self):
        """Store the aliases, the real name and the card of the tags."""
        for record in self.backup.tags:
            values, notes = check_record(record, _TAG_FIELDS)
            tag = values.get("tag", "").strip("/ ")
            if not tag or tag in self.kept["tags"]:
                if ("not_record", "") not in notes:
                    notes.append(("repeated", tag) if tag
                                 else ("missing_name", ""))
                self._add("tag", tag, FAILED, notes)
                continue
            self.kept["tags"].add(tag)
            current_card = self.before["tag_cards"].get(tag)
            current_names = self.before["aliases"].get(tag, ([], None))
            aliases = []
            for alias in values.get("aliases", ()):
                try:
                    aliases.append(clean_alias(alias))
                except AliasError:
                    notes.append(("alias_separator", alias))
            real = values.get("real")
            if real and resolve_real_name(tag, aliases, real) is None:
                notes.append(("real_not_name", real))
                real = None
            info = self._card(values.get("card"), current_card, notes)
            result = self._add("tag", tag, ADDED, notes)
            names = self._store(result, lambda: self.store.put_tag(
                tag, aliases, real, info))
            if names is None:
                continue
            self.by_tag[tag] = result
            known = current_card is not None or current_names != ([], None)
            result.status = change_status(
                (list(current_names[0]), current_names[1], current_card)
                if known else None, (*names, info))

    def restore_templates(self):
        """Store the templates of the cards."""
        for record in self.backup.templates:
            values, notes = check_record(record, _TEMPLATE_FIELDS)
            name = values.get("name", "").strip()
            path = posixpath.normpath(values.get("file", ""))
            text = None
            if ("not_record", "") in notes:
                pass
            elif not name:
                notes.append(("missing_name", ""))
            elif name in self.kept["templates"]:
                notes.append(("repeated", name))
            else:
                self.kept["templates"].add(name)
                if path not in self.backup.files:
                    notes.append(("missing_card", values.get("file", "")))
                else:
                    text = self.backup.text(path)
                    if text is None:
                        notes.append(("unreadable_text", path))
            if text is None:
                self._add("template", name, FAILED, notes)
                continue
            result = self._add("template", name, change_status(
                self.before["templates"].get(name), text), notes)
            if result.status != UNCHANGED:
                self._store(result,
                            lambda: self.store.save_template(name, text))

    def remove_others(self):
        """Remove the records that the backup does not have."""
        for entity in self.before["entities"]:
            # Those replaced by one of the backup are no longer there.
            if entity.id not in self.kept["entities"] and \
                    self.store.delete_entity(entity.id):
                self._add("entity", entity.name, REMOVED)
        for key, (value, _names) in self.before["credits"].items():
            if key not in self.kept["credits"]:
                self.store.set_credit(value, None)
                self._add("credit", value, REMOVED)
        for tag in sorted({*self.before["aliases"], *self.before["tag_cards"]}):
            if tag not in self.kept["tags"]:
                self.store.put_tag(tag)
                self._add("tag", tag, REMOVED)
        for name in self.before["templates"]:
            if name not in self.kept["templates"]:
                self.store.delete_template(name)
                self._add("template", name, REMOVED)

    def remove_unused_cards(self, every):
        """Delete the cards that the restoration left without use.

        Args:
            every (bool): Also those that nothing used before.
        """
        def used(data):
            return {entity.info for entity in data["entities"]} | set(
                data["tag_cards"].values())

        after = self.store.read_all()
        unused = set(after["cards"]) - used(after) - set(self.cards.values())
        if not every:
            unused &= used(self.before)
        self.store.delete_cards(unused)
        for info in sorted(unused):
            title = after["cards"][info].strip().partition("\n")[0].strip("# ")
            self._add("card", title or info, REMOVED)

    def check_index(self, harvest, known_tags):
        """Add a note to what was restored and the index does not have."""
        after = self.store.read_all()
        known = set()
        for tag in known_tags:
            while tag and tag not in known:
                known.add(tag)
                tag = tag.rpartition("/")[0]
        catalog = Catalog(harvest, EntityIndex(
            after["entities"], after["credits"], self.store.alias_index()))
        for entity_id, result in self.by_entity.items():
            person = catalog.person(entity_id)
            if person is not None:
                found = person.total_count()
                result.notes += [("missing_tag", tag)
                                 for tag in person.entity.tags
                                 if tag not in known]
            else:
                found = len(catalog.album(entity_id).files)
            if not found:
                result.notes.append(("no_files", ""))
        values = {name_key(value) for by_value in harvest.values.values()
                  for value in by_value}
        for key, result in self.by_credit.items():
            if key not in values:
                result.notes.append(("missing_value", ""))
        for tag, result in self.by_tag.items():
            if tag not in known:
                result.notes.append(("missing_tag", tag))


def restore_backup(store, backup, harvest=None, known_tags=(),
                   remove_others=False):
    """Put a backup in a store.

    Each record of the backup takes the place of the one with the same
    identifier, value, tag or name; an entity without it, the place of the
    only one with its name. A record that cannot be restored, whole or in
    part, does not stop the others. Everything is written at once: an
    unexpected error leaves the store as it was.

    Args:
        store (TagInformationStore): The store.
        backup (Backup): The backup (see read_backup).
        harvest (Harvest | None): The names of the index, to tell what they
            do not have; None does not compare them.
        known_tags (Iterable[str]): Every existing tag.
        remove_others (bool): Remove what the backup does not have, so the
            store is left as it was when the backup was written.

    Returns:
        Report: What was done with each record.
    """
    with store.batch():
        restorer = _Restorer(store, backup)
        restorer.restore_cards()
        restorer.restore_entities()
        restorer.restore_credits()
        restorer.restore_tags()
        restorer.restore_templates()
        if remove_others:
            restorer.remove_others()
        # A backup older than the shared names has other aliases in each.
        store.share_all_names()
        restorer.remove_unused_cards(every=remove_others)
        if harvest is not None:
            restorer.check_index(harvest, known_tags)
    return Report(restorer.results, index_checked=harvest is not None)
