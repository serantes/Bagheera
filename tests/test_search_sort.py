"""The orders of the results that Baloo does not know: by name and by size."""

import importlib
import os
import random
from types import SimpleNamespace

import pytest

from bagheerasearch.core.app import parse_query_clauses
from bagheerasearch.core.search_lib.search import BagheeraSearcher

search_module = importlib.import_module("bagheerasearch.core.search_lib.search")

REGULAR = os.stat(__file__).st_mode
FOLDER = os.stat(os.path.dirname(__file__)).st_mode

# In the order Baloo finds them; None is a file that is not there.
SIZES = {
    "/f/b/IMG_10.jpg": 30,
    "/f/a/img_9.jpg": 500,
    "/f/a/Ábaco.jpg": 30,
    "/f/a/zeta.jpg": 7,
    "/f/a/gone.jpg": None,
    "/f/b/abeto.jpg": 9000,
}
BY_NAME = ["/f/a/Ábaco.jpg", "/f/b/abeto.jpg", "/f/a/gone.jpg",
           "/f/a/img_9.jpg", "/f/b/IMG_10.jpg", "/f/a/zeta.jpg"]
BY_SIZE = ["/f/b/abeto.jpg", "/f/a/img_9.jpg", "/f/a/Ábaco.jpg",
           "/f/b/IMG_10.jpg", "/f/a/zeta.jpg", "/f/a/gone.jpg"]


@pytest.fixture
def searcher(monkeypatch, having_is_evaluated):
    queries = []

    def execute(self, options):
        queries.append(dict(options))
        if options.get("type") == "folder":
            return [{"id": "1", "path": "/f"}]
        return [{"id": format(number, "x"), "path": path}
                for number, path in enumerate(SIZES, 100)]

    def stat(path):
        if SIZES[path] is None:
            raise FileNotFoundError(path)
        return SimpleNamespace(st_mode=REGULAR, st_size=SIZES[path])

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute)
    monkeypatch.setattr(
        BagheeraSearcher, "_get_item_info",
        lambda self, item, file_id, needs: {
            "path": item["path"], "rating": 5 if "/a/" in item["path"] else 1})
    monkeypatch.setattr(search_module, "stat_path", stat)
    searcher = BagheeraSearcher()
    searcher.queries = queries
    return searcher


def found(searcher, text, main, **options):
    query, having, subqueries = parse_query_clauses(text)
    options["having"] = having
    if subqueries:
        options["subqueries"] = subqueries
    searcher.reset_state()
    return [item["path"] for item in searcher.search(query, main, options)]


@pytest.mark.parametrize("text", ["word", "word SUBQUERY"])
@pytest.mark.parametrize(("sort", "expected"), [("filename", BY_NAME), ("size", BY_SIZE)])
def test_every_result_is_sorted_before_the_limit(searcher, text, sort, expected):
    main = {"sort": sort}
    assert found(searcher, text, main) == expected
    assert found(searcher, text, main, offset=1, limit=2) == expected[1:3]
    assert main == {"sort": sort}
    assert all(query["sort"] == "none" for query in searcher.queries)


@pytest.mark.parametrize(("sort", "expected"), [("filename", BY_NAME), ("size", BY_SIZE)])
def test_the_limit_for_baloo_applies_after_sorting(searcher, sort, expected):
    assert found(searcher, "word", {"sort": sort, "offset": 2, "limit": 3}) == expected[2:5]
    assert found(searcher, "word", {"sort": sort, "limit": 0}) == []
    assert all("limit" not in query and "offset" not in query for query in searcher.queries)


@pytest.mark.parametrize(("sort", "expected"), [("filename", BY_NAME), ("size", BY_SIZE)])
def test_having_filters_before_the_limit(searcher, sort, expected):
    expected = [path for path in expected if "/a/" in path]
    assert found(searcher, "word HAVING rating=5", {"sort": sort}, limit=2) == expected[:2]


def test_only_the_names_of_the_same_size_are_compared(searcher, monkeypatch):
    read = []
    name_key = search_module._name_key
    monkeypatch.setattr(search_module, "_name_key",
                        lambda path: read.append(path) or name_key(path))
    assert found(searcher, "word", {"sort": "size"}) == BY_SIZE
    assert sorted(read) == ["/f/a/Ábaco.jpg", "/f/b/IMG_10.jpg"]


def test_the_folders_have_no_size(monkeypatch):
    monkeypatch.setattr(search_module, "stat_path", lambda path: SimpleNamespace(
        st_mode=FOLDER if path == "/folder" else REGULAR, st_size=4096 if path == "/folder" else 0))
    assert sorted(["/folder", "/empty"], key=search_module._size_key) == ["/empty", "/folder"]


@pytest.mark.parametrize("text", ["word", "word SUBQUERY"])
def test_cancelling_stops_reading_sizes(searcher, monkeypatch, text):
    read = []

    def stat(path):
        read.append(path)
        return SimpleNamespace(st_mode=REGULAR, st_size=1)

    monkeypatch.setattr(search_module, "stat_path", stat)
    assert found(searcher, text, {"sort": "size"}, cancelled=lambda: len(read) >= 2) == []
    assert len(read) == 2


@pytest.mark.parametrize("text", ["word", "word SUBQUERY"])
def test_modified_shows_the_oldest_first(searcher, monkeypatch, text):
    """Those without a date in the index go last, as with auto."""
    paths = list(SIZES)
    times = dict(zip(range(100, 106), [50, 10, 0, 40, 10, 30]))
    monkeypatch.setattr(search_module, "get_mtimes", lambda ids: [times[i] for i in ids])
    expected = [paths[number] for number in (1, 4, 5, 3, 0, 2)]
    assert found(searcher, text, {"sort": "modified"}) == expected
    assert found(searcher, text, {"sort": "modified"}, offset=1, limit=3) == expected[1:4]


def test_names_of_any_kind_can_be_compared():
    rng = random.Random(1213)
    names = ["/" + "".join(rng.choices("a1٣²Áñ .-_", k=rng.randint(0, 6))) for _ in range(500)]
    assert sorted(sorted(names), key=search_module._name_key) == \
        sorted(reversed(names), key=search_module._name_key)
