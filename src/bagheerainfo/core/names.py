"""
Names of the people, groups and albums found in the metadata of the files.

The values of the metadata properties are written by other people and
programs, so one person appears with several spellings ("Dean R. Koontz",
"Dean Koontz", "Stanisław Lem", "Stanislaw Lem") and one value may credit
several people ("Arthur C. Clarke & Gentry Lee"). This module holds the
rules that compare and split those names, without Qt.

Three levels are used:

* name_key: the identity of a name. Case, diacritics, full-width forms,
  katakana versus hiragana (see aliases.normalize_name) and the Latin letters
  NFD does not decompose (ł, ø, ß...) are ignored. Two values with the same
  key are the same entity unless the user separates them.
* variant_keys: looser forms used to suggest that two names are the same
  entity (without middle initials, inverted "Family, Given" order, without
  "Jr."). They are never applied without the user's confirmation.
* split_credits: the names credited by one value, with the separators of
  each kind of property.

Attributes:
    AUTHOR_ROLES: Properties whose values are authors.
    MUSIC_ROLES: Properties whose values are musicians.
    PERSON_ROLES: Every property whose values are people or groups.
    ALBUM_PROPERTY: Property holding the album title.
    ROLE_GROUPS: Virtual properties of Bagheera Search and their properties.
"""
import functools
import re

from .aliases import normalize_name

AUTHOR_ROLES = ("Author",)
MUSIC_ROLES = ("Artist", "AlbumArtist", "Composer", "Lyricist", "Performer",
               "Ensemble", "Arranger", "Conductor")
PERSON_ROLES = AUTHOR_ROLES + MUSIC_ROLES
ALBUM_PROPERTY = "Album"
ALBUM_ARTIST_PROPERTY = "AlbumArtist"
ARTIST_PROPERTY = "Artist"
YEAR_PROPERTY = "ReleaseYear"

#: Virtual properties of Bagheera Search (lowercase) and the properties they
#: look in.
ROLE_GROUPS = {
    "musician": MUSIC_ROLES,
    "person": PERSON_ROLES,
}

# Latin letters that Unicode does not decompose into a base letter and a
# combining mark, so normalize_name keeps them: "Stanisław" and "Stanislaw"
# would be different names. Applied after casefold.
_FOLDED_LETTERS = str.maketrans({
    "ł": "l", "ø": "o", "đ": "d", "ħ": "h", "ı": "i", "ŀ": "l", "æ": "ae",
    "œ": "oe", "þ": "th", "ð": "d",
})

_WORD = re.compile(r"[^\W_]+")

# Generational suffixes left out of the variant keys ("Walter M. Miller Jr.").
_SUFFIXES = frozenset(("jr", "sr", "ii", "iii", "iv"))

# Values that credit nobody in particular (comparison form of their words).
_IGNORED_KEYS = frozenset((
    "aa vv", "vv aa", "varios", "varios autores", "varios artistas",
    "various", "various artists", "unknown", "unknown artist",
    "desconocido", "artista desconocido", "autor desconocido",
))

# Separators of the people credited by one value. EPUB authors are joined
# with " & "; in music " & " usually is part of a group's name ("Simon &
# Garfunkel"), so only the featuring forms split there.
_AUTHOR_SEPARATORS = re.compile(r"\s+&\s+|\s*;\s*")
_MUSIC_SEPARATORS = re.compile(
    r"\s*;\s*|\s+(?:feat\.?|ft\.?|featuring)\s+", re.IGNORECASE)


@functools.lru_cache(maxsize=65536)
def name_key(text):
    """Return the identity form of a name.

    Args:
        text (str | None): A name.

    Returns:
        str: The comparison form of aliases.normalize_name with the Latin
        letters that Unicode does not decompose replaced ("ł" by "l"...).
    """
    return normalize_name(text).translate(_FOLDED_LETTERS)


def name_words(text):
    """Return the words of the identity form of a name."""
    return _WORD.findall(name_key(text))


def _inverted(key):
    """Return "Given Family" for a "Family, Given" key, or None."""
    if "&" in key or key.count(",") != 1:
        return None
    family, given = (part.strip() for part in key.split(","))
    if not family or not given:
        return None
    return f"{given} {family}"


@functools.lru_cache(maxsize=65536)
def variant_keys(text, eastern=False):
    """Return the loose forms of a name, to suggest equal names.

    The forms are made of the words of the name only, so "J.R.R. Tolkien"
    and "J. R. R. Tolkien" share one. Besides, the inverted "Family, Given"
    order ("Clarke, Arthur C."), the name without generational suffixes and,
    when two words or more remain, without one-letter words ("Dean R.
    Koontz" gives "dean koontz").

    Args:
        text (str): A name.
        eastern (bool): Add the name with its two words swapped, for names
            written with the family name first or last ("Yoshida Hiroyuki").

    Returns:
        frozenset[str]: The loose forms; none for a name without words.
    """
    key = name_key(text)
    candidates = [key]
    inverted = _inverted(key)
    if inverted:
        candidates.append(inverted)
    result = set()
    for candidate in candidates:
        words = _WORD.findall(candidate)
        words = [word for word in words if word not in _SUFFIXES] or words
        if not words:
            continue
        result.add(" ".join(words))
        long_words = [word for word in words if len(word) > 1]
        if 2 <= len(long_words) < len(words):
            result.add(" ".join(long_words))
        if eastern and len(words) == 2:
            result.add(" ".join(reversed(words)))
    return frozenset(result)


def is_ignored_name(text):
    """Return whether a name credits nobody ("AA. VV.", "Unknown"...)."""
    words = name_words(text)
    return not words or " ".join(words) in _IGNORED_KEYS


def split_credits(value, role):
    """Return the names credited by a value of a property.

    Args:
        value (object): The value, as read from the index.
        role (str): The property (see PERSON_ROLES); other properties are
            never split.

    Returns:
        list[str]: The names, without surrounding or repeated spaces.
    """
    text = " ".join(str(value).split())
    if not text:
        return []
    if role in AUTHOR_ROLES:
        if "&" not in text and ";" not in text:
            return [text]  # Nearly all of them.
        parts = _AUTHOR_SEPARATORS.split(text)
    elif role in MUSIC_ROLES:
        parts = _MUSIC_SEPARATORS.split(text)
    else:
        parts = [text]
    return [part.strip() for part in parts if part and part.strip()]


def clean_name(text):
    """Return a name with single spaces, or an empty text."""
    return " ".join(str(text or "").split())


def clean_names(names, exclude=()):
    """Return names tidied, without empty or repeated ones (by name_key).

    Args:
        names (Iterable[str]): The names, in order.
        exclude (Iterable[str]): Names left out (an entity's own name).

    Returns:
        list[str]: The names, in their order.
    """
    seen = {name_key(name) for name in exclude}
    result = []
    for name in names:
        text = clean_name(name)
        key = name_key(text)
        if key and key not in seen:
            seen.add(key)
            result.append(text)
    return result
