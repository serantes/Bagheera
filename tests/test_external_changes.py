"""What the watcher tells of each change, and what the window does with it."""
import os
import time
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from bagheeraview.core import app, filesystemwatcher, imagescanner, metadatamanager
from bagheeraview.core.constants import APP_CONFIG, PATH_ROLE, TAGS_ROLE
from bagheeraview.core.imagescanner import is_scanned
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


@pytest.mark.parametrize("level", [0, 1, 3])
@pytest.mark.parametrize("hidden_folders", [False, True])
@pytest.mark.parametrize("hidden_files", [False, True])
def test_is_scanned_follows_the_rules_of_the_scan(
        tmp_path, monkeypatch, level, hidden_folders, hidden_files):
    monkeypatch.setitem(APP_CONFIG, "scan_hidden_dirs", hidden_folders)
    monkeypatch.setitem(APP_CONFIG, "scan_hidden_files", hidden_files)
    # The scanned folder is hidden, and so is one with a similar name.
    root = tmp_path / ".photos"
    images = []
    for folder in ("", "one", "one/two", "one/two/three", "one/two/three/four",
                   ".trash", "one/.trash", ".trash/files"):
        for name in ("a.jpg", ".b.jpg"):
            path = root / folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
            images.append(str(path))
    outside = [str(tmp_path / ".photos2" / "a.jpg"), str(tmp_path / "a.jpg")]
    cache = SimpleNamespace(get_directory_cache=lambda _path: (0, []),
                            set_directory_cache=lambda *_args: None)
    scanner = imagescanner.ImageScanner(
        cache, [str(root)], scan_max_level=level)

    scanner._scan_directory(root, 0)

    assert sorted(scanner.all_files) == sorted(
        path for path in images + outside
        if is_scanned(path, [str(tmp_path / "other"), str(root)], level))


def _shown(win):
    """Return the names of the images of the window, once it is up to date."""
    win._process_fs_created_batch()
    win._process_pending_fs_deletes()
    win._process_pending_fs_modified()
    paths = [item[0] for item in win.found_items_data]
    assert win._known_paths == set(paths)
    assert win.thumbnail_model.rowCount() == len(paths)
    return sorted(map(os.path.basename, paths))


def _scan_levels(win, folder, levels):
    win._scanned_folders = [folder]
    win._scanned_levels = levels


@pytest.mark.parametrize("folder,levels,shown", [
    ("album", 1, True), ("album", 0, False), (".album", 1, False),
    ("album/deep", 1, False)])
def test_new_images_of_the_folders_that_are_not_read_are_not_shown(
        window, folder, levels, shown):
    """The watched folders are more than those that the scan reads."""
    win, path, _other = window
    _scan_levels(win, os.path.dirname(path), levels)
    new_path = os.path.join(os.path.dirname(path), folder, "new.jpg")
    os.makedirs(os.path.dirname(new_path))
    with open(new_path, "wb") as file:
        file.write(b"new")

    win.on_fs_file_created(new_path)

    assert _shown(win) == ["a.jpg", "b.jpg"] + ["new.jpg"] * shown


@pytest.mark.parametrize("folder,trashed", [
    (".Trash-1000/files", True), (".Trash/1000/files", True),
    (".hidden", False), ("album/deep", False)])
def test_an_image_moved_to_a_folder_that_is_not_read_is_no_longer_shown(
        window, monkeypatch, folder, trashed):
    win, path, _other = window
    moves = []
    monkeypatch.setattr(app, "relocate_face_sources", moves.append)
    _scan_levels(win, os.path.dirname(path), 1)
    new_path = os.path.join(os.path.dirname(path), folder, "a.jpg")
    os.makedirs(os.path.dirname(new_path))
    os.rename(path, new_path)

    win.on_fs_file_moved(path, new_path)

    assert _shown(win) == ["b.jpg"]
    # Its data does not follow it to the trash, where it is restored from.
    assert moves == ([] if trashed else [{path: new_path}])

    os.rename(new_path, path)
    win.on_fs_file_moved(new_path, path)
    assert _shown(win) == ["a.jpg", "b.jpg"]


def _expire(win, path):
    """End the time in which the events of a changed file are ignored."""
    assert win.calls == []
    assert _shown(win) == ["a.jpg", "b.jpg"]
    win._expire_app_modified_path(path)


def test_own_changes_are_not_handled_again(window):
    win, path, _other = window
    win._mark_path_as_app_modified(path)
    win.on_fs_file_attributes_changed(path)
    win.on_fs_file_modified(path)

    _expire(win, path)

    assert win.calls == []
    assert win._ignored_fs_events == {}
    assert _shown(win) == ["a.jpg", "b.jpg"]


def test_an_image_deleted_by_others_after_changing_it_here(window):
    win, path, _other = window
    win._mark_path_as_app_modified(path)
    os.remove(path)
    win.on_fs_file_deleted(path)

    _expire(win, path)

    assert _shown(win) == ["b.jpg"]


def test_an_image_written_by_others_after_changing_it_here(window):
    win, path, _other = window
    win._mark_path_as_app_modified(path)
    os.utime(path, (5, 5))
    win.on_fs_file_modified(path)

    _expire(win, path)

    assert _shown(win) == ["a.jpg", "b.jpg"]
    assert win.calls == [("invalidate", path),
                         ("_queue_thumbnail_refresh", [path])]
    assert win.found_items_data[0][2] == 5


def test_an_image_tagged_by_others_after_changing_it_here(window, monkeypatch):
    win, path, _other = window
    win._mark_path_as_app_modified(path)
    monkeypatch.setattr(app, "load_common_metadata",
                        lambda _path: MetadataResult(["cat"], 8))
    win.on_fs_file_attributes_changed(path)

    _expire(win, path)

    assert win.found_items_data[0][3:5] == (["cat"], 8)


def test_an_image_renamed_by_others_after_changing_it_here(window):
    win, path, _other = window
    _scan_levels(win, os.path.dirname(path), 0)
    win._mark_path_as_app_modified(path)
    new_path = os.path.join(os.path.dirname(path), "c.jpg")
    os.rename(path, new_path)
    win.on_fs_file_moved(path, new_path)

    _expire(win, path)

    assert _shown(win) == ["b.jpg", "c.jpg"]


def test_an_image_created_by_others_with_the_name_of_one_deleted_here(window):
    win, path, _other = window
    folder = os.path.dirname(path)
    _scan_levels(win, folder, 0)
    deleted = os.path.join(folder, "c.jpg")
    win._mark_path_as_app_modified(deleted)
    with open(deleted, "wb") as file:
        file.write(b"new")
    win.on_fs_file_created(deleted)

    _expire(win, deleted)

    assert _shown(win) == ["a.jpg", "b.jpg", "c.jpg"]


def test_the_ignored_events_are_dropped_when_closing(window, monkeypatch):
    win, path, _other = window
    win._mark_path_as_app_modified(path)
    os.remove(path)
    win.on_fs_file_deleted(path)

    with monkeypatch.context() as patch:
        patch.setattr(win, "_is_shutting_down", True, raising=False)
        win._expire_app_modified_path(path)

    assert win._pending_fs_deletes == set()


def test_a_folder_deleted_by_others_reloads_the_window(window):
    """Even just after changing one of the images of the folder."""
    win, path, _other = window
    win._is_loading = False
    win._mark_path_as_app_modified(path)

    win.on_fs_directory_modified(os.path.dirname(path))

    assert win._fs_dir_refresh_timer.isActive()
    win._fs_dir_refresh_timer.stop()


@pytest.mark.parametrize("level", [0, 1])
def test_the_changes_of_a_folder_opened_by_a_link_are_followed(
        window, tmp_path, monkeypatch, level):
    """At level 0 the scan gives the real paths of the images."""
    win, path, _other = window
    link = tmp_path / "link"
    link.symlink_to(os.path.dirname(path))
    monkeypatch.setitem(APP_CONFIG, "scan_max_level", level)
    watched = []
    monkeypatch.setattr(win.fs_watcher, "add_path",
                        lambda path, recursive: watched.append((path, recursive)))
    scanners = []

    class Scanner(imagescanner.ImageScanner):
        def start(self):
            scanners.append(self)

    monkeypatch.setattr(app, "ImageScanner", Scanner)

    win.start_scan([str(link)])

    if level == 0:
        scanners[0]._scan_navigation_directory()
    else:
        scanners[0].scan_files()
    folder = str(link) if level else os.path.dirname(path)
    assert watched == [(folder, bool(level))]
    assert f"{folder}/a.jpg" in scanners[0].all_files
    assert app._is_in_view(win, f"{folder}/new.jpg")
    assert app._is_in_view(win, f"{folder}/album/new.jpg") == bool(level)
