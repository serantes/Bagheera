"""
Tags in the saved searches: bookmarks, layouts, histories...

A search is a text. When a tag is renamed, what names it in the searches has
to be found: its path, that path with one term per level or word (as the
viewer wrote it before), or only its last levels.

Classes:
    SearchRenamer: Writes the new name of a tag in the searches.

Functions:
    rename_tag_in_settings: The same in the settings of Bagheera Search.
"""
import logging
import re
import unicodedata
from functools import cached_property, lru_cache

from bagheerainfo.core.tagrenames import renamed_tag_value

logger = logging.getLogger(__name__)

# A comparison of the tags. What is quoted is matched first: it is the text of
# something else. As in bagheerasearch.core.quotes, an apostrophe only opens a
# quoted text where a value starts.
_TERM = re.compile(
    r"\\.|\"[^\"]*\"|(?<![^\s=!:<>(])'[^']*'|"
    r"(?<![\w.])(?P<prop>tags?)(?P<op>[ \t]*(?:==|!=|!:|=|:)[ \t]*)"
    r"(?P<value>\"[^\"]*\"|'[^']*'|[^\s()\"]+)", re.IGNORECASE)
_WORD = re.compile(r"[^\W_]+")
_NEGATED = re.compile(r"(?:^|[\s(])NOT\s*$")
# The values that need no quotes in any part of a search.
_PLAIN_VALUE = re.compile(r"(?!(?:AND|OR|NOT)$)[\w./-]+")
# What is not a search in the history and the bookmarks.
_NOT_A_SEARCH = ("file:/", "layout:/", "/", "~")
_SCHEME = "search:/"


# Several places with searches are renamed one after another.
@lru_cache(maxsize=8192)
def _folded(text):
    """Return a text without what Baloo ignores: the case and the accents."""
    text = unicodedata.normalize("NFD", text.casefold())
    return "".join(char for char in text if unicodedata.category(char) != "Mn")


@lru_cache(maxsize=8192)
def _words(text):
    """Return the words of a text as Baloo compares them."""
    text = _folded(text)
    return tuple(_WORD.findall(text)) or (text.strip(),)


def _levels(tag):
    return [level.strip() for level in tag.split("/") if level.strip()]


def _path_words(tag):
    return tuple(word for level in _levels(tag) for word in _words(level))


def _phrase(words):
    """Return some words as a text that can be looked for inside another."""
    return "\0" + "\0".join(words) + "\0"


def _indexed_tags():
    """Return the tags of the Baloo index, or None if it cannot be read."""
    import lmdb
    from bagheerasearch.tools.baloo_tools import list_tags
    try:
        return list_tags()
    except (lmdb.Error, OSError, UnicodeError) as error:
        logger.warning("Could not read the tags of the index: %s", error)
        return None


class SearchRenamer:
    """Writes the new name of a renamed tag in the saved searches."""

    def __init__(self, old_tag, new_tag):
        """Prepare the renaming.

        Args:
            old_tag (str): The tag renamed.
            new_tag (str): Its new name.
        """
        self.old_tag = old_tag
        self.new_tag = new_tag
        self._old_words = [_words(level) for level in _levels(old_tag)]

    @cached_property
    def _tags(self):
        """The tags of the files, before or after the renaming.

        They tell whether a search is for this tag or for another one. None
        if they are not known: then only what can be nothing else is renamed.
        """
        return _indexed_tags()

    @cached_property
    def _other_tags(self):
        """The words of the tags, with their parents, that are not renamed."""
        others = set()
        for tag in self._tags or ():
            if self._before(tag) is None:
                levels = tag.split("/")
                others.update("/".join(levels[:count])
                              for count in range(1, len(levels) + 1))
        return {tag: _path_words(tag) for tag in others}

    @cached_property
    def _other_names(self):
        return {tag.casefold() for tag in self._other_tags}

    @cached_property
    def _other_phrases(self):
        return [_phrase(words) for words in self._other_tags.values()]

    @cached_property
    def _tags_by_words(self):
        """The tags that several terms can name together, by their words."""
        tags = {_path_words(self.old_tag): self.old_tag}
        for tag in self._tags or ():
            before = self._before(tag)
            if before is not None:
                tags[_path_words(before)] = before
        tags.update((words, tag) for tag, words in self._other_tags.items())
        return tags

    def _before(self, tag):
        """Return the name that a renamed tag had, or None for another tag."""
        before = renamed_tag_value(tag, self.new_tag, self.old_tag)
        return before if self._renamed(before) != before else None

    def _renamed(self, tag):
        return renamed_tag_value(tag, self.old_tag, self.new_tag)

    def rename(self, search):
        """Return a search with the new name of the tag.

        Args:
            search (str): A search, or another entry of the history (a file,
                a folder or a layout), which is returned as it is.
        """
        if not isinstance(search, str) or search.startswith(_NOT_A_SEARCH):
            return search
        folded = _folded(search)
        if not all(word in folded for word in self._old_words[-1]):
            return search
        scheme = _SCHEME if search.startswith(_SCHEME) else ""
        text = search[len(scheme):]
        terms = [term for term in _TERM.finditer(text) if term["prop"]]
        parts = [scheme]
        position = index = 0
        while index < len(terms):
            count, written = self._rename_at(text, terms[index:])
            if written is not None:
                parts += (text[position:terms[index].start()], written)
                position = terms[index + count - 1].end()
            index += count
        return "".join(parts) + text[position:]

    def rename_all(self, searches):
        """Return some searches with the new name, each one only once."""
        return list(dict.fromkeys(self.rename(search) for search in searches))

    def _rename_at(self, text, terms):
        """Rename the tag that the first terms name.

        Returns:
            tuple[int, str | None]: How many terms name a tag, and what
            replaces them; None if they are left as they are.
        """
        together = self._terms_together(text, terms)
        for count in range(together, 1, -1):
            words = tuple(word for term in terms[:count]
                          for word in _words(_unquoted(term["value"])))
            tag = self._tags_by_words.get(words)
            if tag is not None:
                renamed = self._renamed(tag)
                return count, (None if renamed == tag
                               else _written(terms[0], renamed, '"'))
            if self._tags is None:
                break  # The first ones may be the start of another tag.
        return 1, self._rename_term(terms[0])

    @staticmethod
    def _terms_together(text, terms):
        """Return how many of the first terms can name one tag together: one
        term per level or word, all of them required."""
        count = 0
        for term in terms:
            if "!" in term["op"] or "/" in term["value"] or (
                    count and text[terms[count - 1].end():term.start()].strip()):
                break
            count += 1
            if _NEGATED.search(text, 0, term.start()):
                break
        return max(count, 1)

    def _rename_term(self, term):
        """Return a term that names the tag with its new name, or None."""
        levels = _levels(_unquoted(term["value"]))
        words = [_words(level) for level in levels]
        new_levels = _levels(self.new_tag)
        for start in range(len(self._old_words)):
            size = len(self._old_words) - start
            if words[:size] != self._old_words[start:]:
                continue
            rest = levels[size:]
            if start == 0:
                name = "/".join(levels[:size]).casefold()
                if name != self.old_tag.casefold() and name in self._other_names:
                    return None  # They only differ in the accents.
                return _written(term, "/".join(new_levels + rest))
            # Only the last levels, which another tag can also have.
            if self._tags is None or self._is_in_others(words):
                return None
            if not rest and self._is_in_new_name(words):
                return None
            short = new_levels[-size:] + rest
            if self._is_in_others([_words(level) for level in short]):
                short = new_levels + rest
            return _written(term, "/".join(short))
        return None

    def _is_in_new_name(self, levels):
        """Whether some levels are still in the tag, which has other ones."""
        new_words = [_words(level) for level in _levels(self.new_tag)]
        return any(new_words[start:start + len(levels)] == levels
                   for start in range(len(new_words)))

    def _is_in_others(self, levels):
        phrase = _phrase([word for level in levels for word in level])
        return any(phrase in other for other in self._other_phrases)


# The settings of Bagheera Search with a list of searches or of HAVING
# conditions, and the fields of its last state that hold one.
_SETTINGS_HISTORIES = ("query_history", "having_history", "subquery_history",
                       "subquery_having_history")
_STATE_FIELDS = ("query", "having", "subquery", "subquery_having")


def rename_tag_in_settings(settings, old_tag, new_tag):
    """Rename a tag in the searches of the settings of Bagheera Search.

    Args:
        settings (dict): The settings, changed in place.
        old_tag (str): The tag renamed.
        new_tag (str): Its new name.
    """
    searches = SearchRenamer(old_tag, new_tag)
    for key in _SETTINGS_HISTORIES:
        if isinstance(settings.get(key), list):
            settings[key] = searches.rename_all(settings[key])
    state = settings.get("last_state")
    if not isinstance(state, dict):
        return
    subqueries = state.get("extra_subqueries")
    for fields in (state, *(subqueries if isinstance(subqueries, list) else ())):
        for key in _STATE_FIELDS:
            if isinstance(fields, dict) and key in fields:
                fields[key] = searches.rename(fields[key])


def _unquoted(value):
    if len(value) > 1 and value[0] in "\"'" and value[-1] == value[0]:
        return value[1:-1]
    return value


def _written(term, tag, quote=None):
    """Return a term with another tag, or None if it cannot be written.

    Args:
        term (re.Match): The term.
        tag (str): The tag.
        quote (str | None): The quotes; by default, those of the term.
    """
    value = term["value"]
    if quote is None and _unquoted(value) != value:
        quote = value[0]
    if quote is None and _PLAIN_VALUE.fullmatch(tag):
        return term["prop"] + term["op"] + tag
    quote = next((char for char in (quote, '"', "'") if char and char not in tag), None)
    if quote is None:
        logger.warning("The tag %r cannot be written in a search", tag)
        return None
    return term["prop"] + term["op"] + quote + tag + quote
