"""The quoted texts of a query, wherever it is read."""
import pytest

from bagheerasearch.core.app import parse_query_clauses
from bagheerasearch.core.query_parser_lib import parse_date
from bagheerasearch.core.quotes import split_quoted
from bagheerasearch.core.search_lib.search import (
    baloo_phrases, check_baloo_query, unknown_query_properties)


@pytest.mark.parametrize(("text", "quoted"), [
    ('a "b c" d', ['"b c"']),
    ("tags:'b c' (\"d\")", ["'b c'", '"d"']),
    ("('b c' OR d)", ["'b c'"]),
    # Not the start of a value, or never closed.
    ("artist=O'Brien x'y'", []),
    ("rock '90s", []),
    ('rock "90s', []),
    ("'90s \"b c\"", ['"b c"']),
    ("''", ["''"]),
    ("", []),
])
def test_split_quoted(text, quoted):
    parts = split_quoted(text)
    assert [part for is_quoted, part in parts if is_quoted] == quoted
    assert "".join(part for _is_quoted, part in parts) == text


@pytest.mark.parametrize(("text", "expected"), [
    # An apostrophe that is never closed is part of a word.
    ("rock '90s HAVING rating>=8", ("rock '90s", "rating>=8", [])),
    ("a HAVING tags='x SUBQUERY b", ("a", "tags='x", [("AND", "b", None)])),
    # An apostrophe after a parenthesis opens a quoted text.
    ("('Rock HAVING fun' OR x) HAVING y", ("('Rock HAVING fun' OR x)", "y", [])),
    (r"a 'b\' HAVING c' HAVING d", (r"a 'b\' HAVING c'", "d", [])),
    # Without a clause after it, as it is written in KRunner.
    ('title:"Science Fic', ('title:"Science Fic', None, [])),
    ('a "HAVINGS', ('a "HAVINGS', None, [])),
])
def test_clauses_after_a_quote(text, expected):
    assert parse_query_clauses(text) == expected


@pytest.mark.parametrize("text", [
    '"rock HAVING rating>=8', 'a HAVING tags="x SUBQUERY b', '"a HAVING',
])
def test_a_clause_after_an_open_double_quote_is_an_error(text):
    with pytest.raises(ValueError, match="Missing closing quote: \""):
        parse_query_clauses(text)


def test_dates_inside_quotes_are_texts():
    for text in ('title:"MODIFIED TODAY"', "title:'MODIFIED LAST 2 WEEKS'"):
        assert parse_date(text) == text
    today = parse_date("MODIFIED TODAY")
    assert today.startswith("modified=")
    assert parse_date('"MODIFIED TODAY" MODIFIED TODAY "x"') == \
        f'"MODIFIED TODAY" {today} "x"'
    assert parse_date("rock '90s MODIFIED TODAY") == f"rock '90s {today}"


def test_the_query_for_baloo_after_an_open_apostrophe():
    assert baloo_phrases("rock '90s tags:\"a b\"") == "rock '90s tags:\"a_b\""
    with pytest.raises(ValueError, match="no NOT operator"):
        check_baloo_query("rock '90s NOT tags:x")


@pytest.mark.parametrize(("text", "expected"), [
    # Baloo knows no single quotes: it would compare the property "Alien".
    ("'Alien:Romulus' x", '"Alien:Romulus" x'),
    ("filename='a=(b)'", 'filename="a=(b)"'),
    ('"Alien:Romulus"', '"Alien:Romulus"'),
    ("tags:'Beach'", "tags:'Beach'"),
])
def test_quoted_operators_are_text_for_baloo(text, expected):
    assert baloo_phrases(text) == expected
    assert unknown_query_properties(text) == []


# --- What Baloo does not know ---------------------------------------------

@pytest.mark.parametrize(("query", "expected"), [
    ("artits:queen", ["artits"]), ("a OR (Foo=1 AND foo>2) Foo:3", ["Foo", "foo"]),
    ("Alien: Romulus", ["Alien"]), ("Alien : Romulus", ["Alien"]),
    ("std::vector", ["std"]), ("http://a.b", ["http"]), ("it's: x", ["it's"]),
    # The value is the name of the next comparison, as Baloo reads it.
    ("10:30:15", ["10", "30"]), ("tags:x:y", ["x"]),
    ('"Alien":x', ['"Alien"']), ("beach:", ["beach"]), ("size>10", ["size"]),
    # Not a comparison that leaves files out: "Help!" is no property.
    ("Help!: the film", ["Help!"]),
    ("", []), (None, []), ("beach AND (sun OR sea)", []), ("a! b", []),
    ("Rating>=8 TAGS:x type=Image mimetype==png mtime>2024-01-01", []),
    ("kind:Audio tag:x content:y metadata:z includefolder:/f usercomment:x", []),
    ("artist:x person:y musician:z replayGainTrackGain>1", []),
    ("folder:Photos resolution>=10x10 MODIFIED TODAY", []),
    ("'Alien: Romulus' \"a:b\" title:'c:d'", []), ("(:x) =y", []),
    # After a quote that is never closed, everything is text.
    ('title:x "Alien: Romulus', []),
])
def test_unknown_properties_of_a_query(query, expected):
    assert unknown_query_properties(query) == expected


@pytest.mark.parametrize(("query", "message"), [
    ("tags!=Work", "no != operator.*'tags!=Work'.*HAVING"),
    ("a (tags!:Work)", "no !: operator.*'tags!:Work'.*HAVING"),
    ("tags != Work", "no != operator"), ("tags !: Work", "no !: operator"),
    ("Foo!=1", "no != operator"), ("TAGS!=''", "no != operator"),
    ("Changed>=2024-01-01", r"'Changed'.*\(HAVING Changed>=2024-01-01\)"),
    ("changed!:2024", "no !: operator"), ("path:beach", "'path'"),
    ("width>height", r"two properties.*\(HAVING width>height\)"),
    ("a OR Width = Height", "two properties"), ("rating:width", "two properties"),
    ("modified>changed", "two properties"),
    ("photoFNumber<photoApertureValue", "two properties"),
])
def test_what_only_having_has_is_an_error(query, message):
    for check in (check_baloo_query, unknown_query_properties):
        with pytest.raises(ValueError, match=message):
            check(query)


@pytest.mark.parametrize("query", [
    # Words, not a second property nor an operator.
    "title=album", "artist:title", "tags=width", 'width="height"',
    "changed", "path", "width height", "'tags!=x'", '"width>height"',
    "wow!", "a!b", "a ! b", "width>1920", "modified=2024-01-01",
])
def test_what_baloo_knows_is_no_error(query):
    check_baloo_query(query)
