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
from bagheerasearch.tools.harvest_tools import harvest_baloo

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
        for file_id, data in ((1, {AUTHOR: "Arthur C. Clarke"}),
                              (2, {AUTHOR: "Arthur C. Clarke"}),
                              (3, {ARTIST: "Queen"}),
                              (4, {AUTHOR: "Arthur C. Clarke"}),
                              (5, {"1": 320})):
            txn.put(_key(file_id), json.dumps(data).encode(), db=documents)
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
