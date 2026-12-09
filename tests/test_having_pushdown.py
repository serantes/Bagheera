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
])
def test_conditions_baloo_can_look_for(expression, expected):
    assert terms_of(expression) == expected


@pytest.mark.parametrize("expression", [
    # Baloo finds words, not parts of words, and not files without a tag.
    "tags:AI", "tags!=AI", "tags!:AI", "tags=",
    # Several words or other characters: not how Baloo splits the tags.
    "tags='Mayor issues'", "tags=AI/AIg", "tags=Mayor_issues", "tags=Sci-Fi",
    # An unquoted name of a property compares the two properties.
    "tags=width", "width > height",
    # Not a number or a date.
    "rating>=3.5", "modified>=yesterday", "width!=100", "modified>2024-13-45",
    # Other properties, OR and NOT.
    "changed>=2025-01-01", "mimetype=image/jpeg", "filename:holiday",
    "tags=AI OR rating>=3", "NOT tags=AI", "NOT rating>=3",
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


def test_narrowed_query_skips_tags_that_are_alias_words(searcher):
    # HAVING sees the aliases of the tags of a file as tags: Baloo does not.
    searcher.alias_index = AliasIndex(
        {"Travel/Xapón": (["Land of the Sun"], None)})
    for word in ("Sun", "sun", "land"):
        predicate = EvaluateExpression().compile(f"tags={word} rating>=3")
        assert searcher._narrowed_query("q", predicate) == "(q) rating>=3"
    predicate = EvaluateExpression().compile("tags=Kyoto")
    assert searcher._narrowed_query("q", predicate) == "(q) tags:Kyoto"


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
