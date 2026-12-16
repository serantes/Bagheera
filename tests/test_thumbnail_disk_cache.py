"""The disk cache of thumbnails: full, shared by threads and odd names."""
import logging
import os
import struct
import threading

import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from bagheeraview.core import imagescanner
from bagheeraview.core.imagescanner import ThumbnailCache


@pytest.fixture
def open_cache(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    caches = []

    def create():
        caches.append(ThumbnailCache())
        return caches[-1]

    yield create
    for cache in caches:
        cache.lmdb_close()


def key(inode):
    return struct.pack("Q", inode)


def noise(size=128):
    return QImage(os.urandom(size * size * 4), size, size,
                  QImage.Format_RGB32).copy()


def plain(color):
    image = QImage(16, 16, QImage.Format_RGB32)
    image.fill(color)
    return image


def stored(cache, dev, size, inode=1):
    """Read the disk, keeping nothing in memory."""
    return cache._read_disk_cache_locked(
        "/x.jpg", [size], 1.0, dev, key(inode)) is not None


def test_a_full_cache_makes_room(open_cache, monkeypatch):
    """It stopped storing anything, metadata included, for good."""
    monkeypatch.setattr(imagescanner, "DISK_CACHE_MAX_BYTES", 4 << 20)
    cache = open_cache()
    for batch in range(12):
        inodes = [batch * 20 + number + 1 for number in range(20)]
        cache._batch_write_to_lmdb([
            (99, key(inode), noise(), 1.0, 128, f"/x/{inode}.jpg")
            for inode in inodes])
        assert all(stored(cache, 99, 128, inode) for inode in inodes)
    cache._batch_write_to_lmdb(
        [(99, key(7), None, 5.0, -1, None, (["Ana"], 3, "/x/7.jpg"))])
    assert cache.get_metadata(99, 7, 5.0) == (["Ana"], 3, "/x/7.jpg")
    assert sum(cache._database_pages().values()) * 4096 <= 4 << 20


def test_only_images_are_discarded(open_cache, monkeypatch):
    monkeypatch.setattr(imagescanner, "DISK_CACHE_MAX_BYTES", 2 << 20)
    cache = open_cache()
    cache._batch_write_to_lmdb([
        (99, key(inode), None, 5.0, -1, None, (["Ana"], 3, "/x"))
        for inode in range(1, 200)])
    for batch in range(8):
        cache._batch_write_to_lmdb([
            (99, key(batch * 10 + number), noise(), 1.0, 128, "/x")
            for number in range(10)])
    assert all(cache.get_metadata(99, inode, 5.0)[0] == ["Ana"]
               for inode in range(1, 200))


def test_reading_while_new_databases_are_created(open_cache, caplog):
    """Both threads opened databases at once and the write was lost."""
    sizes = (128, 256, 512)
    known, new = range(100, 115), range(200, 230)
    cache = open_cache()
    cache._batch_write_to_lmdb([
        (dev, key(1), plain(dev), 1.0, size, "/x") for dev in known
        for size in sizes])
    cache.lmdb_close()
    cache.lmdb_open()
    stop = threading.Event()
    missing = []

    def read():
        while not stop.is_set():
            missing.extend((dev, size) for dev in known for size in sizes
                           if not stored(cache, dev, size))

    reader = threading.Thread(target=read)
    reader.start()
    try:
        with caplog.at_level(logging.ERROR):
            for dev in new:
                for size in sizes:
                    cache._batch_write_to_lmdb(
                        [(dev, key(1), plain(dev), 1.0, size, "/x")])
    finally:
        stop.set()
        reader.join()
    assert not caplog.records
    assert not missing
    assert all(stored(cache, dev, size) for dev in new for size in sizes)


def test_databases_of_a_failed_write_are_forgotten(open_cache):
    cache = open_cache()
    with pytest.raises(RuntimeError):
        with cache._write_transaction() as txn:
            cache._get_device_db(5, 128, write=True, txn=txn)
            raise RuntimeError
    assert cache._get_device_db(5, 128) is None
    cache._batch_write_to_lmdb([(5, key(1), plain(1), 1.0, 128, "/x")])
    assert stored(cache, 5, 128)


def test_names_that_are_not_utf8(open_cache):
    """Such a name raised an error that lost its whole batch, or the scan."""
    cache = open_cache()
    name = os.fsdecode(b"/photos/caf\xe9.jpg")
    cache._batch_write_to_lmdb([
        (1, key(1), None, 5.0, -1, None, (["Ana"], 1, name)),
        (1, key(2), plain(1), 1.0, 128, name),
        (1, key(3), None, 5.0, imagescanner.CACHE_WRITE_REGIONS_MARKER, name,
         b"[]"),
        (1, key(4), None, 5.0, -1, None, (["Eva"], 1, "/photos/a.jpg"))])
    assert cache.get_metadata(1, 1, 5.0) == (["Ana"], 1, name)
    assert cache.get_metadata(1, 4, 5.0)[0] == ["Eva"]
    assert cache.get_regions_record(f"1-{key(3).hex()}") == (5.0, name, b"[]")
    (_dev, entries), = cache._collect_thumbnail_entries().values()
    assert entries == [(key(2), name, 2)]

    folder = os.fsdecode(b"/photos/caf\xe9")
    cache.set_directory_cache(folder, 3.0, [name])
    assert cache.get_directory_cache(folder) == (3.0, [name])
    cache.invalidate_directory_cache(folder)
    assert cache.get_directory_cache(folder) == (0, [])


def test_one_bad_item_does_not_lose_its_batch(open_cache):
    cache = open_cache()
    cache._batch_write_to_lmdb([
        (1, key(1), None, "not a date", -1, None, (["Ana"], 1, "/a")),
        (1, key(2), None, 5.0, -1, None, (["Eva"], 1, "/b"))])
    assert cache.get_metadata(1, 2, 5.0)[0] == ["Eva"]


def test_memory_in_use_is_counted_once(open_cache, tmp_path):
    cache = open_cache()
    path, other = str(tmp_path / "a.jpg"), str(tmp_path / "b.jpg")
    for name in (path, other):
        open(name, "w").close()
        info = os.stat(name)
        cache._batch_write_to_lmdb([
            (info.st_dev, key(info.st_ino), noise(), info.st_mtime, 128, name)])
        for _ in range(3):  # Read by several threads at once.
            assert cache._check_disk_cache(
                name, [128], info.st_mtime, info.st_dev, key(info.st_ino)).image

    def in_use():
        return sum(image.sizeInBytes()
                   for sizes in cache._thumbnail_cache.values()
                   for image, _mtime in sizes.values())

    assert cache.get_cache_stats()[1] == in_use()
    os.replace(path, other)
    assert cache.rename_entry(path, other)
    assert list(cache._thumbnail_cache) == [other]
    assert cache.get_cache_stats()[1] == in_use()
