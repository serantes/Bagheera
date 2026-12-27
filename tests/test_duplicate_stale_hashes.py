"""Hashes maintenance never forgets the images of an unmounted drive."""
import os
import shutil
from unittest.mock import patch

import pytest

pytest.importorskip("imagehash")

from bagheeraview.core import duplicatecache  # noqa: E402
from bagheeraview.core.duplicatecache import DuplicateCache  # noqa: E402
from bagheeraview.core.mounts import remember_mount_points  # noqa: E402


def _paths(cache):
    return {path for entries in cache.get_all_hashes_with_paths().values()
            for path, _dev, _inode in entries}


def test_clean_stale_hashes_keeps_unavailable_folders(tmp_path):
    photos = tmp_path / "library" / "photos"
    photos.mkdir(parents=True)
    kept = photos / "kept.jpg"
    deleted = photos / "deleted.jpg"
    # An unmounted drive usually leaves an empty mount point...
    unmounted = tmp_path / "library" / "unmounted"
    unmounted.mkdir()
    offline = unmounted / "a.jpg"
    # ... or no folder at all.
    vanished_folder = tmp_path / "library" / "vanished"
    vanished_folder.mkdir()
    vanished = vanished_folder / "b.jpg"
    images = (kept, deleted, offline, vanished)
    for image in images:
        image.write_bytes(b"image")

    with patch("bagheeraview.core.duplicatecache.DUPLICATE_CACHE_PATH",
               str(tmp_path / "db")):
        cache = DuplicateCache()
    try:
        for index, image in enumerate(images):
            cache.add_hash_for_path(str(image), f"{index:016x}",
                                    os.path.getmtime(image))
        deleted.unlink()
        offline.unlink()
        shutil.rmtree(vanished_folder)

        assert cache.clean_stale_hashes() == 1

        assert _paths(cache) == {str(kept), str(offline), str(vanished)}
    finally:
        cache.lmdb_close()


def test_clean_stale_hashes_forgets_the_memory_copy(tmp_path):
    """Removed hashes are dropped from memory and from the reverse index."""
    import struct

    folder = tmp_path / "photos"
    folder.mkdir()
    kept = folder / "kept.jpg"
    deleted = folder / "deleted.jpg"
    for image in (kept, deleted):
        image.write_bytes(b"image")
    with patch("bagheeraview.core.duplicatecache.DUPLICATE_CACHE_PATH",
               str(tmp_path / "db")):
        cache = DuplicateCache()
    try:
        for index, image in enumerate((kept, deleted)):
            cache.add_hash_for_path(str(image), f"{index + 1:016x}",
                                    os.path.getmtime(image))
        st = os.stat(deleted)
        identity = (st.st_dev, struct.pack('Q', st.st_ino))
        assert identity in cache._hash_cache
        deleted.unlink()

        assert cache.clean_stale_hashes() == 1

        assert identity not in cache._hash_cache
        assert cache.get_hash_and_path(*identity) == (None, 0, None)
        assert cache.check_reverse_index_integrity()["orphans"] == 0
    finally:
        cache.lmdb_close()


@pytest.fixture
def library(tmp_path, monkeypatch):
    """A duplicate cache with four images and a vector for each one."""
    import sqlite3
    from bagheeraview.core import embeddingcache

    database = str(tmp_path / "embeddings.db")
    monkeypatch.setattr(embeddingcache, "FAISS_EMBEDDINGS_DB_PATH", database)
    folder = tmp_path / "photos"
    folder.mkdir()
    paths = []
    with patch("bagheeraview.core.duplicatecache.DUPLICATE_CACHE_PATH",
               str(tmp_path / "db")):
        cache = DuplicateCache()
    conn = sqlite3.connect(database)
    conn.execute("CREATE TABLE embeddings (path TEXT PRIMARY KEY)")
    embeddingcache.ensure_generation_table(conn)
    for index, name in enumerate("abcd"):
        path = folder / f"{name}.jpg"
        path.write_bytes(name.encode())
        paths.append(str(path))
        cache.add_hash_for_path(str(path), f"{index + 1:016x}",
                                os.path.getmtime(path))
        conn.execute("INSERT INTO embeddings VALUES (?)", (str(path),))
    # A counter whose vector is already gone.
    conn.execute("INSERT INTO embedding_generations VALUES (?, 3)",
                 (str(folder / "old.jpg"),))
    conn.commit()
    conn.close()
    yield cache, paths
    cache.lmdb_close()


def _run_maintenance(cache, **thresholds):
    """Run the maintenance; return the removed entries, the pairs whose
    similarity changed, and the unneeded ignored pairs."""
    from bagheeraview.core.duplicatecache import HashesMaintenance

    finished, cleanup, errors = [], [], []
    worker = HashesMaintenance(cache, **thresholds)
    worker.maintenance_finished.connect(
        lambda removed, rescored: finished.append((removed, rescored)))
    worker.ignored_cleanup_found.connect(cleanup.append)
    worker.maintenance_failed.connect(errors.append)
    worker.run()
    assert not errors
    return finished[0] + (cleanup[0] if cleanup else {},)


def _maintenance(cache):
    """Run the maintenance and return the number of removed entries."""
    removed, _rescored, unneeded = _run_maintenance(cache)
    assert not unneeded
    return removed


def _ignored(cache):
    """Return the raw ignored pairs."""
    with cache._lmdb_env.begin() as txn:
        return {bytes(key): bytes(value)
                for key, value in txn.cursor(db=cache._exceptions_db)}


def _set_ignored(cache, key, value):
    with cache._lmdb_env.begin(write=True) as txn:
        txn.put(key, value, db=cache._exceptions_db)


def _reuse_inode(cache, path):
    """Leave a hash as if the inode of a deleted file were of a new one."""
    new = path.replace(".jpg", "-new.jpg")
    os.rename(path, new)
    with open(new, "wb") as file:
        file.write(b"another image")
    cache.add_hash_for_path(new, "00000000000000ff", os.path.getmtime(new))
    return new


def _move(cache, path):
    """Move a file with another program; a detection finds it."""
    new = path.replace(".jpg", "-moved.jpg")
    os.rename(path, new)
    cache.add_hash_for_path(new, "00000000000000fe", os.path.getmtime(new))
    return new


def _pair_paths(pairs):
    return {tuple(sorted(min(side) for side in sides))
            for _value, sides in pairs.values()}


def test_maintenance_removes_pairs_and_vectors(library):
    from bagheeraview.core.embeddingcache import stored_embedding_paths

    cache, (a, b, c, d) = library
    for first, second in ((a, b), (c, d)):
        assert cache.mark_as_pending(first, second, True, similarity=97)
    for first, second in ((a, c), (b, d)):
        assert cache.mark_as_exception(first, second, True, similarity=91)
    os.remove(a)

    removed = _maintenance(cache)

    # The hash, both pairs, the vector and the lone counter.
    assert removed == 5
    assert set(stored_embedding_paths()) == {b, c, d}
    pending, ignored = cache.stored_pairs()
    assert _pair_paths(pending) == {(c, d)}
    assert _pair_paths(ignored) == {(b, d)}


def test_maintenance_keeps_the_pairs_of_a_moved_file(library):
    cache, (a, b, c, _d) = library
    assert cache.mark_as_exception(a, b, True, similarity=91)
    assert cache.mark_as_exception(a, c, True, similarity=91)
    moved = a.replace("a.jpg", "moved.jpg")
    os.rename(a, moved)
    # A detection found it in its new place.
    cache.add_hash_for_path(moved, f"{1:016x}", os.path.getmtime(moved))
    os.remove(c)

    _maintenance(cache)

    # The pair with c is removed although the other image was moved.
    (value,) = _ignored(cache).values()
    assert value.decode().split("|")[:2] == [moved, b]


def test_maintenance_keeps_the_pairs_of_unavailable_folders(library):
    cache, (a, b, _c, _d) = library
    assert cache.mark_as_pending(a, b, True, similarity=97)
    assert cache.mark_as_exception(a, b, True, similarity=91)
    before = cache.stored_pairs()
    remember_mount_points([os.path.dirname(a)])
    shutil.rmtree(os.path.dirname(a))
    assert _maintenance(cache) == 0
    assert cache.stored_pairs() == before


def test_maintenance_removes_the_data_of_a_deleted_folder(library):
    from bagheeraview.core.embeddingcache import stored_embedding_paths

    cache, (a, b, _c, _d) = library
    assert cache.mark_as_pending(a, b, True, similarity=97)
    assert cache.mark_as_exception(a, b, True, similarity=91)
    shutil.rmtree(os.path.dirname(a))

    _maintenance(cache)

    assert not _paths(cache)
    assert cache.stored_pairs()[0] == {}
    # The device of the vectors comes from the hashes of the same files;
    # nothing tells where the one that only has a counter was.
    assert set(stored_embedding_paths()) == {a.replace("a.jpg", "old.jpg")}
    assert not _ignored(cache)


def test_a_pair_changed_meanwhile_is_kept(library):
    cache, (a, b, _c, _d) = library
    assert cache.mark_as_exception(a, b, True, similarity=91, timestamp=1)
    _pending, ignored = cache.stored_pairs()
    assert cache.mark_as_exception(a, b, True, similarity=91, timestamp=2)
    assert cache.remove_pairs(ignored, ignored=True) == 0


def _as_old_format(cache, ignored_at):
    """Leave the only ignored pair as the first versions stored it."""
    ((key, value),) = _ignored(cache).items()
    fields = value.decode().split("|")[:3] + [str(ignored_at)]
    _set_ignored(cache, key, "|".join(fields).encode())


@pytest.mark.parametrize("old_format", [False, True])
def test_a_reused_inode_does_not_keep_an_ignored_pair(library, monkeypatch,
                                                      old_format):
    cache, (a, b, _c, _d) = library
    assert cache.mark_as_exception(a, b, True, similarity=91)
    if old_format:
        _as_old_format(cache, 1000)
        monkeypatch.setattr(duplicatecache, "birth_time", lambda path: 2000.0)
    _reuse_inode(cache, a)
    _maintenance(cache)
    assert not _ignored(cache)


def test_a_moved_file_does_not_hide_a_reused_inode(library, monkeypatch):
    cache, (a, b, _c, _d) = library
    assert cache.mark_as_exception(a, b, True, similarity=91)
    _as_old_format(cache, 1000)
    new = _reuse_inode(cache, a)
    _move(cache, b)
    monkeypatch.setattr(duplicatecache, "birth_time",
                        lambda path: 2000.0 if path == new else 500.0)
    _maintenance(cache)
    assert not _ignored(cache)


@pytest.mark.parametrize("born", [500.0, None])
def test_an_old_pair_of_moved_files_is_kept(library, monkeypatch, born):
    cache, (a, b, _c, _d) = library
    assert cache.mark_as_exception(a, b, True, similarity=91)
    _as_old_format(cache, 1000)
    moved = _move(cache, a), _move(cache, b)
    monkeypatch.setattr(duplicatecache, "birth_time", lambda path: born)
    _maintenance(cache)
    (value,) = _ignored(cache).values()
    # Without a creation time they may be other files: nothing is changed.
    assert set(value.decode().split("|")[:2]) == set(moved if born else (a, b))


def test_the_stamps_follow_the_paths_of_moved_files(library):
    cache, (a, b, _c, _d) = library
    assert cache.mark_as_exception(b, a, True, similarity=91)
    moved_a, moved_b = _move(cache, a), _move(cache, b)
    _maintenance(cache)
    (value,) = _ignored(cache).values()
    fields = value.decode().split("|")
    assert fields[:2] == [moved_b, moved_a]
    for path, stamp in zip(fields[:2], fields[4:6]):
        assert int(stamp.split(",")[1]) == os.stat(path).st_ino
    # Both are the same files, so the pair is still ignored.
    assert cache.is_exception(moved_a, moved_b)


@pytest.mark.parametrize("deleted", [0, 1])
def test_an_ignored_pair_with_the_separator_in_a_path(library, deleted):
    cache, (a, b, _c, _d) = library
    odd = a.replace("a.jpg", "x|y.jpg")
    os.rename(a, odd)
    assert cache.mark_as_exception(odd, b, True, similarity=91)
    before = _ignored(cache)
    _maintenance(cache)
    assert _ignored(cache) == before
    os.remove((odd, b)[deleted])
    _maintenance(cache)
    assert not _ignored(cache)


def test_an_ignored_pair_without_paths(library):
    cache, (a, b, _c, _d) = library
    assert cache.mark_as_exception(a, b, True, similarity=91)
    _set_ignored(cache, *_ignored(cache), b"1")
    _maintenance(cache)
    assert len(_ignored(cache)) == 1
    os.remove(a)
    _maintenance(cache)
    assert not _ignored(cache)


def test_birth_time(tmp_path):
    import time
    from bagheeraview.core.utils import birth_time

    path = tmp_path / "image.jpg"
    path.write_bytes(b"x")
    os.utime(path, (1000, 1000))
    born = birth_time(str(path))
    assert born is None or abs(born - time.time()) < 60
    assert birth_time(str(tmp_path / "missing.jpg")) is None
