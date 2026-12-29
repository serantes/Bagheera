"""
Tag aliases in Bagheera Search.

The aliases themselves (record format, comparison form, AliasIndex) live in
bagheerainfo.core.aliases, re-exported here; this module adds what only the
search needs: the expansion of the tags terms of a Baloo query and the
reading of the stored aliases.

Functions:
    expand_tag_aliases: Add to a Baloo query the tags of its aliases.
    load_alias_index: Read the aliases of the tag information store.
"""
import os
import re
import sys

from bagheerainfo.core.aliases import (  # noqa: F401 - re-exported
    ALIASES_DB_NAME, FORBIDDEN_ALIAS_CHARACTERS, AliasError, AliasIndex, clean_alias,
    clean_aliases, decode_aliases, encode_aliases, normalize_name,
    resolve_real_name, tag_name)
from bagheerainfo.core.log import LazyLogger
from bagheerainfo.core.paths import tag_info_path
from bagheerainfo.core.store_lock import STORE_LOCK

logger = LazyLogger(__name__)

#: Tag information store read when no other path is given (its data folder
#: follows BAGHEERA_DATA_DIR, see bagheerainfo.core.paths).
DEFAULT_TAG_INFO_PATH = tag_info_path()


# A tags term of a Baloo query ("tags:Anita", tags="Ana García"...). Quoted
# texts are matched first, so a term inside another term's value is skipped. An
# apostrophe only opens one where a value starts ("tags:O'Brien", see
# quotes.starts_quote).
_TAG_TERM_PATTERN = re.compile(
    r"\"[^\"]*\"|(?<![^\s=!:<>(])'[^']*'|"
    r"\b(?P<prop>tags?)[ \t]*(?P<op>==|=|:)[ \t]*"
    r"(?P<value>\"[^\"]*\"|'[^']*'|[^\s()\"]+)",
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


def opened_store(path):
    """Return the tag information store that this process has open, or None.

    Loading the store takes longer than many searches: when nobody has loaded
    it, nobody has opened it either.
    """
    store = sys.modules.get("bagheerainfo.core.store")
    find = getattr(store, "opened_store", None)
    return find(path) if find is not None else None


def load_alias_index(path=None):
    """Read the aliases of the tag information store.

    When this process already has the store open (see
    bagheerainfo.core.store.get_store), its index is used: LMDB does not
    allow opening an environment twice in one process. Otherwise the
    environment is opened read-only and closed again.

    Args:
        path (str | None): The tag information environment;
            DEFAULT_TAG_INFO_PATH by default.

    Returns:
        AliasIndex: The aliases; empty when there are none or they cannot be
        read.
    """
    path = path or DEFAULT_TAG_INFO_PATH
    with STORE_LOCK:
        store = opened_store(path)
        if store is None:
            return _read_alias_index(path)
    # This process already has the store open (a GUI application searching):
    # LMDB does not allow opening it again.
    return store.alias_index()


def _read_alias_index(path):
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
