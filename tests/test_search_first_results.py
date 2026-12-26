"""Searches with a limit ask Baloo only for the first results when they can."""
import importlib

import pytest

from bagheerasearch.core.search_lib.search import BagheeraSearcher

# The package exports a function called search too.
search_module = importlib.import_module("bagheerasearch.core.search_lib.search")

FILES = 400


@pytest.fixture
def searcher(monkeypatch, having_is_evaluated):
    """A searcher of 400 files; the rating of each one is its number."""
    queries = []

    def execute(self, options):
        queries.append(dict(options))
        start = options.get("offset", 0)
        stop = start + options["limit"] if "limit" in options else None
        return [{"id": format(number, "x"), "path": f"/{number}"}
                for number in range(1, FILES + 1)][start:stop]

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute)
    monkeypatch.setattr(BagheeraSearcher, "_get_item_info",
                        lambda self, item, file_id, needs: {"rating": file_id})
    monkeypatch.setattr(search_module, "_FIRST_RESULTS", 50)
    monkeypatch.setattr(search_module, "_RESULTS_PER_FILE", 10)
    monkeypatch.setattr(search_module, "_MOST_FIRST_RESULTS", 200)
    searcher = BagheeraSearcher()
    searcher.queries = queries
    return searcher


def found(searcher, main=None, **options):
    return [int(item["path"][1:])
            for item in searcher.search("word", main or {}, options)]


def limits(searcher):
    return [query.get("limit") for query in searcher.queries]


def test_without_having_baloo_gets_the_limit_and_the_offset(searcher):
    assert found(searcher, limit=3, offset=2) == [3, 4, 5]
    assert limits(searcher) == [5]


def test_the_files_already_seen_are_asked_for_too(searcher):
    assert found(searcher, limit=3) == [1, 2, 3]
    assert found(searcher, limit=3) == [4, 5, 6]
    assert limits(searcher) == [3, 6]


def test_with_having_more_files_than_the_limit_are_asked_for(searcher):
    assert found(searcher, having="rating!=2", limit=3) == [1, 3, 4]
    assert found(searcher, having="rating>0", limit=10, offset=2) == [
        *range(7, 17)]
    # Never too few, some for each file wanted, and those already seen.
    assert limits(searcher) == [50, 120 + 4]


def test_every_result_is_asked_for_when_the_first_ones_are_not_enough(searcher):
    assert found(searcher, having="rating=3 OR rating>=60", limit=4) == [3, 60, 61, 62]
    assert limits(searcher) == [50, None]


def test_a_query_with_few_results_is_asked_once(searcher, monkeypatch):
    monkeypatch.setattr(search_module, "_FIRST_RESULTS", 150)
    everything = BagheeraSearcher._execute_query
    monkeypatch.setattr(BagheeraSearcher, "_execute_query",
                        lambda self, options: everything(self, options)[:149])
    assert found(searcher, having="rating>=148", limit=4) == [148, 149]
    assert limits(searcher) == [150]


@pytest.mark.parametrize("options", [
    {}, {"limit": None}, {"limit": 99999999999, "offset": 0},
    {"having": "rating>0", "limit": 21}, {"limit": 201}])
def test_every_result_is_asked_for_at_once(searcher, options):
    expected = options.get("limit") or FILES
    assert len(found(searcher, **options)) == min(expected, FILES)
    assert limits(searcher) == [None]


def test_the_limit_for_baloo_is_kept(searcher):
    assert found(searcher, {"limit": 4, "offset": 1}, limit=2) == [2, 3]
    assert found(searcher, {"limit": 60}, having="rating>=59", limit=9) == [59, 60]
    assert limits(searcher) == [4, 60]


@pytest.mark.parametrize("limit", [0, -1])
def test_nothing_is_asked_for_with_a_limit_of_zero(searcher, limit):
    assert found(searcher, limit=limit) == []
    assert limits(searcher) == []


def test_cancelling_stops_before_asking_for_every_result(searcher):
    read = []

    def info(item, file_id, needs):
        read.append(file_id)
        return {"rating": file_id}

    searcher._get_item_info = info
    assert found(searcher, having="rating=300", limit=1,
                 cancelled=lambda: len(read) >= 50) == []
    assert limits(searcher) == [50]
