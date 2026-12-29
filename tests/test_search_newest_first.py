"""The newest results are looked for first among the files of the last days."""
import importlib
import random
from datetime import datetime

import lmdb
import pytest

from bagheerasearch.core.search_lib.search import BagheeraSearcher
from bagheerasearch.tools.baloo_tools.baloo_tools import BalooTools

search_module = importlib.import_module("bagheerasearch.core.search_lib.search")

FILES = 1000


@pytest.fixture
def searcher(monkeypatch):
    """A searcher of 1,000 files, one a day: the last one is number 1. "word"
    finds all of them, "even" half and "few" ten."""
    queries = []
    finds = {"word": lambda number: True, "even": lambda number: number % 2 == 0,
             "few": lambda number: number % 100 == 0}

    def execute(self, options):
        queries.append(dict(options))
        name, _space, date = options["query"].partition(" modified>=")
        last = int(date) if date else FILES
        folder = options.get("directory", "")
        numbers = [number for number in range(1, last + 1)
                   if finds[name.strip("()")](number)
                   and (not folder or f"/{number % 3}" == folder)]
        start = options.get("offset", 0)
        stop = start + options["limit"] if "limit" in options else None
        return [{"id": format(number, "x"), "path": f"/{number % 3}/{number}"}
                for number in numbers[start:stop]]

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute)
    monkeypatch.setattr(search_module, "has_folder_id", lambda path: True)
    monkeypatch.setattr(search_module, "get_newest_day",
                        lambda files, most: str(files) if files <= FILES else None)
    monkeypatch.setattr(search_module, "_MANY_RESULTS", 50)
    monkeypatch.setattr(search_module, "_MOST_RESULTS_OUTSIDE", 50)
    monkeypatch.setattr(search_module, "_FEWEST_NEWEST", 40)
    monkeypatch.setattr(search_module, "_MOST_NEWEST", 300)
    searcher = BagheeraSearcher()
    searcher.queries = queries
    return searcher


def asked(searcher):
    return [query["query"] for query in searcher.queries]


def test_only_the_last_days_are_searched(searcher):
    options = {"query": "word", "limit": 10, "offset": 5}
    expected = searcher._execute_query(options)
    searcher.queries.clear()
    assert searcher._execute_folder_query(options) == expected
    assert asked(searcher) == ["word", "(word) modified>=40"]
    assert searcher.queries[0]["sort"] == "none"


def test_every_day_is_searched_when_the_last_ones_are_not_enough(searcher):
    options = {"query": "even", "limit": 30}
    searcher.queries.clear()
    found = searcher._execute_folder_query(options)
    assert [int(item["id"], 16) for item in found] == list(range(2, 61, 2))
    assert asked(searcher)[-1] == "(even) modified>=60"

    found = searcher._execute_folder_query({"query": "even", "limit": 30, "offset": 100})
    assert [int(item["id"], 16) for item in found] == list(range(202, 261, 2))


@pytest.mark.parametrize("options", [
    {"query": "few", "limit": 5},  # Few results.
    {"query": "word", "limit": 5, "sort": "none"},
    {"query": "word"},  # Every result is wanted.
    {"query": "word", "limit": 301},
    {"query": "word", "limit": 0},
])
def test_other_searches_do_not_look_at_the_dates(searcher, options):
    expected = searcher._execute_query(options)
    searcher.queries.clear()
    assert searcher._execute_folder_query(options) == expected
    assert not [query for query in asked(searcher) if "modified" in query]


def test_random_searches_give_the_same_results(searcher):
    generator = random.Random(7)
    for _ in range(500):
        options = {"query": generator.choice(["word", "even", "few"]),
                   "limit": generator.choice([1, 7, 40, 200]),
                   "offset": generator.choice([0, 0, 3, 90, 990])}
        if generator.random() < .5:
            options["directory"] = f"/{generator.randrange(4)}"
        assert searcher._execute_folder_query(options) == \
            searcher._execute_query(options), options


@pytest.mark.parametrize("query, expected", [
    ("beach", True), ("(a OR b) c", True), ('title:"a) (b"', True),
    ("a) OR (b", False), ("(a", False), ("a)", False), ('"a', False),
])
def test_can_be_joined(query, expected):
    assert search_module._can_be_joined(query) == expected


@pytest.fixture
def index(tmp_path, monkeypatch):
    """An index with 3 files an hour from the first to the tenth of May."""
    path = str(tmp_path / "index")
    with lmdb.open(path, subdir=False, max_dbs=5, map_size=2**24) as env:
        times = env.open_db(b"mtimedb", integerkey=True, dupsort=True, dupfixed=True)
        with env.begin(write=True, db=times) as txn:
            for day in range(1, 11):
                for hour in range(24):
                    timestamp = int(datetime(2026, 5, day, hour).timestamp())
                    for number in range(3):
                        txn.put(timestamp.to_bytes(4, "little"),
                                (timestamp * 10 + number).to_bytes(8, "little"))
    monkeypatch.setattr(BalooTools, "_shared_env", None)
    monkeypatch.setattr(BalooTools, "_shared_dbs", {})
    tools = BalooTools()
    tools.baloo_db_path = path
    yield tools
    BalooTools._shared_env.close()


@pytest.mark.parametrize("files, most, expected", [
    (1, 1000, "2026-05-10"), (72, 1000, "2026-05-10"), (73, 1000, "2026-05-09"),
    (300, 1000, "2026-05-06"),
    (719, 1000, None),  # The first day has every file: there are no others.
    (5000, 9999, None),
    (10, 71, None),  # Too many files the last day.
])
def test_newest_day(index, files, most, expected):
    assert index.get_newest_day(files, most) == expected
