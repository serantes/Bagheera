"""Cache maintenance never forgets the files of an unmounted drive."""
import os
import shutil
import struct
import threading
import time

import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from bagheeraview.core import imagescanner
from bagheeraview.core.constants import (
    CACHE_WRITE_REGION_CROP_MARKER, CACHE_WRITE_REGIONS_MARKER)
from bagheeraview.core.mounts import remember_mount_points
from bagheeraview.core.regionutils import (
    file_cache_key, regions_from_dicts, regions_to_json)


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    thumbnail_cache = imagescanner.ThumbnailCache()
    try:
        yield thumbnail_cache
    finally:
        thumbnail_cache.lmdb_close()


@pytest.fixture
def library(tmp_path, cache):
    """Cached images: one kept, one deleted and two out of reach.

    "offline" is in a folder left empty (an unmounted drive usually leaves
    an empty mount point) and "vanished" in a folder that is gone.
    """
    root = tmp_path / "library"
    for folder in ("photos", "unmounted", "vanished"):
        (root / folder).mkdir(parents=True)
    files = {
        "kept": root / "photos" / "kept.jpg",
        "deleted": root / "photos" / "deleted.jpg",
        "offline": root / "unmounted" / "a.jpg",
        "vanished": root / "vanished" / "b.jpg",
    }
    for path in files.values():
        path.write_bytes(b"image")
    files = {name: str(path) for name, path in files.items()}
    remember_mount_points([str(root / "unmounted"), str(root / "vanished")])

    image = QImage(4, 4, QImage.Format_RGB32)
    image.fill(0)
    region = regions_from_dicts([
        {"name": "Ana", "type": "Face", "x": 0.5, "y": 0.5, "w": 0.2, "h": 0.2}])[0]
    batch = []
    file_keys = {}
    for name, path in files.items():
        st = os.stat(path)
        inode = struct.pack('Q', st.st_ino)
        file_keys[name] = file_cache_key(st.st_dev, st.st_ino)
        batch += [
            (st.st_dev, inode, None, st.st_mtime, -1, None, ([], 0, path)),
            (st.st_dev, inode, image, st.st_mtime, 128, path),
            (st.st_dev, inode, None, st.st_ctime, CACHE_WRITE_REGIONS_MARKER,
             path, regions_to_json([region])),
            (0, f"{file_keys[name]}-{region.geom}-m0".encode(), None,
             st.st_mtime, CACHE_WRITE_REGION_CROP_MARKER, path, b"png"),
        ]
    folders = {
        "photos": str(root / "photos"),
        "offline": str(root / "unmounted" / "sub"),
        "vanished": str(root / "vanished"),
    }
    for folder in folders.values():
        cache.set_directory_cache(folder, 1.0, [])
    cache._batch_write_to_lmdb(batch)

    os.remove(files["deleted"])
    os.remove(files["offline"])
    shutil.rmtree(root / "vanished")
    return files, folders, file_keys, region


def _metadata_paths(cache):
    with cache._lmdb_env.begin(db=cache._metadata_db) as txn:
        return {cache._metadata_entry_path(value) for _key, value in txn.cursor()}


def _folders(cache):
    with cache._lmdb_env.begin(db=cache._directory_db) as txn:
        return {bytes(key).decode("utf-8") for key, _value in txn.cursor()}


def _thumbnail_paths(cache):
    return {entry[1] for _dev, entries in cache._collect_thumbnail_entries().values()
            for entry in entries}


def _assert_only_deleted_entries_removed(cache, files, folders, file_keys, region):
    kept = {files["kept"], files["offline"], files["vanished"]}
    assert _metadata_paths(cache) == kept
    assert _thumbnail_paths(cache) == kept
    # The folder whose parent is available is gone; the one in the
    # unmounted drive is kept.
    assert _folders(cache) == {folders["photos"], folders["offline"]}
    for name in ("kept", "offline", "vanished"):
        assert cache.get_regions_record(file_keys[name]) is not None
        assert cache.get_region_crop(f"{file_keys[name]}-{region.geom}-m0") is not None
    assert cache.get_regions_record(file_keys["deleted"]) is None
    assert cache.get_region_crop(f"{file_keys['deleted']}-{region.geom}-m0") is None


def test_cleaner_keeps_the_entries_of_unavailable_folders(cache, library):
    cleaner = imagescanner.CacheCleaner(cache)
    finished, progress = [], []
    cleaner.finished_clean.connect(finished.append)
    cleaner.progress.connect(lambda done, total: progress.append((done, total)))

    cleaner.start()
    assert cleaner.wait(10000)
    QApplication.processEvents()

    # Metadata, thumbnail, region list and region thumbnail of the deleted
    # image, and the entry of the deleted folder.
    assert finished == [5]
    assert progress and progress[-1][0] == progress[-1][1]
    _assert_only_deleted_entries_removed(cache, *library)


def test_direct_cleanups_keep_the_entries_of_unavailable_folders(cache, library):
    assert cache.clean_stale_directories() == 1
    assert cache.clean_stale_metadata() == 1
    assert cache.clean_orphans() == 3

    _assert_only_deleted_entries_removed(cache, *library)


def test_cleaner_stops_at_once_while_a_check_is_blocked(cache, library, monkeypatch):
    release = threading.Event()
    started = threading.Event()

    def blocked_check(_paths, should_stop, _progress, **_options):
        # A status call on a disconnected mount that does not return.
        started.set()
        release.wait(10)
        return None if should_stop() else pytest.fail("not stopped")

    monkeypatch.setattr(imagescanner, "check_paths", blocked_check)
    cleaner = imagescanner.CacheCleaner(cache)
    finished = []
    cleaner.finished_clean.connect(finished.append)
    cleaner.start()
    try:
        assert started.wait(5)
        begin = time.monotonic()
        cleaner.stop()
        assert time.monotonic() - begin < 2
        QApplication.processEvents()
        assert finished == []
    finally:
        release.set()
    files = library[0]
    assert files["deleted"] in _metadata_paths(cache)


def test_thumbnails_are_read_while_new_databases_are_written(cache):
    """Looking for thumbnails never waits for the transaction that writes."""
    image = QImage(8, 8, QImage.Format.Format_RGB32)
    image.fill(0x336699)
    key = struct.pack("Q", 1)
    sizes = imagescanner.THUMBNAIL_SIZES
    found = []

    def look():
        found.append(cache._get_device_db(7, sizes[0]))

    with cache._write_transaction() as txn:
        reader = threading.Thread(target=look, daemon=True)
        reader.start()
        reader.join(5)
        assert not reader.is_alive()
        cache._get_device_db(8, sizes[0], write=True, txn=txn)
    assert found == [None]

    cache._batch_write_to_lmdb(
        [(device, key, image, 1.0, size, f"/x/{device}")
         for device in (7, 8) for size in sizes])
    with cache._lmdb_env.begin() as txn:
        for device in (7, 8):
            for size in sizes:
                db = cache._get_device_db(device, size)
                assert txn.stat(db)["entries"] == 1
