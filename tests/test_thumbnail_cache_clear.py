"""Clearing the thumbnail cache never closes LMDB under other threads.

The region index, the region thumbnail jobs and the scans read the
environment from their own threads; closing it while they are inside a
transaction is a use after free in the LMDB library. The file is only
deleted when there are no transactions, and the cache is refused otherwise.
"""
import os
import subprocess
import sys
import threading
import time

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


def _data_file(cache_path):
    return os.path.join(cache_path, "data.mdb")


def test_clear_cache_replaces_the_file(cache_path, tmp_path):
    cache = _filled_cache(tmp_path)
    try:
        image = _image(16)
        cache.set_thumbnail("/x/a.jpg", image, 10.0, 128, inode=1, device_id=1)
        with open(_data_file(cache_path), "rb") as old_file:
            cache.clear_cache()
            assert os.fstat(old_file.fileno()).st_nlink == 0  # Deleted.

        assert cache.get_cache_stats() == (0, 0)
        assert cache.get_metadata(1, 1, 100.0) == (None, 0, None)
        assert cache.get_directory_cache(str(tmp_path)) == (0, [])
        # The new file is used right away, by the same threads.
        cache.set_metadata(1, 99, 100.0, ["New"], 0, str(tmp_path / "new.jpg"))
        cache.set_thumbnail("/x/b.jpg", image, 10.0, 128, inode=2, device_id=1)
        cache.lmdb_close()
        cache.lmdb_open()
        assert cache.get_metadata(1, 99, 100.0)[0] == ["New"]
        assert cache.stored_thumbnails(
            [("/x/a.jpg", 10.0, 1, 1), ("/x/b.jpg", 10.0, 2, 1)],
            128) == {"/x/b.jpg"}
    finally:
        cache.lmdb_close()


def test_clear_cache_while_other_threads_use_it(
        cache_path, tmp_path, monkeypatch):
    """Short accesses are waited for; those that come later use the new file."""
    # Each write waits for the disk, which may be busy.
    monkeypatch.setattr(imagescanner, "_CACHE_BUSY_WAIT_MS", 30000)
    cache = _filled_cache(tmp_path)
    stop = threading.Event()
    errors = []

    def use_forever(number):
        # Like the region index loader or a scan worker.
        while not stop.wait(0.002):
            try:
                cache.get_metadata(1, 7, 100.0)
                cache.get_metadata_many([(1, 7, 100.0)])
                cache.get_regions_record("1-0000000000000007")
                cache.set_directory_cache(f"/x/{number}", 1.0, ["a.jpg"])
                cache.get_thumbnail("/x/a.jpg", 128, 10.0, 1, 1)
                cache.set_metadata(1, 1000 + number, 1.0, ["T"], 0, "/x/a.jpg")
            except Exception as exc:  # noqa: BLE001 - reported below
                errors.append(exc)
                return

    threads = [threading.Thread(target=use_forever, args=(number,))
               for number in range(4)]
    for thread in threads:
        thread.start()
    try:
        for _ in range(20):
            cache.clear_cache()
            time.sleep(0.005)
    finally:
        stop.set()
        for thread in threads:
            thread.join(30)
    try:
        assert errors == []
        # The writer thread may still be saving what the threads queued last.
        with cache._env_condition:
            assert cache._env_condition.wait_for(
                lambda: not cache._env_transactions, 30)
        assert cache.get_metadata(1, 1, 100.0) == (None, 0, None)
        # Nothing was written with a handle of another database.
        with cache._lmdb_env.begin() as txn:
            names = set(txn.cursor().iternext(values=False))
        assert names == set(cache._db_handles)
    finally:
        cache.lmdb_close()


def _assert_refused(cache, cache_path):
    """Clearing fails, and the cache goes on with the same contents."""
    inode = os.stat(_data_file(cache_path)).st_ino
    cache.set_thumbnail("/x/a.jpg", _image(16), 10.0, 128, inode=1, device_id=1)
    with pytest.raises(imagescanner.CacheBusyError):
        cache.clear_cache()
    assert os.stat(_data_file(cache_path)).st_ino == inode
    assert cache.get_cache_stats()[0] == 1


@pytest.mark.parametrize("write", [False, True])
def test_clear_cache_is_refused_during_a_transaction(
        cache_path, tmp_path, monkeypatch, write):
    monkeypatch.setattr(imagescanner, "_CACHE_BUSY_WAIT_MS", 50)
    cache = _filled_cache(tmp_path)
    started, release = threading.Event(), threading.Event()

    def hold():
        with cache._transaction(write=write):
            started.set()
            release.wait(10)

    thread = threading.Thread(target=hold)
    thread.start()
    try:
        assert started.wait(5)
        _assert_refused(cache, cache_path)
        release.set()
        thread.join(5)
        assert cache.get_metadata(1, 1, 100.0)[0] == ["Tag0"]
        cache.clear_cache()
        assert cache.get_metadata(1, 1, 100.0) == (None, 0, None)
    finally:
        release.set()
        thread.join(5)
        cache.lmdb_close()


def test_clear_cache_is_refused_while_a_batch_is_written(
        cache_path, tmp_path, monkeypatch):
    monkeypatch.setattr(imagescanner, "_CACHE_BUSY_WAIT_MS", 50)
    cache = _filled_cache(tmp_path)
    started, release = threading.Event(), threading.Event()
    write = cache._batch_write_to_lmdb

    def slow_write(batch):
        started.set()
        release.wait(10)
        write(batch)

    monkeypatch.setattr(cache, "_batch_write_to_lmdb", slow_write)
    try:
        cache.set_metadata(1, 99, 100.0, ["New"], 0, "/x/new.jpg")
        assert started.wait(5)
        _assert_refused(cache, cache_path)
        release.set()
        cache.lmdb_close()
        cache.lmdb_open()
        # The writes that were queued are not lost.
        assert cache.get_metadata(1, 99, 100.0)[0] == ["New"]
        assert cache.stored_thumbnails([("/x/a.jpg", 10.0, 1, 1)], 128)
    finally:
        release.set()
        cache.lmdb_close()


def test_clear_cache_is_refused_while_another_process_uses_it(
        cache_path, tmp_path):
    cache = _filled_cache(tmp_path)
    other = subprocess.Popen(
        [sys.executable, "-c",
         "import lmdb, sys; env = lmdb.open(sys.argv[1], max_dbs=8);"
         "print('open', flush=True); sys.stdin.read()", cache_path],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert other.stdout.readline() == "open\n"
        _assert_refused(cache, cache_path)
        assert cache.get_metadata(1, 1, 100.0)[0] == ["Tag0"]
        other.communicate(timeout=10)
        cache.clear_cache()
        assert cache.get_metadata(1, 1, 100.0) == (None, 0, None)
    finally:
        other.kill()
        other.wait()
        cache.lmdb_close()


def test_the_cache_goes_on_when_its_file_cannot_be_deleted(
        cache_path, tmp_path, monkeypatch):
    cache = _filled_cache(tmp_path)

    def fail(*_args, **_kwargs):
        raise PermissionError("no")

    monkeypatch.setattr(imagescanner.Path, "unlink", fail)
    try:
        with pytest.raises(OSError):
            cache.clear_cache()
        assert cache.get_metadata(1, 1, 100.0)[0] == ["Tag0"]
    finally:
        cache.lmdb_close()


def test_files_of_a_cache_cleared_by_a_previous_version_are_deleted(
        cache_path, tmp_path):
    _filled_cache(tmp_path).lmdb_close()
    marker = imagescanner._cache_removal_marker()
    with open(marker, "w"):
        pass

    cache = imagescanner.ThumbnailCache()
    try:
        assert not os.path.exists(marker)
        assert cache.get_metadata(1, 1, 100.0) == (None, 0, None)
    finally:
        cache.lmdb_close()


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
