"""The quoted texts of a query, wherever it is read."""
import pytest

from bagheerasearch.core.app import parse_query_clauses
from bagheerasearch.core.query_parser_lib import parse_date
from bagheerasearch.core.quotes import split_quoted
from bagheerasearch.core.search_lib.search import baloo_phrases, check_baloo_query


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
