"""HAVING conditions that Baloo looks for itself to narrow the files."""
import importlib

import pytest

from bagheerasearch.core.search_lib.search import (
    BagheeraSearcher, EvaluateExpression, _baloo_terms)
from bagheerasearch.tools.alias_tools import AliasIndex

# The package exports a function called search too.
search_module = importlib.import_module("bagheerasearch.core.search_lib.search")


def terms_of(expression):
    return [term for _key, _value, term in
            _baloo_terms(EvaluateExpression().compile(expression))]


@pytest.mark.parametrize(("expression", "expected"), [
    ("rating>=3", ["rating>=3"]),
    ("width > 3000", ["width>3000"]),
    ("height<=512", ["height<=512"]),
    ("rating==10", ["rating=10"]),
    ("rating='4'", ["rating=4"]),
    # Baloo compares dates with the start of the day: a day more each side.
    ("modified>=2025-01-01", ["modified>=2024-12-31"]),
    ("modified>2025-01-01", ["modified>=2024-12-31"]),
    ("modified<=2023-12-31", ["modified<2024-01-02"]),
    ("modified<2024-03-01", ["modified<2024-03-03"]),
    ("modified=2024-02-28", ["modified>=2024-02-27 modified<2024-03-01"]),
    ("tags=AI", ["tags:AI"]),
    ("tags==Korean", ["tags:Korean"]),
    ("tags='María'", ["tags:María"]),
    ("tags=AI rating>=8", ["tags:AI", "rating>=8"]),
    ("tags=AI AND (width>2000 rating>4)", ["tags:AI", "width>2000", "rating>4"]),
    ("mimetype=png", ["mimetype=png"]),
    ("mimetype=='JPEG' width>9", ["mimetype=JPEG", "width>9"]),
    ("mimetype=image/jpeg", ["mimetype=image mimetype=jpeg"]),
    ("mimetype='application/epub+zip'",
     ["mimetype=application mimetype=epub mimetype=zip"]),
    # Baloo finds the start of a word with three letters.
    ("mimetype:image/jpe", ["mimetype=image mimetype:jpe"]),
    ("mimetype:image/jp", ["mimetype=image"]),
    ("rating:5", ["rating=5"]),
    ("width:01920", ["width=1920"]),
])
def test_conditions_baloo_can_look_for(expression, expected):
    assert terms_of(expression) == expected


@pytest.mark.parametrize("expression", [
    # Baloo does not find the files without a tag (nor parts of words: see
    # test_tags_with for "tags:AI").
    "tags!=AI", "tags!:AI", "tags=",
    # Several words or other characters: not how Baloo splits the tags.
    "tags='Mayor issues'", "tags=AI/AIg", "tags=Mayor_issues", "tags=Sci-Fi",
    # An unquoted name of a property compares the two properties.
    "tags=width", "width > height",
    # Baloo finds nothing for a number that does not fit in 64 bits.
    "rating<9223372036854775808", "width<99999999999999999999",
    # Not a number or a date.
    "rating>=3.5", "modified>=yesterday", "width!=100", "modified>2024-13-45",
    # Other properties, OR and NOT.
    "changed>=2025-01-01", "mimetype!=image/jpeg", "filename:holiday",
    # Baloo writes this word as three characters, and one is not a letter.
    "tags=½",
    # The type of the files without one in the index, a part of a word, a
    # number (which also equals 007) and the name of a property.
    "mimetype=Unknown", "mimetype:jp", "mimetype!=png", "mimetype=7",
    "mimetype=title",
    "NOT tags=AI", "NOT rating>=3", "NOT (tags=AI OR rating>=3)",
    # An OR with a condition that Baloo cannot look for.
    "tags=AI OR filename:AI", "rating>=3 OR NOT tags=AI", "width=7 OR holiday",
])
def test_conditions_left_to_the_having_filter(expression):
    assert terms_of(expression) == []


def test_numbers_are_never_property_names():
    # get_info keeps an unknown property under its number: "width>100" must
    # compare with 100, not with a property called "100".
    predicate = EvaluateExpression().compile("width>100")
    assert predicate({"width": 200, "100": 500})
    assert not predicate({"width": 50, "100": 10})


@pytest.fixture
def searcher(monkeypatch):
    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper",
                        lambda self, path: None)
    return BagheeraSearcher()


def test_narrowed_query_adds_the_terms_to_the_query(searcher):
    predicate = EvaluateExpression().compile("tags=AI rating>=3")
    assert searcher._narrowed_query("type:Image OR 2024", predicate) == \
        "(type:Image OR 2024) tags:AI rating>=3"
    assert searcher._narrowed_query("", predicate) == "tags:AI rating>=3"
    assert searcher._narrowed_query("main", None) == "main"


@pytest.mark.parametrize(("expression", "expected"), [
    ("width<200 OR height=77", "((width<200) OR (height=77))"),
    ("tags=AI OR tags=IA OR rating>=3",
     "((tags:AI) OR (tags:IA) OR (rating>=3))"),
    # AND binds tighter, and a date is two terms.
    ("tags=AI rating>=3 OR modified=2024-02-28",
     "((tags:AI rating>=3) OR (modified>=2024-02-27 modified<2024-03-01))"),
    ("rating>=3 (width=7 OR height=7)",
     "rating>=3 ((width=7) OR (height=7))"),
    ("width=7 OR height=7 AND (rating=1 OR rating=2)",
     "((width=7) OR (height=7 ((rating=1) OR (rating=2))))"),
    # One term is enough for each condition; the rest is for HAVING.
    ("width=7 title=x OR height=7", "((width=7) OR (height=7))"),
    # The terms outside an OR that Baloo cannot look for.
    ("rating>=3 (tags:AI OR width=7)", "rating>=3"),
])
def test_conditions_joined_by_or(searcher, expression, expected):
    predicate = EvaluateExpression().compile(expression)
    assert searcher._narrowed_query("", predicate) == expected
    assert searcher._narrowed_query("a OR b", predicate) == f"(a OR b) {expected}"


def test_an_or_with_an_alias_word_is_left_to_having(searcher):
    searcher.alias_index = AliasIndex({"Japan": (["Sun"], None)})
    evaluator = EvaluateExpression()
    assert searcher._narrowed_query(
        "q", evaluator.compile("rating>=3 (tags=Sun OR width=7)")) == \
        "(q) rating>=3"
    # Without the alias word, Baloo finds more files: none is missing.
    assert searcher._narrowed_query(
        "q", evaluator.compile("tags=Sun rating=4 OR width=7")) == \
        "(q) ((rating=4) OR (width=7))"


def test_the_ranges_of_an_or_add_up(searcher, monkeypatch):
    # Worth looking for on its own, but not two of them.
    monkeypatch.setattr(search_module, "get_range_counts",
                        lambda name, accepts: (1000, 300, 500))
    evaluator = EvaluateExpression()
    for expression, expected in (
            ("width>5", "(q) width>5"), ("width>5 OR height>5", "q"),
            ("width>5 OR rating=1", "q"),
            ("width>5 rating=2 OR rating=1", "(q) ((rating=2) OR (rating=1))")):
        assert searcher._narrowed_query(
            "q", evaluator.compile(expression)) == expected


def test_narrowed_query_skips_tags_that_are_alias_words(searcher):
    # HAVING sees the aliases of the tags of a file as tags: Baloo does not.
    searcher.alias_index = AliasIndex(
        {"Travel/Xapón": (["Land of the Sun"], None)})
    for word in ("Sun", "sun", "land"):
        predicate = EvaluateExpression().compile(f"tags={word} rating>=3")
        assert searcher._narrowed_query("q", predicate) == "(q) rating>=3"
    predicate = EvaluateExpression().compile("tags=Kyoto")
    assert searcher._narrowed_query("q", predicate) == "(q) tags:Kyoto"


@pytest.mark.parametrize(("counts", "narrowed"), [
    # As in an index of 490,000 images: values, files and files with a width.
    ((2973, 497694, 497721), False),  # width>100
    ((2119, 310545, 497721), False),  # width>1000
    ((1619, 131707, 497721), True),  # width>1500
    ((184, 38082, 497721), True),  # width>4000
    ((0, 0, 497721), True),
    ((0, 0, 0), True),
    # The index cannot be read.
    (None, True),
])
def test_a_range_is_left_to_having_when_baloo_is_slower(
        searcher, monkeypatch, counts, narrowed):
    asked = []

    def get_range_counts(name, accepts):
        asked.append((name, [value for value in (99, 100, 101) if accepts(value)]))
        return counts

    monkeypatch.setattr(search_module, "get_range_counts", get_range_counts)
    predicate = EvaluateExpression().compile("width>100 rating>=3 height=100")
    assert searcher._narrowed_query("main", predicate) == (
        "(main) width>100 rating>=3 height=100" if narrowed
        else "(main) rating>=3 height=100")
    # Only a range has many values.
    assert asked == [("width", [101])]


def test_search_sends_the_narrowed_query_and_still_filters(searcher, monkeypatch):
    queries = []

    def execute_query(self, options):
        queries.append(options["query"])
        return [{"id": "1", "path": "/a"}, {"id": "2", "path": "/b"}]

    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute_query)
    monkeypatch.setattr(
        BagheeraSearcher, "_get_item_info",
        lambda self, item, file_id, needs: {"rating": {1: 5, 2: 2}[file_id]})
    monkeypatch.setattr(search_module, "parse_date", lambda text: text)
    results = list(searcher.search("type:Image", {}, {
        "having": "rating>=3", "limit": 10, "offset": 0}))
    assert queries == ["(type:Image) rating>=3"]
    # Baloo may find more files: the expression is still evaluated.
    assert [item["path"] for item in results] == ["/a"]
