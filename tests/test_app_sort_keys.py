"""The flat view sorts by keys stored in the rows, compared by Qt itself.

A lessThan written in Python took 2.7 s to sort 10,000 rows, and every
filter change sorted them again. The rows keep a name key and a date key;
the navigation rows get keys that keep them first in both orders.
"""
import os

import pytest
from PySide6.QtWidgets import QApplication

from bagheeraview.core import app, filesystemwatcher, imagescanner, metadatamanager
from bagheeraview.core.constants import (
    DATE_SORT_ROLE, ITEM_TYPE_ROLE, NAME_SORT_ROLE, PATH_ROLE,
)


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
    try:
        yield win
    finally:
        win.perform_shutdown()
        win.deleteLater()
        qapp.processEvents()


def _shown_paths(window):
    """Return the paths of the rows of the view, in order."""
    proxy = window.proxy_model
    return [proxy.index(row, 0).data(PATH_ROLE)
            for row in range(proxy.rowCount())]


def _show(window, root, images, folders=()):
    """Show some images and navigation folders in the flat view."""
    window._directory_navigation_root = str(root)
    window._directory_navigation_paths = [str(root / name) for name in folders]
    window.found_items_data = [
        (str(root / name), None, mtime, [], 0, None, None)
        for name, mtime in images]
    window.view_mode_combo.setCurrentIndex(
        window.view_mode_combo.findData("flat"))
    window.rebuild_view(full_reset=True)


@pytest.mark.parametrize(("mode", "expected"), [
    ("name_asc", ["a.jpg", "B.jpg", "c.jpg"]),
    ("name_desc", ["c.jpg", "B.jpg", "a.jpg"]),
    ("date_asc", ["c.jpg", "a.jpg", "B.jpg"]),
    ("date_desc", ["B.jpg", "a.jpg", "c.jpg"]),
])
def test_flat_view_sorts_images_after_the_navigation_rows(
        window, tmp_path, mode, expected):
    (tmp_path / "sub").mkdir()
    window.sort_combo.blockSignals(True)
    window.sort_combo.setCurrentIndex(window.sort_combo.findData(mode))
    window.sort_combo.blockSignals(False)

    _show(window, tmp_path, [("B.jpg", 300), ("a.jpg", 200), ("c.jpg", 100)],
          folders=["sub"])

    proxy = window.proxy_model
    types = [proxy.index(row, 0).data(ITEM_TYPE_ROLE)
             for row in range(proxy.rowCount())]
    assert types == ["parent_directory", "directory", "thumbnail",
                     "thumbnail", "thumbnail"]
    assert _shown_paths(window)[2:] == [str(tmp_path / name)
                                        for name in expected]


def test_thumbnail_rows_carry_their_sort_keys(window, tmp_path):
    _show(window, tmp_path, [("Photo.JPG", 123.5), ("none.jpg", None)])

    rows = {window.thumbnail_model.item(row).data(PATH_ROLE):
            window.thumbnail_model.item(row)
            for row in range(window.thumbnail_model.rowCount())}
    photo = rows[str(tmp_path / "Photo.JPG")]
    assert photo.data(NAME_SORT_ROLE) == "photo.jpg"
    assert photo.data(DATE_SORT_ROLE) == 123.5
    # Like the old lessThan, a missing date sorts as 0.
    assert rows[str(tmp_path / "none.jpg")].data(DATE_SORT_ROLE) == 0.0


def test_a_renamed_image_moves_to_its_new_place(window, tmp_path, monkeypatch):
    monkeypatch.setattr(app, "relocate_face_sources", lambda moves: None)
    _show(window, tmp_path, [("a.jpg", 1), ("b.jpg", 2), ("c.jpg", 3)])
    old, new = str(tmp_path / "a.jpg"), str(tmp_path / "d.jpg")

    window.propagate_rename(old, new)
    window.apply_filters()

    paths = [path for path in _shown_paths(window)
             if os.path.dirname(path) == str(tmp_path)]
    assert paths == [str(tmp_path / name)
                     for name in ("b.jpg", "c.jpg", "d.jpg")]
