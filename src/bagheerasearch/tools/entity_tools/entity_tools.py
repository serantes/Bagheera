"""
Names of people, groups and albums in Bagheera Search.

A person property term of a Baloo query (``author:"Arthur Clarke"``) finds
its entity (see bagheerainfo.core.entities) and becomes an OR of the
spellings of that entity, so a person is found by any of their names. Two
virtual properties look in several properties at once:

* ``musician:`` looks in every music property (Artist, AlbumArtist,
  Composer, Lyricist, Performer, Ensemble, Arranger and Conductor);
* ``person:`` looks in every person property (Author and the music ones)
  and in the tags linked to the entity.

An ``album:`` term also finds the other names of the stored albums with
that title.

A name is looked for by its words, all of them in the property
(``(author:"Arthur" AND author:"C" AND author:"Clarke")``), split as Baloo
splits them: Baloo does not always find a name as a phrase (not in a file
with several values of the property, nor next to symbols, as in
"◀꼬깔이" or "A$AP Ferg").

The terms are short when the names harvest is available (see
bagheerainfo.core.catalog): only the spellings found in each property are
added, and a spelling is left out when the words of another one are part of
its words. Without the harvest every name of the entity is looked for in
every property.

Functions:
    load_entity_index: Read the stored entities.
    load_harvest_catalog: Join the names harvest with the entities.
    load_entity_catalog: Read the entities and the names harvest.
    mentions_entities: Whether a query has person or album terms.
    entity_query: The query that finds the files of an entity.
    album_query: The query that finds the files of an album.
    expand_entity_terms: Expand the person and album terms of a query.
    add_entity_names: Add the names of the entities to file properties.
"""
import logging
import os
import re
import unicodedata

from bagheerainfo.core.catalog import Catalog, Harvest
from bagheerainfo.core.entities import (
    EntityIndex, decode_credit, decode_entity)
from bagheerainfo.core.names import (
    ALBUM_PROPERTY, MUSIC_ROLES, PERSON_ROLES, ROLE_GROUPS, name_key)
from bagheerainfo.core.paths import harvest_path
from bagheerainfo.core.store import opened_store

from ..alias_tools import alias_tools

logger = logging.getLogger(__name__)

#: The names harvest read when no other is given.
DEFAULT_HARVEST_PATH = harvest_path()

#: Lowercase query names of the person properties.
ROLE_BY_LOWER = {role.lower(): role for role in PERSON_ROLES}

_PROPERTY_NAMES = sorted(
    [*ROLE_BY_LOWER, *ROLE_GROUPS, ALBUM_PROPERTY.lower()], key=len,
    reverse=True)

# A person or album term ("author:Clarke", person="Arthur C. Clarke").
# Quoted texts are matched first, so a term inside another term's value is
# skipped (as in alias_tools).
_TERM_PATTERN = re.compile(
    r"\"[^\"]*\"|'[^']*'|"
    r"\b(?P<prop>" + "|".join(_PROPERTY_NAMES) + r")[ \t]*(?P<op>==|=|:)"
    r"[ \t]*(?P<value>\"[^\"]*\"|'[^']*'|[^\s()\"']+)",
    re.IGNORECASE)

# A word as Baloo splits a text: letters and digits, with the apostrophes
# and middle dots inside a word ("O'Brian", "Nel·lo") and the points and
# commas between digits ("3.00"). Symbols ("◀", "$") and the rest of the
# punctuation ("R.R.", "E-Young") separate words.
_LETTERS = r"(?:[^\W_]|[\u0300-\u036f])+"
_WORD = re.compile(_LETTERS + r"(?:(?:['’·]|(?<=\d)[.,](?=\d))" + _LETTERS + r")*")


def _name_words(name):
    """Return the words of a name, as written."""
    return _WORD.findall(unicodedata.normalize("NFC", str(name)))


def _baloo_words(text):
    """Return the words Baloo compares a text by (no case nor accents)."""
    text = unicodedata.normalize("NFKD", str(text).casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return tuple(_WORD.findall(text))


def _minimal_phrases(phrases, values=None):
    """Return the names Baloo needs to find some values.

    A name finds a value that has all its words (see _term). Without
    values, the names whose words do not include those of another one. With
    values, the names found in some value, without those whose words include
    another one's, plus the values no name is found in.

    Args:
        phrases (Iterable[str]): Candidate names.
        values (Iterable[str] | None): Values of the files.

    Returns:
        list[str]: The names, in their order (the values last).
    """
    candidates = []
    seen = set()
    for phrase in phrases:
        words = frozenset(_baloo_words(phrase))
        if words and words not in seen:
            seen.add(words)
            candidates.append((phrase, words))
    value_words = None
    if values is not None:
        value_words = [(value, frozenset(_baloo_words(value)))
                       for value in values]
        candidates = [(phrase, words) for phrase, words in candidates
                      if any(words <= found for _value, found in value_words)]
    kept = [(phrase, words) for phrase, words in candidates
            if not any(other < words for _phrase, other in candidates)]
    result = [phrase for phrase, _words in kept]
    if value_words is not None:
        for value, words in value_words:
            if words and not any(other <= words for _phrase, other in kept):
                kept.append((value, words))
                result.append(value)
    return result


def _quote(value):
    """Return a name in double quotes, a phrase for Baloo.

    Baloo has no escapes, and a double quote is one more word separator for
    it: the double quotes of a name are written as spaces.
    """
    return '"' + " ".join(str(value).replace('"', " ").split()) + '"'


def _term(prop, op, name):
    """Return the term that finds a name in a property: all its words.

    Baloo does not always find a name as a phrase: not in a file with
    several values of the property, nor when a word is next to a symbol
    ("◀꼬깔이") or has quotes ('"Joliet" Jake Blues').
    """
    words = _name_words(name)
    if not words:
        return f"{prop}{op}{_quote(name)}"
    if len(words) == 1:
        return f'{prop}{op}"{words[0]}"'
    return "(" + " AND ".join(f'{prop}{op}"{word}"' for word in words) + ")"


def _role_phrases(catalog, row, entity, role):
    """Return the names whose words find an entity in a property.

    The names of the linked tags find the entity, but are not looked for
    in the properties: the last level of "People/Clarke" would find every
    Clarke.
    """
    if catalog is None or row is None:
        return _minimal_phrases(entity.names())
    values = row.values.get(role)
    if not values:
        return []
    names = [*entity.names(), *(name for name, _count in row.spelling_counts())]
    return _minimal_phrases(names, values)


def entity_terms(entity, roles, catalog=None, op=":", include_tags=False,
                 written=None):
    """Return the Baloo terms that find the files of an entity.

    Args:
        entity (Entity): The entity.
        roles (Iterable[str]): Properties looked in.
        catalog (Catalog | None): The names harvest joined with the
            entities; without it every name is looked for in every property.
        op (str): Operator of the terms.
        include_tags (bool): Add the tags linked to the entity.
        written (str | None): A name already looked for, left out.

    Returns:
        list[str]: The terms, without repeating one.
    """
    row = catalog.person(entity.id) if catalog is not None else None
    # A word written finds the same files as its term; a phrase may find
    # fewer (see _term).
    skipped = frozenset(_baloo_words(written)) if written else None
    terms = []
    for role in roles:
        for phrase in _role_phrases(catalog, row, entity, role):
            words = frozenset(_baloo_words(phrase))
            if skipped and len(words) == 1 and words == skipped:
                continue
            term = _term(role.lower(), op, phrase)
            if term not in terms:
                terms.append(term)
    if include_tags:
        for tag in entity.tags:
            if '"' not in tag:
                terms.append(f'tags={_quote(tag)}')
    return terms


def _or(terms):
    if not terms:
        return ""
    return terms[0] if len(terms) == 1 else "(" + " OR ".join(terms) + ")"


def entity_query(entity, roles, catalog=None, include_tags=False):
    """Return the Baloo query that finds the files of an entity.

    Returns:
        str: An OR of the terms of entity_terms; empty when there is none.
    """
    return _or(entity_terms(entity, roles, catalog, ":", include_tags))


def album_query(row):
    """Return the query and the folder that find the files of an album.

    Args:
        row (AlbumRow): The album.

    Returns:
        tuple[str, str | None]: The Baloo query and the folder the search
        is limited to (for albums without artist).
    """
    titles = [row.entity.name, *row.titles, *row.entity.aliases]
    phrases = _minimal_phrases(titles)
    query = _or([_term("album", ":", title) for title in phrases])
    if row.artist and _baloo_words(row.artist):
        prop = (row.artist_role or "AlbumArtist").lower()
        return f"{query} AND {_term(prop, ':', row.artist)}", None
    return query, row.folder


def _unquoted(value):
    if len(value) > 1 and value[0] in "\"'" and value[-1] == value[0]:
        return value[1:-1]
    return value


def find_entities(catalog, index, name, role=None):
    """Return the entities a name stands for in a query.

    The stored entities and the spellings found in the files with that name
    first; otherwise the only entity sharing a loose form with it (see
    bagheerainfo.core.names.variant_keys).

    Returns:
        list[tuple[Entity, PersonRow | None]]: The entities and their rows.
    """
    if catalog is not None:
        rows = catalog.find_persons(name, role)
        if not rows:
            rows = catalog.variant_matches(name, role)
            if len(rows) != 1:
                rows = []
        return [(row.entity, row) for row in rows]
    entities = index.stored_for_name(name, role)
    if not entities:
        entities = index.stored_for_variant(name, role)
        if len(entities) != 1:
            entities = []
    return [(entity, None) for entity in entities]


def mentions_entities(query_text):
    """Return whether a query has person or album terms to expand."""
    return bool(query_text) and any(
        match.group("prop") for match in _TERM_PATTERN.finditer(query_text))


def expand_entity_terms(query_text, index, catalog=None):
    """Expand the person and album terms of a Baloo query.

    ``author:"Arthur Clarke"`` becomes an OR of the term and the spellings
    of the entity; ``person:`` and ``musician:`` terms, which Baloo does not
    know, always become an OR of real properties (also without entities).

    Args:
        query_text (str | None): A Baloo query.
        index (EntityIndex | None): The stored entities.
        catalog (Catalog | None): The names harvest joined with them.

    Returns:
        str | None: The query with the terms expanded.
    """
    if not query_text:
        return query_text
    if index is None:
        index = catalog.index if catalog is not None else EntityIndex()

    def expand(match):
        prop = match.group("prop")
        if prop is None:
            return match.group(0)
        prop = prop.lower()
        op = match.group("op")
        op = "=" if op == "==" else op
        value = _unquoted(match.group("value"))
        if prop == ALBUM_PROPERTY.lower():
            return _expand_album(match.group(0), value, op, index)
        group = ROLE_GROUPS.get(prop)
        role = None if group else ROLE_BY_LOWER[prop]
        found = find_entities(catalog, index, value, role)
        if group is None:
            terms = [match.group(0)]
            for entity, row in found:
                for term in entity_terms(entity, [role], catalog, op,
                                         written=value):
                    if term not in terms:
                        terms.append(term)
            return _or(terms)
        terms = []
        for entity, row in found:
            roles = [item for item in group if row is None
                     or item in row.roles()] if catalog else list(group)
            for term in entity_terms(entity, roles, catalog, op,
                                     include_tags=prop == "person"):
                if term not in terms:
                    terms.append(term)
        if not terms and _baloo_words(value):
            terms = [_term(item.lower(), op, value) for item in group]
        return _or(terms) or match.group(0)

    return _TERM_PATTERN.sub(expand, query_text)


def _expand_album(term, title, op, index):
    names = []
    for entity in index.albums_for_title(title):
        names.extend(entity.names())
    phrases = [name for name in _minimal_phrases([title, *names])
               if name_key(name) != name_key(title)]
    if not phrases:
        return term
    return _or([term, *(_term("album", op, name) for name in phrases)])


def add_entity_names(info, index):
    """Add to the properties of a file the names of their entities.

    HAVING compares the properties of each file: a value crediting an
    entity gets the entity's names too, so ``author==Arthur Clarke`` holds
    for "Arthur C. Clarke & Gentry Lee" when Clarke has that alias. The
    virtual ``person`` and ``musician`` properties get every name of their
    properties.

    Args:
        info (dict): Properties of a file by lowercase name; modified.
        index (EntityIndex | None): The stored entities; without them only
            the virtual properties are added.
    """
    groups = {name: [] for name in ROLE_GROUPS}
    for lower, role in ROLE_BY_LOWER.items():
        if lower not in info:
            continue
        raw = info[lower]
        values = raw if isinstance(raw, list) else [raw]
        names = [str(value) for value in values]
        for value in values if index is not None else ():
            for name, entity in index.resolve_value(value, role):
                for item in (name, *entity.names()):
                    if item not in names:
                        names.append(item)
        info[lower] = names
        groups["person"].extend(names)
        if role in MUSIC_ROLES:
            groups["musician"].extend(names)
    for name, names in groups.items():
        info.setdefault(name, names)


def load_entity_index(path=None, alias_index=None):
    """Read the stored entities.

    The store already open in this process is used when there is one (see
    alias_tools.load_alias_index); otherwise it is opened read-only and
    closed again.

    Args:
        path (str | None): The tag information store; the one of the
            aliases when None (alias_tools.DEFAULT_TAG_INFO_PATH).
        alias_index (AliasIndex | None): The tag aliases (names of the
            linked tags).

    Returns:
        EntityIndex: The entities; empty when the store cannot be read.
    """
    entities, credits = _read_entities(
        path or alias_tools.DEFAULT_TAG_INFO_PATH)
    return EntityIndex(entities, credits, alias_index)


def load_harvest_catalog(index, harvest_file=None):
    """Join the names harvest with the entities.

    Args:
        index (EntityIndex): The stored entities.
        harvest_file (str | None): The names harvest; DEFAULT_HARVEST_PATH
            when None.

    Returns:
        Catalog | None: The catalog; None without a harvest.
    """
    harvest = Harvest.load(harvest_file or DEFAULT_HARVEST_PATH)
    return Catalog(harvest, index) if harvest is not None else None


def load_entity_catalog(path=None, harvest_file=None, alias_index=None):
    """Read the stored entities and the names harvest.

    Returns:
        tuple[EntityIndex, Catalog | None]: The entities, and the catalog
        when there is a harvest (see load_entity_index and
        load_harvest_catalog).
    """
    index = load_entity_index(path, alias_index)
    return index, load_harvest_catalog(index, harvest_file)


def _read_entities(path):
    store = opened_store(path)
    if store is not None:
        return store.entity_records()
    if not os.path.isfile(os.path.join(path, "data.mdb")):
        return [], {}
    try:
        import lmdb
        env = lmdb.open(path, readonly=True, max_dbs=8, create=False)
        try:
            with env.begin() as txn:
                entities = _read_db(env, txn, b"entities", decode_entity, True)
                credits = _read_db(env, txn, b"credits", decode_credit, False)
        finally:
            env.close()
    except Exception:  # noqa: BLE001 - searching must work without entities
        logger.warning("Could not read the entities from %s", path,
                       exc_info=True)
        return [], {}
    return [entity for entity in entities.values() if entity is not None], \
        {key: record for key, record in credits.items() if record is not None}


def _read_db(env, txn, name, decode, with_key):
    import lmdb
    try:
        db = env.open_db(name, txn=txn, create=False)
    except lmdb.NotFoundError:
        return {}
    result = {}
    for key, value in txn.cursor(db):
        text = bytes(key).decode("utf-8")
        result[text] = decode(text, value) if with_key else decode(value)
    return result
