"""What the watcher tells of each change, and what the window does with it."""
import os
import time

import pytest
from PySide6.QtWidgets import QApplication

from bagheeraview.core import app, filesystemwatcher, imagescanner, metadatamanager
from bagheeraview.core.constants import PATH_ROLE, TAGS_ROLE
from bagheeraview.core.metadatamanager import MetadataResult

pytestmark = pytest.mark.skipif(
    not filesystemwatcher.HAVE_WATCHDOG, reason="watchdog is not installed")


def _wait(condition, seconds=5):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        QApplication.processEvents()
        time.sleep(0.01)


@pytest.fixture
def watched(tmp_path):
    """Record the signals of a watcher of a folder with two images."""
    QApplication.instance() or QApplication([])
    for name in ("a.jpg", "b.jpg"):
        (tmp_path / name).write_bytes(b"image")
    watcher = filesystemwatcher.FileSystemWatcher()
    watcher._debounce_interval = 100
    events = []
    for signal in ("file_created", "file_deleted", "file_modified",
                   "file_attributes_changed", "file_moved",
                   "directory_modified"):
        getattr(watcher, signal).connect(
            lambda path, *_rest, name=signal: events.append(
                (name, os.path.basename(path))))
    watcher.add_path(str(tmp_path), recursive=False)
    watcher.wait_for_jobs()
    yield tmp_path, events
    watcher.stop()
    watcher.deleteLater()


def test_reading_an_image_sends_nothing(watched):
    folder, events = watched
    (folder / "a.jpg").read_bytes()
    os.utime(folder / "b.jpg")  # Something to wait for.
    _wait(lambda: events)
    assert events == [("file_attributes_changed", "b.jpg")]


def test_attributes_and_content_have_their_own_signal(watched):
    folder, events = watched
    os.chmod(folder / "a.jpg", 0o600)
    (folder / "b.jpg").write_bytes(b"other image")
    _wait(lambda: len(events) == 2)
    assert sorted(events) == [("file_attributes_changed", "a.jpg"),
                              ("file_modified", "b.jpg")]


def test_other_files_do_not_refresh_the_folder(watched):
    folder, events = watched
    (folder / "notes.xmp").write_text("x")
    os.remove(folder / "notes.xmp")
    os.remove(folder / "a.jpg")
    (folder / "album").mkdir()
    _wait(lambda: len(events) == 2)
    time.sleep(0.15)
    QApplication.processEvents()
    assert events == [("file_deleted", "a.jpg"),
                      ("directory_modified", "album")]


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
    win = app.MainWindow(imagescanner.ThumbnailCache(), [],
                         imagescanner.ThreadPoolManager(), None)
    win._is_loading = True  # No thumbnails are generated.
    folder = tmp_path / "photos"
    folder.mkdir()
    for name in ("a.jpg", "b.jpg"):
        path = folder / name
        path.write_bytes(b"image")
        stat = path.stat()
        win._known_paths.add(str(path))
        win.found_items_data.append(
            (str(path), None, stat.st_mtime, [], 0, stat.st_ino, stat.st_dev))
    win.rebuild_view(full_reset=True)
    win.calls = []
    for name in ("_queue_thumbnail_refresh", "refresh_content"):
        monkeypatch.setattr(win, name, lambda *args, name=name:
                            win.calls.append((name, *args)))
    monkeypatch.setattr(win.cache, "invalidate_path",
                        lambda path: win.calls.append(("invalidate", path)))
    try:
        yield win, str(folder / "a.jpg"), str(folder / "b.jpg")
    finally:
        win._is_loading = False
        win.perform_shutdown()
        win.deleteLater()
        qapp.processEvents()


def test_new_tags_keep_the_thumbnail(window, monkeypatch):
    win, path, _other = window
    monkeypatch.setattr(app, "load_common_metadata",
                        lambda _path: MetadataResult(["cat"], 8))
    win.on_fs_file_attributes_changed(path)
    win._process_pending_fs_modified()
    assert win.calls == []
    assert win.found_items_data[0][3:5] == (["cat"], 8)
    item = next(item for item in map(win.thumbnail_model.item, range(2))
                if item.data(PATH_ROLE) == path)
    assert item.data(TAGS_ROLE) == ["cat"]
    assert "cat" in item.toolTip()


def test_a_new_date_updates_the_thumbnail(window):
    win, path, _other = window
    os.utime(path, (5, 5))
    win.on_fs_file_attributes_changed(path)
    win._process_pending_fs_modified()
    assert win.calls == [("invalidate", path),
                         ("_queue_thumbnail_refresh", [path])]


def test_an_image_replaced_by_another_file_is_updated(window):
    """Many programs save to a temporary file and rename it."""
    win, path, other = window
    win.on_fs_file_moved(path + ".tmp", path)
    win._process_pending_fs_modified()
    assert ("_queue_thumbnail_refresh", [path]) in win.calls

    # The same with the name of an image, already in the window.
    os.replace(other, path)
    win.on_fs_file_moved(other, path)
    win._process_pending_fs_deletes()
    win._process_pending_fs_modified()
    assert [item[0] for item in win.found_items_data] == [path]
    assert win.thumbnail_model.rowCount() == 1
