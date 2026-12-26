"""The paths of a search at once, when Baloo alone gives them."""
import importlib

import pytest

from bagheerasearch.core.search_lib.search import BagheeraSearcher, _QueryResults

# The package exports a function called search too.
search_module = importlib.import_module("bagheerasearch.core.search_lib.search")

PATHS = [f"/f/ñandú {number}.jpg" for number in range(1, 9)]


@pytest.fixture(params=["bytes", "dicts"])
def searcher(request, monkeypatch):
    """A searcher of a Baloo with eight files, that gives them in one of the
    two ways of the wrapper, and the queries it gets."""
    queries = []

    def execute(self, options):
        queries.append(dict(options))
        paths = PATHS[:options.get("limit")]
        ids = [format(number, "x") for number in range(1, len(paths) + 1)]
        if request.param == "bytes":
            return _QueryResults([text.encode() for text in ids],
                                 [path.encode() for path in paths])
        return [{"id": text, "path": path} for text, path in zip(ids, paths)]

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute)
    searcher = BagheeraSearcher()
    searcher.queries = queries
    return searcher


@pytest.mark.parametrize("main", [
    {}, {"limit": 5}, {"sort": "none"}, {"sort": "auto", "type": "image"},
    {"directory": "/f"}])
@pytest.mark.parametrize("options", [
    {}, {"limit": 3}, {"limit": 3, "offset": 2}, {"offset": 6},
    {"limit": 99}, {"limit": 0}, {"limit": -1}, {"limit": 2, "offset": 20},
    {"having": "rating>=3"}, {"having": "rating>=3", "limit": 2, "offset": 1},
])
def test_the_paths_are_those_of_the_search(searcher, main, options):
    paths = searcher.search_paths("beach", main, options)
    asked = [query["query"] for query in searcher.queries]
    searcher.queries.clear()
    assert [path.decode() for path in paths] == [
        item["path"] for item in searcher.search("beach", main, options)]
    assert asked == [query["query"] for query in searcher.queries]
    if paths:
        assert asked == ["(beach) rating>=3" if "having" in options else "beach"]


@pytest.mark.parametrize(("main", "options"), [
    ({}, {"subqueries": [("AND", "sea", None)]}),
    ({"sort": "filename"}, {}), ({"sort": "size"}, {}),
    ({}, {"having": "tags=AI"}), ({}, {"having": "rating>=3 beach"}),
])
def test_other_searches_have_no_paths_at_once(searcher, main, options):
    assert searcher.search_paths("beach", main, options) is None
    assert searcher.queries == []


def test_a_range_that_takes_longer_has_no_paths_at_once(searcher, monkeypatch):
    monkeypatch.setattr(search_module, "get_range_counts",
                        lambda name, accepts: (9000, 90, 100))
    assert searcher.search_paths("beach", {}, {"having": "width>7"}) is None
    assert searcher.queries == []


@pytest.mark.parametrize(("query", "having"), [
    ("NOT beach", None), ("beach", "(rating=5"),
])
def test_wrong_queries_are_errors(searcher, query, having):
    with pytest.raises(ValueError):
        searcher.search_paths(query, {}, {"having": having})


def test_the_first_results_are_the_only_ones_asked_for(searcher):
    assert len(searcher.search_paths("beach", {}, {"limit": 3, "offset": 2})) == 3
    assert searcher.queries[0]["limit"] == 5
