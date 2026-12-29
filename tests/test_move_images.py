"""«Move to...» leaves the main window as if its folder were loaded again."""
import os

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from bagheeraview.core import app, filesystemwatcher, imagescanner, metadatamanager
from bagheeraview.core.constants import PATH_ROLE


@pytest.fixture
def window(tmp_path, monkeypatch):
    """The main window with a.jpg, b.jpg and album/c.jpg."""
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
    for name in ("a.jpg", "b.jpg", "album/c.jpg"):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)
        _show(win, path)
    win._scanned_folders = [str(folder)]
    win._scanned_levels = 1
    win.rebuild_view(full_reset=True)
    messages = []
    monkeypatch.setattr(QMessageBox, "critical",
                        lambda *args: messages.append(args[-1]))
    try:
        yield win
        assert messages == []
    finally:
        win._is_loading = False
        win.perform_shutdown()
        win.deleteLater()
        qapp.processEvents()


@pytest.fixture
def move(window, tmp_path, monkeypatch):
    """Move an image of the folder to another folder."""
    def run(name, folder, overwrite=None):
        source = tmp_path / "photos" / name
        monkeypatch.setattr(
            window, "get_selected_paths", lambda: [str(source)])
        monkeypatch.setattr(app.QFileDialog, "getExistingDirectory",
                            lambda *_args: str(tmp_path / "photos" / folder))
        asked = []
        monkeypatch.setattr(
            QMessageBox, "question",
            lambda *args: asked.append(args[2]) or overwrite)
        window.move_current_image()
        assert len(asked) == (overwrite is not None)

    return run


def _show(win, path):
    info = path.stat()
    win._known_paths.add(str(path))
    win.found_items_data.append(
        (str(path), None, info.st_mtime, [], 0, info.st_ino, info.st_dev))


def _shown(win, tmp_path):
    """The images of the window, in every place that lists them."""
    folder = str(tmp_path / "photos")
    data = sorted(os.path.relpath(item[0], folder)
                  for item in win.found_items_data)
    model = win.thumbnail_model
    rows = sorted(os.path.relpath(model.item(row).data(PATH_ROLE), folder)
                  for row in range(model.rowCount()))
    assert rows == data
    assert win._known_paths == {os.path.join(folder, name) for name in data}
    for item in win.found_items_data:
        info = os.stat(item[0])
        assert item[5:7] == (info.st_ino, info.st_dev)
    return data


def test_move_to_another_folder_of_the_view(window, move, tmp_path):
    move("a.jpg", "album")
    assert _shown(window, tmp_path) == ["album/a.jpg", "album/c.jpg", "b.jpg"]


@pytest.mark.parametrize("folder,left", [
    ("album", ["album/a.jpg", "album/c.jpg", "b.jpg"]),
    ("../unified", ["album/c.jpg", "b.jpg"])])
def test_the_open_viewers_follow_an_image_moved_inside_the_view(
        window, move, tmp_path, folder, left):
    photos = tmp_path / "photos"
    (photos / folder).mkdir(exist_ok=True)
    viewer = window.open_viewer_for_paths(
        [str(photos / name) for name in ("a.jpg", "b.jpg", "album/c.jpg")], 1)
    move("a.jpg", folder)
    assert sorted(viewer.controller.image_list) == [
        str(photos / name) for name in left]
    assert viewer.controller.get_current_path() == str(photos / "b.jpg")
    viewer.close()


@pytest.mark.parametrize("folder,levels", [
    ("../unified", 1), (".hidden", 1), ("album/deep", 1), ("album", 0)])
def test_move_out_of_the_view(
        window, move, tmp_path, monkeypatch, folder, levels):
    renamed = []
    monkeypatch.setattr(app, "_notify_region_browser",
                        lambda _win, *args: renamed.append(args))
    window._scanned_levels = levels
    target = tmp_path / "photos" / folder
    target.mkdir(parents=True, exist_ok=True)

    move("a.jpg", folder)

    assert (target / "a.jpg").read_text() == "a.jpg"
    assert _shown(window, tmp_path) == ["album/c.jpg", "b.jpg"]
    # The views by people, objects... may show it from any folder.
    assert ("notify_rename", str(tmp_path / "photos" / "a.jpg"),
            str(target / "a.jpg")) in renamed


def test_move_over_an_image_of_the_view(window, move, tmp_path, monkeypatch):
    replaced = tmp_path / "photos" / "album" / "a.jpg"
    replaced.write_text("replaced")
    _show(window, replaced)
    window.rebuild_view(full_reset=True)
    forgotten = []
    forget = window._forget_path
    monkeypatch.setattr(
        window, "_forget_path",
        lambda path, names: forgotten.append(path) or forget(path, names))

    move("a.jpg", "album", overwrite=QMessageBox.No)

    assert forgotten == []
    assert _shown(window, tmp_path) == [
        "a.jpg", "album/a.jpg", "album/c.jpg", "b.jpg"]

    move("a.jpg", "album", overwrite=QMessageBox.Yes)

    assert forgotten == [str(replaced)]
    assert replaced.read_text() == "a.jpg"
    assert _shown(window, tmp_path) == ["album/a.jpg", "album/c.jpg", "b.jpg"]


def test_move_to_its_own_folder(window, move, tmp_path):
    move("a.jpg", ".")
    assert (tmp_path / "photos" / "a.jpg").read_text() == "a.jpg"
    assert _shown(window, tmp_path) == ["a.jpg", "album/c.jpg", "b.jpg"]


def test_a_link_is_not_moved_over_its_image(window, move, tmp_path):
    """The image would be lost."""
    photos = tmp_path / "photos"
    (photos / "c.jpg").symlink_to(photos / "album" / "c.jpg")
    move("c.jpg", "album")
    assert (photos / "album" / "c.jpg").read_text() == "album/c.jpg"
    assert (photos / "c.jpg").is_symlink()
