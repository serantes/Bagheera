"""Clearing the thumbnail cache never closes LMDB under other threads.

The region index, the region thumbnail jobs and the scans read the
environment from their own threads; closing it while they are inside a
transaction is a use after free in the LMDB library. The databases are
emptied instead, and the files are deleted on the next start.
"""
import os
import threading

import pytest
from PySide6.QtWidgets import QApplication

from bagheeraview.core import imagescanner


@pytest.fixture
def cache_path(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    path = str(tmp_path / "cache")
    monkeypatch.setattr(imagescanner, "CACHE_PATH", path)
    return path


def _filled_cache(tmp_path):
    cache = imagescanner.ThumbnailCache()
    for index in range(50):
        cache.set_metadata(1, index + 1, 100.0, [f"Tag{index}"], 3,
                           str(tmp_path / f"{index}.jpg"))
    cache.set_directory_cache(str(tmp_path), 5.0, ["a.jpg"])
    # Closing drains the writer queue; reopening reads what it wrote.
    cache.lmdb_close()
    cache.lmdb_open()
    assert cache.get_metadata(1, 1, 100.0)[0] == ["Tag0"]
    return cache


def test_clear_cache_keeps_lmdb_open_for_other_threads(cache_path, tmp_path):
    cache = _filled_cache(tmp_path)
    env = cache._lmdb_env
    stop = threading.Event()
    errors = []

    def read_forever():
        # Like the region index loader or a scan worker.
        while not stop.is_set():
            try:
                cache.get_metadata(1, 7, 100.0)
                cache.get_regions_record("1-0000000000000007")
            except Exception as exc:  # noqa: BLE001 - reported below
                errors.append(exc)
                return

    readers = [threading.Thread(target=read_forever) for _ in range(3)]
    for reader in readers:
        reader.start()
    try:
        cache.clear_cache()
    finally:
        stop.set()
        for reader in readers:
            reader.join(5)

    assert errors == []
    assert cache._lmdb_env is env  # Never closed.
    assert cache.get_metadata(1, 1, 100.0) == (None, 0, None)
    assert cache.get_directory_cache(str(tmp_path))[1] in (None, [])
    assert os.path.exists(imagescanner._cache_removal_marker())
    # New entries can be written right away.
    cache.set_metadata(1, 99, 100.0, ["New"], 0, str(tmp_path / "new.jpg"))
    cache.lmdb_close()


def test_cleared_cache_files_are_deleted_on_the_next_start(cache_path, tmp_path):
    cache = _filled_cache(tmp_path)
    cache.clear_cache()
    cache.lmdb_close()
    stale = os.path.join(cache_path, "stale-file")
    with open(stale, "w"):
        pass

    reopened = imagescanner.ThumbnailCache()
    try:
        assert not os.path.exists(stale)
        assert not os.path.exists(imagescanner._cache_removal_marker())
        assert reopened._lmdb_env is not None
        assert reopened.get_metadata(1, 1, 100.0) == (None, 0, None)
    finally:
        reopened.lmdb_close()


def test_reading_a_thumbnail_keeps_it_in_memory(cache_path, monkeypatch):
    """The memory cache evicts the least recently used path, not the oldest."""
    from PySide6.QtGui import QImage

    monkeypatch.setattr(imagescanner, "CACHE_MAX_SIZE", 3)
    image = QImage(8, 8, QImage.Format_RGB32)
    image.fill(0)
    cache = imagescanner.ThumbnailCache()
    try:
        for inode, name in enumerate("abc", start=1):
            cache.set_thumbnail(f"/x/{name}.jpg", image, 10.0, 128,
                                inode=inode, device_id=1)
        # The oldest entry is read: it becomes the most recently used.
        assert cache.get_thumbnail("/x/a.jpg", 128, curr_mtime=10.0,
                                   inode=1, device_id=1).image is not None

        cache.set_thumbnail("/x/d.jpg", image, 10.0, 128, inode=4, device_id=1)

        assert list(cache._thumbnail_cache) == ["/x/c.jpg", "/x/a.jpg",
                                                "/x/d.jpg"]
    finally:
        cache.lmdb_close()


def _image(side):
    from PySide6.QtGui import QImage
    image = QImage(side, side, QImage.Format_RGB32)
    image.fill(0)
    return image


def _assert_consistent(cache):
    """Every path has thumbnails, and the byte count matches them."""
    assert all(cache._thumbnail_cache.values())
    assert set(cache._path_to_inode) == set(cache._thumbnail_cache)
    assert cache._cache_bytes_size == sum(
        image.sizeInBytes() for sizes in cache._thumbnail_cache.values()
        for image, _mtime in sizes.values())


def test_a_full_cache_evicts_one_path_for_a_new_one(cache_path, monkeypatch):
    """Paths with only large tiers: the oldest one goes, the rest stay."""
    monkeypatch.setattr(imagescanner, "CACHE_MAX_SIZE", 5)
    cache = imagescanner.ThumbnailCache()
    try:
        for inode in range(1, 7):
            cache.set_thumbnail(f"/x/{inode}.jpg", _image(16), 10.0, 256,
                                inode=inode, device_id=1)

        assert list(cache._thumbnail_cache) == [
            f"/x/{inode}.jpg" for inode in range(2, 7)]
        _assert_consistent(cache)
    finally:
        cache.lmdb_close()


def test_the_memory_limit_drops_large_tiers_and_emptied_paths(
        cache_path, monkeypatch):
    small, large = _image(8), _image(16)
    # Room for two paths with both tiers.
    monkeypatch.setattr(imagescanner, "CACHE_MAX_RAM_BYTES",
                        2 * (small.sizeInBytes() + large.sizeInBytes()))
    cache = imagescanner.ThumbnailCache()
    try:
        cache.set_thumbnail("/x/a.jpg", large, 10.0, 256, inode=1, device_id=1)
        for inode, name in ((2, "b"), (3, "c")):
            cache.set_thumbnail(f"/x/{name}.jpg", small, 10.0, 128,
                                inode=inode, device_id=1)
            cache.set_thumbnail(f"/x/{name}.jpg", large, 10.0, 256,
                                inode=inode, device_id=1)

        # Over the limit: the oldest large thumbnail goes, and a.jpg, left
        # without thumbnails, goes with it.
        cache.set_thumbnail("/x/d.jpg", small, 10.0, 128, inode=4, device_id=1)
        assert list(cache._thumbnail_cache) == [
            "/x/b.jpg", "/x/c.jpg", "/x/d.jpg"]
        assert set(cache._thumbnail_cache["/x/b.jpg"]) == {128, 256}
        _assert_consistent(cache)

        # Over it again: b.jpg loses its large thumbnail and keeps the small.
        cache.set_thumbnail("/x/e.jpg", small, 10.0, 128, inode=5, device_id=1)
        assert list(cache._thumbnail_cache) == [
            "/x/b.jpg", "/x/c.jpg", "/x/d.jpg", "/x/e.jpg"]
        assert set(cache._thumbnail_cache["/x/b.jpg"]) == {128}
        _assert_consistent(cache)
    finally:
        cache.lmdb_close()


def test_pruning_a_tier_under_memory_pressure_drops_emptied_paths(cache_path):
    cache = imagescanner.ThumbnailCache()
    try:
        cache.set_thumbnail("/x/a.jpg", _image(16), 10.0, 256,
                            inode=1, device_id=1)
        cache.set_thumbnail("/x/b.jpg", _image(8), 10.0, 128,
                            inode=2, device_id=1)
        cache.set_thumbnail("/x/b.jpg", _image(16), 10.0, 256,
                            inode=2, device_id=1)

        with cache._write_lock():
            cache._prune_tier(256)

        assert list(cache._thumbnail_cache) == ["/x/b.jpg"]
        _assert_consistent(cache)
    finally:
        cache.lmdb_close()
