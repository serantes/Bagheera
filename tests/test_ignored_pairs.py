"""The pairs that the user ignored are only lost when the user wants it.

Nothing can calculate them again: they outlive the hashes, the numbers that
the system gives to disks and files, and any character in a path.
"""
import itertools
import os
import shutil
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from PIL import Image

pytest.importorskip("imagehash")

from bagheeraview.core import duplicatecache  # noqa: E402
from bagheeraview.core.duplicatecache import (  # noqa: E402
    DuplicateCache, DuplicateDetector)
from bagheeraview.core.pairrecords import (  # noqa: E402
    detached_key, have_same_files, join_pair, split_pair)
from test_duplicate_stale_hashes import (  # noqa: E402
    _ignored, _run_maintenance, _set_ignored)


@pytest.fixture
def cache(tmp_path):
    with patch.object(duplicatecache, "DUPLICATE_CACHE_PATH",
                      str(tmp_path / "db")):
        duplicate_cache = DuplicateCache()
    try:
        yield duplicate_cache
    finally:
        duplicate_cache.lmdb_close()


@pytest.fixture
def images(tmp_path, cache):
    """Four images with a hash."""
    folder = tmp_path / "photos"
    folder.mkdir()
    paths = []
    for index, name in enumerate("abcd"):
        path = folder / f"{name}.jpg"
        path.write_bytes(os.urandom(64))
        paths.append(str(path))
        cache.add_hash_for_path(str(path), f"{index + 1:016x}",
                                os.path.getmtime(path))
    return paths


@pytest.fixture
def no_reads(monkeypatch):
    """Fail when the contents of an image are read."""
    def fail(cls, path, expected_stat):
        pytest.fail(f"{path} was read")

    monkeypatch.setattr(DuplicateCache, "_content_digest_cache", {})
    monkeypatch.setattr(DuplicateCache, "_compute_content_digest",
                        classmethod(fail))


def _identity(path):
    stat_info = os.stat(path)
    return stat_info.st_dev, stat_info.st_ino


def _pairs(cache):
    """Return the paths of the ignored pairs."""
    return {tuple(split_pair(value.decode())[:2])
            for value in _ignored(cache).values()}


def _hidden(cache, scanned=None):
    """Return the keys of the pairs that a detection does not show."""
    return {"-".join(sorted(files)).encode()
            for files in cache.get_all_exceptions_set(scanned)}


def _keys_are_current(cache):
    """Return whether every pair has the identities of its files."""
    return all(
        key == cache._get_pair_lmdb_key(*split_pair(value.decode())[:2])
        for key, value in _ignored(cache).items())


def _store_with_numbers(cache, key, value, numbers):
    """Store a pair as if its files had other device and inode numbers."""
    fields = split_pair(value.decode())
    numbers = list(numbers)
    for index, (dev, inode) in enumerate(numbers, start=4):
        fields[index] = ",".join(
            (str(dev), str(inode), *fields[index].split(",")[2:]))
    new_key = cache._get_pair_lmdb_key_from_ids(*itertools.chain(*(
        (dev, inode.to_bytes(8, "little")) for dev, inode in numbers)))
    with cache._lmdb_env.begin(write=True) as txn:
        txn.delete(key, db=cache._exceptions_db)
    _set_ignored(cache, new_key, join_pair(fields).encode())
    return new_key


def _replace_by_a_copy(path):
    shutil.copy2(path, path + ".new")
    os.replace(path + ".new", path)


def _detect(cache, paths):
    """Return the pairs that a full detection finds."""
    class Pool:
        def maxThreadCount(self):
            return 2

        def start(self, worker):
            worker.run()

    detector = DuplicateDetector(
        paths, cache, SimpleNamespace(get_pool=Pool), threshold=90,
        color_check=False, force_full=True)
    found, errors = [], []
    detector.duplicates_found.connect(found.extend)
    detector.detection_failed.connect(errors.append)
    detector.run()
    assert not errors
    return {frozenset((pair.path1, pair.path2)) for pair in found}


# --- Clearing the hashes ---

def test_clearing_the_hashes_keeps_the_ignored_pairs(cache, images):
    a, b, c, d = images
    assert cache.mark_as_pending(a, b, True, similarity=97)
    assert cache.mark_as_exception(b, c, True, similarity=91)
    assert cache.mark_as_exception(c, d, True, similarity=92)
    cache.set_pending_scan_metadata(90)
    with cache._lmdb_env.begin(write=True) as txn:
        txn.put(b"__scan_completed_file_states__", bytes(5_000_000),
                db=cache._pending_db)
    before = _ignored(cache)
    assert cache.get_hash_stats()[1] > 5_000_000

    assert cache.clear_hashes()

    assert _ignored(cache) == before
    count, size = cache.get_hash_stats()
    assert count == 0 and size < 500_000
    assert os.listdir(cache._path).count("data.mdb") == 1
    assert len(os.listdir(cache._path)) == 2
    assert cache.get_hash_info_for_path(a, os.path.getmtime(a))[0] is None
    assert cache.persistent_bktree_query("0" * 16, 64) == []
    assert cache.get_files_for_hash(bytes(7) + b"\1") == []
    assert cache.stored_pairs()[0] == {}
    assert not cache.is_pending_scan_completed(90)

    # The database goes on working, and what it has is on the disk.
    cache.add_hash_for_path(a, f"{1:016x}", os.path.getmtime(a))
    cache.lmdb_close()
    cache.lmdb_open()
    assert cache.get_hash_stats()[0] == 1
    assert _ignored(cache) == before
    assert cache.is_exception(b, c) and cache.is_exception(c, d)


def test_clearing_the_hashes_that_another_process_uses(cache, images):
    a, b, c, _d = images
    assert cache.mark_as_exception(a, b, True, similarity=91)
    before = _ignored(cache)
    data_file = os.path.join(cache._path, "data.mdb")
    inode = os.stat(data_file).st_ino
    other = subprocess.Popen(
        [sys.executable, "-c",
         "import lmdb, sys\n"
         "env = lmdb.open(sys.argv[1], max_dbs=5, map_size=2 ** 30)\n"
         "db = env.open_db(b'exceptions')\n"
         "print('open', flush=True)\n"
         "sys.stdin.readline()\n"
         "with env.begin(write=True, db=db) as txn:\n"
         "    txn.put(b'later', b'x')\n"
         "print('written', flush=True)\n"
         "sys.stdin.read()", cache._path],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert other.stdout.readline() == "open\n"
        assert cache.clear_hashes()
        assert cache.get_hash_stats()[0] == 0
        # Replacing the file would lose what the other process writes.
        assert os.stat(data_file).st_ino == inode
        other.stdin.write("\n")
        other.stdin.flush()
        assert other.stdout.readline() == "written\n"
        assert _ignored(cache) == {**before, b"later": b"x"}
        other.communicate(timeout=10)
    finally:
        other.kill()
        other.wait()


def test_an_error_making_the_file_smaller_loses_nothing(
        cache, images, monkeypatch):
    a, b, _c, _d = images
    assert cache.mark_as_exception(a, b, True, similarity=91)
    before = _ignored(cache)

    def full(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(duplicatecache, "replace_file", full)
    assert cache.clear_hashes()
    assert cache.get_hash_stats()[0] == 0
    assert _ignored(cache) == before
    assert cache.is_exception(a, b)


def _leave_free_space(cache, size):
    """Write and delete some data, as a big detection does."""
    for _step in range(2):
        with cache._lmdb_env.begin(write=True) as txn:
            if not txn.delete(b"__big__", db=cache._pending_db):
                txn.put(b"__big__", bytes(size), db=cache._pending_db)


def _all_records(cache):
    with cache._lmdb_env.begin() as txn:
        return [list(txn.cursor(db=db)) for db in (
            cache._hash_db, cache._exceptions_db, cache._pending_db,
            cache._bktree_db, cache._hash_to_files_db)]


def test_the_maintenance_gives_the_free_space_back(cache, images, monkeypatch):
    a, b, c, _d = images
    monkeypatch.setattr(duplicatecache, "_MIN_FREE_BYTES", 1_000_000)
    assert cache.mark_as_exception(a, b, True, similarity=91)
    assert cache.mark_as_pending(b, c, True, similarity=97)
    _run_maintenance(cache)
    before = _all_records(cache)
    _leave_free_space(cache, 5_000_000)
    assert cache.get_hash_stats()[1] > 5_000_000
    _run_maintenance(cache)
    assert cache.get_hash_stats()[1] < 1_000_000
    assert _all_records(cache) == before
    assert cache.is_exception(a, b)
    assert cache.mark_as_exception(a, c, True, similarity=91)


def test_a_file_with_little_free_space_is_not_compacted(
        cache, images, monkeypatch):
    def fail():
        pytest.fail("compacted")

    monkeypatch.setattr(cache, "_shrink_file", fail)
    # Less than the minimum.
    _leave_free_space(cache, 5_000_000)
    assert not cache.release_free_space()
    # Less than half of the file.
    monkeypatch.setattr(duplicatecache, "_MIN_FREE_BYTES", 1_000_000)
    with cache._lmdb_env.begin(write=True) as txn:
        txn.put(b"__data__", bytes(20_000_000), db=cache._pending_db)
    assert not cache.release_free_space()
    cache.lmdb_close()
    assert not cache.release_free_space()


def test_a_database_that_cannot_be_opened_is_not_deleted(cache, images):
    a, b, _c, _d = images
    assert cache.mark_as_exception(a, b, True, similarity=91)
    before = _ignored(cache)
    cache.lmdb_close()
    assert not cache.clear_hashes()
    cache.lmdb_open()
    assert _ignored(cache) == before
    assert cache.get_hash_stats()[0] == 4


def test_only_the_open_database_is_cleared(cache, images, tmp_path, monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    (other / "data.mdb").write_bytes(b"the database of the user")
    monkeypatch.setattr(duplicatecache, "DUPLICATE_CACHE_PATH", str(other))
    assert cache.clear_hashes()
    assert os.listdir(other) == ["data.mdb"]
    assert (other / "data.mdb").read_bytes() == b"the database of the user"
    assert cache.get_hash_stats()[0] == 0


def test_a_pair_follows_its_files_without_their_hashes(cache, images):
    a, b, _c, _d = images
    assert cache.mark_as_exception(a, b, True, similarity=91)
    assert cache.clear_hashes()
    moved = a.replace("a.jpg", "moved.jpg")
    os.rename(a, moved)
    cache.rename_entries({a: moved})
    # The maintenance deletes the pairs of the images that are gone.
    _run_maintenance(cache)
    assert _pairs(cache) == {(moved, b)}
    assert cache.is_exception(moved, b)


# --- Files with other numbers ---

def test_a_copy_that_replaces_an_image_keeps_its_pairs(cache, images):
    a, b, c, _d = images
    assert cache.mark_as_exception(a, b, True, similarity=91, timestamp=1000)
    assert cache.mark_as_exception(c, a, True, similarity=92)
    (old_key, *_others) = _ignored(cache)
    old_inode = os.stat(a).st_ino
    _replace_by_a_copy(a)
    assert os.stat(a).st_ino != old_inode

    ignored = cache.get_all_exceptions_set()

    assert len(ignored) == 2
    assert old_key not in _ignored(cache)
    assert _keys_are_current(cache)
    assert _pairs(cache) == {(a, b), (c, a)}
    value = _ignored(cache)[cache._get_pair_lmdb_key(a, b)]
    assert split_pair(value.decode())[2:4] == ["91", "1000"]
    # Nor are its other data forgotten: its contents are the same.
    assert cache.get_hash_stats()[0] == 4


def test_a_copy_with_other_contents_does_not_keep_its_pairs(cache, images):
    a, b, c, _d = images
    assert cache.mark_as_exception(a, b, True, similarity=91)
    assert cache.mark_as_exception(b, c, True, similarity=92)
    stat_info = os.stat(a)
    with open(a + ".new", "wb") as file:
        file.write(os.urandom(64))
    os.utime(a + ".new", ns=(stat_info.st_atime_ns, stat_info.st_mtime_ns))
    os.replace(a + ".new", a)
    assert not cache.is_exception(a, b)
    assert _pairs(cache) == {(b, c)}


@pytest.mark.parametrize("numbers", ["device", "device and inodes"])
def test_other_numbers_do_not_need_reading_the_images(
        cache, images, numbers, request):
    """A disk mounted again: its number changes, and exFAT numbers its files."""
    a, b, _c, _d = images
    assert cache.mark_as_exception(b, a, True, similarity=91)
    ((key, value),) = _ignored(cache).items()
    old_key = _store_with_numbers(cache, key, value, [
        (dev + 16, inode if numbers == "device" else inode + 1000)
        for dev, inode in map(_identity, (b, a))])
    request.getfixturevalue("no_reads")

    assert cache.is_exception(a, b)
    assert old_key != key and _ignored(cache) == {key: value}


def test_two_disks_that_swap_their_numbers(cache, images, no_reads):
    """The old key of each pair is the new one of the other."""
    a, b, c, d = images
    with patch.object(DuplicateCache, "_exception_content_digest",
                      return_value="0" * 64):
        assert cache.mark_as_exception(a, b, True, similarity=91)
        assert cache.mark_as_exception(c, d, True, similarity=92)
    before = _ignored(cache)
    first, second = (cache._get_pair_lmdb_key(*pair) for pair in ((a, b), (c, d)))
    _store_with_numbers(cache, first, before[first], map(_identity, (c, d)))
    fields = split_pair(before[second].decode())
    for index, path in zip((4, 5), (a, b)):
        fields[index] = ",".join(
            (*map(str, _identity(path)), *fields[index].split(",")[2:]))
    _set_ignored(cache, first, join_pair(fields).encode())
    # The pair a, b is in the key of c, d, and the other way around.
    assert _pairs(cache) == {(a, b), (c, d)} and not _keys_are_current(cache)

    assert len(cache.get_all_exceptions_set()) == 2
    assert _ignored(cache) == before


def test_a_pair_ignored_again_is_not_repeated(cache, images):
    a, b, _c, _d = images
    assert cache.mark_as_exception(a, b, True, similarity=91)
    ((key, value),) = _ignored(cache).items()
    _store_with_numbers(cache, key, value,
                        [(dev + 16, inode) for dev, inode in map(_identity, (a, b))])
    assert cache.mark_as_exception(a, b, True, similarity=91)
    assert len(_ignored(cache)) == 2
    assert len(cache.get_all_exceptions()) == 1
    assert _keys_are_current(cache)


def test_an_image_that_cannot_be_read_keeps_its_pairs(cache, images):
    a, b, c, d = images
    assert cache.mark_as_exception(a, b, True, similarity=91)
    assert cache.mark_as_exception(c, d, True, similarity=92)
    before = _ignored(cache)[cache._get_pair_lmdb_key(a, b)]
    _replace_by_a_copy(a)
    os.chmod(a, 0)
    if os.access(a, os.R_OK):
        pytest.skip("this user reads every file")
    with open(c, "ab") as file:
        file.write(b"changed")
    # The other pairs are checked.
    assert len(cache.get_all_exceptions_set()) == 1
    assert list(_ignored(cache).values()) == [before]
    os.chmod(a, 0o600)
    assert cache.is_exception(a, b)


def test_two_links_to_an_image_are_not_a_pair(cache, images):
    a, b, c, _d = images
    shutil.copy2(a, b)
    assert cache.mark_as_exception(a, b, True, similarity=100)
    assert cache.mark_as_exception(b, c, True, similarity=91)
    os.remove(b)
    os.link(a, b)  # What the programs that save space do.
    cache.get_all_exceptions_set()
    assert _pairs(cache) == {(b, c)}
    assert _keys_are_current(cache)


@pytest.mark.parametrize("same_date", [True, False])
def test_a_restored_pair_without_digests(cache, images, same_date):
    a, b, _c, _d = images
    assert cache.mark_as_exception(a, b, True, similarity=91)
    ((key, value),) = _ignored(cache).items()
    _set_ignored(cache, key, join_pair(split_pair(value.decode())[:6]).encode())
    _replace_by_a_copy(a)
    if not same_date:
        os.utime(a, (1000, 1000))
    assert cache.is_exception(a, b) is same_date
    assert [len(split_pair(stored.decode()))
            for stored in _ignored(cache).values()] == [8] * same_date


def test_an_old_pair_on_a_disk_with_another_number(cache, images):
    """The first versions stored neither the state nor the digests."""
    a, b, _c, _d = images
    assert cache.mark_as_exception(a, b, True, similarity=91)
    ((key, value),) = _ignored(cache).items()
    old_key = _store_with_numbers(cache, key, value, [
        (dev + 16, inode) for dev, inode in map(_identity, (a, b))])
    _set_ignored(cache, old_key, join_pair(split_pair(value.decode())[:4]).encode())
    assert cache.is_exception(a, b)
    assert _ignored(cache) == {key: value}


def test_a_pair_follows_an_image_to_another_disk(cache, images, tmp_path):
    a, b, _c, _d = images
    assert cache.mark_as_exception(a, b, True, similarity=91)
    moved = str(tmp_path / "moved.jpg")
    shutil.copy2(a, moved)  # The new file has another inode.
    os.remove(a)
    cache.rename_entries({a: moved})
    assert cache.is_exception(moved, b)
    assert _pairs(cache) == {(moved, b)} and _keys_are_current(cache)


# --- Files that have now the numbers of others ---

class _Disk:
    """A disk with an ignored pair that is not connected.

    Another one has now its number, and two images of this one have the
    inodes of the pair.
    """

    def __init__(self, cache, folder, present):
        self.cache = cache
        self.folder = folder
        self.missing = tuple(str(folder / name) for name in ("e.jpg", "f.jpg"))
        folder.mkdir()
        for path in self.missing:
            with open(path, "wb") as file:
                file.write(os.urandom(64))
        assert cache.mark_as_exception(*self.missing, True, similarity=91,
                                       timestamp=1000)
        key = cache._get_pair_lmdb_key(*self.missing)
        self.key = _store_with_numbers(cache, key, _ignored(cache)[key],
                                       map(_identity, present))
        assert self.key == cache._get_pair_lmdb_key(*present)
        # What is left is an empty folder, where it is mounted.
        folder.rename(folder.with_suffix(".disconnected"))
        folder.mkdir()

    def connect(self):
        self.folder.rmdir()
        self.folder.with_suffix(".disconnected").rename(self.folder)

    def assert_kept(self):
        """Connect the disk again and check that its pair is still ignored."""
        self.connect()
        assert self.cache.is_exception(*self.missing)
        assert _keys_are_current(self.cache)
        (pair,) = [pair for pair in self.cache.get_all_exceptions()
                   if (pair.path1, pair.path2) == self.missing]
        assert (pair.similarity, pair.timestamp) == (91, 1000)


@pytest.fixture
def disk(cache, images, tmp_path):
    return _Disk(cache, tmp_path / "disk", images[2:])


def test_a_detection_in_another_disk_with_the_same_number(cache, images, disk):
    assert _hidden(cache) == {disk.key}
    for _ in range(2):
        assert _hidden(cache, images) == {detached_key(disk.missing)}
        assert set(_ignored(cache)) == {detached_key(disk.missing)}
        _run_maintenance(cache)
    disk.assert_kept()


def test_images_with_the_numbers_of_an_ignored_pair_are_detected(
        cache, images, disk):
    _a, _b, c, d = images
    for path in (c, d):  # Written in place: they keep their numbers.
        Image.new("RGB", (9, 8), "red").save(path)
    assert cache._get_pair_lmdb_key(c, d) == disk.key
    assert _detect(cache, [c, d]) == {frozenset((c, d))}
    disk.assert_kept()


def test_only_one_file_has_the_numbers_of_another(cache, images):
    a, b, c, _d = images
    assert cache.mark_as_exception(b, a, True, similarity=91, timestamp=1000)
    ((key, value),) = _ignored(cache).items()
    other_key = _store_with_numbers(cache, key, value, map(_identity, (b, c)))
    os.rename(a, a + ".disconnected")
    assert _hidden(cache, [b]) == {other_key}
    assert _hidden(cache, [b, c]) == {detached_key((a, b))}
    os.rename(a + ".disconnected", a)
    assert _hidden(cache, [a, b, c]) == {key}


def test_other_sizes_do_not_need_reading_the_images(
        cache, images, disk, no_reads):
    _a, _b, c, d = images
    for path in (c, d):
        with open(path, "ab") as file:
            file.write(b"longer")
    assert _hidden(cache, [c, d]) == {detached_key(disk.missing)}
    disk.assert_kept()


@pytest.mark.parametrize("known", [True, False])
def test_deleting_an_image_with_the_numbers_of_another(
        cache, images, disk, known):
    _a, _b, c, d = images
    identity = _identity(c)
    os.remove(c)
    cache.forget_files({c: identity if known else None})
    assert cache.get_hash_stats()[0] == 3
    disk.assert_kept()


def test_replacing_an_image_with_the_numbers_of_another(cache, images, disk):
    a, _b, c, d = images
    assert cache.mark_as_exception(a, c, True, similarity=95)
    cache.remove_hash_for_path(c)
    assert _pairs(cache) == {disk.missing}
    disk.assert_kept()


def test_ignoring_a_pair_with_the_numbers_of_another(cache, images, disk):
    _a, _b, c, d = images
    assert cache.get_stored_pair(c, d) == (None, None)
    assert cache.mark_as_exception(c, d, False)  # It was not ignored.
    assert _pairs(cache) == {disk.missing}
    assert cache.mark_as_exception(c, d, True, similarity=95)
    assert _pairs(cache) == {disk.missing, (c, d)}
    assert cache.get_stored_pair(c, d)[1].similarity == 95
    assert cache.mark_as_exception(c, d, True, similarity=96)
    assert len(_ignored(cache)) == 2
    disk.assert_kept()
    assert cache.is_exception(c, d)
    assert cache.mark_as_exception(c, d, False)
    assert _pairs(cache) == {disk.missing}


def test_a_pair_gets_the_numbers_of_another(cache, images, disk):
    _a, _b, c, d = images
    assert cache.mark_as_exception(c, d, True, similarity=95)
    value = _ignored(cache)[disk.key]
    _store_with_numbers(cache, disk.key, value, [
        (dev + 16, inode) for dev, inode in map(_identity, (c, d))])
    detached = detached_key(disk.missing)
    with cache._lmdb_env.begin(write=True) as txn:  # As it was before.
        txn.put(disk.key, txn.pop(detached, db=cache._exceptions_db),
                db=cache._exceptions_db)
    assert _hidden(cache) == {disk.key, detached}
    assert _ignored(cache)[disk.key] == value
    disk.assert_kept()


def test_the_maintenance_deletes_a_pair_of_deleted_images(cache, images, disk):
    cache.get_all_exceptions_set(images)
    disk.connect()
    os.remove(disk.missing[0])
    _run_maintenance(cache)
    assert not _ignored(cache)


def test_deleting_an_image_deletes_its_pairs_with_any_key(cache, images):
    a, b, c, _d = images
    assert cache.mark_as_exception(a, b, True, similarity=91)
    assert cache.mark_as_exception(b, c, True, similarity=92)
    key = cache._get_pair_lmdb_key(a, b)
    _store_with_numbers(cache, key, _ignored(cache)[key], [
        (dev + 16, inode) for dev, inode in map(_identity, (a, b))])
    os.remove(a)
    cache.forget_files({a: None})
    assert _pairs(cache) == {(b, c)}


def test_deleting_an_image_without_a_hash_deletes_its_pairs(cache, images):
    a, b, c, d = images
    for score, pair in enumerate(((a, b), (b, c), (b, d)), 91):
        assert cache.mark_as_exception(*pair, True, similarity=score)
    assert cache.clear_hashes()
    identity = _identity(c)
    for path in (a, c):
        os.remove(path)
    cache.forget_files({a: None}, keep_ignored=True)
    assert len(_pairs(cache)) == 3
    cache.forget_files({a: None})
    assert _pairs(cache) == {(b, c), (b, d)}
    cache.forget_files({a: None, c: identity})
    assert _pairs(cache) == {(b, d)}


def test_a_pair_of_the_first_versions_is_found_by_its_key(cache, images):
    a, b, c, d = images
    for pair in ((a, b), (c, d)):
        _set_ignored(cache, cache._get_pair_lmdb_key(*pair), b"1")
    assert cache.get_stored_pair(a, b)[1] is not None
    assert cache.mark_as_exception(a, b, False)
    assert len(_ignored(cache)) == 1
    os.remove(c)
    cache.forget_files({c: None})
    assert not _ignored(cache)


def test_the_files_of_two_records():
    stamps = ["65025,1,1000,2000,64", "65025,2,1000,2000,64"]
    fields = ["/a.jpg", "/b.jpg", "95", "1750003700", *stamps]
    assert have_same_files(fields, ["/b.jpg", "/a.jpg", "", "0"])
    moved = ["/x.jpg", "/y.jpg", "", "0"]
    assert not have_same_files(fields, moved)
    assert not have_same_files(moved, ["/z.jpg", "/y.jpg", "", "0"])
    # Moving a file changes its ctime.
    assert have_same_files(
        fields, moved + ["65025,2,1000,3000,64", "65025,1,1000,3000,64"])
    for other in ("65025,1,1001,2000,64", "65025,1,1000,2000,65"):
        assert not have_same_files(fields, moved + [other, stamps[1]])


def test_the_key_of_a_pair_without_its_numbers():
    key = detached_key(["/fotos/a|b.jpg", "/fotos/c.jpg"])
    assert key == detached_key(["/fotos/c.jpg", "/fotos/a|b.jpg"])
    assert key != detached_key(["/fotos/c.jpg", "/fotos/d.jpg"])
    device1, inode1, device2, inode2 = key.split(b"-")
    assert device1 == device2 == b"0"
    assert len(bytes.fromhex((inode1 + inode2).decode())) == 16


# --- Paths with the separator of the fields ---

_STAMP = "65025,12345,1750000000250000000,-1750003600000000000,2483921"
_DIGEST = "0123456789abcdef" * 4
_ODD_PATHS = [
    "/fotos/verano/playa.jpg", "/fotos/a|b.jpg", "/fotos/playa.jpg|",
    "/fotos/verano|/playa.jpg", "/||/|/|", "/fotos/a|95|1750003700",
    "/fotos/a|95|1750003700|hash|", f"/fotos/a|{_STAMP}", f"/a|{_DIGEST}",
    "/fotos/a\nb|c.jpg"]


@pytest.mark.parametrize("fields", [
    [], ["95", "1750003700"], ["", "0"],
    ["95", "1750003700", "hash", ""], ["", "1750003700", "ai", "93"],
    ["95", "1750003700", _STAMP, _STAMP],
    ["95", "1750003700", _STAMP, _STAMP, _DIGEST, _DIGEST]])
def test_records_with_any_path(fields):
    for paths in itertools.product(_ODD_PATHS, repeat=2):
        if not fields and any("|" in path for path in paths):
            continue  # Never written like that.
        record = join_pair((*paths, *fields))
        assert split_pair(record) == [*paths, *fields]
        if not any("|" in path for path in paths):
            assert record == "|".join((*paths, *fields))


def test_records_of_earlier_versions():
    tail = ["95", "1750003700"]
    for paths in (["/a|b.jpg", "/c.jpg"], ["/a.jpg", "/b|c.jpg|"]):
        assert split_pair("|".join(paths + tail)) == paths + tail
    # Nobody knows where the second path starts.
    assert split_pair("|".join(["/a|/b.jpg", "/c.jpg"] + tail)) == []
    assert split_pair("1") == []


@pytest.fixture(params=[("a|b.jpg", "c.jpg"), ("a.jpg", "b|95|17"),
                        ("one|/a.jpg", "two/b.jpg"),
                        ("one/a|.jpg|", "two|/|b.jpg")])
def odd_images(request, tmp_path):
    paths = []
    for name in request.param:
        path = tmp_path / "photos" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(os.urandom(64))
        paths.append(str(path))
    return paths


def _shown(pairs):
    return [(str(pair.path1), str(pair.path2), pair.similarity,
             pair.ai_similarity) for pair in pairs]


def test_a_pending_pair_with_the_separator(cache, odd_images):
    a, b = odd_images
    for _ in range(2):  # The second time it is merged with the stored one.
        assert cache.mark_as_pending(a, b, True, similarity=97)
        assert cache.mark_as_pending_batch([(a, b, 96, 1000, "ai", 93)])
        assert _shown(cache.get_all_pending_duplicates()) == [(a, b, 97, 93)]


def test_an_ignored_pair_with_the_separator(cache, odd_images):
    a, b = odd_images
    assert cache.mark_as_exception(a, b, True, similarity=91, timestamp=1000)
    assert _shown(cache.get_all_exceptions()) == [(a, b, 91, None)]
    assert cache.get_exception_scores([a, b]) == {frozenset((a, b)): 91.0}
    _pending, ignored = cache.get_stored_pair(a, b)
    assert (ignored.similarity, ignored.timestamp) == (91, 1000)

    moved = os.path.join(os.path.dirname(a), "x|/moved|.jpg")
    os.mkdir(os.path.dirname(moved))
    os.rename(a, moved)
    cache.rename_entries({a: moved})
    _replace_by_a_copy(b)
    _run_maintenance(cache)
    assert _shown(cache.get_all_exceptions()) == [(moved, b, 91, None)]

    with open(b, "ab") as file:
        file.write(b"changed")
    assert not cache.is_exception(moved, b)


def test_the_maintenance_follows_a_file_to_a_path_with_the_separator(
        cache, images):
    a, b, _c, _d = images
    assert cache.mark_as_exception(a, b, True, similarity=91)
    moved = a.replace("a.jpg", "x|y.jpg")
    os.rename(a, moved)
    cache.add_hash_for_path(moved, f"{1:016x}", os.path.getmtime(moved))
    _run_maintenance(cache)
    assert _pairs(cache) == {(moved, b)}


def test_deleting_an_image_with_the_separator_deletes_its_data(cache, odd_images):
    a, b = odd_images
    for index, path in enumerate(odd_images):
        cache.add_hash_for_path(path, f"{index:016x}", os.path.getmtime(path))
    _run_maintenance(cache)
    assert cache.get_hash_stats()[0] == 2  # Both are still there.
    assert cache.mark_as_exception(a, b, True, similarity=91)
    os.remove(a)
    assert cache.forget_files({a: None}) == 1
    assert not _ignored(cache)


def test_images_with_the_separator_are_detected_and_ignored(cache, tmp_path):
    paths = [str(tmp_path / name) for name in ("one|a.png", "two|b.png")]
    for path in paths:
        Image.new("RGB", (9, 8), "red").save(path)
    assert _detect(cache, paths) == {frozenset(paths)}
    assert cache.mark_as_exception(*paths, True, similarity=100)
    assert cache.mark_as_pending(*paths, False)
    assert _detect(cache, paths) == set()
