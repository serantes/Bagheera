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

A name is looked for as a phrase (``author:"Arthur C. Clarke"``): its
words together and in that order, in one value of the property. Baloo 6.32
and later miss a phrase in a property with several values (the artists of a
duet) unless they are patched (see the Bagheera Search manual, "A phrase is
not found in a property with several values").

The terms are short when the names harvest is available (see
bagheerainfo.core.catalog): only the spellings found in each property are
added, and a spelling is left out when another one is part of it (Baloo
finds a phrase inside a longer value). Without the harvest every name of
the entity is looked for in every property, and so it is, with the spellings
of the harvest, when Baloo has changed its index since the harvest was read:
a file indexed later may have any of the names in any property.

Functions:
    load_entity_index: Read the stored entities.
    load_harvest_catalog: Join the names harvest with the entities.
    load_entity_catalog: Read the entities and the names harvest.
    catalog_is_current: Whether the harvest has every file of the index.
    entity_loaders: Functions that read them when they are needed, from the
        names table when it is up to date.
    mentions_entities: Whether a query has person or album terms.
    entity_query: The query that finds the files of an entity.
    album_query: The query that finds the files of an album.
    expand_entity_terms: Expand the person and album terms of a query.
    add_entity_names: Add the names of the entities to file properties.
    names_of_tags: The names of the people linked to the tags of a file.

The modules of the entities, the catalog and the store are loaded when they
are needed: most searches name nobody, and loading them took a tenth of the
start of Bagheera Search.
"""
import functools
import os
import re
import unicodedata

from bagheerainfo.core.log import LazyLogger
from bagheerainfo.core.names import (
    ALBUM_PROPERTY, MUSIC_ROLES, PERSON_ROLES, ROLE_GROUPS, name_key)
from bagheerainfo.core.paths import harvest_path, names_table_path
from bagheerainfo.core.store_lock import STORE_LOCK

from ..alias_tools import alias_tools

logger = LazyLogger(__name__)

#: The names harvest read when no other is given.
DEFAULT_HARVEST_PATH = harvest_path()

#: The names of the entities and the harvest, by name.
DEFAULT_NAMES_TABLE_PATH = names_table_path()

#: Lowercase query names of the person properties.
ROLE_BY_LOWER = {role.lower(): role for role in PERSON_ROLES}

_PROPERTY_NAMES = sorted(
    [*ROLE_BY_LOWER, *ROLE_GROUPS, ALBUM_PROPERTY.lower()], key=len,
    reverse=True)

# A person or album term ("author:Clarke", person="Arthur C. Clarke").
# Quoted texts are matched first, so a term inside another term's value is
# skipped (as in alias_tools). An apostrophe only opens one where a value starts
# ("author:O'Brien", see quotes.starts_quote).
_TERM_PATTERN = re.compile(
    r"\"[^\"]*\"|(?<![^\s=!:<>(])'[^']*'|"
    r"\b(?P<prop>" + "|".join(_PROPERTY_NAMES) + r")[ \t]*(?P<op>==|=|:)"
    r"[ \t]*(?P<value>\"[^\"]*\"|'[^']*'|[^\s()\"]+)",
    re.IGNORECASE)

# A word as Baloo splits a text: letters and digits, with the apostrophes
# and middle dots inside a word ("O'Brian", "Nel·lo") and the points and
# commas between digits ("3.00"). Symbols ("◀", "$") and the rest of the
# punctuation ("R.R.", "E-Young") separate words.
_LETTERS = r"(?:[^\W_]|[\u0300-\u036f])+"
_WORD = re.compile(_LETTERS + r"(?:(?:['’·]|(?<=\d)[.,](?=\d))" + _LETTERS + r")*")


def _baloo_words(text):
    """Return the words Baloo compares a text by (no case nor accents)."""
    text = unicodedata.normalize("NFKD", str(text).casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return tuple(_WORD.findall(text))


def _contains(words, part):
    """Return whether a word sequence contains another one."""
    size = len(part)
    if not size or size > len(words):
        return False
    return any(words[start:start + size] == part
               for start in range(len(words) - size + 1))


def _minimal_phrases(phrases, values=None, current=True):
    """Return the phrases Baloo needs to find some values.

    Without values, the phrases that do not contain another one. With
    values, the phrases found in some value, without those containing
    another one, plus the values no phrase is found in.

    Args:
        phrases (Iterable[str]): Candidate names.
        values (Iterable[str] | None): Values of the files.
        current (bool): Whether those are the values of every file; when
            not, the phrases found in no value are kept too.

    Returns:
        list[str]: The phrases, in their order (the values last).
    """
    candidates = []
    seen = set()
    for phrase in phrases:
        words = _baloo_words(phrase)
        if words and words not in seen:
            seen.add(words)
            candidates.append((phrase, words))
    value_words = None
    if values is not None:
        value_words = [(value, _baloo_words(value)) for value in values]
    if value_words is not None and current:
        candidates = [(phrase, words) for phrase, words in candidates
                      if any(_contains(found, words)
                             for _value, found in value_words)]
    kept = [(phrase, words) for phrase, words in candidates
            if not any(other != words and _contains(words, other)
                       for _phrase, other in candidates)]
    result = [phrase for phrase, _words in kept]
    if value_words is not None:
        for value, words in value_words:
            if words and not any(_contains(words, other)
                                 for _phrase, other in kept):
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
    """Return the term that finds a name in a property: a phrase."""
    return f"{prop}{op}{_quote(name)}"


def _role_phrases(catalog, row, entity, role, current):
    """Return the phrases that find an entity in a property.

    The names of the linked tags find the entity, but are not looked for
    in the properties: the last level of "People/Clarke" would find every
    Clarke.
    """
    if catalog is None or row is None:
        return _minimal_phrases(entity.names())
    values = row.values.get(role) or ()
    if not values and current:
        return []
    names = [*entity.names(), *(name for name, _count in row.spelling_counts())]
    return _minimal_phrases(names, values, current)


def entity_terms(entity, roles, catalog=None, op=":", include_tags=False,
                 written=None, current=True):
    """Return the Baloo terms that find the files of an entity.

    Args:
        entity (Entity): The entity.
        roles (Iterable[str]): Properties looked in.
        catalog (Catalog | None): The names harvest joined with the
            entities; without it every name is looked for in every property.
        op (str): Operator of the terms.
        include_tags (bool): Add the tags linked to the entity.
        written (str | None): A name already looked for, left out.
        current (bool): Whether the catalog has every file of the index
            (see catalog_is_current).

    Returns:
        list[str]: The terms, without repeating one.
    """
    row = catalog.person(entity.id) if catalog is not None else None
    # The name written finds the same files.
    skipped = _baloo_words(written) if written else None
    terms = []
    for role in roles:
        for phrase in _role_phrases(catalog, row, entity, role, current):
            if skipped and _baloo_words(phrase) == skipped:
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

    The terms use "=": a name of one word is a whole word, not the start of
    longer ones ("Blue" is not "Blues"); with several words ":" and "=" are
    the same phrase.

    Returns:
        str: An OR of the terms of entity_terms; empty when there is none.
    """
    return _or(entity_terms(entity, roles, catalog, "=", include_tags))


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
    # Whole words, as in entity_query.
    query = _or([_term("album", "=", title) for title in phrases])
    if row.artist and _baloo_words(row.artist):
        prop = (row.artist_role or "AlbumArtist").lower()
        return f"{query} AND {_term(prop, '=', row.artist)}", None
    return query, row.folder


def _unquoted(value):
    if len(value) > 1 and value[0] in "\"'" and value[-1] == value[0]:
        return value[1:-1]
    return value


def find_entities(catalog, index, name, role=None, current=True):
    """Return the entities a name stands for in a query.

    The stored entities and the spellings found in the files with that name
    first; otherwise the only entity sharing a loose form with it (see
    bagheerainfo.core.names.variant_keys).

    Args:
        catalog (Catalog | None): The names harvest joined with the entities.
        index (EntityIndex): The stored entities.
        name (str): The name.
        role (str | None): The property it is looked for in.
        current (bool): Whether the catalog has every file of the index;
            when not, a stored entity may be in a property where the catalog
            has no file of it.

    Returns:
        list[tuple[Entity, PersonRow | None]]: The entities and their rows.
    """
    if catalog is not None:
        rows = catalog.find_persons(name, role)
        if not rows:
            rows = catalog.variant_matches(name, role)
            if len(rows) != 1:
                rows = []
        found = [(row.entity, row) for row in rows]
        if not current:
            known = {entity.id for entity, _row in found}
            found += [(entity, catalog.person(entity.id))
                      for entity in index.stored_for_name(name, role)
                      if entity.id not in known]
        return found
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


def expand_entity_terms(query_text, index, catalog=None, current=True):
    """Expand the person and album terms of a Baloo query.

    ``author:"Arthur Clarke"`` becomes an OR of the term and the spellings
    of the entity; ``person:`` and ``musician:`` terms, which Baloo does not
    know, always become an OR of real properties (also without entities).

    Args:
        query_text (str | None): A Baloo query.
        index (EntityIndex | None): The stored entities.
        catalog (Catalog | None): The names harvest joined with them.
        current (bool): Whether the catalog has every file of the index (see
            catalog_is_current). When not, the names are looked for in every
            property, not only in those where the catalog has them.

    Returns:
        str | None: The query with the terms expanded.
    """
    if not query_text:
        return query_text
    if index is None:
        if catalog is not None:
            index = catalog.index
        else:
            from bagheerainfo.core.entities import EntityIndex
            index = EntityIndex()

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
        found = find_entities(catalog, index, value, role, current)
        if group is None:
            terms = [match.group(0)]
            for entity, row in found:
                for term in entity_terms(entity, [role], catalog, op,
                                         written=value, current=current):
                    if term not in terms:
                        terms.append(term)
            return _or(terms)
        terms = []
        for entity, row in found:
            roles = [item for item in group if row is None
                     or item in row.roles()] \
                if catalog and current else list(group)
            for term in entity_terms(entity, roles, catalog, op,
                                     include_tags=prop == "person",
                                     current=current):
                if term not in terms:
                    terms.append(term)
        # An entity found only by a loose form of the name does not have it
        # as written, but a file that the catalog does not have may.
        unknown = catalog is not None and not current \
            and not catalog.find_persons(value)
        if (not terms or unknown) and _baloo_words(value):
            terms += [term for item in group if (
                term := _term(item.lower(), op, value)) not in terms]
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


def names_of_tags(tags, index):
    """Return the names of the people linked to some tags.

    A person linked to a level of a tag is in its subtags too, as Baloo finds
    them by the ``tags=`` term of a person (see entity_terms).

    Args:
        tags (Iterable[str]): The full tags of a file, as written: a word of
            a tag may be another tag.
        index (EntityLookups): The stored entities.

    Returns:
        list[str]: The names, without repeating one.
    """
    names = {}  # In order, without repeated ones.
    for tag in tags:
        levels = tag.split("/")
        for depth in range(1, len(levels) + 1):
            for entity in index.entities_for_tag("/".join(levels[:depth])):
                names.update(dict.fromkeys(index.person_names(entity)))
    return list(names)


def _value_names(values, index, role):
    """Return the values of a property and the names of their entities."""
    names = [str(value) for value in values]
    for value in values if index is not None else ():
        for name, entity in index.resolve_value(value, role):
            for item in (name, *index.person_names(entity)):
                if item not in names:
                    names.append(item)
    return names


# The most values whose names are kept (see add_entity_names).
_MOST_VALUES = 8192


def add_entity_names(info, index, tag_names=(), known=None):
    """Add to the properties of a file the names of their entities.

    HAVING compares the properties of each file: a value crediting an
    entity gets the entity's names too, so ``author==Arthur Clarke`` holds
    for "Arthur C. Clarke & Gentry Lee" when Clarke has that alias. The
    virtual ``person`` and ``musician`` properties get every name of their
    properties, and ``person`` those of the people linked to the tags too.

    Args:
        info (dict): Properties of a file by lowercase name; modified.
        index (EntityIndex | None): The stored entities; without them only
            the virtual properties are added.
        tag_names (Iterable[str]): The names of the people linked to the
            tags of the file (see names_of_tags).
        known (dict | None): The names of the values already seen with that
            index, which are kept there: the files of an album have the same
            ones, and looking for them took longer than reading the files.
    """
    known = {} if known is None else known
    groups = {name: [] for name in ROLE_GROUPS}
    for lower, role in ROLE_BY_LOWER.items():
        if lower not in info:
            continue
        raw = info[lower]
        values = raw if isinstance(raw, list) else [raw]
        key = (role, *values)
        names = known.get(key)
        if names is None:
            names = _value_names(values, index, role)
            if len(known) >= _MOST_VALUES:
                known.clear()
            known[key] = names
        info[lower] = names = list(names)
        groups["person"].extend(names)
        if role in MUSIC_ROLES:
            groups["musician"].extend(names)
    groups["person"].extend(tag_names)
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
    from bagheerainfo.core.entities import EntityIndex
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
    from bagheerainfo.core.catalog import Catalog, Harvest
    harvest = Harvest.load(harvest_file or DEFAULT_HARVEST_PATH)
    return Catalog(harvest, index) if harvest is not None else None


def catalog_is_current(catalog):
    """Return whether a catalog has every file of the Baloo index: whether
    its names harvest was read from the index as it is now.

    Args:
        catalog (Catalog | None): The catalog, or None, which has nothing
            that can be old.
    """
    if catalog is None:
        return True
    # Here: it is needed only by a query with person terms.
    from ..harvest_tools import harvest_is_current
    return harvest_is_current(catalog.harvest)


def load_entity_catalog(path=None, harvest_file=None, alias_index=None):
    """Read the stored entities and the names harvest.

    Returns:
        tuple[EntityIndex, Catalog | None]: The entities, and the catalog
        when there is a harvest (see load_entity_index and
        load_harvest_catalog).
    """
    index = load_entity_index(path, alias_index)
    return index, load_harvest_catalog(index, harvest_file)


def entity_loaders(alias_index=None):
    """Return functions that read the entities and the names harvest.

    Most searches have no person nor album terms, and reading the entities
    took longer than some of them: BagheeraSearcher calls these functions the
    first time a search needs what they return. Each one reads only once.

    They read from the names table (see bagheerainfo.core.names_table) the
    names that the search asks for. When the entities, the aliases or the
    harvest have changed since the table was made, they read everything, and
    the second one makes the table again for the next searches.

    Args:
        alias_index (AliasIndex | None): The tag aliases (names of the
            linked tags), those of alias_tools.load_alias_index. Without
            them the table, which has them, is not used.

    Returns:
        tuple[Callable[[], EntityLookups], Callable[[], PersonLookups | None]]:
        The entity_index and entity_catalog arguments of BagheeraSearcher.
    """
    @functools.cache
    def table():
        # Before anything else is read: if something changes meanwhile, the
        # table made has an old state and is not used.
        state = None if alias_index is None else _names_state()
        if state is None:
            return None, None
        from bagheerainfo.core.names_table import open_table
        return state, open_table(DEFAULT_NAMES_TABLE_PATH, state)

    @functools.cache
    def index():
        _state, names = table()
        return names.index if names is not None else \
            load_entity_index(alias_index=alias_index)

    @functools.cache
    def catalog():
        state, names = table()
        if names is not None:
            return names.catalog
        result = load_harvest_catalog(index())
        if state is not None:
            _write_names_table(state, index(), result)
        return result

    return index, catalog


def _names_state():
    """Return what identifies what the names table is made of, or None when
    it cannot be known.

    It changes with every write to the tag information store, which has the
    entities and the aliases, with every harvest, and with the version of
    the rules that compare the names.
    """
    from bagheerainfo.core.names_table import TABLE_VERSION
    path = alias_tools.DEFAULT_TAG_INFO_PATH
    try:
        store = _file_state(os.path.join(path, "data.mdb"))
        if store is not None:
            # The number of the last transaction: LMDB may write one without
            # changing the size or, within the same instant, the time.
            store = [store[0], _last_transaction(path)]
        harvest = _file_state(DEFAULT_HARVEST_PATH)
    except Exception:  # noqa: BLE001 - searching must work without the table
        logger.warning("Could not read the state of the names", exc_info=True)
        return None
    return [TABLE_VERSION, unicodedata.unidata_version, store, harvest]


def _file_state(path):
    try:
        status = os.stat(path)
    except FileNotFoundError:
        return None
    return [status.st_ino, status.st_size, status.st_mtime_ns]


def _last_transaction(path):
    import lmdb
    with STORE_LOCK:
        store = alias_tools.opened_store(path)
        if store is None:
            with lmdb.open(path, readonly=True, max_dbs=8, create=False) as env:
                return env.info()["last_txnid"]
    return store.env.info()["last_txnid"]


def _write_names_table(state, index, catalog):
    from bagheerainfo.core.names_table import write_table
    try:
        write_table(DEFAULT_NAMES_TABLE_PATH, state, index, catalog)
    except Exception:  # noqa: BLE001 - it only makes the next search slower
        logger.warning("Could not write the names table %s",
                       DEFAULT_NAMES_TABLE_PATH, exc_info=True)


def _read_entities(path):
    with STORE_LOCK:
        store = alias_tools.opened_store(path)
        if store is None:
            return _read_stored_entities(path)
    return store.entity_records()


def _read_stored_entities(path):
    if not os.path.isfile(os.path.join(path, "data.mdb")):
        return [], {}
    try:
        import lmdb
        from bagheerainfo.core.entities import (
            credit_key, decode_credit, decode_entity)
        env = lmdb.open(path, readonly=True, max_dbs=8, create=False)
        try:
            with env.begin() as txn:
                entities = [decode_entity(key.decode("utf-8"), value) for
                            key, value in _read_db(env, txn, b"entities")]
                records = [(key, decode_credit(value)) for
                           key, value in _read_db(env, txn, b"credits")]
        finally:
            env.close()
    except Exception:  # noqa: BLE001 - searching must work without entities
        logger.warning("Could not read the entities from %s", path,
                       exc_info=True)
        return [], {}
    return [entity for entity in entities if entity is not None], \
        {credit_key(key, record): record
         for key, record in records if record is not None}


def _read_db(env, txn, name):
    """Return the keys and the values of a database; none if it is missing."""
    import lmdb
    try:
        db = env.open_db(name, txn=txn, create=False)
    except lmdb.NotFoundError:
        return []
    return [(bytes(key), bytes(value)) for key, value in txn.cursor(db)]
