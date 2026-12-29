"""Reading of the names harvest from the Baloo index.

The index is a small LMDB database of the test with the tables of Baloo
the harvest reads: "documentdatadb" (the properties of each file as JSON)
and "postingdb" (each term with the identifiers of its files).
"""
import json
from types import SimpleNamespace

import lmdb
import pytest

from bagheerainfo.core.catalog import Catalog, Harvest
from bagheerainfo.core.entities import EntityIndex
from bagheerasearch.tools.baloo_tools.baloo_tools import PROPERTY_IDS_BY_LOWER
from bagheerasearch.tools.harvest_tools import HarvestCancelled, harvest_baloo

AUTHOR = PROPERTY_IDS_BY_LOWER["author"]
ARTIST = PROPERTY_IDS_BY_LOWER["artist"]


def _key(file_id):
    return file_id.to_bytes(8, "little")


def _ids(*file_ids):
    return b"".join(_key(file_id) for file_id in file_ids)


@pytest.fixture
def tools(tmp_path):
    path = str(tmp_path / "index")
    env = lmdb.open(path, max_dbs=4)
    with env.begin(write=True) as txn:
        documents = env.open_db(b"documentdatadb", txn=txn)
        postings = env.open_db(b"postingdb", txn=txn)
        words = {}
        for file_id, data in ((1, {AUTHOR: "Arthur C. Clarke"}),
                              (2, {AUTHOR: "Arthur C. Clarke"}),
                              (3, {ARTIST: "Queen"}),
                              (4, {AUTHOR: "Arthur C. Clarke"}),
                              (5, {"1": 320})):
            txn.put(_key(file_id), json.dumps(data).encode(), db=documents)
            for prop, value in data.items():
                for word in str(value).lower().replace(".", "").split():
                    words.setdefault(f"X{prop}-{word}", []).append(file_id)
        for word, file_ids in words.items():
            txn.put(word.encode(), _ids(*file_ids), db=postings)
        # A document, an audio (an audiobook), a video with sound and an
        # image; 5 is a document without names.
        txn.put(b"T5", _ids(1, 5), db=postings)
        txn.put(b"T2", _ids(2, 3), db=postings)
        txn.put(b"T3", _ids(3), db=postings)
        txn.put(b"T4", _ids(4), db=postings)
        txn.put(b"TAG-People/Clarke", _ids(1, 2), db=postings)
    yield SimpleNamespace(env=env, baloo_db_path=path)
    env.close()


def test_harvest_reads_the_kinds_of_the_files(tools):
    harvest = harvest_baloo(tools)
    assert harvest.values == {"Author": {"Arthur C. Clarke": [1, 2, 4]},
                              "Artist": {"Queen": [3]}}
    assert harvest.tags == {"People/Clarke": [1, 2]}
    # Only the files of the names.
    assert harvest.kinds == {"video": [3], "audio": [2, 3], "document": [1]}
    assert Harvest.from_json(harvest.to_json()) == harvest
    # A harvest of an older version is read again.
    assert Harvest.from_json(dict(harvest.to_json(), version=2)) is None
    # A file of several kinds counts as the first one (video).
    catalog = Catalog(harvest, EntityIndex())
    assert catalog.kind_counts([1, 2, 3, 4]) == {
        "video": 1, "audio": 1, "document": 1, "other": 1}


def _put(tools, file_id, data, *terms):
    """Add a file to the index of the test."""
    with tools.env.begin(write=True) as txn:
        documents = tools.env.open_db(b"documentdatadb", txn=txn)
        postings = tools.env.open_db(b"postingdb", txn=txn)
        if data is not None:
            txn.put(_key(file_id), data, db=documents)
        for term in terms:
            files = bytes(txn.get(term, db=postings) or b"") + _key(file_id)
            txn.put(term, files, db=postings)


def test_audio_files_are_read_without_words_in_their_names(tools):
    # Baloo has no words of a name without letters nor digits.
    _put(tools, 6, json.dumps({ARTIST: "!!!"}).encode(), b"T2")
    assert harvest_baloo(tools).values["Artist"] == {"Queen": [3], "!!!": [6]}


def test_files_come_in_the_order_of_their_identifiers(tools):
    last = 2 ** 63 + 5
    for file_id in (last, 300, 256):
        _put(tools, file_id, json.dumps({AUTHOR: ["Lem", "Clarke"]}).encode(),
             f"X{AUTHOR}-lem".encode(), f"X{AUTHOR}-clarke".encode())
    authors = harvest_baloo(tools).values["Author"]
    assert authors["Lem"] == authors["Clarke"] == [256, 300, last]
    assert list(authors) == ["Arthur C. Clarke", "Lem", "Clarke"]


def test_other_properties_and_damaged_files_are_ignored(tools):
    # A property whose number starts with that of the author.
    _put(tools, 6, json.dumps({f"{AUTHOR}0": "Nobody"}).encode(),
         f"X{AUTHOR}0-nobody".encode())
    # Gone from the index while it is read, and unreadable.
    _put(tools, 7, None, f"X{AUTHOR}-gone".encode())
    _put(tools, 8, b"{", f"X{AUTHOR}-damaged".encode())
    assert harvest_baloo(tools).values == {
        "Author": {"Arthur C. Clarke": [1, 2, 4]}, "Artist": {"Queen": [3]}}


def test_reading_stops_when_asked(tools):
    with pytest.raises(HarvestCancelled):
        harvest_baloo(tools, should_stop=lambda: True)


def test_harvest_is_saved_and_read_again(tools, tmp_path):
    harvest = harvest_baloo(tools)
    harvest.values["Author"]["Stanisław Lem"] = [9]
    path = str(tmp_path / "names" / "harvest.json")
    harvest.save(path)
    assert Harvest.load(path) == harvest
    with open(path, encoding="utf-8") as file:
        assert "Stanisław" in file.read()
