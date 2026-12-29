"""The cache and hashes maintenance never block the window."""
import os
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QApplication

pytest.importorskip("imagehash")

from bagheeraview.core import (  # noqa: E402
    app, duplicatecache, filesystemwatcher, imagescanner, metadatamanager)
from bagheeraview.core.mounts import remember_mount_points  # noqa: E402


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
    remember_mount_points([str(tmp_path / "unmounted")])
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


@pytest.fixture
def confirmed(monkeypatch):
    """Answer Yes to the questions, recording them."""
    asked = []

    def answer(box):
        asked.append(box.text())
        return app.QMessageBox.Yes

    monkeypatch.setattr(app.QMessageBox, "exec", answer)
    return asked


class _Running:
    def isRunning(self):
        return True


def test_the_cache_is_not_cleared_while_images_load(
        window, monkeypatch, informed, confirmed):
    cleared = []
    monkeypatch.setattr(window.cache, "clear_cache",
                        lambda: cleared.append(True))
    loading = "Images are being loaded. Try again when it finishes."
    with monkeypatch.context() as patched:
        patched.setattr(window, "scanner", _Running())
        patched.setattr(window, "_is_loading", True)
        window.clear_thumbnail_cache()
        assert (informed, confirmed, cleared) == ([loading], [], [])
        # The scanner is idle once the images are loaded.
        patched.setattr(window, "_is_loading", False)
        window.clear_thumbnail_cache()
        assert cleared == [True]

        # The thumbnails start to be generated while the user answers.
        def answer(_box):
            patched.setattr(window, "thumbnail_generator", _Running())
            return app.QMessageBox.Yes

        patched.setattr(app.QMessageBox, "exec", answer)
        window.clear_thumbnail_cache()
        assert (informed, cleared) == ([loading] * 2, [True])


def test_clearing_a_cache_in_use_is_reported(
        window, monkeypatch, informed, confirmed):
    monkeypatch.setattr(imagescanner, "_CACHE_BUSY_WAIT_MS", 50)
    window.status_lbl.setText("")
    with window.cache._transaction():
        window.clear_thumbnail_cache()
    assert len(informed) == 1 and "being used" in informed[0]
    assert window.status_lbl.text() == ""

    window.clear_thumbnail_cache()
    assert len(informed) == 1
    assert window.status_lbl.text() == "Thumbnail cache cleared."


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

    assert window.status_lbl.text() == "Removed 1 stale entry."
    remaining = {entry[0] for entries in
                 window.duplicate_cache.get_all_hashes_with_paths().values()
                 for entry in entries}
    assert remaining == {kept, offline}


def test_clearing_the_hashes_keeps_the_ignored_pairs(
        window, tmp_path, monkeypatch):
    kept, deleted, _offline = _library(tmp_path)
    hashes = window.duplicate_cache
    hashes.add_hash_for_path(kept, "0" * 16, os.path.getmtime(kept))
    assert hashes.mark_as_exception(kept, deleted, similarity=95)
    asked = []

    def answer(box):
        asked.append(box.informativeText())
        return app.QMessageBox.Yes

    monkeypatch.setattr(app.QMessageBox, "exec", answer)
    window.clear_duplicate_hashes()

    assert len(asked) == 1 and "The ignored pairs are kept." in asked[0]
    assert window.status_lbl.text() == "Duplicate hash cache cleared."
    assert hashes.get_hash_stats()[0] == 0
    assert hashes.is_exception(kept, deleted)


def test_the_hashes_are_not_cleared_during_a_detection(
        window, monkeypatch, informed):
    with monkeypatch.context() as patched:
        patched.setattr(app.QMessageBox, "exec",
                        lambda _box: pytest.fail("asked during a detection"))
        patched.setattr(window, "duplicate_detector",
                        SimpleNamespace(isRunning=lambda: True))
        window.clear_duplicate_hashes()
    assert informed == ["Duplicate detection is already in progress."]


def test_hashes_that_cannot_be_cleared_are_told(window, monkeypatch):
    warnings = []
    monkeypatch.setattr(app.QMessageBox, "exec",
                        lambda _box: app.QMessageBox.Yes)
    monkeypatch.setattr(app.QMessageBox, "warning",
                        lambda _parent, _title, text: warnings.append(text))
    window.duplicate_cache.lmdb_close()
    window.clear_duplicate_hashes()
    assert len(warnings) == 1 and "could not be deleted" in warnings[0]
    assert window.status_lbl.text() != "Duplicate hash cache cleared."


@pytest.mark.parametrize("name, kind, start", [
    ("cache_cleaner", app.CacheCleaner, app.MainWindow.cache_maintenance),
    ("hashes_maintenance_worker", app.HashesMaintenance,
     app.MainWindow.hashes_maintenance),
    ("ignored_pairs_loader", app.IgnoredPairsLoader,
     app.MainWindow.review_ignored_duplicates),
    ("recognition_checker", app.ReferenceFaceChecker,
     app.MainWindow.person_recognition_maintenance)])
def test_a_thread_started_just_as_another_ends_is_kept(
        window, monkeypatch, name, kind, start):
    """The window forgot the new one, which was running: it was destroyed."""
    release = threading.Event()
    runs = []

    def run(_self):
        runs.append(None)
        if len(runs) > 1:
            release.wait(10)

    monkeypatch.setattr(kind, "run", run)
    monkeypatch.setattr(app, "stored_person_recognition_db", object)
    try:
        start(window)
        assert getattr(window, name).wait(5000)
        # The window has not been told yet that it has ended.
        start(window)
        second = getattr(window, name)
        QApplication.processEvents()
        assert getattr(window, name) is second
        assert second.isRunning()
        start(window)  # Nor is a third one started meanwhile.
        assert getattr(window, name) is second
    finally:
        release.set()
    _wait_until(lambda: getattr(window, name) is None)
    assert len(runs) == 2


def test_shutdown_does_not_wait_forever_for_a_blocked_thread(
        window, monkeypatch):
    from PySide6.QtCore import QThread
    from bagheeraview.core import utils

    release = threading.Event()
    started = threading.Event()

    class Blocked(QThread):
        def run(self):
            started.set()
            release.wait(30)

    monkeypatch.setattr(utils, "_forced_exit", False)
    monkeypatch.setattr(app, "SHUTDOWN_WAIT_MS", 300)
    thread = Blocked()
    thread.start()
    assert started.wait(5)
    utils.linger(thread)
    try:
        begun = time.monotonic()
        window.perform_shutdown()
        assert time.monotonic() - begun < 5
        assert utils.forced_exit_requested()
        # The databases stay open for the thread that may be using them.
        assert window.cache._lmdb_env is not None
    finally:
        release.set()
        _wait_until(lambda: not thread.isRunning())
        QApplication.processEvents()
        assert window.cache.lmdb_close()
        window.duplicate_cache.lmdb_close()


def test_shutdown_waits_for_a_replaced_scan(window, monkeypatch):
    from bagheeraview.core import utils

    release = threading.Event()
    started = threading.Event()

    def search(_scanner, query):
        if query == "replaced":
            started.set()
            release.wait(30)

    monkeypatch.setattr(utils, "_forced_exit", False)
    monkeypatch.setattr(app, "SHUTDOWN_WAIT_MS", 300)
    monkeypatch.setattr(imagescanner.ImageScanner, "_search", search)
    window.process_term("search:/replaced")
    replaced = window.scanner
    try:
        assert started.wait(5)
        window.process_term("search:/current")
        assert window.scanner is not replaced
        window.perform_shutdown()
        assert replaced.isRunning()
        assert utils.forced_exit_requested()
    finally:
        release.set()
        _wait_until(lambda: not replaced.isRunning())
        QApplication.processEvents()
        assert window.cache.lmdb_close()
        window.duplicate_cache.lmdb_close()


@pytest.mark.parametrize("term", ["search:/late", "file:/image", "layout:/late"])
def test_no_scan_starts_when_closed_while_a_search_is_prepared(
        window, tmp_path, monkeypatch, term):
    from PySide6.QtCore import QTimer

    image = tmp_path / "image.png"
    image.write_bytes(b"image")
    if term == "file:/image":
        term = f"file:/{image}"
    monkeypatch.setattr(app, "_layout_path_from_term", lambda _term: str(image))
    window.is_xcb = True
    for name in ("ImageScanner", "ImageViewer"):
        monkeypatch.setattr(
            app, name, lambda *_args, **_kwargs: pytest.fail("started at exit"))
    monkeypatch.setattr(window, "restore_layout",
                        lambda _path: pytest.fail("layout restored at exit"))

    # process_term processes the events pending before it starts the scan.
    QTimer.singleShot(0, window.perform_shutdown)
    assert not window.process_term(term)
    assert window._is_shutting_down

    # Nor is one started by what is still delivered afterwards.
    assert not window.process_term(term)
    window.start_scan([str(tmp_path)])


def test_shutdown_closes_the_databases_when_threads_end(window, monkeypatch):
    from bagheeraview.core import utils
    monkeypatch.setattr(utils, "_forced_exit", False)
    window.perform_shutdown()
    assert not utils.forced_exit_requested()
    assert window.cache._lmdb_env is None


def test_stale_ignored_pairs_are_deleted_without_asking(
        window, tmp_path, monkeypatch):
    kept, deleted, _offline = _library(tmp_path)
    cache = window.duplicate_cache
    for index, path in enumerate((kept, deleted)):
        cache.add_hash_for_path(path, f"{index:016x}", os.path.getmtime(path))
    assert cache.mark_as_exception(kept, deleted, True, similarity=91)
    os.remove(deleted)
    asked = []
    monkeypatch.setattr(app.QMessageBox, "exec", asked.append)
    window.hashes_maintenance()
    _wait_until(lambda: window.hashes_maintenance_worker is None)

    assert not asked
    assert cache.stored_pairs()[1] == {}
    # The hash and the pair.
    assert window.status_lbl.text() == "Removed 2 stale entries."


@pytest.mark.parametrize("accept", [True, False])
def test_ignored_pairs_no_longer_detected_are_deleted_only_if_confirmed(
        window, tmp_path, monkeypatch, accept):
    from PIL import Image, ImageOps

    photos = tmp_path / "similar"
    photos.mkdir()
    image = Image.linear_gradient("L").convert("RGB").resize((128, 96))
    first, second = str(photos / "first.png"), str(photos / "second.png")
    image.save(first)
    ImageOps.flip(image).save(second)
    cache = window.duplicate_cache
    # Stored as 100 % before the pixels were compared.
    assert cache.mark_as_exception(first, second, True, similarity=100)
    monkeypatch.setitem(app.APP_CONFIG, "duplicate_threshold", 90)
    monkeypatch.setitem(app.APP_CONFIG, "duplicate_ai_enabled", False)
    asked = []

    def answer(box):
        asked.append(box.text())
        name = "Delete" if accept else "Keep"
        next(b for b in box.buttons() if b.text() == name).click()

    monkeypatch.setattr(app.QMessageBox, "exec", answer)
    window.hashes_maintenance()
    _wait_until(lambda: window.hashes_maintenance_worker is None)

    assert asked == ["1 ignored pair would no longer be detected as duplicate."]
    assert len(cache.stored_pairs()[1]) == (0 if accept else 1)
