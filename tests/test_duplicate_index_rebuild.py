"""The maintenance builds the index of the hashes without blocking the window."""
import random
import struct

import pytest

pytest.importorskip("imagehash")

from bagheeraview.core import duplicatecache  # noqa: E402
from bagheeraview.core.duplicatecache import DuplicateCache  # noqa: E402

DEVICE = 66310


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(duplicatecache, "DUPLICATE_CACHE_PATH",
                        str(tmp_path / "db"))
    cache = DuplicateCache()
    yield cache
    cache.lmdb_close()


def _inode(number):
    return struct.pack("Q", 10 ** 7 + number)


def _add(cache, hashes, first=0):
    cache.add_hashes_batch([
        (f"/home/ana/{first + number}.jpg", hash_value, 5.0, DEVICE,
         _inode(first + number)) for number, hash_value in enumerate(hashes)])


def _random_hashes(count):
    """Some hashes, several of them repeated or alike."""
    rng = random.Random(count)
    result = [f"{rng.getrandbits(64):016x}" for _ in range(count)]
    for index in range(0, count, 7):
        near = int(rng.choice(result), 16) ^ rng.choice((0, 1, 1 << 63))
        result[index] = f"{near:016x}"
    return result


def _content(cache):
    """Return the records of the tree and of the reverse index."""
    with cache._lmdb_env.begin() as txn:
        return [list(txn.cursor(db=db))
                for db in (cache._bktree_db, cache._hash_to_files_db)]


def _one_by_one(cache):
    """Rebuild the index like adding the hashes one by one."""
    with cache._lmdb_env.begin(write=True) as txn:
        for db in (cache._bktree_db, cache._hash_to_files_db):
            txn.drop(db, delete=False)
        for file_id, value in list(txn.cursor(db=cache._hash_db)):
            hash_bytes = cache._hash_str_to_bytes(value.split(b"|")[0])
            cache._persistent_bktree_add(txn, hash_bytes)
            txn.put(hash_bytes, file_id, db=cache._hash_to_files_db)


@pytest.mark.parametrize("count", (0, 1, 2, 30, 700))
def test_the_index_is_the_same_as_adding_the_hashes_one_by_one(cache, count):
    _add(cache, _random_hashes(count))
    _one_by_one(cache)
    expected = _content(cache)
    # What was there is replaced: hashes of deleted files, or nothing.
    with cache._lmdb_env.begin(write=True) as txn:
        cache._persistent_bktree_add(txn, b"\x01" * 8)
        txn.put(b"\x01" * 8, b"0-00", db=cache._hash_to_files_db)

    assert cache.regenerate_bktree()

    assert _content(cache) == expected
    assert cache.check_reverse_index_integrity() == {
        "total": count, "orphans": 0, "mismatches": 0}
    # New hashes are added to it.
    _add(cache, _random_hashes(40), first=1000)
    query = _random_hashes(40)[3]
    found = cache.persistent_bktree_query(query, 20)
    assert (cache._hash_str_to_bytes(query), 0) in found
    assert sorted(found) == sorted(cache._persistent_bktree_walk(
        cache._hash_str_to_bytes(query), 20))


def test_a_damaged_hash_is_left_out(cache, caplog):
    _add(cache, ["1" * 16, "2" * 16])
    with cache._lmdb_env.begin(write=True) as txn:
        for number, value in enumerate((b"no", b"\xff\xfe|5|/a", b"", b"-1|5|/a",
                                        b"1" * 17 + b"|5|/a")):
            txn.put(b"%d-00" % number, value, db=cache._hash_db)
    assert cache.regenerate_bktree()
    assert len(_content(cache)[1]) == 2
    assert caplog.text.count("Error re-indexing") == 5
    assert len(cache.persistent_bktree_query("1" * 16, 64)) == 2


@pytest.fixture
def while_building(cache, monkeypatch):
    """Do something, once, while the tree is built."""
    build = DuplicateCache._bktree_records
    actions, builds = [], []

    def build_records(hashes):
        # The window is not kept waiting.
        assert cache._db_lock.tryLock()
        cache._db_lock.unlock()
        builds.append(1)
        records = build(hashes)
        while actions:
            actions.pop()()
        return records

    monkeypatch.setattr(cache, "_bktree_records", build_records)
    return actions, builds


def test_an_image_renamed_while_building_the_index(
        cache, while_building, tmp_path):
    actions, builds = while_building
    path, new_path = str(tmp_path / "a.jpg"), str(tmp_path / "b.jpg")
    open(new_path, "wb").close()
    cache.add_hash_for_path(new_path, "7" * 16, 5.0)
    dev, inode = cache._get_inode_info(new_path)
    with cache._lmdb_env.begin(write=True) as txn:
        txn.put(cache._get_lmdb_key(dev, inode), f"{'7' * 16}|5.0|{path}".encode(),
                db=cache._hash_db)
    cache._hash_cache.clear()
    renamed = []
    actions.append(lambda: renamed.append(cache.rename_entry(path, new_path)))

    assert cache.regenerate_bktree()

    assert renamed == [True]
    assert cache.get_files_for_hash(b"\x77" * 8) == [(new_path, dev, inode)]
    assert len(builds) == 1  # The hashes are the same.


def test_the_hashes_changed_while_building_the_index(cache, monkeypatch):
    _add(cache, _random_hashes(60))
    build = DuplicateCache._bktree_records
    pending = [lambda: _add(cache, ["f" * 16], first=500),
               lambda: cache.remove_stale_hash_entries([(DEVICE, _inode(3))])]

    def build_records(hashes):
        records = build(hashes)
        if len(pending) == 2:
            for action in pending:
                action()
            pending.clear()
        return records

    monkeypatch.setattr(cache, "_bktree_records", build_records)
    assert cache.regenerate_bktree()
    content = _content(cache)
    assert len(content[1]) == 60  # One more, and one less.
    _one_by_one(cache)
    assert content == _content(cache)


def test_the_database_closed_while_building_the_index(cache, while_building):
    actions, _builds = while_building
    _add(cache, _random_hashes(5))
    actions.append(cache.lmdb_close)
    assert not cache.regenerate_bktree()
