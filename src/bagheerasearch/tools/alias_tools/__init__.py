"""Person aliases shared by Bagheera Image Viewer and Bagheera Search."""
from .alias_tools import (
    ALIASES_DB_NAME, FORBIDDEN_ALIAS_CHARACTERS, AliasError, AliasIndex,
    clean_alias, clean_aliases, decode_aliases, encode_aliases,
    expand_tag_aliases, load_alias_index, normalize_name, resolve_real_name,
    tag_name)

__all__ = [
    "ALIASES_DB_NAME", "FORBIDDEN_ALIAS_CHARACTERS", "AliasError",
    "AliasIndex", "clean_alias", "clean_aliases", "decode_aliases",
    "encode_aliases", "expand_tag_aliases", "load_alias_index",
    "normalize_name", "resolve_real_name", "tag_name",
]
