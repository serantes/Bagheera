"""Reading of the paths of the files of a harvest from the Baloo index.

The index is a small LMDB database of the test with the tables Baloo uses:
"idfilename" (identifier to parent identifier and name) and "postingdb"
(term to identifiers).
"""
from types import SimpleNamespace

import lmdb
import pytest

from bagheerasearch.tools.harvest_tools import HarvestCancelled, file_paths


def _key(file_id):
    return file_id.to_bytes(8, "little")


@pytest.fixture
def tools(tmp_path):
    env = lmdb.open(str(tmp_path / "index"), max_dbs=4)
    with env.begin(write=True) as txn:
        idfilename = env.open_db(b"idfilename", txn=txn)
        postings = env.open_db(b"postingdb", txn=txn)
        for file_id, parent, name in ((1, 0, "home"), (2, 1, "music"),
                                      (10, 2, "◀꼬깔이.mp3"), (11, 2, "b.mp3"),
                                      (12, 1, "c.png")):
            txn.put(_key(file_id), _key(parent) + name.encode(), db=idfilename)
        txn.put(b"TAG-People/X", _key(11) + _key(12), db=postings)
    yield SimpleNamespace(env=env)
    env.close()


def test_file_paths_of_identifiers_and_tags(tools):
    # A file no longer in the index (99) is left out.
    assert file_paths([10, 99], ["People/X", "People/Y"], tools) == (
        ["/home/music/◀꼬깔이.mp3", "/home/music/b.mp3", "/home/c.png"], False)
    assert file_paths([10, 11, 12], (), tools, limit=2) == (
        ["/home/music/◀꼬깔이.mp3", "/home/music/b.mp3"], True)
    with pytest.raises(HarvestCancelled):
        file_paths([10], (), tools, should_stop=lambda: True)
