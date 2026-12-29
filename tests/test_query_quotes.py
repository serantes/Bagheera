"""The quoted texts of a query, wherever it is read."""
import pytest

from bagheerasearch.core.app import parse_query_clauses
from bagheerasearch.core.query_parser_lib import parse_date
from bagheerasearch.core.quotes import split_quoted
from bagheerasearch.core.search_lib.search import (
    baloo_phrases, check_baloo_query, unknown_query_properties,
    wrong_query_values)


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
    ("tags:'Beach'", 'tags:"Beach"'),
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


@pytest.mark.parametrize(("condition", "expected"), [
    # What the real Baloo finds nothing for.
    ("rating:high", "whole number"), ("rating=8.5", "whole number"),
    ("width>1920px", "whole number"), ("width>1,920", "whole number"),
    ("tracknumber=08", "whole number"), ("rating:", "whole number"),
    ("Duration>='1920s'", "whole number"), ('width<"high"', "whole number"),
    ("photoFNumber>2,8", "number"), ("photoExposureTime:1/60", "number"),
    ("framerate=2fps", "number"), ("aspectratio<wide", "number"),
    ("photopixelxdimension>1.5", "whole number"), ("replaygaintrackgain>x", "number"),
    ("type:Imagen", "type"), ("kind=Images", "type"), ("type:image/png", "type"),
    ("type:", "type"),
    ("modified>yesterday", "date"), ("modified:2024", "date"),
    ("mtime>=2024-06", "date"), ("modified<2024-6-1", "date"),
    ("modified=2023-02-29", "date"), ("modified>10/06/2024", "date"),
    ("imagedatetime>2024", "date"), ("creationdate<=2024-06", "date"),
    ("imagedatetime:2024-06-10", "year"), ("creationdate=2024", "year"),
    ("photodatetimeoriginal:june", "year"),
])
def test_values_that_a_property_cannot_have(condition, expected):
    found = wrong_query_values(f"beach OR (sea) {condition}")
    assert [("".join(item[:3]), item[3]) for item in found] == [
        (condition, expected)]


@pytest.mark.parametrize("query", [
    # What the real Baloo finds files for.
    "rating:8 rating=0 rating:'8' rating:8. rating > 8", 'rating:"8" width>"1920"',
    "tracknumber>08 width>+8 width>-8", "photofnumber>.5 photofnumber<1e1",
    "photofnumber>5. photofnumber:2.8 framerate:29.9",
    "framerate=02 photofnumber:.5 photofnumber=5.60 photogpslatitude:2.",
    "width>'1920' type:'Image' modified<='2024-06-10'",
    "type:Image kind=audio TYPE:FOLDER type:\"Video\"",
    "modified>2024-06-10 modified:2024-02-29 mtime<=2024/06/10",
    'modified>2024_06.10 modified>2024-06-10T10 modified<"2024-06-10T10:20:30"',
    "imagedatetime:2024 creationdate:'202' imagedatetime:2011.",
    "imagedatetime>=2011-10-14 imagedatetime<2011-10-15",
    # Texts, whatever they say.
    "title:high artist=2,8 tags:Imagen comment:1920px mimetype:image/png",
    "beach 'rating:high' \"type:Imagen\"", "foo:bar",
    "resolution>=1920x1080 folder:x MODIFIED LAST 3 DAYS", "", None,
])
def test_values_that_a_property_can_have(query):
    assert wrong_query_values(query) == []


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
