"""Reading a Baloo index that grows while the application is running."""

import os
import subprocess
import sys

from bagheerasearch.tools.baloo_tools.baloo_tools import BalooTools

_GROW = """
import lmdb, sys
env = lmdb.open(sys.argv[1], subdir=False, map_size=1 << 30, max_dbs=5)
db = env.open_db(b"docterms")
with env.begin(write=True) as txn:
    for number in range(int(sys.argv[2])):
        txn.put(number.to_bytes(8, "little"), b"x" * 3000, db=db)
"""


def test_an_index_that_grows_is_still_read(tmp_path, monkeypatch):
    """The map had the size of the index when it was opened: a new file
    indexed by Baloo could leave it unreadable (MDB_MAP_RESIZED)."""
    path = str(tmp_path / "index")
    subprocess.run([sys.executable, "-c", _GROW, path, "1"], check=True)
    monkeypatch.setattr(BalooTools, "_shared_env", None)
    monkeypatch.setattr(BalooTools, "_shared_dbs", {})
    tools = BalooTools()
    tools.baloo_db_path = path
    try:
        db = tools._open_db(b"docterms")
        subprocess.run([sys.executable, "-c", _GROW, path, "6000"], check=True)
        assert os.path.getsize(path) > 10 * 1024**2
        with tools.env.begin() as txn:
            assert txn.stat(db)["entries"] == 6000
    finally:
        if BalooTools._shared_env is not None:
            BalooTools._shared_env.close()
