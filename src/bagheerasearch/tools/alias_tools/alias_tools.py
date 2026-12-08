"""
Tag aliases shared by Bagheera Image Viewer and Bagheera Search.

Any tag can have aliases: other names of what it stands for. A person may
have a nickname, a former or stage name or the name in another script; a
place, its official and its common name ("Kinkaku-ji" and "Rokuon-ji"); any
other tag, its synonyms. One of the names can be marked as the real name.
Nothing here depends on the kind of tag. They are stored
by Bagheera Image Viewer in the "aliases" database of its tag information
LMDB environment, keyed by the full tag, and never written to the images.

This module holds what both applications need, without Qt: the record
format, the comparison form of names and an in-memory index for lookups.
Bagheera Search reads the stored aliases with load_alias_index.

Classes:
    AliasError: An alias that cannot be stored.
    AliasIndex: The aliases of every tag, with lookups by name.

Functions:
    normalize_name: Comparison form of a name.
    tag_name: Last level of a tag.
    clean_alias: Validate and tidy one alias.
    clean_aliases: Validate and tidy the aliases of a tag.
    resolve_real_name: The spelling of a real name among the names of a tag.
    encode_aliases: Record of the aliases of a tag.
    decode_aliases: Aliases and real name of a record.
    expand_tag_aliases: Add to a Baloo query the tags of its aliases.
    load_alias_index: Read the aliases stored by Bagheera Image Viewer.
"""
import json
import logging
import os
import re
import unicodedata

try:
    from bagheeraview.paths import data_dir
except ImportError:
    # Bagheera Search installed without the viewer: the aliases are still
    # read from the viewer's folder, if another installation created it.
    def data_dir():
        """Return the data folder of Bagheera Image Viewer."""
        override = os.environ.get("BAGHEERA_DATA_DIR", "").strip()
        if override:
            return os.path.abspath(os.path.expanduser(override))
        xdg = os.environ.get("XDG_DATA_HOME", "")
        if not os.path.isabs(xdg):
            xdg = os.path.expanduser("~/.local/share")
        return os.path.join(xdg, "iserantes", "bagheeraview")

logger = logging.getLogger(__name__)

#: Named database of the tag information environment holding the aliases.
ALIASES_DB_NAME = b"aliases"

#: Tag information environment of Bagheera Image Viewer (its data folder
#: follows BAGHEERA_DATA_DIR, see bagheeraview.paths).
DEFAULT_TAG_INFO_PATH = os.path.join(data_dir(), "tag_information")

#: Characters an alias cannot contain: they separate the levels of a tag
#: and the tags of a file.
FORBIDDEN_ALIAS_CHARACTERS = "/,"

# Combining marks ignored when names are compared: the diacritics of the
# Latin, Greek and Cyrillic scripts. Marks of other scripts are kept:
# removing the Japanese voiced sound marks would make "が" and "か" equal.
_DIACRITIC_RANGES = (
    (0x0300, 0x036F), (0x1AB0, 0x1AFF), (0x1DC0, 0x1DFF), (0x20D0, 0x20FF),
    (0xFE20, 0xFE2F))

# Katakana to hiragana, so either way of writing a Japanese name matches.
_KATAKANA_TO_HIRAGANA = {code: code - 0x60 for code in range(0x30A1, 0x30F7)}
_KATAKANA_TO_HIRAGANA.update({0x30FD: 0x309D, 0x30FE: 0x309E})


def _is_diacritic(char):
    code = ord(char)
    return any(low <= code <= high for low, high in _DIACRITIC_RANGES)


def normalize_name(text):
    """Return the form used to compare names.

    Case, Latin diacritics ("Kōno" matches "Kono"), full-width and
    half-width forms, katakana versus hiragana and repeated spaces are
    ignored.

    Args:
        text (str | None): A name.

    Returns:
        str: The comparison form; empty for an empty name.
    """
    text = unicodedata.normalize("NFKC", text or "").casefold()
    text = text.translate(_KATAKANA_TO_HIRAGANA)
    text = "".join(char for char in unicodedata.normalize("NFD", text)
                   if not _is_diacritic(char))
    return " ".join(unicodedata.normalize("NFC", text).split())


def tag_name(tag):
    """Return the last level of a tag: the name it is known by."""
    return tag.rsplit("/", 1)[-1]


class AliasError(ValueError):
    """An alias that cannot be stored.

    Attributes:
        alias (str): The alias as given.
        reason (str): ``"empty"`` or ``"separator"`` (it contains one of
            FORBIDDEN_ALIAS_CHARACTERS).
    """

    def __init__(self, alias, reason):
        super().__init__(f"Invalid alias {alias!r}: {reason}")
        self.alias = alias
        self.reason = reason


def clean_alias(alias):
    """Validate one alias and tidy its spaces.

    Args:
        alias (str): The alias.

    Returns:
        str: The alias with single spaces and no leading or trailing ones.

    Raises:
        AliasError: When it is empty or contains a separator.
    """
    text = " ".join(str(alias).split())
    if not text:
        raise AliasError(alias, "empty")
    if any(char in text for char in FORBIDDEN_ALIAS_CHARACTERS):
        raise AliasError(alias, "separator")
    return text


def clean_aliases(tag, aliases):
    """Return the aliases of a tag ready to be stored.

    Spaces are tidied (see clean_alias). Empty aliases, repeated ones and
    the tag's own name are dropped, comparing with normalize_name; the order
    is kept.

    Args:
        tag (str): The full tag.
        aliases (Iterable[str]): Its aliases.

    Returns:
        list[str]: The aliases to store.

    Raises:
        AliasError: When an alias contains a separator.
    """
    seen = {normalize_name(tag_name(tag))}
    result = []
    for alias in aliases:
        try:
            text = clean_alias(alias)
        except AliasError as exc:
            if exc.reason == "empty":
                continue
            raise
        key = normalize_name(text)
        if key and key not in seen:
            seen.add(key)
            result.append(text)
    return result


def resolve_real_name(tag, aliases, name):
    """Return the spelling of a real name among the names of a tag.

    Args:
        tag (str): The full tag.
        aliases (Iterable[str]): Its aliases.
        name (str | None): The real name, compared with normalize_name.

    Returns:
        str | None: The tag's own name or the matching alias, or ``None``
        when ``name`` is empty or is not one of the names of the tag.
    """
    key = normalize_name(name)
    if not key:
        return None
    for candidate in (tag_name(tag), *aliases):
        if normalize_name(candidate) == key:
            return candidate
    return None


def encode_aliases(aliases, real_name=None):
    """Return the stored record of the aliases of a tag.

    Args:
        aliases (Iterable[str]): The aliases, as returned by clean_aliases.
        real_name (str | None): The real name, if one is marked.

    Returns:
        bytes: UTF-8 JSON ``{"aliases": [...], "real": "..."}``.
    """
    record = {"aliases": list(aliases)}
    if real_name:
        record["real"] = real_name
    return json.dumps(record, ensure_ascii=False).encode("utf-8")


def decode_aliases(value):
    """Return the aliases and the real name of a stored record.

    Args:
        value (bytes | None): The record.

    Returns:
        tuple[list[str], str | None]: The aliases and the real name; a
        missing or unreadable record has neither.
    """
    if not value:
        return [], None
    try:
        record = json.loads(bytes(value).decode("utf-8"))
        aliases = [alias for alias in record.get("aliases", [])
                   if isinstance(alias, str) and alias]
        real_name = record.get("real")
    except (UnicodeDecodeError, ValueError, AttributeError):
        logger.warning("Ignoring an unreadable alias record")
        return [], None
    if not isinstance(real_name, str) or not real_name:
        real_name = None
    return aliases, real_name


class AliasIndex:
    """The aliases of every tag, with lookups by name.

    Names are compared with normalize_name. An alias may belong to several
    tags (two people called "Grandma").
    """

    def __init__(self, entries=None):
        """Build the index.

        Args:
            entries (Mapping[str, tuple[list[str], str | None]] | None): Tag
                to its aliases and real name, as stored.
        """
        self._entries = {}
        # tag -> ((alias, comparison form), ...)
        self._normalized = {}
        # comparison form -> tags having that alias
        self._tags_by_name = {}
        for tag, (aliases, real_name) in (entries or {}).items():
            if not aliases and not real_name:
                continue
            self._entries[tag] = (tuple(aliases), real_name)
            normalized = tuple((alias, normalize_name(alias))
                               for alias in aliases)
            self._normalized[tag] = normalized
            for _alias, key in normalized:
                self._tags_by_name.setdefault(key, set()).add(tag)

    def __bool__(self):
        return bool(self._entries)

    def __len__(self):
        return len(self._entries)

    def tags(self):
        """Return the tags with aliases or a real name."""
        return list(self._entries)

    def aliases(self, tag):
        """Return the aliases of a tag, in their order."""
        entry = self._entries.get(tag)
        return list(entry[0]) if entry else []

    def inherited_aliases(self, tag):
        """Return the aliases of a tag and of every level above it.

        The aliases of a level apply to its subtags: "Travel/Xapón/Kyoto"
        gets those of "Travel" and "Travel/Xapón" as well as its own.

        Args:
            tag (str): The full tag.

        Returns:
            list[str]: The aliases, from the top level down, without
            repeating one.
        """
        if not self._entries:
            return []
        result = []
        levels = tag.split("/")
        for depth in range(1, len(levels) + 1):
            for alias in self.aliases("/".join(levels[:depth])):
                if alias not in result:
                    result.append(alias)
        return result

    def real_name(self, tag):
        """Return the real name marked for a tag, or ``None``."""
        entry = self._entries.get(tag)
        return entry[1] if entry else None

    def tags_for(self, name):
        """Return the tags having an alias equal to a name, sorted."""
        return sorted(self._tags_by_name.get(normalize_name(name), ()))

    def matching_aliases(self, tag, text):
        """Return the aliases of a tag that contain a text.

        Args:
            tag (str): The full tag.
            text (str): The text looked for, compared with normalize_name.

        Returns:
            list[str]: The matching aliases; none for an empty text.
        """
        needle = normalize_name(text)
        if not needle:
            return []
        return [alias for alias, key in self._normalized.get(tag, ())
                if needle in key]


# A tags term of a Baloo query ("tags:Anita", tags="Ana García"...). Quoted
# texts are matched first, so a term inside another term's value is skipped.
_TAG_TERM_PATTERN = re.compile(
    r"\"[^\"]*\"|'[^']*'|"
    r"\b(?P<prop>tags?)[ \t]*(?P<op>==|=|:)[ \t]*"
    r"(?P<value>\"[^\"]*\"|'[^']*'|[^\s()\"']+)",
    re.IGNORECASE)


def expand_tag_aliases(query_text, alias_index):
    """Add to a Baloo query the tags of the aliases it looks for.

    Each ``tags:`` or ``tags=`` term whose value is an alias becomes an OR
    of the term and the tags that have that alias, so a tag is found by any
    of its names. The term itself is kept: images may carry the alias as a
    tag of their own. An alias of several tags finds all of them.

    An alias stands for a whole value, never for a level of a path: if
    "Travel/Xapón" has the alias "Nihon", ``tags:Nihon`` is expanded but
    ``tags:"Travel/Nihon/Kyoto"`` is left as written and does not find
    "Travel/Xapón/Kyoto". ``tags:Nihon`` does find it: Baloo matches the
    subtags of a ``tags=`` value.

    Args:
        query_text (str | None): A Baloo query.
        alias_index (AliasIndex | None): The aliases.

    Returns:
        str | None: The query with the alias terms expanded.
    """
    if not query_text or not alias_index:
        return query_text

    def expand(match):
        if match.group("prop") is None:
            return match.group(0)
        value = match.group("value")
        if len(value) > 1 and value[0] in "\"'" and value[-1] == value[0]:
            value = value[1:-1]
        # A tag with a double quote cannot be written in a Baloo query.
        tags = [tag for tag in alias_index.tags_for(value) if '"' not in tag]
        if not tags:
            return match.group(0)
        terms = [match.group(0)] + [f'tags="{tag}"' for tag in tags]
        return "(" + " OR ".join(terms) + ")"

    return _TAG_TERM_PATTERN.sub(expand, query_text)


def load_alias_index(path=None):
    """Read the aliases stored by Bagheera Image Viewer.

    The environment is opened read-only. LMDB does not allow opening an
    environment twice in one process, so Bagheera Image Viewer, which keeps
    it open, builds its index from its own store instead of calling this.

    Args:
        path (str | None): The tag information environment;
            DEFAULT_TAG_INFO_PATH by default.

    Returns:
        AliasIndex: The aliases; empty when there are none or they cannot be
        read.
    """
    path = path or DEFAULT_TAG_INFO_PATH
    if not os.path.isfile(os.path.join(path, "data.mdb")):
        return AliasIndex()
    try:
        import lmdb
        env = lmdb.open(path, readonly=True, max_dbs=8, create=False)
        try:
            try:
                db = env.open_db(ALIASES_DB_NAME, create=False)
            except lmdb.NotFoundError:
                return AliasIndex()
            with env.begin(db=db) as txn:
                entries = {bytes(key).decode("utf-8"): decode_aliases(value)
                           for key, value in txn.cursor()}
        finally:
            env.close()
    except Exception:  # noqa: BLE001 - searching must work without aliases
        logger.warning("Could not read the aliases from %s", path,
                       exc_info=True)
        return AliasIndex()
    return AliasIndex(entries)
