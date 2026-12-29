"""Moved files update the reference faces and the duplicate cache in batches.

Both find the records of a file by reading their whole database, so an
external bulk rename (one file system event per file) is applied at once.
"""
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QApplication

from bagheeraview.core import app, filesystemwatcher, imagescanner, metadatamanager


def test_chained_moves_are_merged():
    window = SimpleNamespace()
    app._queue_moved_file(window, "/a.jpg", "/b.jpg")
    app._queue_moved_file(window, "/x.jpg", "/y.jpg")
    app._queue_moved_file(window, "/b.jpg", "/c.jpg")

    assert window._pending_moves == {"/a.jpg": "/c.jpg", "/x.jpg": "/y.jpg"}


def test_flush_updates_faces_and_hashes_once(monkeypatch):
    relocate = MagicMock()
    monkeypatch.setattr(app, "relocate_face_sources", relocate)
    window = SimpleNamespace(duplicate_cache=MagicMock(),
                             _pending_moves={"/a.jpg": "/b.jpg",
                                             "/c.jpg": "/d.jpg"})

    app._flush_moved_files(window)
    app._flush_moved_files(window)  # Nothing left.

    moves = {"/a.jpg": "/b.jpg", "/c.jpg": "/d.jpg"}
    relocate.assert_called_once_with(moves)
    window.duplicate_cache.rename_entries.assert_called_once_with(moves)
    assert window._pending_moves == {}


@pytest.fixture
def window(tmp_path, monkeypatch):
    qapp = QApplication.instance() or QApplication([])
    monkeypatch.setattr(app, "CONFIG_PATH", str(tmp_path / "config"))
    monkeypatch.setattr(app, "HISTORY_PATH", str(tmp_path / "history"))
    monkeypatch.setattr(app, "BOOKMARKS_PATH", str(tmp_path / "bookmarks"))
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    monkeypatch.setattr(filesystemwatcher, "HAVE_WATCHDOG", False)
    monkeypatch.setattr(metadatamanager, "set_app_modified_callback", lambda _: None)
    monkeypatch.setattr(app.MainWindow, "save_config", lambda self: None)
    cache = imagescanner.ThumbnailCache()
    win = app.MainWindow(cache, [], imagescanner.ThreadPoolManager(), None)
    win._scanned_folders = [str(tmp_path)]
    try:
        yield win
    finally:
        win.perform_shutdown()
        win.deleteLater()
        qapp.processEvents()


def _wait_for(condition, timeout=2.0):
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    return condition()


def test_external_moves_are_applied_together(window, tmp_path, monkeypatch):
    relocate = MagicMock()
    monkeypatch.setattr(app, "relocate_face_sources", relocate)
    paths = [str(tmp_path / f"{name}.jpg") for name in "ab"]
    window._known_paths.update(paths)
    renamed = [str(tmp_path / f"{name}2.jpg") for name in "ab"]

    for old, new in zip(paths, renamed):
        window.on_fs_file_moved(old, new)
    assert not relocate.called  # Waiting for the next events.

    assert _wait_for(lambda: relocate.called)
    relocate.assert_called_once_with(dict(zip(paths, renamed)))


def test_application_renames_are_applied_at_once(window, tmp_path, monkeypatch):
    relocate = MagicMock()
    monkeypatch.setattr(app, "relocate_face_sources", relocate)
    old, new = str(tmp_path / "a.jpg"), str(tmp_path / "b.jpg")

    window.propagate_rename(old, new)

    relocate.assert_called_once_with({old: new})


def test_pending_moves_are_applied_before_a_deletion(window, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(app, "relocate_face_sources",
                        lambda moves: calls.append(("move", dict(moves))))
    monkeypatch.setattr(app, "remove_face_sources",
                        lambda paths: calls.append(("remove", set(paths))))
    old, new = str(tmp_path / "a.jpg"), str(tmp_path / "b.jpg")
    window._known_paths.add(old)

    window.on_fs_file_moved(old, new)
    window._forget_paths([new])

    assert calls == [("move", {old: new}), ("remove", {new})]
