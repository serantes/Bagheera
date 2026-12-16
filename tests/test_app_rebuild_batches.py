"""Grouped rebuilds insert and remove contiguous model rows in blocks."""
import pytest
from PySide6.QtWidgets import QApplication

from bagheeraview.core import app, filesystemwatcher, imagescanner, metadatamanager
from bagheeraview.core.constants import GROUP_NAME_ROLE, ITEM_TYPE_ROLE, PATH_ROLE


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


def _items(folder, count):
    return [(f"/photos/{folder}/{index}.jpg", None, 1000.0 + index, [], 0,
             index + 1, 1) for index in range(count)]


def _model_rows(win):
    rows = []
    for row in range(win.thumbnail_model.rowCount()):
        item = win.thumbnail_model.item(row)
        if item.data(ITEM_TYPE_ROLE) == "header":
            rows.append(("H", item.data(GROUP_NAME_ROLE)))
        else:
            rows.append(item.data(PATH_ROLE))
    return rows


def test_grouped_rebuild_inserts_and_removes_blocks(window, monkeypatch):
    window.view_mode_combo.setCurrentIndex(1)  # group by folder
    window.found_items_data = _items("a", 3) + _items("c", 2)
    window.rebuild_view(full_reset=True)
    assert _model_rows(window)[0] == ("H", "/photos/a")

    inserted, removed = [], []
    model = window.thumbnail_model
    model.rowsInserted.connect(
        lambda _parent, first, last: inserted.append(last - first + 1))
    model.rowsRemoved.connect(
        lambda _parent, first, last: removed.append(last - first + 1))

    # Folder "a" disappears and folder "b" appears before "c".
    window.found_items_data = _items("b", 4) + _items("c", 2)
    window.rebuild_view()

    assert _model_rows(window) == (
        [("H", "/photos/b")] + [item[0] for item in _items("b", 4)] +
        [("H", "/photos/c")] + [item[0] for item in _items("c", 2)])
    assert removed == [4]   # header + 3 thumbnails of "a", in one call
    assert inserted == [5]  # header + 4 thumbnails of "b", in one call
    for row, entry in enumerate(_model_rows(window)):
        if isinstance(entry, str):
            index = window._path_to_model_index[entry]
            assert index.isValid() and index.row() == row
    assert not any(path.startswith("/photos/a/")
                   for path in window._path_to_model_index)


def test_flat_rebuild_and_incremental_add_insert_in_one_block(window):
    window.found_items_data = _items("a", 5)
    inserted = []
    window.thumbnail_model.rowsInserted.connect(
        lambda _parent, first, last: inserted.append((first, last)))
    window.rebuild_view(full_reset=True)
    assert inserted[0] == (0, 4)

    inserted.clear()
    window.found_items_data += _items("b", 3)
    window._incremental_add_to_model(_items("b", 3))
    assert inserted == [(5, 7)]
    for path in (item[0] for item in window.found_items_data):
        index = window._path_to_model_index[path]
        assert window.thumbnail_model.data(
            app._model_index(index), PATH_ROLE) == path


def test_flat_rebuild_adds_only_the_images_still_queued(window):
    """The end of a scan does not create again the rows it already has."""
    window.found_items_data = _items("a", 5)
    window.rebuild_view(full_reset=True)
    first = window.thumbnail_model.item(0)
    inserted = []
    window.thumbnail_model.rowsInserted.connect(
        lambda _parent, first, last: inserted.append((first, last)))

    window.collect_found_images(_items("b", 3))
    assert len(window._model_update_queue) == 3
    window.rebuild_view()

    assert inserted == [(5, 7)]
    assert window.thumbnail_model.item(0) is first
    assert not window._model_update_queue
    assert sorted(_model_rows(window)) == sorted(
        item[0] for item in window.found_items_data)


def test_large_folders_are_added_in_large_insertions(window, monkeypatch):
    monkeypatch.setattr(app, "MODEL_UPDATE_MANY_ROWS", 150)
    window.found_items_data = _items("a", 1)
    window.rebuild_view(full_reset=True)
    inserted = []
    window.thumbnail_model.rowsInserted.connect(
        lambda _parent, first, last: inserted.append(last - first + 1))
    window.collect_found_images(_items("b", 600))
    while window._model_update_queue:
        window._process_model_update_queue()
    assert inserted == [100, 100, 400]
    assert window._model_update_timer.interval() == 250
