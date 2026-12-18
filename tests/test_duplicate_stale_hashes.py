"""Hashes maintenance never forgets the images of an unmounted drive."""
import os
import shutil
from unittest.mock import patch

import pytest

pytest.importorskip("imagehash")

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
    similarity changed, and the stale and unneeded ignored pairs."""
    from bagheeraview.core.duplicatecache import HashesMaintenance

    finished, cleanup, errors = [], [], []
    worker = HashesMaintenance(cache, **thresholds)
    worker.maintenance_finished.connect(
        lambda removed, rescored: finished.append((removed, rescored)))
    worker.ignored_cleanup_found.connect(
        lambda stale, unneeded: cleanup.append((stale, unneeded)))
    worker.maintenance_failed.connect(errors.append)
    worker.run()
    assert not errors
    stale, unneeded = cleanup[0] if cleanup else ({}, {})
    return finished[0] + (stale, unneeded)


def _maintenance(cache):
    """Run the maintenance and return the removed entries and stale pairs."""
    removed, _rescored, stale, _unneeded = _run_maintenance(cache)
    return removed, stale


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

    removed, stale = _maintenance(cache)

    # The hash, the pending pair, the vector and the lone counter.
    assert removed == 4
    assert set(stored_embedding_paths()) == {b, c, d}
    pending, ignored = cache.stored_pairs()
    assert _pair_paths(pending) == {(c, d)}
    # The ignored pairs are only reported.
    assert _pair_paths(stale) == {(a, c)}
    assert _pair_paths(ignored) == {(a, c), (b, d)}
    assert cache.remove_pairs(stale, ignored=True) == 1
    assert _pair_paths(cache.stored_pairs()[1]) == {(b, d)}


def test_maintenance_keeps_the_pairs_of_a_moved_file(library):
    cache, (a, b, c, _d) = library
    assert cache.mark_as_exception(a, b, True, similarity=91)
    assert cache.mark_as_exception(a, c, True, similarity=91)
    moved = a.replace("a.jpg", "moved.jpg")
    os.rename(a, moved)
    # A detection found it in its new place.
    cache.add_hash_for_path(moved, f"{1:016x}", os.path.getmtime(moved))
    os.remove(c)

    _removed, stale = _maintenance(cache)

    # The pair with c is stale although the other image was moved.
    assert _pair_paths(stale) == {(a, c)}


def test_maintenance_keeps_the_pairs_of_unavailable_folders(library):
    cache, (a, b, _c, _d) = library
    assert cache.mark_as_pending(a, b, True, similarity=97)
    assert cache.mark_as_exception(a, b, True, similarity=91)
    before = cache.stored_pairs()
    remember_mount_points([os.path.dirname(a)])
    shutil.rmtree(os.path.dirname(a))
    assert _maintenance(cache) == (0, {})
    assert cache.stored_pairs() == before


def test_maintenance_removes_the_data_of_a_deleted_folder(library):
    from bagheeraview.core.embeddingcache import stored_embedding_paths

    cache, (a, b, _c, _d) = library
    assert cache.mark_as_pending(a, b, True, similarity=97)
    assert cache.mark_as_exception(a, b, True, similarity=91)
    shutil.rmtree(os.path.dirname(a))

    _removed, stale = _maintenance(cache)

    assert not _paths(cache)
    assert cache.stored_pairs()[0] == {}
    # The device of the vectors comes from the hashes of the same files;
    # nothing tells where the one that only has a counter was.
    assert set(stored_embedding_paths()) == {a.replace("a.jpg", "old.jpg")}
    assert _pair_paths(stale) == {(a, b)}


def test_a_pair_changed_meanwhile_is_kept(library):
    cache, (a, b, _c, _d) = library
    assert cache.mark_as_exception(a, b, True, similarity=91, timestamp=1)
    _pending, ignored = cache.stored_pairs()
    assert cache.mark_as_exception(a, b, True, similarity=91, timestamp=2)
    assert cache.remove_pairs(ignored, ignored=True) == 0
