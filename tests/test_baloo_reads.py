"""Reads of the Baloo index: shared transaction, partial properties, days."""

import datetime
import json
import random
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


def _write_random_files(env, rng):
    """Write 300 files with few different values; return their numbers."""
    texts = ['say "26":1 "27": x\\', "Título", "a,b", "]", "[x", "", "é" * 90]
    numbers = [1, 1.0, 10, 1080, -3, 1e-7]
    written = {name: [] for name in (
        b"documentdatadb", b"docxatrrterms", b"docterms", b"documenttimedb")}
    for file_id in range(1, 301):
        if rng.random() < 0.9:
            data = {key: rng.choice(values) for key, values in {
                "26": numbers, "27": numbers, "17": texts, "15": texts,
                "9": [["Ana", "Luis"], ["Ana"], ["a]", 'b"', "\\"], "Ana", [1, 2]],
                "70": [True, False, None]}.items() if rng.random() < 0.6}
            written[b"documentdatadb"].append((file_id, json.dumps(
                data, separators=(",", ":"), ensure_ascii=False).encode()))
        if rng.random() < 0.9:
            terms = [b"Cnice", b"Csea"][:rng.randint(0, 2)]
            terms += [b"R%d" % rng.randint(1, 10)] * rng.randint(0, 1)
            tags = [b"Birds", b"Sea/Fish", b"T"][:rng.randint(0, 3)]
            terms += [b"TA" + tag.lower() for tag in tags]
            terms += [b"TAG-" + tag for tag in tags]
            if terms:
                written[b"docxatrrterms"].append(
                    (file_id, b"\0".join(terms) + b"\0"))
        if rng.random() < 0.9:
            terms = [b"12", b"Mimage", b"Mjpeg", b"T4", b"T5", b"word%d" % file_id]
            written[b"docterms"].append((file_id, b"\0".join(
                sorted(rng.sample(terms, rng.randint(1, 6)))) + b"\0"))
        if rng.random() < 0.9:
            written[b"documenttimedb"].append((file_id, b"".join(
                (rng.randint(1, 3) * 86400 * 30).to_bytes(4, "little")
                for _ in range(2)) if rng.random() < 0.9 else b"short"))
    for name, values in written.items():
        db = env.open_db(name, create=True)
        with env.begin(write=True) as txn:
            for file_id, value in values:
                txn.put(file_id.to_bytes(8, "little"), value, db=db)
    return list(range(1, 303))  # Two of them are not in the index.


def test_files_with_the_same_key_have_the_same_values(index):
    rng = random.Random(1226)
    file_ids = _write_random_files(index, rng)
    tools = BalooTools()
    names = ["width", "height", "generator", "title", "artist", "compilation", "84"]
    shared = 0
    for _ in range(150):
        needs = {name: rng.random() < 0.4 for name in (
            "xattr", "tags", "usercomment", "mimetype", "changed", "modified")}
        needs["properties"] = keys = property_keys(
            rng.sample(names, rng.choice((0, 1, 1, 2, 3))))
        told = tools.get_value_keys(file_ids, needs)
        assert len(told) == len(file_ids)
        values = {}
        for file_id, key in zip(file_ids, told):
            value = [tools.get_properties(file_id, keys)]
            if needs["xattr"]:
                terms = tools.get_xattr_terms(file_id, needs["usercomment"])
                if not needs["tags"] and not needs["usercomment"]:
                    terms.pop("tags", None)
                value.append(terms)
            if needs["mimetype"]:
                value.append(tools.get_mime_type(file_id))
            if needs["changed"] or needs["modified"]:
                value.append(tools.get_dates(
                    file_id, needs["changed"], needs["modified"]))
            # The repr tells 1 from 1.0 and from True, as HAVING does.
            assert values.setdefault(key, repr(value)) == repr(value)
        shared += len(values) < len(file_ids) / 2
    # Most of the keys tell several files together.
    assert shared > 50


def test_values_that_are_not_compact_are_told_whole(index):
    # Baloo writes no objects or lists inside others.
    needs = {"properties": property_keys({"width"}), "xattr": False,
             "mimetype": False, "changed": False, "modified": False}
    values = [b'{"26":[[1],2]}', b'{"26":[[1],3]}', b'{"26":{"a":1,"b":2}}',
              b'{"26":{"a":1,"b":3}}', b'{"26":"not closed', b'{"26":',
              b'{"26":7}', b'{"26":7,"27":1}', b'{"27":1,"26":7}']
    for file_id, value in enumerate(values, 1):
        _put(index, b"documentdatadb", file_id, value)
    told = BalooTools().get_value_keys(range(1, 10), needs)
    assert len(set(told[:7])) == 7
    assert told[7] == told[6] == told[8]


def test_no_file_is_told_when_the_index_cannot_be_read(index, monkeypatch, capsys):
    def fail(self, name):
        raise lmdb.Error("no index")
    monkeypatch.setattr(BalooTools, "_open_db", fail)
    needs = {"properties": (), "xattr": True, "tags": True, "usercomment": False,
             "mimetype": False, "changed": False, "modified": False}
    assert BalooTools().get_value_keys([1, 2], needs) == []
    assert "no index" in capsys.readouterr().err
