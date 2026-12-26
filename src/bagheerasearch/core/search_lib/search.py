"""
Bagheera Search Library
A Python interface for the Baloo search wrapper.
"""

import ctypes
import datetime
from collections.abc import Callable, Iterable, Iterator, Sequence
import itertools
import json
import os
import re
import struct
import threading
import time
from collections import Counter
from operator import eq, ge, gt, le, lt, ne
from os import stat as stat_path
from stat import S_ISDIR

from ...tools.alias_tools import expand_tag_aliases
from ...tools.entity_tools import (
    ROLE_BY_LOWER, add_entity_names, catalog_is_current, expand_entity_terms,
    mentions_entities, names_of_tags)
from bagheerainfo.core.log import LazyLogger
from bagheerainfo.core.names import ROLE_GROUPS
from ...tools.baloo_tools import (
    BalooTools, get_dates, get_mime_type, get_mtimes, get_newest_day,
    get_original_tags, get_properties, get_range_counts, get_value_keys,
    get_xattr_terms, has_folder_id, has_slow_mime_type, list_tags, top_folders)
from ...tools.baloo_tools.baloo_tools import (
    FILE_TYPES, PROPERTIES_ID_MAP, fold_text, normalize_text, property_keys)
from ..baloo_library import find_library
from ..query_parser_lib import parse_date
from ..quotes import split_quoted
from .having_parser import Quoted, parse_having

import lmdb

logger = LazyLogger(__name__)
_baloo_wrapper_lock = threading.Lock()


def with_alias_tags(tags: list, alias_index) -> list:
    """Add to the tags of a file the aliases of those tags.

    The aliases of a level apply to its subtags (see
    AliasIndex.inherited_aliases): a file tagged "Travel/Xapón/Kyoto" gets
    the aliases of "Travel/Xapón", as Baloo finds it by ``tags="Travel/Xapón"``.
    The aliases are expanded like the tags themselves (every word, and
    without accents; see BalooTools._expand_tags), so HAVING clauses compare
    them as if the file had them as tags.

    Args:
        tags: The expanded tags of a file (see BalooTools.get_xattr_terms).
        alias_index: The aliases (see alias_tools.AliasIndex), or None.

    Returns:
        The tags plus the alias terms.
    """
    if not tags or not alias_index:
        return tags
    aliases = [alias for tag in tags for alias in alias_index.inherited_aliases(tag)]
    if not aliases:
        return tags
    return sorted(set(tags) | set(BalooTools._expand_tags(aliases)))


# Operators that hold when the value is not there: on a list of values
# (tags) they must hold for every item, so ``tags!=X`` is ``NOT tags=X``.
_NEGATIVE_OPERATORS = frozenset(("!=", "!:"))
_ORDER_OPERATORS = {">": gt, "<": lt, ">=": ge, "<=": le}


def _is_empty(value):
    """Checks if a value is None, an empty string, or an empty list."""
    return value is None or (isinstance(value, (str, list)) and not value)


def _is_empty_value(r_val):
    """Whether a right value is empty ("" in the expression, or a property
    without a value): it checks for a value instead (see _single_comparator).
    A zero is a value."""
    if isinstance(r_val, str):
        return not r_val.strip()
    return r_val is None or (isinstance(r_val, list) and not r_val)


# A number written as text: digits with an optional sign, decimals and
# exponent. Not "nan", "inf" or "1_000", which float() also takes.
_NUMBER_TEXT = re.compile(r"\s*[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?\s*")


def _as_number(value):
    """Return a value as a number when it is one (or a text of one), else
    None. Values of both kinds compare as numbers (see _single_comparator)."""
    kind = type(value)
    if kind is int or kind is float:
        return value
    if kind is str or isinstance(value, str):
        if _NUMBER_TEXT.fullmatch(value):
            return float(value)
    return None


def _shown_range(number: float) -> tuple:
    """Return the least and the greatest value that are shown as a number.

    Many decimals are kept in the index with the precision of the metadata
    of the photos: an aperture of 3.3 is 3.299999952316284 there. They are
    the number too, with every operator.
    """
    try:
        single = struct.unpack("f", struct.pack("f", number))[0]
    except OverflowError:
        return number, number
    if float(number).is_integer():
        return number, number
    return min(number, single), max(number, single)


# The fewest characters that ":" takes in Baloo as the start of a longer word
# or, in the properties with decimals, of a longer number.
_FEWEST_START = 3


def _number_finder(number, text):
    """Return a function telling whether ':' finds a number in a value.

    Baloo finds a number, not its digits: "rating:1" is not 10. One with
    decimals is also found by how it starts: "framerate:29.9" finds 29.97.
    Other values are texts, where the digits are looked for ("title:19").

    Args:
        number: The number looked for.
        text: The number as it was written.
    """
    start = text.strip()
    is_start = len(start) >= _FEWEST_START
    least, greatest = _shown_range(number)

    def finds(l_val):
        kind = type(l_val)
        if kind is int:
            return l_val == number
        if kind is float:
            return least <= l_val <= greatest or \
                is_start and str(l_val).startswith(start)
        return l_val is not None and text in fold_text(l_val)
    return finds


def _single_comparator(op, r_val):
    """Return a function comparing one value with a fixed right value.

    Two numbers (or texts of numbers) compare as numbers with '=', '!=',
    '>', '<', '>=' and '<='; other values compare as texts, whatever their
    case and their accents, as Baloo does (see fold_text). '==' compares the
    exact texts, and ':' and '!:' look for a text, or for a number in the
    properties that have one (see _number_finder). A number with decimals is
    the one that is shown (see _shown_range).

    Everything that depends only on the right value (its folded and numeric
    forms) is worked out once, not once per file.
    """
    if _is_empty_value(r_val):
        # An empty value checks whether the property has a value.
        if op in ("=", ":", "=="):
            return _is_empty
        if op in _NEGATIVE_OPERATORS:
            return lambda l_val: not _is_empty(l_val)
        return lambda l_val: False

    r_number = _as_number(r_val)
    least, greatest = (None, None) if r_number is None \
        else _shown_range(r_number)
    if op == "==":
        r_text = str(r_val)
        if least != greatest and r_text == repr(r_number):
            return lambda l_val: str(l_val) == r_text or \
                type(l_val) is float and least <= l_val <= greatest
        return lambda l_val: l_val is not None and str(l_val) == r_text

    r_text = fold_text(r_val)
    if op in _ORDER_OPERATORS or (op in ("=", "!=") and r_number is not None):
        compare = _ORDER_OPERATORS.get(op) or (eq if op == "=" else ne)
        compare_numbers = compare
        if least != greatest:
            if op in ("=", "!="):
                is_equal = op == "="
                compare_numbers = lambda l_number, _number: (  # noqa: E731
                    least <= l_number <= greatest) is is_equal
            else:
                r_number = greatest if op in (">", "<=") else least

        def ordered(l_val):
            if l_val is None:
                return op == "!="
            if r_number is not None:
                l_number = _as_number(l_val)
                if l_number is not None:
                    return compare_numbers(l_number, r_number)
            return compare(fold_text(l_val), r_text)
        return ordered

    if op in (":", "!:") and r_number is not None:
        finds = _number_finder(r_number, r_text)
        return finds if op == ":" else lambda l_val: not finds(l_val)
    if op == "=":
        return lambda l_val: l_val is not None and fold_text(l_val) == r_text
    if op == ":":
        return lambda l_val: l_val is not None and r_text in fold_text(l_val)
    if op == "!=":
        return lambda l_val: l_val is None or fold_text(l_val) != r_text
    if op == "!:":
        return lambda l_val: l_val is None or r_text not in fold_text(l_val)
    return lambda l_val: False


def _value_comparator(op, r_val):
    """Return a function comparing a property value (one value or a list)
    with a fixed right value.

    The right value is a list too when it is the one of another property
    ("albumartist!=artist"): a positive operator needs a pair of values that
    match, and a negative one, that every pair does.
    """
    every = op in _NEGATIVE_OPERATORS
    if isinstance(r_val, list):
        values = [value for value in r_val if not _is_empty_value(value)]
        if len(values) > 1:
            comparators = [_value_comparator(op, value) for value in values]
            combine = all if every else any
            return lambda l_val: combine(
                compare(l_val) for compare in comparators)
        r_val = values[0] if values else None
    single = _single_comparator(op, r_val)

    def compare(l_val):
        if isinstance(l_val, list):
            if not l_val:
                return single(None)
            if every:
                return all(map(single, l_val))
            return any(map(single, l_val))
        return single(l_val)
    return compare


# The words of a mime type, as Baloo keeps them ("application/epub+zip").
_MIME_TYPE_WORD = re.compile(r"[^\W_]+")
_MIME_TYPE_OPERATORS = frozenset(("=", "==", "!=", ":", "!:"))


def _mime_type_words(value: str) -> list:
    """Return the words of a whole mime type ("image/jpeg"), without
    repeating one, or an empty list when the value is a single word."""
    words = list(dict.fromkeys(_MIME_TYPE_WORD.findall(value)))
    return words if len(words) > 1 else []


def _mime_type_comparator(op, words):
    """Return a function comparing the mime type of a file with a whole one.

    The index has the words of the type of a file, sorted: '=' needs the
    same words ("application/zip" is not "application/epub+zip"), and ':'
    that the type has all of them, the last one maybe not finished.
    """
    if op != "==":
        words = [word.lower() for word in words]
    whole = frozenset(words)
    first, last = whole.difference(words[-1:]), words[-1]

    def holds(l_val):
        values = l_val if isinstance(l_val, list) else \
            _MIME_TYPE_WORD.findall(l_val or "")
        if op in (":", "!:"):
            return first.issubset(values) and \
                any(value.startswith(last) for value in values)
        # "+" is a word for Baloo.
        return whole == {value for value in values
                         if _MIME_TYPE_WORD.fullmatch(value)}
    if op in _NEGATIVE_OPERATORS:
        return lambda l_val: not holds(l_val)
    return holds


# HAVING conditions that Baloo can look for itself (see _baloo_term). Baloo
# reads the same values from its index, and its terms are only used to
# narrow the files the HAVING expression is evaluated on.
# The properties with integers, which Baloo compares as HAVING does.
_BALOO_NUMBER_KEYS = frozenset((
    "bitrate", "channels", "discnumber", "duration", "height", "imageorientation",
    "linecount", "pagecount", "photoisospeedratings", "rating", "releaseyear",
    "samplerate", "tracknumber", "width", "wordcount"))
# The properties with texts. Not those of people: HAVING sees other names in
# them (see add_entity_names).
_BALOO_TEXT_KEYS = frozenset((
    "album", "audiocodec", "colorspace", "comment", "copyright", "description",
    "generator", "genre", "label", "language", "manufacturer", "model",
    "pixelformat", "publisher", "subject", "title", "videocodec"))
_BALOO_DATE_KEYS = frozenset(("modified",))
_BALOO_ORDER_OPERATORS = frozenset(("=", "==", ":", ">", "<", ">=", "<="))
_INTEGER_VALUE = re.compile(r"\d+")
_DATE_VALUE = re.compile(r"\d{4}-\d{2}-\d{2}")
# Baloo finds nothing when a number does not fit in 64 bits: one with these
# digits always does.
_MOST_DIGITS = 18
# A word as Baloo stores it (letters and digits): a HAVING tag of that form
# is one of the words Baloo indexes for the tags of the file.
_WORD_VALUE = re.compile(r"[^\W_]+")
# The names a HAVING value can refer to (see _get_item_info).
_PROPERTY_NAMES = frozenset(
    [name.lower() for name in PROPERTIES_ID_MAP.values()]
    + ["path", "filename", "type", "mimetype", "tags", "rating",
       "usercomment", "changed", "modified"])


# The names a Baloo query can compare, and those of Bagheera that are written
# with them (see BagheeraSearcher.parse_properties).
_QUERY_NAMES = frozenset(
    [name.lower() for key, name in PROPERTIES_ID_MAP.items() if key != "0"]
    + ["content", "embeddedrating", "filename", "includefolder", "kind",
       "metadata", "mimetype", "modified", "mtime", "tag", "tags", "type",
       "usercomment", *ROLE_GROUPS])
# The names that only HAVING can compare.
_HAVING_NAMES = frozenset(("changed", "path"))
# The other names that Baloo gives to some properties.
_OTHER_NAMES = {"kind": "type", "mtime": "modified", "tag": "tags"}
# The names that only a Baloo query can compare: the index has their words,
# but not the values of a file.
QUERY_ONLY_NAMES = _QUERY_NAMES - _PROPERTY_NAMES - _OTHER_NAMES.keys() \
    - ROLE_GROUPS.keys()
# The dates of the metadata, which have a time: Baloo compares them as dates
# with ">" and "<", and as a text with ":".
_DATE_TIME_NAMES = frozenset((
    "creationdate", "imagedatetime", "photodatetimeoriginal"))
# The numbers with decimals, and those without them that HAVING does not leave
# to Baloo.
_DECIMAL_NAMES = frozenset((
    "aspectratio", "framerate", "photoaperturevalue", "photoexposurebiasvalue",
    "photoexposuretime", "photofnumber", "photofocallength",
    "photofocallengthin35mmfilm", "photogpsaltitude", "photogpslatitude",
    "photogpslongitude", "replaygainalbumgain", "replaygainalbumpeak",
    "replaygaintrackgain", "replaygaintrackpeak"))
_PIXEL_NAMES = frozenset(("photopixelxdimension", "photopixelydimension"))
_DAY_NAMES = frozenset(("changed", "modified"))
# The properties that Baloo compares with a number or a date, never with a
# word.
_NOT_TEXT_NAMES = _BALOO_NUMBER_KEYS | _PIXEL_NAMES | _DECIMAL_NAMES \
    | _DATE_TIME_NAMES | {"modified", "mtime"}
# The patterns that tell whether a property can have a value are texts: Python
# compiles, and keeps, those that a query needs. All of them took 2 ms.
# The numbers that Baloo reads: with ":" and "=" it looks for the word, which
# has no zeros before it, and what is not a letter or a digit ends a word.
_BALOO_WHOLE_ORDER = r"[+-]?[0-9]+"
_BALOO_WHOLE_WORD = r"[\W_]*(?:0|[1-9][0-9]*)[\W_]*"
_BALOO_NUMBER = r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
_BALOO_NUMBER_WORD = r"[\W_]*(?:0|[1-9][0-9]*)(?:\.[0-9]*)?[\W_]*"
_DECIMAL_TERM = (
    r"""(?i)(?P<quoted>"[^"]*"|(?<![^\s=!:<>(])'[^']*')|(?<![^\s(])(?P<name>"""
    + "|".join(sorted(_DECIMAL_NAMES, key=len, reverse=True))
    + r""")\s*(?P<op>==|>=|<=|=|:|>|<)\s*"""
    r"""(?P<value>"[^"]*"|'[^']*'|[^\s()<>:=]+)(?![^\s()])""")
# A date is three numbers with any separator between them.
_BALOO_DATE = r"([0-9]{4})[\W_]([0-9]{2})[\W_]([0-9]{2})(?:T[0-9]{2}.*)?"
# The start of a year.
_BALOO_YEAR = r"[\W_]*[0-9]{3,4}[\W_]*"
# HAVING compares the dates as texts: how one starts and, for ":", any part,
# as in the numbers.
_DATE_START = r"(?i)[0-9]{4}(?:-[0-9]{2}(?:-[0-9]{2}(?:T.*)?)?)?"
_DATE_PART = r"(?i)[0-9T:.-]+"
_NUMBER_PART = r"(?i)[0-9e.+-]+"


def _baloo_term(key, op, value):
    """Return a Baloo term that finds every file where the HAVING condition
    ``key op value`` holds (and maybe others: see _is_exact), or None.

    Returns:
        tuple | None: (key, value, Baloo term). For ``tags:value`` and for a
        tag of several words, the term is None and the value is (op, value):
        it depends on the tags in the index (see BagheeraSearcher._tags_with).
    """
    value = str(value)
    if key == "tags" and op == ":":
        return key, (op, value), None
    if op in _BALOO_ORDER_OPERATORS:
        # ":" finds a whole number too (see _number_finder).
        baloo_op = op if op in _ORDER_OPERATORS else "="
        if key in _BALOO_NUMBER_KEYS and _INTEGER_VALUE.fullmatch(value) \
                and len(value.lstrip("0")) <= _MOST_DIGITS:
            # Baloo finds nothing for "rating=05": the number is written
            # as Baloo reads it, while HAVING compares 05 as 5.
            return key, value, f"{key}{baloo_op}{int(value)}"
        if key in _BALOO_DATE_KEYS and _DATE_VALUE.fullmatch(value):
            return _baloo_date_term(key, op, value)
    # Baloo finds these words in the types that HAVING accepts, and in others
    # that have more.
    if key == "mimetype" and op in ("=", "==", ":") and value.isascii():
        words = _mime_type_words(value)
        if words:
            terms = [f"mimetype={word}" for word in words]
            if op == ":":
                terms[-1] = f"mimetype:{words[-1]}"
                if len(words[-1]) < _FEWEST_START:
                    del terms[-1]
            return key, value, " ".join(terms)
    # tags=X holds when a tag, a level or a word of a tag is X: Baloo
    # indexes every word of the tags, so tags:X finds the files with a word
    # X. Only for a single word, which is how Baloo splits the tags.
    # "½" is a word that Baloo writes as "1⁄2", which is not.
    if key == "tags" and op in ("=", "==") and _WORD_VALUE.fullmatch(value) \
            and _WORD_VALUE.fullmatch(fold_text(value)):
        return key, value, f"tags:{value}"
    if key == "tags" and op in ("=", "=="):
        return key, (op, value), None
    # A text has the words of the value, one by one: Baloo may miss a phrase
    # in a property with several values, and it splits the words of some
    # scripts, as the Japanese ones, into one. The name of a file is one value.
    if key in _BALOO_TEXT_KEYS and op in ("=", "==") and _as_number(value) is None:
        words = [word for word in dict.fromkeys(_tag_words(value))
                 if fold_text(word).isascii()]
        if words:
            return key, value, " ".join(f"{key}={word}" for word in words)
    if key == "filename" and op in ("=", "==") and '"' not in value \
            and any(map(str.isalnum, value)):
        return key, value, f'filename="{value}"'
    # Every type has a different name, and none is in another one.
    if key == "type" and op in ("=", "==", ":") and value.lower() in FILE_TYPES:
        return key, value, f"type:{value}"
    # The words of the mime type are the ones Baloo indexes. Not the one of
    # the files without a type in the index (see get_mime_type_baloo_name),
    # nor a number, which also equals other ways of writing it.
    if key == "mimetype" and op in ("=", "==") \
            and _WORD_VALUE.fullmatch(value) and value.isascii() \
            and value.lower() != "unknown" and _as_number(value) is None:
        return key, value, f"mimetype={value}"
    return None


def _is_exact(key, op, value) -> bool:
    """Whether the term of _baloo_term finds only the files where the HAVING
    condition holds: with only such conditions, there is nothing to evaluate."""
    if key in _BALOO_NUMBER_KEYS:
        # "rating==05" compares the texts.
        return op != "==" or value == str(int(value))
    if key == "mimetype":
        return op == "=" and _WORD_VALUE.fullmatch(value) is not None
    return key == "type" and op != "=="


def _baloo_date_term(key, op, value):
    """Return a Baloo term for a date comparison, or None.

    Baloo compares with the start of the day ("modified<=2023-12-31" leaves
    out that day) and may not use the same time zone: the term looks for a
    day more on each side, and the HAVING expression keeps the exact days.
    """
    try:
        day = datetime.date.fromisoformat(value)
        before = (day - datetime.timedelta(days=1)).isoformat()
        after = (day + datetime.timedelta(days=2)).isoformat()
    except (ValueError, OverflowError):
        return None
    if op in (">", ">="):
        return key, value, f"{key}>={before}"
    if op in ("<", "<="):
        return key, value, f"{key}<{after}"
    return key, value, f"{key}>={before} {key}<{after}"


# The most conditions sent to Baloo for "tags:text" (see
# BagheeraSearcher._tags_with).
_MOST_TAG_CONDITIONS = 500
# A term that finds no file: the ratings go up to 10.
_NO_FILE = "rating=11"
# What separates the words of a tag, for Baloo too.
_TAG_SEPARATORS = re.compile(r"[\s/_-]+")
# Baloo cuts the longer words.
_LONGEST_WORD = 25


def _tag_words(tag: str) -> list:
    """Return words of a tag or another text, in lowercase, that Baloo surely
    indexes as they are: maybe not all of them ("O'Brien" is left out)."""
    return [word for word in _TAG_SEPARATORS.split(tag.lower())
            if _WORD_VALUE.fullmatch(word)
            and len(word.encode()) <= _LONGEST_WORD
            and word not in ("and", "or", "not")]


# A term that looks for a range of numbers (see _narrows). Not of ratings,
# which have ten values.
_RANGE_TERM = re.compile(
    "(" + "|".join(sorted(_BALOO_NUMBER_KEYS - {"rating"})) + r")(>=|<=|>|<)(\d+)")
# To find a range of numbers, Baloo goes through every value of the range for
# each file it finds: about 3.5 ns for each value and file. Each file left out
# saves about 10 us, the time to read its path and evaluate the expression.
_VALUES_PER_FILE_LEFT_OUT = 2500
# When Baloo leaves nothing to evaluate, each file saves that time whether it
# is left out or not. A Baloo that goes through the range only once takes far
# less, but it cannot be known.
_VALUES_PER_FILE = 3000


def _range_counts(term: str) -> tuple | None:
    """Return get_range_counts of the range that a Baloo term looks for, or
    None when it looks for no range or the index cannot be read."""
    match = _RANGE_TERM.fullmatch(term)
    if match is None:
        return None
    compare, number = _ORDER_OPERATORS[match[2]], int(match[3])
    return get_range_counts(match[1], lambda value: compare(value, number))


def _range_terms(terms) -> Iterator[str]:
    """Yield the texts of the Baloo terms of an expression (see _baloo_terms),
    those of the conditions joined by OR too."""
    for term in terms:
        if isinstance(term, _AnyOf):
            for branch in term:
                yield from _range_terms(branch)
        else:
            yield term[2]


def _is_resolved_sooner(terms) -> bool:
    """Whether Baloo finds the files of some terms (see _baloo_terms) in less
    time than the HAVING expression takes to be evaluated on every file."""
    work = 0
    for counts in map(_range_counts, _range_terms(terms)):
        if counts is not None:
            values, files, every = counts
            work += values * files / max(every, 1)
    return work <= _VALUES_PER_FILE


def _narrows(term: str, alternatives: int = 1) -> bool:
    """Whether looking for a Baloo term takes less time than evaluating the
    HAVING expression on the files it leaves out.

    "width>100" holds for almost every image, with thousands of different
    widths: looking for it took twice as long as the search without it.

    Args:
        term: The Baloo term.
        alternatives: How many conditions joined by OR the term is one of.
            Their times and their files add up, so each one may only take
            its share: if all of them do, the whole OR is worth looking for.
    """
    counts = _range_counts(term)
    if counts is None:
        return True
    values, files, every = counts
    return values * files * alternatives <= (
        every - files * alternatives) * _VALUES_PER_FILE_LEFT_OUT


class _AnyOf(tuple):
    """The Baloo terms of conditions joined by OR: for each condition, its
    terms as _baloo_terms returns them, never empty."""


def _with_baloo_terms(func, terms, exact=False):
    """Attach to a compiled HAVING function the Baloo terms that hold for
    every file it accepts, and whether they hold only for those (see
    BagheeraSearcher._baloo_query)."""
    func.baloo_terms = tuple(terms)
    func.baloo_exact = exact and bool(func.baloo_terms)
    return func


# The names that depend only on the extended attributes of a file.
_XATTR_NAMES = frozenset(("tags", "rating", "usercomment"))
# Those that each file has its own.
_PATH_NAMES = frozenset(("path", "filename"))


def _with_names(func, names):
    """Attach to a compiled HAVING function the lowercase names of the
    properties it reads of a file (see _having_filter)."""
    func.names = frozenset(names)
    return func


def _names(func):
    """Return the names of the properties a compiled HAVING function reads."""
    return getattr(func, "names", frozenset())


def _baloo_terms(func):
    """Return the Baloo terms of a compiled HAVING function, which hold
    together: each one as _baloo_term returns it, or an _AnyOf."""
    return getattr(func, "baloo_terms", ())


def _baloo_exact(func) -> bool:
    """Whether the Baloo terms of a compiled HAVING function find only the
    files it accepts."""
    return getattr(func, "baloo_exact", False)


class EvaluateExpression:
    """
    A class to evaluate complex search expressions (their syntax is in
    having_parser).

    Features:
    - Logical operators (AND, OR, NOT).
    - Comparison operators (==, =, !=, !:, :, >, <, >=, <=).
    - True recursive implicit AND logic (handles 'a (b c)' and '(a b)').
    - Empty value handling (property: matches non-existence).
    - Property-to-property comparison ('width > height'): an unquoted value
      that names a property of the file is compared with that property.
      Quoted values are always literal texts.
    - On a list of values (tags), positive operators need one item to
      match and negative ones (!=, !:) need every item to match, so
      'tags!=X' finds the files without the tag X.
    """

    def __init__(self):
        """Initializes the evaluator."""
        # Compiled expressions by text: they do not depend on the files.
        self._compiled = {}

    def _is_empty(self, value):
        """Checks if a value is None, an empty string, or an empty list."""
        return _is_empty(value)

    def _compare_single(self, l_val, op, r_val):
        """Performs comparison between two values based on the operator."""
        return _single_comparator(op, r_val)(l_val)

    def _compare(self, data, left_key, op, right_val):
        """Resolves data keys and handles list-type values."""
        r_val = right_val
        if not isinstance(right_val, Quoted):
            r_val = data.get(str(right_val).lower(), right_val)
        return _value_comparator(op, r_val)(data.get(left_key))

    def _create_evaluator_func(self, t):
        """Creates a function for a condition, from its texts."""
        if len(t) == 1:
            names = ["path"]
        else:
            name = t[0].lower()
            t = [_OTHER_NAMES.get(name, name), *t[1:]]
            if len(t) > 2 and t[2].lower() == "mtime" \
                    and not isinstance(t[2], Quoted):
                t[2] = "modified"
            names = [t[0]]
            # An unquoted value may be the name of another property.
            if len(t) > 2 and not isinstance(t[2], Quoted) \
                    and t[2].lower() in _PROPERTY_NAMES:
                names.append(t[2].lower())
        return _with_names(self._create_condition(t), names)

    def _create_condition(self, t):
        """Creates the function of a condition, from its texts."""
        if len(t) == 1:
            # Free text: looked for in the path.
            in_path = _value_comparator(":", str(t[0]))
            return lambda data: in_path(data.get('path'))

        l_key, op = t[:2]
        r_val = t[2] if len(t) > 2 else ""
        words = _mime_type_words(r_val) if l_key == "mimetype" \
            and op in _MIME_TYPE_OPERATORS else ()
        literal = _mime_type_comparator(op, words) if words \
            else _value_comparator(op, r_val)
        if not str(r_val):
            return lambda data: literal(data.get(l_key))
        term = _baloo_term(l_key, op, r_val)
        terms = (term,) if term else ()
        exact = term is not None and _is_exact(l_key, op, r_val)
        if isinstance(r_val, Quoted) or _INTEGER_VALUE.fullmatch(r_val) \
                or _DATE_VALUE.fullmatch(r_val):
            # Numbers and dates are literal too: get_info keeps the number
            # of a property it does not know as its name.
            return _with_baloo_terms(
                lambda data: literal(data.get(l_key)), terms, exact)
        # An unquoted value may name another property of the file, but not
        # a virtual one: tags=Person is a tag, whatever the expression
        # compares elsewhere (see add_entity_names).
        r_key = str(r_val).lower()
        if r_key in ROLE_GROUPS:
            return _with_baloo_terms(
                lambda data: literal(data.get(l_key)), terms, exact)
        # Comparators by the value of that property ('width>height' would
        # build one per file). By type too: 1 and 1.0 are the same key, but
        # not the same text.
        comparators = {}
        # A file without that property is not compared with its name in order
        # ("width<height"), but tags=title still finds the tag "title".
        no_order = op in _ORDER_OPERATORS and r_key in _PROPERTY_NAMES
        # tags=model finds the tag "model" too, whatever the camera is.
        every = op in _NEGATIVE_OPERATORS
        is_tag = l_key == "tags" and op not in _ORDER_OPERATORS

        def condition(data):
            if r_key not in data:
                return not no_order and literal(data.get(l_key))
            if is_tag and literal(data.get(l_key)) is not every:
                return not every
            r_data = data[r_key]
            key = (type(r_data), r_data)
            try:
                compare = comparators[key]
            except KeyError:
                if len(comparators) >= 4096:
                    comparators.clear()
                compare = comparators[key] = _value_comparator(op, r_data)
            except TypeError:  # A list of values.
                compare = _value_comparator(op, r_data)
            return compare(data.get(l_key))
        if r_key in _PROPERTY_NAMES:
            # tags=word compares with the property called word if the file
            # has one: Baloo cannot look for that.
            terms = ()
        return _with_baloo_terms(condition, terms, exact)

    @staticmethod
    def _negate(func):
        """Creates the function of a NOT, which gives Baloo nothing to look
        for."""
        return _with_names(lambda data: not func(data), _names(func))

    @staticmethod
    def _join(combine, items):
        """Creates the function of conditions joined by AND (all) or OR
        (any)."""
        func = _with_names(lambda data: combine(f(data) for f in items),
                           frozenset().union(*map(_names, items)))
        terms = [_baloo_terms(f) for f in items]
        exact = all(map(_baloo_exact, items))
        if combine is all:  # Every term of every item holds.
            return _with_baloo_terms(
                func, itertools.chain.from_iterable(terms), exact)
        # An OR with a condition Baloo cannot look for, or a NOT, gives it
        # nothing to look for.
        return _with_baloo_terms(
            func, [_AnyOf(terms)] if all(terms) else (), exact)

    def compile(self, expression, strict=False):
        """Compiles a query string into a callable function.

        Args:
            expression: The HAVING expression.
            strict: Raise ValueError on a syntax error; otherwise the
                returned function rejects every file.
        """
        if not expression or not expression.strip():
            return lambda data: True

        compiled = self._compiled.get(expression)
        if compiled is not None:
            return compiled
        try:
            compiled = parse_having(
                expression, self._create_evaluator_func, self._negate, self._join)
        except Exception as e:
            if strict:
                raise ValueError(
                    f"Syntax error in HAVING expression {expression!r}: {e}"
                ) from e
            logger.warning("Syntax error on expression: %s", e)
            return lambda data: False
        self._compiled[expression] = compiled
        return compiled


# Module-level cached evaluator, which keeps the compiled expressions of the
# searches before.
_evaluator: EvaluateExpression = None


def _get_evaluator() -> EvaluateExpression:
    """Lazily creates and caches the EvaluateExpression singleton."""
    global _evaluator
    if _evaluator is None:
        _evaluator = EvaluateExpression()
    return _evaluator


# Lowercase form of the property names (a few hundred at most).
_LOWERCASE_NAMES: dict[str, str] = {}


def _update_lowercase(info: dict, values: dict) -> None:
    """Add values to the data of a file with lowercase property names."""
    names = _LOWERCASE_NAMES
    for key, value in values.items():
        name = names.get(key)
        if name is None:
            name = names[key] = key.lower()
        info[name] = value


def _outermost_folders(paths) -> list:
    """Return the folders that are not inside another one of the list.

    Args:
        paths: Folder paths.

    Returns:
        The outermost folders, in their order, without repeating one.
    """
    paths = list(dict.fromkeys(paths))
    # Without the final "/" ("/" is ""): rpartition takes a third of the
    # time of os.path.dirname with thousands of folders.
    selected = {path.rstrip("/") for path in paths}
    root = "" in selected
    result = []
    for path in paths:
        name = path.rstrip("/")
        if root and name:
            continue
        parent = name.rpartition("/")[0]
        while parent and parent not in selected:
            parent = parent.rpartition("/")[0]
        if not parent:
            result.append(path)
    return result


def _inside_folders(folders) -> Callable[[str], bool]:
    """Return a function telling whether a path is one of some folders or
    inside one of them, as Baloo's directory option finds them.

    The answer for each parent folder is kept: the results of a query
    share few of them.

    Args:
        folders: Folder paths.
    """
    names = {folder.rstrip("/") for folder in folders}
    root = "" in names
    parents: dict[str, bool] = {}

    def inside(path: str) -> bool:
        name = path.rstrip("/")
        if name in names:
            return True
        parent = name.rpartition("/")[0]
        known = parents.get(parent)
        if known is None:
            ancestor = parent
            while ancestor and ancestor not in names:
                ancestor = ancestor.rpartition("/")[0]
            known = parents[parent] = root or bool(ancestor)
        return known

    return inside


# Baloo takes about half a millisecond for each query, whatever it finds.
# With many selected folders, a subquery is first asked once, outside
# every folder, and the files outside the selected ones are left out.
# That query stops after _PROBE_RESULTS_PER_FOLDER results for each
# folder, which take Baloo a fifth of the time of a query; when it reaches
# them, the subquery is asked folder by folder, as with fewer folders.
# Baloo finds nothing for an empty query without a type outside a folder:
# that one is asked in the main directory, which Baloo walks whole first
# (10 ms for 30,000 files), and only with many more folders.
_MANY_FOLDERS = 16
_MANY_FOLDERS_IN_DIRECTORY = 256
_PROBE_RESULTS_PER_FOLDER = 50


# To search in a folder, Baloo first lists every file inside it: a tenth of a
# second with 500,000. A query with fewer results than these in the whole
# index is asked without the folder, and the files outside it are left out.
# Finding out that it has more takes at most 5 ms.
_MOST_RESULTS_OUTSIDE = 2000

# To give the newest results of a query, Baloo reads the date of all of them
# and sorts them: a tenth of a second with 500,000. A query with at least
# _MANY_RESULTS is asked first only for the files modified in the last days,
# those with twice the files wanted and never fewer than _FEWEST_NEWEST, which
# takes one or two milliseconds. With more files wanted than _MOST_NEWEST it
# saves less than it costs when those days do not have enough results.
_MANY_RESULTS = 500
_FEWEST_NEWEST = 2000
_MOST_NEWEST = 10000


# How many results Baloo is asked for at first in a search with a limit (see
# BagheeraSearcher._query_results): with HAVING, some for each file wanted and
# never too few, as asking for a few thousand takes about the same. With more
# than the last number, every result is asked for at once.
_FIRST_RESULTS = 5000
_RESULTS_PER_FILE = 20
_MOST_FIRST_RESULTS = 100000
# The largest limit and offset that the Baloo wrapper reads.
_MOST_RESULTS = 2**31 - 1


# What a Baloo query with no condition is made of.
_NO_CONDITION = re.compile(r"[()\s]|\b(?:AND|OR)\b")


def _can_be_joined(query: str) -> bool:
    """Whether a Baloo query means the same in parentheses, joined to another
    condition.

    "a) OR (b" does not, nor a query with no condition such as "()" or "OR":
    Baloo finds nothing for it alone, and leaves it out of another one.
    """
    if query.strip() and not _NO_CONDITION.sub("", query):
        return False
    depth = 0
    for char in _without_quotes(query):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0 and query.count('"') % 2 == 0


# The operators of the SUBQUERY clauses, as (join, negated): how the results
# join those of the preceding subquery, and whether they are complemented.
# The join of the first subquery is ignored (see _combine_results).
_SUBQUERY_OPERATORS = {
    "AND": ("AND", False),
    "AND NOT": ("AND", True),
    "NOT": ("AND", True),
    "OR": ("OR", False),
    "OR NOT": ("OR", True),
    "OR EXCLUSIVE": ("XOR", False),
}


def _combine_results(terms, joins, results, universe) -> set:
    """Combine the results of the subqueries as sets.

    AND binds before XOR, and XOR before OR. A run of terms joined by AND
    is the intersection of its terms that are not complemented minus the
    union of those that are: "NOT SUBQUERY a AND SUBQUERY b" is b - a. The
    universe is read only for a run with no term that is not complemented,
    as in "a OR NOT SUBQUERY b".

    In a run, the results of a term are asked only among the files that
    can still be in it, the candidates: in "SUBQUERY a AND SUBQUERY b
    HAVING x", x is evaluated only on the files of b that are in a. The
    terms that are not complemented go from the lowest cost up, as the
    first one gives the candidates; once a run has no file, the rest of
    its terms are not asked.

    Args:
        terms: (complemented, cost, key) of each subquery, in their order.
        joins: "AND", "XOR" or "OR", between each term and the next one.
        results: Function(key, candidates) returning a set with the files
            of a subquery: every one when candidates is None, or else
            those among the candidates (and maybe others).
        universe: The key of every file of the selected folders, which
            holds the results of every term.

    Returns:
        A new set (the sets that results returns are not changed).
    """
    runs = [[terms[0]]]
    run_joins = []
    for join, term in zip(joins, terms[1:]):
        if join == "AND":
            runs[-1].append(term)
        else:
            runs.append([term])
            run_joins.append(join)

    values = []
    for run in runs:
        found = sorted((term for term in run if not term[0]),
                       key=lambda term: term[1])
        value = set(results(found[0][2] if found else universe, None))
        for complemented, _cost, key in found[1:] + \
                [term for term in run if term[0]]:
            if not value:
                break
            if complemented:
                value -= results(key, value)
            else:
                value &= results(key, value)
        values.append(value)

    chains = [values[0]]
    for join, value in zip(run_joins, values[1:]):
        if join == "XOR":
            chains[-1] ^= value
        else:
            chains.append(value)
    result = chains[0]
    for chain in chains[1:]:
        result |= chain
    return result


def _top_folders() -> list:
    """Return the folders that hold every file of the Baloo index (see
    file_show.top_folders), or an empty list when it cannot be read."""
    try:
        return top_folders()
    except (lmdb.Error, OSError):
        return []


def _is_listed_file(path: str) -> bool:
    """Whether a result of a typed search is still there and is not a
    directory: Baloo may index a directory as a file of that type.

    A path that cannot be checked (no permission, a mount that fails) is
    kept, as Baloo found it with that type: one such path used to stop the
    whole search.
    """
    try:
        return not S_ISDIR(stat_path(path).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        logger.debug("Indexed file no longer exists: %s", path)
        return False
    except OSError as error:
        logger.debug("Could not check the indexed file %s: %s", path, error)
        return True


_DIGITS = re.compile(r"(\d+)")


def _name_key(path: str) -> tuple:
    """The key that sorts the files by name: whatever the case and the
    accents, with the numbers by their value ("IMG_9" before "IMG_10"). The
    path decides between files with the same name."""
    # Not cached: the names are not repeated, as the words of the tags are.
    name = normalize_text.__wrapped__(path.rpartition("/")[2])
    parts = _DIGITS.split(name.casefold())
    parts[1::2] = map(int, parts[1::2])
    return parts, path


def _size_key(path: str) -> int:
    """The key that sorts the files by size, largest first (_sort_files sorts
    those of the same size by name).

    The index has no sizes: they are read from the disk. The folders, and
    the files that cannot be read, go last.
    """
    size = -1
    try:
        info = stat_path(path)
        if not S_ISDIR(info.st_mode):
            size = info.st_size
    except OSError as error:
        logger.debug("Could not read the size of %s: %s", path, error)
    return -size


# The values of the sort option that Baloo does not know, which sort by the
# path. "modified" (oldest first) is another one, sorted by the index. With
# any other value, but "none", the results are sorted by modification date,
# newest first, as Baloo does.
_SORTS = frozenset(("modified", "filename", "size"))


def _sort_files(sort: str, paths: dict[str, str], check) -> list:
    """Sort files in an order that Baloo does not know (see _SORTS).

    Args:
        sort: The sort option.
        paths: The path of each file, by hexadecimal document id.
        check: Called before reading each file; it raises an exception to
            stop.

    Returns:
        The document ids, sorted. With the same modification date they keep
        their order; those without a date in the index go last.
    """
    if sort == "modified":
        check()
        times = dict(zip(paths, get_mtimes([int(doc_id, 16) for doc_id in paths])))
        return sorted(paths, key=lambda doc_id: times[doc_id] or float("inf"))
    if sort == "filename":
        def name_key(doc_id: str) -> tuple:
            check()
            return _name_key(paths[doc_id])
        return sorted(paths, key=name_key)

    sizes = {}
    for doc_id, path in paths.items():
        check()  # A size is read from the disk, maybe a slow one.
        sizes[doc_id] = _size_key(path)
    # The names, which take longer than the sizes, only where they decide.
    repeated = Counter(sizes.values())
    return sorted(paths, key=lambda doc_id: (
        sizes[doc_id],
        _name_key(paths[doc_id]) if repeated[sizes[doc_id]] > 1 else ()))


class _SearchCancelled(Exception):
    """The search was cancelled (see BagheeraSearcher.search_combined)."""


class _Pagination:
    """Offset and limit applied to the files that pass the filters.

    The caller's options are not changed.
    """
    __slots__ = ("offset", "remaining", "seen")

    def __init__(self, search_opts):
        self.offset = search_opts.get("offset") or 0
        limit = search_opts.get("limit")
        self.remaining = float("inf") if limit is None else limit
        self.seen = 0

    def done(self):
        """Return whether the limit was reached."""
        return self.remaining <= 0

    def accept(self):
        """Count a file that passed the filters; return whether to yield it."""
        self.seen += 1
        if self.seen <= self.offset:
            return False
        self.remaining -= 1
        return True


def _compile_having(having):
    """Return the compiled function of a HAVING expression (see
    EvaluateExpression.compile).

    Raises:
        ValueError: The expression has a syntax error or a wrong term (see
            expand_shortcuts).
    """
    return _get_evaluator().compile(
        expand_shortcuts(parse_date(having)), strict=True)


def unknown_properties(having: str | None) -> list:
    """Return the names a HAVING expression compares that are no property,
    in lowercase: no file has a value for them. Those of QUERY_ONLY_NAMES are
    a property for Baloo.

    Raises:
        ValueError: The expression has a syntax error or a wrong term.
    """
    if not having:
        return []
    # A number is the name of a property that Bagheera does not know yet
    # (see BalooTools.get_info).
    return sorted(name for name in _names(_compile_having(having))
                  if name not in _PROPERTY_NAMES and name not in ROLE_GROUPS
                  and not name.isdigit())


def _having_filter(having):
    """Return the predicate and the data sources of a HAVING expression.

    Raises:
        ValueError: The expression has a syntax error or a wrong term (see
            expand_shortcuts).
    """
    if not having:
        return None, {}
    predicate = _compile_having(having)
    names = _names(predicate)
    # person and musician name every property they look in (see
    # add_entity_names).
    names = names.union(*(
        [role.lower() for role in roles]
        for group, roles in ROLE_GROUPS.items() if group in names))
    # Only what the expression names is read. The rating is the one of the
    # extended attributes, as for Baloo.
    properties = property_keys(names - _XATTR_NAMES)
    needs = {
        'property': bool(properties),
        'properties': properties,
        'xattr': not names.isdisjoint(_XATTR_NAMES),
        'tags': not names.isdisjoint(("tags", "person")),
        # Splitting the user comment words is most of the cost of reading
        # the xattr terms.
        'usercomment': 'usercomment' in names,
        'mimetype': not names.isdisjoint(("mimetype", "type")),
        'dates': not names.isdisjoint(("changed", "modified")),
        'changed': 'changed' in names,
        'modified': 'modified' in names,
        'entities': not names.isdisjoint(ROLE_BY_LOWER),
        # The people linked to the tags of the file.
        'tagged': 'person' in names,
    }
    return predicate, needs


# A folder or resolution term. The quoted texts are matched first, so that
# what looks like a term inside them is left alone; an apostrophe only opens
# one where a value starts (see quotes.starts_quote).
_SHORTCUT_TERM = re.compile(
    r"""(?P<quoted>"[^"]*"|(?<![^\s=!:<>(])'[^']*')|"""
    r"""(?<![^\s(])(?P<prop>folder|resolution)\s*"""
    r"""(?P<op>==|!=|!:|>=|<=|=|:|>|<)\s*"""
    r"""(?P<value>"[^"]*"|'[^']*'|[^\s()]+)""", re.IGNORECASE)
_DIMENSIONS = re.compile(r"(\d+)x(\d+)", re.IGNORECASE)


def expand_shortcuts(query_text: str | None) -> str | None:
    """Write the folder and resolution terms with real properties.

    ``folder:Photos`` is ``(type:folder AND filename:Photos)``, and
    ``resolution>=1920x1080`` is ``(width>=1920 AND height>=1080)``. The
    negative operators, only for HAVING, negate the whole term.

    Args:
        query_text: A Baloo query or a HAVING expression.

    Returns:
        The query with the terms expanded.

    Raises:
        ValueError: A resolution is not WIDTHxHEIGHT, or a folder is
            compared with an order operator.
    """
    if not query_text:
        return query_text

    def expand(match):
        if match["prop"] is None:
            return match[0]
        value = match["value"]
        negative = match["op"] in _NEGATIVE_OPERATORS
        op = match["op"][1:] if negative else match["op"]
        if match["prop"].lower() == "folder":
            if op in _ORDER_OPERATORS:
                raise ValueError(
                    f"Wrong term {match[0]!r}: folder is compared with a "
                    "name, like folder:Photos or folder=Photos.")
            terms = f"(type:folder AND filename{op}{value})"
        else:
            size = _DIMENSIONS.fullmatch(value.strip("\"'"))
            if size is None:
                raise ValueError(
                    f"Wrong term {match[0]!r}: a resolution is a width and a "
                    "height, like resolution>=1920x1080.")
            op = "=" if op == ":" else op
            terms = f"(width{op}{size[1]} AND height{op}{size[2]})"
        return f"(NOT {terms})" if negative else terms

    return _SHORTCUT_TERM.sub(expand, query_text)


# A mimetype term, as in _SHORTCUT_TERM.
_MIME_TYPE_TERM = re.compile(
    r"""(?P<quoted>"[^"]*"|(?<![^\s=!:<>(])'[^']*')|"""
    r"""(?<![^\s(])mimetype\s*(?:==|=|:)\s*"""
    r"""(?P<value>"[^"]*"|'[^']*'|[^\s()]+)""", re.IGNORECASE)


def _split_slow_mime_types(query_text: str | None) -> str | None:
    """Write the whole mime types of a Baloo query that Baloo finds too
    slowly as their words: ``mimetype:image/jpeg`` is ``(mimetype=image AND
    mimetype=jpeg)``. See BalooTools.has_slow_mime_type."""
    if not query_text or "mimetype" not in query_text.lower():
        return query_text

    def split(match):
        words = _mime_type_words((match["value"] or "").lower())
        if not words or not has_slow_mime_type(words):
            return match[0]
        return "(" + " AND ".join(f"mimetype={word}" for word in words) + ")"

    return _MIME_TYPE_TERM.sub(split, query_text)


def _split_decimals(query_text: str | None) -> str | None:
    """Write the comparisons of a Baloo query with a number with decimals so
    that Baloo finds the number that is shown (see _shown_range).

    Baloo looks for the digits kept in the index with ":" and "=", where
    those of 3.3 are 3.299999952316284, and its ">" and "<" find the number
    itself too. ``photofnumber=3.3`` is ``(photofnumber>=3.299999952316284
    AND photofnumber<=3.3)``. The index has no signs: a negative number is
    left as it is written.
    """
    if not query_text:
        return query_text
    names = query_text.lower()
    if not any(name in names for name in _DECIMAL_NAMES):
        return query_text
    # Not at the start of the module: a compiled module waits there until
    # Baloo's library, which another thread loads, is ready (9 ms).
    import math

    def text(number):
        return str(int(number)) if float(number).is_integer() else repr(number)

    def split(match):
        value = match["value"] or ""
        # The two quotes of a value, not one alone.
        if value[1:] and value[0] in "\"'" and value[-1] == value[0]:
            value = value[1:-1].strip()
        if not re.fullmatch(_BALOO_NUMBER, value) or value.startswith("-"):
            return match[0]
        name, operator, number = match["name"], match["op"], float(value)
        if not math.isfinite(number):
            return match[0]
        least, greatest = _shown_range(number)
        if operator == ">":
            return f"{name}>={text(math.nextafter(greatest, math.inf))}"
        if operator == "<":
            return f"{name}<={text(math.nextafter(least, 0))}" \
                if least else match[0]
        if operator == ">=":
            return f"{name}>={text(least)}"
        if operator == "<=":
            return f"{name}<={text(greatest)}"
        shown = f"{name}={text(number)}" if least == greatest else \
            f"({name}>={text(least)} AND {name}<={text(greatest)})"
        # ":" also finds how a longer number starts.
        return shown if operator != ":" or len(value) < _FEWEST_START \
            else f"({name}:{value} OR {shown})"

    return re.sub(_DECIMAL_TERM, split, query_text)


# NOT as a word of its own, outside quotes (see check_baloo_query).
_BALOO_NOT = re.compile(r"(?<![\w./\\-])NOT(?![\w./\\-])")


def _without_quotes(text: str) -> str:
    """Return a Baloo query without its quoted values (see quotes)."""
    return "".join(part for quoted, part in split_quoted(text) if not quoted)


def baloo_phrases(query_text: str | None) -> str | None:
    """Write the quoted texts of a Baloo query as Baloo finds them.

    Baloo looks for a text in double quotes as a phrase, its words together
    and in order, and so for words joined by "_": tags:"Science Fiction"
    and tags:Science_Fiction find the same files, in every property and in
    the text of the files. Baloo does not know single quotes: in
    tags:'Science Fiction' it looks for the words anywhere, 'Alien:Romulus'
    compares a property and type:'Image' finds nothing. Every quoted text is
    written in double quotes with its words joined by "_", so it is a phrase
    whatever the quotes, and if a later step drops them.
    """
    if not query_text or ("'" not in query_text and '"' not in query_text):
        return query_text
    result = []
    for quoted, part in split_quoted(query_text):
        if quoted:
            # Baloo has no escapes: a double quote inside single quotes is
            # one more separator.
            part = '"' + "_".join(part[1:-1].replace('"', " ").split()) + '"'
        result.append(part)
    return "".join(result)


# The pieces of a Baloo query outside quotes.
_QUERY_TOKEN = re.compile(r"[()]|[<>:=]=?|[^\s()<>:=]+")


def _comparisons(query_text: str | None) -> Iterator[tuple]:
    """Yield the (name, operator, value) of the conditions of a Baloo query,
    as Baloo reads them: a quoted text keeps its quotes.

    For Baloo, "!" is one more character of a name: tags!=Work compares
    "tags!" with Work.
    """
    if not query_text or not any(char in query_text for char in "<>:="):
        return
    name, operator = "", None
    for quoted, part in split_quoted(query_text):
        # After a double quote that is never closed, everything is a text.
        text, unclosed, _rest = (part, "", "") if quoted \
            else part.partition('"')
        for token in [text] if quoted else _QUERY_TOKEN.findall(text):
            if operator is not None:
                yield name, operator, token
                name, operator = token, None
            elif not quoted and token[0] in "<>:=":
                operator = token
            else:
                name = "" if token in ("(", ")", "AND", "OR") else token
        if unclosed:
            return
    if operator is not None:
        yield name, operator, ""


def unknown_query_properties(query_text: str | None) -> list:
    """Return the names a Baloo query compares that are no property: Baloo
    finds nothing for them, as for the title in "Alien: Romulus".

    Raises:
        ValueError: The query has a wrong term (see check_baloo_query and
            expand_shortcuts).
    """
    query_text = expand_shortcuts(parse_date(query_text)) if query_text else ""
    check_baloo_query(query_text)
    return list(dict.fromkeys(
        name for name, _operator, _value in _comparisons(query_text)
        if name and name.lower() not in _QUERY_NAMES))


def _is_baloo_date(text: str) -> bool:
    """Whether Baloo reads a text as a date, maybe with a time."""
    match = re.fullmatch(_BALOO_DATE, text)
    if match is None:
        return False
    try:
        datetime.date(*map(int, match.groups()))
    except ValueError:  # 2023-02-29
        return False
    return True


def _expected_in_query(name: str, operator: str, value: str) -> str | None:
    """Return what the value of a condition of a Baloo query has to be (see
    wrong_query_values), or None when Baloo may find it."""
    name = _OTHER_NAMES.get(name, name)
    if name != "type" and name not in _NOT_TEXT_NAMES:
        return None
    value = baloo_phrases(value)
    text = value.strip('"').strip()
    in_order = operator[0] in "<>"
    if name == "type":
        return None if text.lower() in FILE_TYPES else "type"
    if name in _DAY_NAMES or name in _DATE_TIME_NAMES and in_order:
        return None if _is_baloo_date(text) else "date"
    if name in _DATE_TIME_NAMES:
        return None if operator == ":" and re.fullmatch(_BALOO_YEAR, text) \
            else "year"
    if name not in _DECIMAL_NAMES:
        numbers = _BALOO_WHOLE_ORDER if in_order else _BALOO_WHOLE_WORD
        return None if re.fullmatch(numbers, text) else "whole number"
    # See _split_decimals.
    if re.fullmatch(_BALOO_NUMBER, text) or \
            not in_order and re.fullmatch(_BALOO_NUMBER_WORD, text):
        return None
    return "number"


def wrong_query_values(query_text: str | None) -> list:
    """Return the conditions of a Baloo query whose value the property cannot
    have, like "rating:high" or "width>1920px": Baloo finds nothing for them,
    without an error.

    Returns:
        list: (name, operator, value, expected) tuples. What was expected is
        a "whole number", a "number", a "date" (a whole one), a "type" (one
        of FILE_TYPES) or a "year": the only value that ":" finds in a date
        with a time, where "=" finds none.

    Raises:
        ValueError: The query has a wrong term (see check_baloo_query and
            expand_shortcuts).
    """
    query_text = expand_shortcuts(parse_date(query_text)) if query_text else ""
    check_baloo_query(query_text)
    return [(name, operator, value, expected)
            for name, operator, value in dict.fromkeys(_comparisons(query_text))
            if (expected := _expected_in_query(name.lower(), operator, value))]


def _expected_in_having(name: str, operator: str, value: str) -> str | None:
    """Return what the value of a HAVING condition has to be (see
    wrong_having_values), or None when a file may have it."""
    name = _OTHER_NAMES.get(name, name)
    if _is_empty_value(value) or not isinstance(value, Quoted) \
            and value.lower() in _PROPERTY_NAMES:
        return None
    if name == "type":
        types = [*FILE_TYPES, "unknown"]
        text = fold_text(value)
        if operator == "==":
            # The exact text: Image, not image.
            known = value.lower() in types and value == value.capitalize()
        elif operator in (":", "!:"):
            known = any(text in file_type for file_type in types)
        else:
            known = operator in _ORDER_OPERATORS or text in types
        return None if known else "type"
    is_part = operator in (":", "!:")
    if name in _DAY_NAMES or name in _DATE_TIME_NAMES:
        is_equal = not is_part and operator not in _ORDER_OPERATORS
        if is_part:
            dates = _DATE_PART
        elif is_equal and name in _DAY_NAMES:
            dates = _DATE_VALUE.pattern
        else:
            dates = _DATE_START
        if not re.fullmatch(dates, value.strip()):
            return "date"
        return "time" if is_equal and name in _DATE_TIME_NAMES \
            and "T" not in value.upper() else None
    if name in _NOT_TEXT_NAMES and _as_number(value) is None \
            and not (is_part and re.fullmatch(_NUMBER_PART, value)):
        return "number"
    return None


def wrong_having_values(having: str | None) -> list:
    """Return the conditions of a HAVING expression whose value the property
    cannot have, as wrong_query_values does. HAVING compares them as texts:
    "width>1920px" found 275,000 images, those over 1920 and many others.

    What was expected may also be a "time": a date with a time is not equal
    to a day.

    Raises:
        ValueError: The expression has a syntax error or a wrong term.
    """
    if not having:
        return []
    conditions = []
    parse_having(expand_shortcuts(parse_date(having)), conditions.append,
                 lambda value: None, lambda combine, values: None)
    return [(*condition, expected) for condition in
            dict.fromkeys(tuple(item) for item in conditions if len(item) == 3)
            if (expected := _expected_in_having(
                condition[0].lower(), *condition[1:]))]


def check_baloo_query(query_text: str | None) -> None:
    """Reject a Baloo query with what only HAVING has: the NOT operator, a
    negative comparison, one of two properties or a property that Baloo does
    not know.

    Baloo has no NOT: it looks for the word "NOT", joined with AND to the
    rest of the query, so it finds nothing or only the files that contain
    that word, without an error. A lowercase "not" and a quoted "NOT" are
    words. It finds nothing for the others.

    Raises:
        ValueError: The query has one of them.
    """
    if query_text and "NOT" in query_text \
            and _BALOO_NOT.search(_without_quotes(query_text)):
        raise ValueError(
            f"Baloo has no NOT operator: in the query {query_text!r} it would "
            "look for the word \"NOT\" instead of leaving files out. Use "
            "HAVING to leave files out (HAVING \"NOT tags=Work\" or HAVING "
            "tags!=Work), or AND NOT SUBQUERY to subtract the results of a "
            "subquery.")
    for name, operator, value in _comparisons(query_text):
        term, key = f"{name}{operator}{value}", name.lower()
        # The name of "Help!: the film" is no property (see
        # unknown_query_properties).
        if key.endswith("!") and (
                operator[0] == "=" or operator == ":"
                and key[:-1] in {"", *_QUERY_NAMES, *_HAVING_NAMES}):
            raise ValueError(
                f"Baloo has no !{operator} operator: it would find nothing for "
                f"{term!r} in a query. Use HAVING to leave files out (HAVING "
                "tags!=Work), or AND NOT SUBQUERY to subtract the results of a "
                "subquery.")
        if key in _HAVING_NAMES:
            raise ValueError(
                f"Baloo does not know the property {name!r}: it would find "
                f"nothing for {term!r} in a query. Use HAVING (HAVING {term}).")
        if key in _NOT_TEXT_NAMES and value.lower() in _PROPERTY_NAMES:
            raise ValueError(
                "Baloo does not compare two properties: it would find nothing "
                f"for {term!r} in a query. Use HAVING (HAVING {term}).")


# The size of the results of a query, about 80,000 of them, from which the
# memory that Baloo used is returned to the system.
_BIG_RESPONSE = 10_000_000


def _return_free_memory() -> None:
    """Return to the system the memory that the C libraries have freed.

    The system library keeps it for the next allocations: 100 MB after a
    query with 490,000 results, for as long as the program runs.
    """
    try:
        ctypes.CDLL(None).malloc_trim(ctypes.c_size_t(0))
    except (OSError, AttributeError):
        pass  # Only glibc has it.


class _QueryResults(Sequence):
    """The results of a query, as dicts made when they are read.

    The search reads the results one by one and keeps only those it yields:
    a dict per result made at once took 90 MB with 490.000 results. The ids
    and paths are also decoded when they are read: as one text, an emoji in
    a single path made it take four bytes for each character of all.
    """

    __slots__ = ("_ids", "_paths")

    def __init__(self, ids: list, paths: list) -> None:
        """Keep the hexadecimal ids and the paths, in the same order, as
        UTF-8 bytes."""
        self._ids = ids
        self._paths = paths

    def __len__(self) -> int:
        return len(self._paths)

    @property
    def paths(self) -> list[bytes]:
        """The paths of the results, in UTF-8."""
        return self._paths

    def __getitem__(self, index):
        if isinstance(index, slice):
            return [{"path": path.decode(), "id": file_id.decode()}
                    for file_id, path in
                    zip(self._ids[index], self._paths[index])]
        return {"path": self._paths[index].decode(),
                "id": self._ids[index].decode()}

    def __iter__(self) -> Iterator[dict[str, str]]:
        for file_id, path in zip(self._ids, self._paths):
            yield {"path": path.decode(), "id": file_id.decode()}


def search_folder(folder: str) -> str | None:
    """The folder of a search as Baloo finds it, or None for the root folder.

    Baloo finds nothing in a folder written with ~ (quoted in a shell, or
    typed in a graphical interface), relative or with '..', nor in the
    root folder, which holds every file: it is no filter at all
    (the Dolphin search "Everywhere").
    """
    path = os.path.abspath(os.path.expanduser(folder))
    return path if path.strip("/") else None


class _FileFilter:
    """Tells whether a HAVING filter accepts each file of a search.

    An expression that does not read the path of the files is evaluated once
    for each different value of what it reads: 490,000 images had 22,000
    sizes, 7,000 days and 6,000 sets of tags and rating. Those results are
    kept in the object, which is for one search.
    """

    _FILES_AT_ONCE = 500
    _FIRST_FILES = 100
    # Seconds that reading some files may take, for the search to be cancelled
    # soon when the index is not in memory.
    _LONGEST_READ = 0.02
    _MOST_VERDICTS = 65536

    def __init__(self, searcher: "BagheeraSearcher", having_filter) -> None:
        """Args:
            searcher: It reads the files.
            having_filter: The (predicate, needs) pair of _having_filter.
        """
        self._predicate, needs = having_filter
        self._read = searcher._get_item_info
        self._needs = needs
        names = _names(self._predicate)
        self._by_value = bool(names) and names.isdisjoint(_PATH_NAMES)
        if self._by_value and needs["tagged"] and not needs["xattr"]:
            # The people linked to the tags.
            needs = dict(needs, xattr=True)
        self._key_needs = needs
        self._verdicts = {}
        self._keys = {}  # Those read ahead, by file.
        self._files = 0  # Those read ahead.
        self._evaluated = 0

    def __call__(self, item: dict, file_id: int) -> bool:
        """Whether a file is accepted, from its item and its number."""
        if file_id not in self._keys:
            return bool(self._predicate(self._read(item, file_id, self._needs)))
        key = self._keys[file_id]
        verdict = self._verdicts.get(key)
        if verdict is None:
            self._evaluated += 1
            if len(self._verdicts) >= self._MOST_VERDICTS:
                self._verdicts.clear()
            verdict = self._verdicts[key] = bool(
                self._predicate(self._read(item, file_id, self._needs)))
        return verdict

    def reading_ahead(self, files: Iterable) -> Iterator[dict]:
        """Yield the results of a query, reading at once what tells the
        values of several of them: one by one it took four times longer."""
        files = iter(files)
        size = self._FIRST_FILES
        while self._by_value and (
                items := list(itertools.islice(files, size))):
            start = time.monotonic()
            file_ids = [int(item["id"], 16) for item in items]
            self._keys = dict(zip(
                file_ids, get_value_keys(file_ids, self._key_needs)))
            if time.monotonic() - start > self._LONGEST_READ:
                size = max(size // 4, 1)
            else:
                size = min(size * 2, self._FILES_AT_ONCE)
            yield from items
            self._files += len(items)
            # Nearly every file has its own title: telling the values costs
            # a quarter of evaluating the expression.
            if self._files >= self._FILES_AT_ONCE and \
                    self._evaluated > self._files * 3 // 4:
                self._by_value = False
        self._keys = {}
        yield from files


class BagheeraSearcher:
    """Class to handle Baloo searches and interact with the C wrapper.

    With an alias index, a tag is found by any of its names: tags terms
    whose value is an alias also look for the tags with that alias (see
    expand_tag_aliases), and HAVING clauses see the aliases of the tags of
    each file (see with_alias_tags).

    With an entity index, a person is found by any of their names: person
    property terms also look for the other names of the entity, and HAVING
    clauses see them as values of the property (see entity_tools). The
    person and musician terms look in several properties at once, and person
    in the tags linked to the entity too.
    """

    def __init__(self, lib_path: str | os.PathLike | None = None,
                 alias_index=None, entity_index=None,
                 entity_catalog=None) -> None:
        """Load the Baloo wrapper.

        Args:
            lib_path: Path of the wrapper library; searched for when None.
            alias_index: The aliases (see alias_tools.AliasIndex and
                load_alias_index), or None to search the tags as written.
            entity_index: The stored entities (see
                entity_tools.load_entity_index), None to search the names as
                written, or a function returning them, called the first time
                a search needs them (reading them takes a moment).
            entity_catalog: The names harvest joined with the entities
                (it makes the expanded terms shorter), or a function
                returning it, called the first time a query has a person
                term (reading the harvest takes a moment).
        """
        # Baloo document ids (hexadecimal texts, as Baloo writes them) of
        # the files already seen.
        self.ids_processed: set[str] = set()
        self.alias_index = alias_index
        self._entity_index = entity_index
        self.entity_catalog = entity_catalog
        # Tags of a file with the alias terms (see with_alias_tags), by tags.
        self._alias_tags = {}
        # Names of the people linked to the tags of a file, by tags, and
        # those of the values of a property (see add_entity_names).
        self._names_by_tags = {}
        self._names_by_value = {}
        # Words of the aliases, folded (see _narrowed_query).
        self._alias_words = None
        self.baloo_lib = self._load_baloo_wrapper(lib_path)

    @property
    def entity_index(self):
        """The stored entities, read the first time they are needed."""
        if callable(self._entity_index):
            self._entity_index = self._entity_index()
        return self._entity_index

    @entity_index.setter
    def entity_index(self, index) -> None:
        self._entity_index = index
        self._names_by_tags = {}
        self._names_by_value = {}

    def _load_baloo_wrapper(self, custom_path: str | os.PathLike | None) \
            -> ctypes.CDLL:
        """Loads and configures the Baloo C wrapper library."""
        if custom_path and not os.path.exists(custom_path):
            raise FileNotFoundError(
                f"ERROR: Baloo wrapper not found at {custom_path}")
        lib = ctypes.CDLL(os.fspath(custom_path or find_library()))
        lib.execute_baloo_query.argtypes = [ctypes.c_char_p]
        lib.execute_baloo_query.restype = ctypes.c_char_p
        lib.get_file_properties.argtypes = [ctypes.c_char_p]
        lib.get_file_properties.restype = ctypes.c_char_p
        try:
            raw_query = lib.execute_baloo_query_raw
        except AttributeError:
            pass  # A wrapper built before 1.4.1: JSON results only.
        else:
            raw_query.argtypes = [ctypes.c_char_p,
                                  ctypes.POINTER(ctypes.c_size_t)]
            raw_query.restype = ctypes.c_void_p

        return lib

    def get_baloo_info(self, file_path: str) -> dict[str, str]:
        """Extract properties for a specific file directly from file."""
        with _baloo_wrapper_lock:
            result = self.baloo_lib.get_file_properties(file_path.encode("utf-8"))
        if not result:
            return {}

        data_raw = result.decode("utf-8")
        properties = {}
        for entry in data_raw.split("|"):
            if ":" in entry:
                k, v = entry.split(":", 1)
                properties[k] = v

        return properties

    def _execute_query(self, options: dict) -> Sequence:
        """Helper method to execute the query against the C wrapper.

        Returns:
            The results, as ``{"path": ..., "id": ...}`` dicts (the id is
            the hexadecimal Baloo document id).
        """
        # The wrapper reads as 0 a number that does not fit in 32 bits.
        options = {key: min(value, _MOST_RESULTS)
                   if key in ("limit", "offset") and value else value
                   for key, value in options.items()}
        query_json = json.dumps(options).encode("utf-8")
        raw_query = getattr(self.baloo_lib, "execute_baloo_query_raw", None)
        if raw_query is not None and \
                isinstance(self.baloo_lib, ctypes.CDLL):
            return self._execute_raw_query(raw_query, query_json)
        with _baloo_wrapper_lock:
            result_ptr = self.baloo_lib.execute_baloo_query(query_json)

        if result_ptr is None:
            raise RuntimeError("Baloo wrapper returned no query response")

        try:
            raw_results = result_ptr.decode("utf-8")
            results = json.loads(raw_results)
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise RuntimeError("Baloo wrapper returned an invalid query response") from e
        if not isinstance(results, list):
            raise RuntimeError("Baloo wrapper returned a non-list query response")
        return results

    @staticmethod
    def _execute_raw_query(raw_query, query_json: bytes) -> "_QueryResults":
        """Run a query with the wrapper's "id\\0path\\0" results.

        Building and parsing JSON took more than half of the time of a
        query with hundreds of thousands of results.
        """
        size = ctypes.c_size_t()
        with _baloo_wrapper_lock:
            pointer = raw_query(query_json, ctypes.byref(size))
            if pointer is None:
                raise RuntimeError("Baloo wrapper returned no query response")
            # The buffer is reused by the next call: copy it under the lock.
            raw = ctypes.string_at(pointer, size.value)
        if size.value >= _BIG_RESPONSE:
            _return_free_memory()
        fields = raw.split(b"\0")
        if len(fields) % 2 != 1 or fields[-1]:
            raise RuntimeError(
                "Baloo wrapper returned an invalid query response")
        return _QueryResults(fields[0:-1:2], fields[1::2])

    def _execute_folder_query(self, options: dict) -> Sequence:
        """Give the results of _execute_query, sooner when the query has a
        folder with many files and few results (see _MOST_RESULTS_OUTSIDE), or
        when only the newest of many results are wanted (see _MANY_RESULTS).
        """
        directory = options.get("directory")
        limit = options.get("limit")
        offset = options.get("offset") or 0
        query = options.get("query") or ""
        newest = options.get("sort") != "none" and limit is not None \
            and offset + limit <= _MOST_NEWEST and _can_be_joined(query)
        # Baloo finds nothing for an empty query without a type or a folder.
        if not (directory or newest) or limit is not None and limit <= 0 \
                or offset < 0 or not (query.strip() or options.get("type")) \
                or directory and not has_folder_id(directory):
            return self._execute_query(options)
        everywhere = {key: value for key, value in options.items()
                      if key not in ("directory", "limit", "offset")}
        # Without sorting, Baloo stops at the limit.
        many = _MOST_RESULTS_OUTSIDE if directory else _MANY_RESULTS
        files = self._execute_query(dict(everywhere, sort="none", limit=many))
        if len(files) >= many:
            files = self._newest_results(
                everywhere, directory, offset + limit) if newest else None
            if files is None:
                return self._execute_query(options)
            return files[offset:offset + limit]
        if not directory:
            return self._execute_query(options)
        if files and options.get("sort") != "none":
            files = self._execute_query(everywhere)
        inside = _inside_folders([directory])
        files = [item for item in files if inside(item["path"])]
        return files[offset:None if limit is None else offset + limit]

    def _newest_results(self, options: dict, directory: str | None,
                        wanted: int) -> Sequence | None:
        """Give the newest results of a query, looking for them only among
        the files modified in the last days (see _MANY_RESULTS).

        The files left out are older than all of those: when enough are
        found, they are the first ones of the whole query, in its order.

        Args:
            options: The options of the query, without a folder nor a limit.
            directory: The folder the results have to be in, or None.
            wanted: How many results are needed.

        Returns:
            At least the results wanted, or None when those days have fewer.
        """
        files = max(_FEWEST_NEWEST, 2 * wanted)
        day = get_newest_day(files, 3 * files)
        if day is None:
            return None
        query = options.get("query") or ""
        options = dict(options, query=(
            f"({query}) " if query.strip() else "") + f"modified>={day}")
        if not directory:
            options["limit"] = wanted
        results = self._execute_query(options)
        if directory:
            inside = _inside_folders([directory])
            results = [item for item in results if inside(item["path"])]
        return results if len(results) >= wanted else None

    def _query_results(self, options: dict,
                       search_opts: dict,
                       file_filter: _FileFilter | None) \
            -> Iterator[dict[str, str]]:
        """Yield the results of a query, in their order, asking Baloo only
        for the first ones when they may be enough.

        Reading the path of every result is most of the time of a search
        with many: the limit of search_opts, which applies to the files that
        pass the HAVING expression, tells how many are needed. When they are
        not enough every result is asked for, and the first ones are given
        again: the caller leaves out the files already seen.

        Args:
            options: The options of the Baloo query.
            search_opts: The options of the search (see search).
            file_filter: The filter of the HAVING expression, which may
                leave results out, or None.
        """
        def items(files):
            if file_filter is None:
                return files
            return file_filter.reading_ahead(files)

        limit = search_opts.get("limit")
        if limit is not None and "limit" not in options:
            first = limit + max(0, search_opts.get("offset") or 0)
            if file_filter is not None:
                first = max(_FIRST_RESULTS, first * _RESULTS_PER_FILE)
            # Those of the searches before this one are left out too.
            first += len(self.ids_processed)
            if first <= _MOST_FIRST_RESULTS:
                files = self._execute_folder_query(
                    dict(options, limit=first))
                yield from items(files)
                cancelled = search_opts.get("cancelled")
                if len(files) < first or (
                        cancelled is not None and cancelled()):
                    return
        yield from items(self._execute_folder_query(options))

    def _is_alias_word(self, word: str) -> bool:
        """Whether a word is one of the words of an alias: HAVING sees the
        aliases of the tags of a file as tags (see with_alias_tags)."""
        if not self.alias_index:
            return False
        if self._alias_words is None:
            index = self.alias_index
            aliases = [alias for tag in index.tags()
                       for alias in index.aliases(tag)]
            self._alias_words = {fold_text(word) for word in
                                 BalooTools._expand_tags(aliases)}
        return fold_text(word) in self._alias_words

    def _narrowed_query(self, query: str, predicate) -> str:
        """Add to a Baloo query the conditions of a HAVING expression that
        Baloo can look for itself (see _baloo_term).

        Baloo finds every file the expression accepts, and maybe others:
        the expression is still evaluated, on far fewer files (but see
        _baloo_query).
        """
        # A quote that is never closed would take the terms into its text.
        if not _baloo_terms(predicate) or not _can_be_joined(query or ""):
            return query
        return self._joined_terms(
            query, self._useful_terms(_baloo_terms(predicate)))

    @staticmethod
    def _joined_terms(query: str, terms: list) -> str:
        if not terms:
            return query
        if query and query.strip():
            terms = [f"({query})", *terms]
        return " ".join(terms)

    def _baloo_query(self, query: str, having_filter: tuple) -> tuple:
        """Return the query for Baloo of a search with a HAVING filter, and
        the filter that its results still need.

        When Baloo finds just the files the expression accepts, as with
        "width>=1920 height>=1080", there is nothing left to evaluate, which
        is most of the time of a search with many files.

        Args:
            query: The Baloo query.
            having_filter: The (predicate, needs) pair of _having_filter.
        """
        predicate = having_filter[0]
        terms = _baloo_terms(predicate)
        if _baloo_exact(predicate) and _can_be_joined(query or "") \
                and _is_resolved_sooner(terms):
            return self._joined_terms(
                query, self._useful_terms(terms, None)), (None, {})
        return self._narrowed_query(query, predicate), having_filter

    def _useful_terms(self, terms, alternatives: int | None = 1) -> list:
        """Write, as texts of a Baloo query, the terms of a HAVING expression
        (see _baloo_terms) that Baloo finds whole and in less time.

        Args:
            terms: The terms, which hold together: any can be left out.
            alternatives: How many conditions joined by OR they are one of,
                or None to write them all, whatever time they take.
        """
        texts = []
        for term in terms:
            if isinstance(term, _AnyOf):
                # Without one of the conditions, the others would leave out
                # files that the expression accepts.
                branches = [
                    self._useful_terms(
                        branch, alternatives and alternatives * len(term))
                    for branch in term]
                if all(branches):
                    texts.append("(" + " OR ".join(
                        f"({' '.join(branch)})" for branch in branches) + ")")
                continue
            key, value, text = term
            if text is None:
                text = self._tags_with(*value)
            elif key == "tags" and self._is_alias_word(value):
                # Baloo does not know the aliases.
                text = self._tags_with("=", value)
            elif alternatives is not None and not _narrows(text, alternatives):
                continue
            if text is not None:
                texts.append(text)
        return texts

    def _tags_with(self, op: str, value: str) -> str | None:
        """Return the text of a Baloo query that finds every file where the
        HAVING condition ``tags op value`` holds, or None.

        Baloo finds words and how they start, not any part of a tag nor a
        whole level: the condition is evaluated on each tag of the index, far
        fewer than the files, and Baloo looks for the words of the tags where
        it holds.

        Args:
            op: ":", "=" or "==".
            value: The value of the condition.
        """
        try:
            tags = list_tags()
        except (lmdb.Error, UnicodeDecodeError) as error:
            logger.warning("Could not read the tags of the index: %s", error)
            return None
        if tags is None:
            return None
        holds = _value_comparator(op, value)
        text = fold_text(value)
        # The words of the value are enough for "=", and all the tags with
        # that level share them.
        value_words = {fold_text(word) for word in _tag_words(value)} \
            if op != ":" else ()
        conditions = {}  # In order, without repeated ones.
        for tag in tags:
            # What HAVING compares in a file with this tag.
            terms = BalooTools._expand_tags([tag])
            if self.alias_index:
                terms = self._with_alias_tags(terms)
            if not holds(terms):
                continue
            words = _tag_words(tag)
            if not words:
                return None
            # The condition holds for every tag with a word that has the
            # text: that word is enough, and other tags may share it.
            for word in words:
                if text in fold_text(word):
                    words = [word]
                    break
            else:
                words = [word for word in words
                         if fold_text(word) in value_words] or words
            conditions[" ".join(f"tags:{word}" for word in words)] = None
            if len(conditions) > _MOST_TAG_CONDITIONS:
                return None
        if not conditions:
            return _NO_FILE
        return "(" + " OR ".join(
            f"({condition})" for condition in conditions) + ")"

    def _with_alias_tags(self, tags: list) -> list:
        """Return with_alias_tags of some tags, computed once per tag set."""
        key = tuple(tags)
        result = self._alias_tags.get(key)
        if result is None:
            if len(self._alias_tags) > 65536:
                self._alias_tags.clear()
            result = self._alias_tags[key] = with_alias_tags(
                tags, self.alias_index)
        return list(result)

    def _tagged_names(self, file_id: int) -> list:
        """Return names_of_tags of the tags of a file, computed once per tag
        set."""
        index = self.entity_index
        tags = get_original_tags(file_id) if index is not None else ()
        if not tags:
            return []
        names = self._names_by_tags.get(tags)
        if names is None:
            if len(self._names_by_tags) > 65536:
                self._names_by_tags.clear()
            names = self._names_by_tags[tags] = names_of_tags(tags, index)
        return names

    def _get_item_info(self, item, file_id, needs: dict) -> dict:
        """
        Optimized helper to build the file metadata dictionary.
        It populates keys in lowercase directly to avoid redundant loops.
        """
        file_path = item["path"]  # Access item["path"] once
        info = {
            'path': file_path,
            'filename': file_path.rpartition("/")[2],
            'type': "unknown"
        }
        if needs.get('property'):
            # Lowercase names already; only the properties the expression
            # names when the needs say which (see _having_filter).
            info.update(get_properties(file_id, needs.get('properties')))
        if needs.get('xattr'):
            terms = get_xattr_terms(file_id, needs.get('usercomment', True))
            if self.alias_index and terms.get('tags'):
                terms['tags'] = self._with_alias_tags(terms['tags'])
            _update_lowercase(info, terms)
        if needs.get('mimetype'):
            mime_type = get_mime_type(file_id)
            info['mimetype'] = mime_type['mimetype']
            # Every type, as Baloo finds the file by any of them.
            info['type'] = mime_type['types']
        if needs.get('dates'):
            info.update(get_dates(file_id, needs.get('changed', True),
                                  needs.get('modified', True)))
        if needs.get('entities'):
            add_entity_names(
                info, self.entity_index,
                self._tagged_names(file_id) if needs.get('tagged') else (),
                self._names_by_value)
        return info

    def _entity_catalog(self):
        """Return the entity catalog, read the first time it is needed."""
        catalog = self.entity_catalog
        if callable(catalog):
            try:
                catalog = catalog()
            except Exception:  # noqa: BLE001 - the names work without it
                logger.warning("Could not read the names harvest",
                               exc_info=True)
                catalog = None
            self.entity_catalog = catalog
        return catalog

    def expand_names(self, query_text: str | None) -> str | None:
        """Return a query with its person and tags terms expanded (see
        expand_entity_terms and expand_tag_aliases)."""
        if mentions_entities(query_text):
            catalog = self._entity_catalog()
            query_text = expand_entity_terms(
                query_text, self.entity_index, catalog,
                catalog_is_current(catalog))
        return expand_tag_aliases(query_text, self.alias_index)

    def parse_properties(self, query_text: str) -> str:
        """
        Parses the query text to identify and handle properties.
        Returns a modified query string suitable for Baloo.

        Every query sent to Baloo goes through here (main query, folders and
        subqueries). Person terms also look for the other names of their
        entities (see expand_entity_terms), tags terms that name an alias
        also look for the tags with that alias (see expand_tag_aliases), and
        quoted texts are phrases whatever the quotes (see baloo_phrases).
        The folder and resolution terms are written with the properties that
        Baloo knows (see expand_shortcuts), and the mime types that it finds
        slowly, by their words (see _split_slow_mime_types). The numbers with
        decimals are those that are shown (see _split_decimals).
        """
        query_text = expand_shortcuts(query_text)
        check_baloo_query(query_text)
        query_text = _split_decimals(_split_slow_mime_types(query_text))
        return baloo_phrases(self.expand_names(query_text))

    def _found_in(self, files, having_filter, check) -> Iterator[dict]:
        """Yield the results of a query that pass its HAVING filter (a
        (predicate, needs) pair of _having_filter), calling check before
        each evaluation."""
        if having_filter[0] is None:
            yield from files
            return
        accepts = _FileFilter(self, having_filter)
        for item in accepts.reading_ahead(files):
            check()
            if accepts(item, int(item["id"], 16)):
                yield item

    def search_combined(
        self,
        query_text: str,
        main_options: dict,
        search_opts: dict,
    ) -> Iterator[dict]:
        """Combine the results of the subqueries inside the folders that the
        main query selects.

        The main query, filtered by its HAVING, selects folders; each
        subquery searches inside them, and their results are combined as
        sets (see _combine_results). The selected folders are not results:
        Baloo finds a folder inside itself. The results are sorted by
        modification date, newest first, as Baloo sorts a search, by name
        or by size (see _SORTS), or keep the order in which the
        searches first found them when the sort option is "none"; offset
        and limit apply after that.

        The results are known only once every subquery was searched: a
        "cancelled" function in search_opts (see search) is called before
        each query and each HAVING evaluation, and the search ends without
        results once it returns True.

        Raises:
            ValueError: An operator is unknown or a HAVING expression has a
                syntax error, whatever the index holds.
        """
        try:
            yield from self._search_combined(
                query_text, main_options, search_opts)
        except _SearchCancelled:
            return

    def _search_combined(
        self,
        query_text: str,
        main_options: dict,
        search_opts: dict,
    ) -> Iterator[dict]:
        """See search_combined.

        Raises:
            _SearchCancelled: The "cancelled" function returned True.
        """
        cancelled = search_opts.get("cancelled")

        def check():
            if cancelled is not None and cancelled():
                raise _SearchCancelled

        subqueries = search_opts["subqueries"]
        # The errors before the first query: they do not depend on what
        # the index holds.
        operators = []
        for operator, _query, _having in subqueries:
            if operator not in _SUBQUERY_OPERATORS:
                raise ValueError(f"Unknown subquery operator: {operator}")
            operators.append(_SUBQUERY_OPERATORS[operator])
        folder_filter = _having_filter(search_opts.get("having"))
        filters = {None: (None, {})}
        for _operator, _query, having in subqueries:
            if (having or None) not in filters:
                filters[having or None] = _having_filter(having)

        offset = max(0, search_opts.get("offset") or 0)
        limit = search_opts.get("limit")
        if limit is not None and limit <= 0:
            return

        options = {key: value for key, value in main_options.items()
                   if key not in ("limit", "offset")}
        sort = options.get("sort")
        # The order is decided here: Baloo sorting each query is wasted.
        options["sort"] = "none"
        typed = bool(options.get("type")) and \
            options["type"].lower() != "folder"

        # An empty main query selects every folder: those of the directory
        # come down to the directory itself. A query for them read thousands,
        # and does not find a folder that Baloo keeps without a type, as it
        # does with an indexed root folder: its loose files were left out.
        directory = options.get("directory")
        search_folders = []
        everywhere = False
        if not (query_text or "").strip() and not search_opts.get("having"):
            search_folders = [directory] if directory else _top_folders()
            everywhere = not directory and bool(search_folders)
        if not search_folders:
            folder_options = {key: value for key, value in options.items()
                              if key not in ("year", "month", "day")}
            folder_options["type"] = "folder"
            folder_options["query"], folder_filter = self._baloo_query(
                self.parse_properties(parse_date(query_text)), folder_filter)
            check()
            folders = list(self._found_in(
                self._execute_folder_query(folder_options), folder_filter,
                check))
            if not folders:
                return
            # Baloo searches the subfolders of a folder too: the folders
            # inside another selected folder would only find its files
            # again.
            search_folders = _outermost_folders(
                item["path"] for item in folders)
        # Baloo finds a folder inside itself (the folders inside another
        # selected folder are inside it, and are results).
        left_out = frozenset(search_folders)
        inside = _inside_folders(search_folders)

        # Hexadecimal document id -> path of every item Baloo found, in the
        # order it found them (a dict per item took seven times more).
        items: dict[str, str] = {}
        # By subquery, as (query, HAVING expression): the ids Baloo found
        # and, once every one was evaluated, those that pass the HAVING.
        searched: dict[tuple, list] = {}
        complete: dict[tuple, set] = {}
        # What is left of the HAVING expression of each subquery.
        pending: dict[tuple, tuple] = {}
        # Whether a file passes a HAVING expression that several subqueries
        # share ("SUBQUERY a HAVING x OR SUBQUERY b HAVING x").
        havings = [having or None for _operator, _query, having in subqueries]
        file_filters = {}  # See _FileFilter, by HAVING expression.
        verdicts = {having: {} for having in set(havings)
                    if having and havings.count(having) > 1}

        def single_query(query_options: dict) -> dict | None:
            # The options of the one query that may find a subquery's files
            # in every selected folder (see _MANY_FOLDERS), if it is asked.
            count = len(search_folders)
            if count < _MANY_FOLDERS:
                return None
            single = dict(query_options,
                          limit=_PROBE_RESULTS_PER_FOLDER * count)
            if (single.get("query") or "").strip() or single.get("type"):
                single.pop("directory", None)
            elif not single.get("directory") or \
                    count < _MANY_FOLDERS_IN_DIRECTORY:
                return None
            return single

        def found_items(query_options: dict) -> Iterator[dict[str, str]]:
            # What Baloo finds in the selected folders: by one query when
            # it finds every file, or else by folder.
            if everywhere and ((query_options.get("query") or "").strip()
                               or query_options.get("type")):
                check()
                yield from self._execute_query(query_options)
                return
            single = single_query(query_options)
            if single is not None:
                check()
                found = self._execute_query(single)
                if len(found) < single["limit"]:
                    yield from (item for item in found
                                if inside(item["path"]))
                    return
            # With several folders it would be asked again for each one.
            execute = self._execute_folder_query \
                if len(search_folders) == 1 else self._execute_query
            for folder in search_folders:
                check()
                query_options["directory"] = folder
                yield from execute(query_options)

        def search(key: tuple) -> list:
            ids = searched.get(key)
            if ids is None:
                query_options = dict(options)
                query_options["query"], pending[key] = self._baloo_query(
                    self.parse_properties(parse_date(key[0])),
                    filters[key[1]])
                ids = searched[key] = []
                for item in found_items(query_options):
                    if item["path"] not in left_out:
                        doc_id = item["id"]
                        items.setdefault(doc_id, item["path"])
                        ids.append(doc_id)
            return ids

        def accepted(having: str, doc_ids: Iterable[str]) -> set:
            known = verdicts.get(having)
            found = set()
            if known is not None:
                doc_ids = list(doc_ids)
                found.update(doc_id for doc_id in doc_ids if known.get(doc_id))
                doc_ids = (doc_id for doc_id in doc_ids if doc_id not in known)
            file_filter = file_filters.get(having)
            if file_filter is None:
                file_filter = file_filters[having] = _FileFilter(
                    self, filters[having])
            for item in file_filter.reading_ahead(
                    {"path": items[doc_id], "id": doc_id} for doc_id in doc_ids):
                check()
                doc_id = item["id"]
                verdict = file_filter(item, int(doc_id, 16))
                if known is not None:
                    known[doc_id] = verdict
                if verdict:
                    found.add(doc_id)
            return found

        def results(key: tuple, candidates: set | None) -> set:
            # See _combine_results: the HAVING expression is evaluated only
            # on the candidates.
            found = complete.get(key)
            if found is not None:
                return found
            having = key[1]
            search(key)
            if pending[key][0] is None:
                found = complete[key] = set(search(key))
            elif candidates is None:
                found = complete[key] = accepted(having, search(key))
            else:
                found = accepted(having, (doc_id for doc_id in search(key)
                                          if doc_id in candidates))
            return found

        # Baloo searches in the order of the subqueries, whatever files
        # their HAVING expressions read: the items keep that order. Without
        # HAVING, or with fewer files, a subquery costs less.
        keys = [(query or "", having or None)
                for _operator, query, having in subqueries]
        counts = [len(search(key)) for key in keys]
        terms = [(complemented, (pending[key][0] is not None, count), key)
                 for (_join, complemented), key, count in
                 zip(operators, keys, counts)]
        joins = [join for join, _complemented in operators[1:]]
        # An empty subquery without HAVING is the universe already.
        combined = _combine_results(terms, joins, results, ("", None))

        processed = self.ids_processed
        selected = [doc_id for doc_id in items
                    if doc_id in combined and doc_id not in processed]
        if sort in _SORTS:
            selected = _sort_files(
                sort, {doc_id: items[doc_id] for doc_id in selected}, check)
        elif sort != "none":
            times = dict(zip(selected, get_mtimes(
                [int(doc_id, 16) for doc_id in selected])))
            # The same time keeps the order of the searches (a stable sort).
            selected.sort(key=times.__getitem__, reverse=True)
        # A path is checked only when it would be shown: a stat of every
        # item found took long on slow mounts. It is the same as checking
        # every set, as an item in no set is never a result.
        if typed:
            selected = (doc_id for doc_id in selected
                        if _is_listed_file(items[doc_id]))
        stop = None if limit is None else offset + limit
        for doc_id in itertools.islice(selected, offset, stop):
            processed.add(doc_id)
            yield {"path": items[doc_id], "id": doc_id}

    def _search_sorted(
        self,
        query_text: str,
        main_options: dict,
        search_opts: dict,
    ) -> Iterator[dict]:
        """Search without subqueries in an order that Baloo does not know
        (see _SORTS).

        Every result is read and sorted before the first one is yielded: the
        limit and the offset, also those meant for Baloo, apply after that.

        Raises:
            _SearchCancelled: The "cancelled" function returned True.
        """
        cancelled = search_opts.get("cancelled")

        def check():
            if cancelled is not None and cancelled():
                raise _SearchCancelled

        having_filter = _having_filter(search_opts.get("having"))
        options = dict(main_options)
        sort = options["sort"]
        options["sort"] = "none"
        limit = options.pop("limit", None)
        offset = options.pop("offset", None) or 0
        options["query"], having_filter = self._baloo_query(
            self.parse_properties(parse_date(query_text)), having_filter)

        processed = self.ids_processed
        check()
        paths = {item["id"]: item["path"] for item in self._found_in(
                     self._execute_folder_query(options), having_filter,
                     check)
                 if item["id"] not in processed}
        page = _Pagination(search_opts)
        stop = None if limit is None else offset + limit
        for doc_id in itertools.islice(
                _sort_files(sort, paths, check), offset, stop):
            if page.done():
                break
            if page.accept():
                processed.add(doc_id)
                yield {"path": paths[doc_id], "id": doc_id}

    def _checked_options(self, query_text: str, main_options: dict,
                         search_opts: dict) -> dict:
        """Return the options of a search with its folder as Baloo finds it
        (see search_folder).

        Raises:
            ValueError: A query has a NOT or a wrong term, which is an error
                whatever the index holds.
        """
        directory = main_options.get("directory")
        if directory:
            directory = search_folder(directory)
            if directory:
                main_options = dict(main_options, directory=directory)
            else:
                main_options = {key: value for key, value in main_options.items()
                                if key != "directory"}
        check_baloo_query(expand_shortcuts(query_text))
        for subquery in search_opts.get("subqueries") or ():
            check_baloo_query(expand_shortcuts(subquery[1]))
        return main_options

    def search_paths(self, query_text: str, main_options: dict,
                     search_opts: dict) -> list[bytes] | None:
        """Return the paths of a search at once, when Baloo alone gives them.

        One by one (see search), the results of a search with hundreds of
        thousands took as long as Baloo itself. The files already seen (see
        ids_processed) are neither left out nor added.

        Returns:
            The paths, as Baloo writes them, or None when the search needs
            something else: subqueries, an order that Baloo does not know or
            a HAVING expression that has to be evaluated.
        """
        if search_opts.get("subqueries") or main_options.get("sort") in _SORTS:
            return None
        options = dict(self._checked_options(
            query_text, main_options, search_opts))
        having_filter = _having_filter(search_opts.get("having"))
        if having_filter[0] is not None:
            # The query of an expression to evaluate is written only once.
            if not _baloo_exact(having_filter[0]):
                return None
            options["query"], having_filter = self._baloo_query(
                self.parse_properties(parse_date(query_text)), having_filter)
            if having_filter[0] is not None:
                return None
        else:
            options["query"] = self.parse_properties(parse_date(query_text))
        limit = search_opts.get("limit")
        if limit is not None and limit <= 0:
            return []
        start = max(0, search_opts.get("offset") or 0)
        stop = None if limit is None else start + limit
        if stop is not None and stop < _MOST_RESULTS and "limit" not in options:
            options["limit"] = stop
        files = self._execute_folder_query(options)
        paths = files.paths if isinstance(files, _QueryResults) else \
            [item["path"].encode() for item in files]
        return paths[start:stop]

    def search(
        self,
        query_text: str,
        main_options: dict,
        search_opts: dict,
    ) -> Iterator[dict]:
        """
        Main search generator. Yields file dictionaries.

        The "sort" of main_options is "auto" (by modification date, newest
        first), "modified" (the same, oldest first), "filename" (by name), "size" (largest first)
        or "none" (as Baloo finds them).

        A graphical interface can stop a search with a function in
        search_opts["cancelled"] that returns True once the user cancels
        it: the search ends at the next query to Baloo or the next file
        it reads, without more results. Between the results the caller
        can stop reading them, but a search with HAVING or SUBQUERY may
        read many files before the first one.
        """
        main_options = self._checked_options(
            query_text, main_options, search_opts)

        if search_opts.get("subqueries"):
            yield from self.search_combined(query_text, main_options, search_opts)
            return

        if main_options.get("sort") in _SORTS:
            try:
                yield from self._search_sorted(
                    query_text, main_options, search_opts)
            except _SearchCancelled:
                pass
            return

        # Make a copy to avoid mutating the caller's dict
        options = dict(main_options)
        options["query"], having_filter = self._baloo_query(
            self.parse_properties(parse_date(query_text)),
            _having_filter(search_opts.get('having')))
        accepts = None
        if having_filter[0] is not None:
            accepts = _FileFilter(self, having_filter)

        # limit/offset are applied here (after HAVING) when the caller kept
        # them out of the Baloo query options.
        page = _Pagination(search_opts)
        if page.done():
            return
        files = self._query_results(options, search_opts, accepts)
        processed = self.ids_processed
        cancelled = search_opts.get("cancelled")
        for item in files:
            if cancelled is not None and cancelled():
                break

            doc_id = item["id"]
            if doc_id in processed:
                continue
            processed.add(doc_id)

            if accepts is not None and not accepts(item, int(doc_id, 16)):
                continue
            if page.accept():
                yield item
                # Before the next result, which may need another query.
                if page.done():
                    break

    def reset_state(self) -> None:
        """Clears the processed IDs to allow for fresh consecutive searches."""
        self.ids_processed.clear()


if __name__ == "__main__":
    # Integration test block
    print(f"Testing {__file__} integration:")
    try:
        searcher = BagheeraSearcher()
        print("✔ Library and wrapper loaded successfully.")

        # Test search (limited to 1 result for today)
        test_main_opts = {"limit": 1}
        test_search_opts = {"limit": 1}

        print("Searching for recent files...")
        results = list(searcher.search(
            "MODIFIED TODAY", test_main_opts, test_search_opts
        ))

        if results:
            print(f"✔ Found: {results[0].get('path')}")
        else:
            print("? No files found for today, but search executed correctly.")

    except FileNotFoundError as e:
        print(f"✘ Setup error: {e}")
    except Exception as e:
        print(f"✘ Unexpected error: {e}")
