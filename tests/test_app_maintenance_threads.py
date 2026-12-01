"""The cache and hashes maintenance never block the window."""
import os
import threading
import time
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QApplication

pytest.importorskip("imagehash")

from bagheeraview.core import (  # noqa: E402
    app, duplicatecache, filesystemwatcher, imagescanner, metadatamanager)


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
    with patch("bagheeraview.core.duplicatecache.DUPLICATE_CACHE_PATH",
               str(tmp_path / "duplicates")):
        hashes = duplicatecache.DuplicateCache()
    cache = imagescanner.ThumbnailCache()
    win = app.MainWindow(cache, [], imagescanner.ThreadPoolManager(), hashes)
    try:
        yield win
    finally:
        win.perform_shutdown()
        win.deleteLater()
        qapp.processEvents()


@pytest.fixture
def informed(monkeypatch):
    """Record the information dialogs instead of showing them."""
    messages = []
    monkeypatch.setattr(app.QMessageBox, "information",
                        lambda _parent, _title, text, *_args: messages.append(text))
    return messages


def _wait_until(condition, timeout=10):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        QApplication.processEvents()
        time.sleep(0.01)


def _blocked(monkeypatch, module):
    """Make the file checks of a module hang like a disconnected mount."""
    release = threading.Event()
    started = threading.Event()

    def blocked_check(_paths, should_stop, *_args, **_kwargs):
        started.set()
        release.wait(10)
        return None

    monkeypatch.setattr(module, "check_paths", blocked_check)
    return started, release


def _library(tmp_path):
    photos = tmp_path / "photos"
    photos.mkdir()
    kept = photos / "kept.jpg"
    deleted = photos / "deleted.jpg"
    (tmp_path / "unmounted").mkdir()
    offline = tmp_path / "unmounted" / "a.jpg"
    for path in (kept, deleted, offline):
        path.write_bytes(b"image")
    return str(kept), str(deleted), str(offline)


def test_cache_maintenance_runs_in_the_background(window, monkeypatch, informed):
    started, release = _blocked(monkeypatch, imagescanner)
    monkeypatch.setattr(window.cache, "clear_cache",
                        lambda: pytest.fail("cache cleared during maintenance"))
    try:
        begin = time.monotonic()
        window.cache_maintenance()
        assert time.monotonic() - begin < 1
        assert started.wait(5)

        window.cache_maintenance()
        assert window.status_lbl.text() == "Cache maintenance is running."
        window.clear_thumbnail_cache()
        assert informed == ["Cache maintenance is running. Try again when it finishes."]

        begin = time.monotonic()
        window.perform_shutdown()
        assert time.monotonic() - begin < 3
    finally:
        release.set()


def test_cache_maintenance_reports_the_result(window, tmp_path):
    kept, deleted, offline = _library(tmp_path)
    for path in (kept, deleted, offline):
        st = os.stat(path)
        window.cache._batch_write_to_lmdb([
            (st.st_dev, st.st_ino.to_bytes(8, "little"), None, st.st_mtime,
             -1, None, ([], 0, path))])
    os.remove(deleted)
    os.remove(offline)

    window.cache_maintenance()
    _wait_until(lambda: window.cache_cleaner is None)

    assert window.status_lbl.text() == "Cache cleaned. Removed 1 invalid entries."


def test_hashes_maintenance_runs_in_the_background(window, monkeypatch, informed):
    started, release = _blocked(monkeypatch, duplicatecache)
    monkeypatch.setattr(window.duplicate_cache, "clear_hashes",
                        lambda: pytest.fail("hashes cleared during maintenance"))
    try:
        begin = time.monotonic()
        window.hashes_maintenance()
        assert time.monotonic() - begin < 1
        assert started.wait(5)

        window.hashes_maintenance()
        assert window.status_lbl.text() == "Hashes maintenance is running."
        window.start_duplicate_detection(custom_paths=["/images/a.jpg"])
        window.clear_duplicate_hashes()
        assert informed == ["Hashes maintenance is running. Try again when it finishes."] * 2
        assert window.duplicate_detector is None

        begin = time.monotonic()
        window.perform_shutdown()
        assert time.monotonic() - begin < 3
    finally:
        release.set()


def test_hashes_maintenance_reports_the_result(window, tmp_path):
    kept, deleted, offline = _library(tmp_path)
    for index, path in enumerate((kept, deleted, offline)):
        window.duplicate_cache.add_hash_for_path(
            path, f"{index:016x}", os.path.getmtime(path))
    os.remove(deleted)
    os.remove(offline)

    window.hashes_maintenance()
    _wait_until(lambda: window.hashes_maintenance_worker is None)

    assert window.status_lbl.text() == "Removed 1 stale hash entry."
    remaining = {entry[0] for entries in
                 window.duplicate_cache.get_all_hashes_with_paths().values()
                 for entry in entries}
    assert remaining == {kept, offline}
