"""Deleting an image also removes the data kept about it."""
import os
import shutil
import sqlite3
import struct
from unittest.mock import MagicMock

import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from bagheeraview.core import (
    app, deletedfiles, embeddingcache, filesystemwatcher, imagescanner,
    metadatamanager)
from bagheeraview.core.embeddingcache import ensure_generation_table


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "data/cache"))
    result = imagescanner.ThumbnailCache()
    yield result
    result.lmdb_close()


@pytest.fixture
def embeddings(tmp_path, monkeypatch):
    path = str(tmp_path / "embeddings.db")
    monkeypatch.setattr(embeddingcache, "FAISS_EMBEDDINGS_DB_PATH", path)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE embeddings "
                 "(path TEXT PRIMARY KEY, mtime REAL, embedding BLOB)")
    ensure_generation_table(conn)
    conn.commit()
    yield conn
    conn.close()


def _image(folder, name):
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_bytes(name.encode())
    return str(path)


def _identity(path):
    st = os.stat(path)
    return st.st_dev, st.st_ino


def _store(cache, path, stored_path=None):
    """Queue an entry of every kind for a file."""
    dev, inode = _identity(path)
    stored_path = stored_path or path
    key = f"{dev}-{struct.pack('Q', inode).hex()}"
    image = QImage(8, 8, QImage.Format_RGB32)
    image.fill(0)
    cache.set_thumbnail(stored_path, image, 1.0, 128, inode=inode, device_id=dev)
    cache.set_metadata(dev, inode, 1.0, ["cat"], 2, stored_path)
    cache.set_regions_record(dev, inode, 1.0, stored_path, b"[]")
    cache.set_region_crop(f"{key}-1_2_3_4-m10", 1.0, stored_path, b"one")
    cache.set_region_crop(f"{key}-5_6_7_8-m10", 1.0, stored_path, b"two")


def _flush(cache):
    """Wait for the writer thread, which drains its queue."""
    writer = cache._cache_writer
    writer.stop()
    assert writer.wait(5000)
    cache._cache_writer = imagescanner.CacheWriter(cache)
    cache._cache_writer.start()


def _entries(cache, identity):
    """Count the entries stored on disk for a file."""
    dev, inode = identity
    inode_key = struct.pack('Q', inode)
    prefix = f"{dev}-{inode_key.hex()}".encode()
    total = 0
    with cache._lmdb_env.begin() as txn:
        for db in (cache._metadata_db, cache._regions_db,
                   cache._region_crops_db):
            total += sum(bytes(key).startswith(prefix)
                         for key in txn.cursor(db=db).iternext(values=False))
        db = cache._get_device_db(dev, 128)
        total += txn.get(inode_key, db=db) is not None
    return total


def _add_vector(conn, path):
    conn.execute("INSERT INTO embeddings VALUES (?, 1.0, x'00')", (path,))
    conn.execute("INSERT INTO embedding_file_states VALUES (?, 'x')", (path,))
    conn.execute("INSERT INTO embedding_generations VALUES (?, 1)", (path,))
    conn.commit()


def _vectors(conn, table="embeddings"):
    return {row[0] for row in conn.execute(f"SELECT path FROM {table}")}


@pytest.mark.parametrize("known", [True, False])
def test_every_entry_of_a_deleted_file_is_removed(cache, tmp_path, known):
    a = _image(tmp_path / "images", "a.jpg")
    b = _image(tmp_path / "images", "b.jpg")
    c = _image(tmp_path / "images", "c.jpg")
    ids = {path: _identity(path) for path in (a, b, c)}
    for path in (a, b, c):
        _store(cache, path)
    _flush(cache)
    assert [_entries(cache, ids[path]) for path in (a, b, c)] == [5, 5, 5]
    if not known:
        cache._path_to_inode.clear()
    os.remove(a)
    os.remove(b)

    # Two removals in a row: neither replaces the other in the queue.
    for path in (a, b):
        cache.forget_files({path: ids[path] if known else None})
    assert a not in cache._thumbnail_cache
    _flush(cache)

    assert [_entries(cache, ids[path]) for path in (a, b, c)] == [0, 0, 5]


def test_writes_already_queued_do_not_come_back(cache, tmp_path):
    a = _image(tmp_path / "images", "a.jpg")
    identity = _identity(a)
    _store(cache, a)
    cache.forget_files({a: identity})
    _flush(cache)
    assert _entries(cache, identity) == 0


def test_entries_in_use_by_another_path_are_kept(cache, tmp_path):
    """The inode was reused, or the file has another hard link."""
    a = _image(tmp_path / "images", "a.jpg")
    identity = _identity(a)
    _store(cache, a)
    cache.forget_files({str(tmp_path / "images" / "old.jpg"): identity})
    _flush(cache)
    assert _entries(cache, identity) == 5


def test_entries_with_the_name_before_a_rename_are_removed(cache, tmp_path):
    a = _image(tmp_path / "images", "a.jpg")
    identity = _identity(a)
    _store(cache, a, stored_path=str(tmp_path / "images" / "old.jpg"))
    os.remove(a)
    cache.forget_files({a: identity})
    _flush(cache)
    assert _entries(cache, identity) == 0


def test_forget_embeddings(embeddings):
    for path in ("/a.jpg", "/b.jpg"):
        _add_vector(embeddings, path)
    assert embeddingcache.forget_embeddings(["/a.jpg", "/bad\udcff.jpg"])
    for table in ("embeddings", "embedding_file_states",
                  "embedding_generations"):
        assert _vectors(embeddings, table) == {"/b.jpg"}


def test_forget_embeddings_stops_while_the_database_is_locked(embeddings):
    _add_vector(embeddings, "/a.jpg")
    embeddings.execute("BEGIN IMMEDIATE")
    answers = iter([False, True])
    assert not embeddingcache.forget_embeddings(
        ["/a.jpg"], lambda: next(answers))
    embeddings.rollback()
    assert _vectors(embeddings) == {"/a.jpg"}


def test_external_deletions_are_checked(embeddings, tmp_path):
    images = tmp_path / "images"
    gone, back = _image(images, "gone.jpg"), _image(images, "back.jpg")
    lost = _image(tmp_path / "drive", "lost.jpg")
    for path in (gone, back, lost):
        _add_vector(embeddings, path)
    os.remove(gone)
    shutil.rmtree(tmp_path / "drive")  # E.g. an unmounted drive.
    cache, duplicate_cache = MagicMock(), MagicMock()

    deletedfiles.DeletedFilesCleaner(
        cache, duplicate_cache, [],
        {gone: (1, 2), back: (1, 3), lost: (1, 4)}).run()

    cache.forget_files.assert_called_once_with({gone: (1, 2)})
    duplicate_cache.forget_files.assert_called_once_with(
        {gone: (1, 2)}, keep_ignored=True)
    assert _vectors(embeddings) == {back, lost}


@pytest.fixture
def window(tmp_path, monkeypatch, cache):
    qapp = QApplication.instance()
    for name in ("CONFIG_PATH", "HISTORY_PATH", "BOOKMARKS_PATH"):
        monkeypatch.setattr(app, name, str(tmp_path / name.lower()))
    monkeypatch.setattr(filesystemwatcher, "HAVE_WATCHDOG", False)
    monkeypatch.setattr(metadatamanager, "set_app_modified_callback",
                        lambda _: None)
    monkeypatch.setattr(app.MainWindow, "save_config", lambda self: None)
    win = app.MainWindow(cache, [], imagescanner.ThreadPoolManager(),
                         MagicMock())
    try:
        yield win
    finally:
        win.perform_shutdown()
        win.deleteLater()
        qapp.processEvents()


def _wait_cleaner(win):
    while win.deleted_files_cleaner is not None:
        assert win.deleted_files_cleaner.wait(5000)
        QApplication.processEvents()


@pytest.mark.parametrize("external", [False, True])
def test_the_window_removes_everything(window, embeddings, tmp_path,
                                       monkeypatch, external):
    removed_faces = []
    monkeypatch.setattr(app, "remove_face_sources", removed_faces.extend)
    paths = [_image(tmp_path / "images", name)
             for name in ("a.jpg", "b.jpg", "c.jpg")]
    ids = [_identity(path) for path in paths]
    for path in paths:
        _store(window.cache, path)
        _add_vector(embeddings, path)
    _flush(window.cache)
    window.found_items_data = [(path, None, 1.0, [], 0, ino, dev)
                               for path, (dev, ino) in zip(paths, ids)]
    window._known_paths = set(paths)
    window.rebuild_view(full_reset=True)

    # The second one arrives while the first is being cleaned.
    for path in paths[:2]:
        if external:
            os.remove(path)
            window.on_fs_file_deleted(path)
            window._process_pending_fs_deletes()
        else:
            window.delete_file_by_path(path, permanent=True)
    _wait_cleaner(window)
    _flush(window.cache)

    assert [_entries(window.cache, identity) for identity in ids] == [0, 0, 5]
    assert _vectors(embeddings) == {paths[2]}
    # The faces cannot be calculated again: only its maintenance removes
    # those of images deleted by other programs.
    assert removed_faces == ([] if external else paths[:2])
    for call in window.duplicate_cache.forget_files.call_args_list:
        assert call.kwargs == ({"keep_ignored": True} if external else {})
