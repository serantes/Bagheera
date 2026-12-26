"""Reads of the Baloo index: shared transaction, partial properties, days."""

import datetime
import json
import time

import lmdb
import pytest

from bagheerasearch.core.search_lib.search import (
    EvaluateExpression, _having_filter, _value_comparator)
from bagheerasearch.tools.baloo_tools import baloo_tools
from bagheerasearch.tools.baloo_tools.baloo_tools import (
    BalooTools, local_day, property_keys)


@pytest.fixture
def index(tmp_path, monkeypatch):
    """A Baloo-like index with documentdatadb and documenttimedb."""
    env = lmdb.open(str(tmp_path / "index"), max_dbs=20)
    monkeypatch.setattr(BalooTools, "_shared_env", env)
    monkeypatch.setattr(BalooTools, "_shared_dbs", {})
    yield env
    BalooTools._drop_read_txn()
    env.close()


def _put(env, db_name, file_id, value):
    db = env.open_db(db_name, create=True)
    with env.begin(write=True) as txn:
        txn.put(file_id.to_bytes(8, "little"), value, db=db)


DATA = {"17": 'say "26":1 "27": x\\', "26": 1920, "27": 1080,
        "9": ["Ana", "Luis"], "84": 7, "15": "Título"}


def test_partial_properties_are_the_same_as_the_whole_value(index):
    _put(index, b"documentdatadb", 1,
         json.dumps(DATA, separators=(",", ":"), ensure_ascii=False).encode())
    tools = BalooTools()

    every = tools.get_properties(1)
    assert every == {"generator": DATA["17"], "width": 1920, "height": 1080,
                     "artist": ["Ana", "Luis"], "84": 7, "title": "Título"}
    # A key written inside a text (escaped quotes) is not a key.
    keys = property_keys({"width", "height", "artist", "title", "84",
                          "generator", "rating", "notaproperty", "100"})
    assert tools.get_properties(1, keys) == every
    assert tools.get_properties(1, property_keys({"height"})) == {"height": 1080}
    assert tools.get_properties(1, ()) == {}
    assert tools.get_properties(2, keys) == {}


def test_a_database_opened_after_the_shared_transaction_is_read(index):
    _put(index, b"documentdatadb", 1, b'{"26":10}')
    _put(index, b"documenttimedb", 1, (1000).to_bytes(4, "little") * 2)
    tools = BalooTools()
    # The shared transaction begins before documenttimedb is opened.
    assert tools.get_properties(1, property_keys({"width"})) == {"width": 10}
    assert tools.get_dates(1) != {}


def test_the_shared_transaction_sees_new_values_after_a_while(index):
    _put(index, b"documentdatadb", 1, b'{"26":10}')
    tools = BalooTools()
    keys = property_keys({"width"})
    assert tools.get_properties(1, keys) == {"width": 10}
    _put(index, b"documentdatadb", 1, b'{"26":20}')
    time.sleep(0.01)
    assert tools.get_properties(1, keys) == {"width": 20}


@pytest.mark.parametrize("zone", [
    "Europe/Madrid", "Asia/Kathmandu", "Australia/Lord_Howe",
    "America/St_Johns", "UTC"])
def test_local_day_is_the_day_of_the_timestamp(monkeypatch, zone):
    if not hasattr(time, "tzset"):
        pytest.skip("no tzset")
    monkeypatch.setenv("TZ", zone)
    time.tzset()
    try:
        baloo_tools._local_day.cache_clear()
        # Around midnight and the changes of time of several years.
        start = int(datetime.datetime(2019, 1, 1).timestamp())
        for timestamp in range(start, start + 6 * 366 * 86400, 7 * 3600 + 13):
            expected = datetime.datetime.fromtimestamp(timestamp).date()
            assert local_day(timestamp) == expected.isoformat(), timestamp
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()
        baloo_tools._local_day.cache_clear()


def test_the_files_of_a_range_of_numbers_are_counted(index):
    db = index.open_db(b"postingdb", create=True)
    with index.begin(write=True) as txn:
        for term, files in (("X26-90", 1), ("X26-100", 2), ("X26-1920", 5),
                            ("X260-95", 9), ("X27-100", 7), ("X2-100", 8)):
            txn.put(term.encode(), bytes(8 * files), db=db)
    tools = BalooTools()
    assert tools.get_range_counts("width", lambda value: value >= 100) == (2, 7, 8)
    assert tools.get_range_counts("width", lambda value: value < 90) == (0, 0, 8)
    assert tools.get_range_counts("height", lambda value: value > 0) == (1, 7, 7)
    assert tools.get_range_counts("pagecount", lambda value: True) == (0, 0, 0)


def test_the_range_of_an_index_that_cannot_be_read_is_unknown(
        index, monkeypatch, capsys):
    def fail(self, name):
        raise lmdb.Error("no index")

    monkeypatch.setattr(BalooTools, "_open_db", fail)
    assert BalooTools().get_range_counts("width", lambda value: True) is None
    assert "Failed to access Baloo LMDB index" in capsys.readouterr().err


def test_a_mime_type_is_slow_when_baloo_compares_many_files(index, monkeypatch):
    """The words find the same files, unless a type has them and others."""
    files = {"image": range(1, 101), "jpeg": range(1, 81), "png": range(81, 101),
             "application": range(200, 260), "zip": range(200, 260),
             "epub": range(200, 230), "+": range(200, 230), "video": [300]}
    db = index.open_db(b"postingdb", create=True)
    with index.begin(write=True) as txn:
        for word, ids in files.items():
            txn.put(f"M{word}".encode(), b"".join(
                number.to_bytes(8, "little") for number in ids), db=db)
        txn.put(b"N", (1).to_bytes(8, "little"), db=db)
    slow = BalooTools().has_slow_mime_type
    types = (["image", "jpeg"], ["image", "png"], ["application", "zip"],
             ["application", "epub", "zip"], ["image", "missing"], ["image", "video"])

    # Few files: Baloo finds them soon.
    assert not any(map(slow, types))
    monkeypatch.setattr(baloo_tools, "_SLOW_PAIRS", 1000)
    assert [slow(words) for words in types] == [
        True, True,
        False,  # Those of application/epub+zip have the two words.
        True, False, False]
    # It would take minutes: the words, whatever they find.
    monkeypatch.setattr(baloo_tools, "_TOO_MANY_PAIRS", 2000)
    assert [slow(words) for words in types] == [True, True, True, True, False, False]


def test_a_mime_type_is_not_slow_when_the_index_cannot_be_read(
        index, monkeypatch, capsys):
    def fail(self, name):
        raise lmdb.Error("no index")

    monkeypatch.setattr(BalooTools, "_open_db", fail)
    assert BalooTools().has_slow_mime_type(["image", "jpeg"]) is False
    assert "Failed to access Baloo LMDB index" in capsys.readouterr().err


def test_dates_are_read_only_when_asked(index):
    _put(index, b"documenttimedb", 1,
         (86400 * 400).to_bytes(4, "little") + (86400 * 10).to_bytes(4, "little"))
    tools = BalooTools()
    both = tools.get_dates(1)
    assert set(both) == {"changed", "modified"}
    assert tools.get_dates(1, changed=False) == {"modified": both["modified"]}
    assert tools.get_dates(1, modified=False) == {"changed": both["changed"]}


def test_the_modification_time_is_read_as_baloo_sorts_by_it(index):
    _put(index, b"documenttimedb", 1,
         (86400 * 400).to_bytes(4, "little") + (86400 * 10).to_bytes(4, "little"))
    _put(index, b"documenttimedb", 2, b"short")
    tools = BalooTools()
    # Without a time, a file goes last, as Baloo sorts it.
    assert tools.get_mtimes([3, 1, 2, 1]) == [0, 86400 * 400, 0, 86400 * 400]
    assert tools.get_mtimes([]) == []


def test_having_reads_the_properties_it_names():
    _predicate, needs = _having_filter("width>height OR album:'x'")
    assert dict(needs["properties"]) == {
        "width": '"26":', "height": '"27":', "album": '"10":'}
    assert not needs["changed"] and not needs["modified"]
    _predicate, needs = _having_filter("modified>2020-01-01")
    assert needs["modified"] and not needs["changed"]


def test_property_comparisons_keep_the_type_of_the_value():
    predicate = EvaluateExpression().compile("width==height")
    # 1 and 1.0 are the same key of a dict, but "1" and "1.0" are not equal.
    assert predicate({"width": 1, "height": 1})
    assert not predicate({"width": 1, "height": 1.0})
    assert predicate({"width": 1.0, "height": 1.0})
    greater = EvaluateExpression().compile("width>height")
    assert greater({"width": 3, "height": 2})
    assert not greater({"width": 2, "height": 3})
    # A list (not hashable) is compared as before, without the cache.
    assert greater({"width": 3, "height": [1, 2]}) is \
        _value_comparator(">", [1, 2])(3)
