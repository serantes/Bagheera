"""Going up a folder selects the folder left."""
import time

import pytest
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bagheeraview.core import app, filesystemwatcher, imagescanner, metadatamanager
from bagheeraview.core.constants import APP_CONFIG, PATH_ROLE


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
    monkeypatch.setitem(APP_CONFIG, "scan_max_level", 0)
    monkeypatch.setattr(app.MainWindow, "save_config", lambda self: None)
    cache = imagescanner.ThumbnailCache()
    win = app.MainWindow(cache, [], imagescanner.ThreadPoolManager(), None)
    try:
        yield win
    finally:
        win.perform_shutdown()
        win.deleteLater()
        qapp.processEvents()


def _open(win, action):
    """Run action, which starts a scan, and wait for the scan to finish."""
    finished = []
    original = win._on_scan_finished
    win._on_scan_finished = lambda *args: (original(*args), finished.append(1))
    try:
        action()
        deadline = time.monotonic() + 10
        while not finished and time.monotonic() < deadline:
            QTest.qWait(10)
        assert finished
    finally:
        del win._on_scan_finished


def _selected(win):
    return [index.data(PATH_ROLE)
            for index in win.thumbnail_view.selectedIndexes()]


@pytest.fixture
def photos(tmp_path):
    root = tmp_path / "photos"
    for name in ("a", "b", "c"):
        (root / name).mkdir(parents=True)
    image = QImage(8, 8, QImage.Format_RGB32)
    image.fill(0)
    assert image.save(str(root / "image.png"))
    return root


def test_going_up_selects_the_folder_left(window, photos):
    _open(window, lambda: window.open_and_search_location(str(photos / "b")))
    assert _selected(window) == []

    _open(window, window.open_parent_folder)

    assert window._directory_navigation_root == str(photos)
    assert str(photos / "image.png") in window._path_to_model_index
    assert _selected(window) == [str(photos / "b")]
    assert window.thumbnail_view.currentIndex().data(PATH_ROLE) == \
        str(photos / "b")


def test_the_selection_of_the_user_is_kept(window, photos):
    _open(window, lambda: window.open_and_search_location(str(photos)))
    window.set_selection(window.proxy_model.index(1, 0))
    selected = _selected(window)
    assert selected == [str(photos / "a")]

    window._select_navigation_folder([str(photos / "b")])

    assert _selected(window) == selected
