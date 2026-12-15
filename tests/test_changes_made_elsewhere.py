"""What other windows and programs change in an image open in the viewer.

The viewer keeps the pixels, the tags, the rating and the regions that the
image had when it was loaded. Saving one of them must not bring back the old
value of the others, and what changed has to be shown.
"""
import os
import shutil
from types import SimpleNamespace

import pytest
from PIL import Image
from PySide6.QtCore import QObject, QPersistentModelIndex
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

from bagheeraview.core import app as app_module
from bagheeraview.core import imagecontroller, regionbrowser
from bagheeraview.core.app import MainWindow
from bagheeraview.core.constants import (
    RATING_ROLE, RATING_XATTR_NAME, TAGS_ROLE, XATTR_NAME)
from bagheeraview.core.imagecontroller import ImageController
from bagheeraview.core.imageviewer import ImageViewer
from bagheeraview.core.regionutils import regions_from_dicts
from bagheeraview.core.xmpmanager import XmpManager

pytest.importorskip("exiv2")


def region(name, x, y=0.2, size=0.1):
    return {"name": name, "x": x, "y": y, "w": size, "h": size, "type": "Face"}


def set_tags(path, *tags):
    os.setxattr(path, XATTR_NAME, ",".join(tags).encode())


def tags_of(path):
    return os.getxattr(path, XATTR_NAME).decode().split(",")


def names_of(path):
    return sorted(data["name"] for data in XmpManager.load_regions(path))


def replace_image(path, size, keep_date=False):
    """Change the pixels of a file, as another program or a rotation does."""
    before = os.stat(path)
    temporary = path + ".new.jpg"
    Image.new("RGB", size, "green").save(temporary)
    if keep_date:
        os.utime(temporary, ns=(before.st_atime_ns, before.st_mtime_ns))
    os.replace(temporary, path)


@pytest.fixture
def paths(tmp_path):
    QApplication.instance() or QApplication([])
    paths = []
    for name in ("a.jpg", "b.jpg", "c.jpg", "d.jpg"):
        path = str(tmp_path / name)
        Image.new("RGB", (60, 40), "red").save(path)
        os.utime(path, (1_700_000_000, 1_700_000_000))
        paths.append(path)
    return paths


@pytest.fixture
def controller(paths, monkeypatch):
    # Nothing is loaded ahead: each test says what the controller has.
    monkeypatch.setattr(ImageController, "_trigger_preload", lambda self: None)
    controller = ImageController(list(paths), 0)
    yield controller
    controller.cleanup()


def test_tags_saved_elsewhere_are_kept(controller, paths):
    set_tags(paths[0], "Family")
    controller.load_image()
    set_tags(paths[0], "Family", "Trip")  # The tag editor, Dolphin...

    changes = []
    controller.metadata_changed.connect(
        lambda path, data: changes.append((path, data["tags"])))
    controller.toggle_tag("Beach", True)
    assert tags_of(paths[0]) == ["Beach", "Family", "Trip"]
    controller.toggle_tag("Family", False)
    assert tags_of(paths[0]) == ["Beach", "Trip"]
    assert changes == [(paths[0], ["Beach", "Family", "Trip"]),
                       (paths[0], ["Beach", "Trip"])]


def test_quick_tags_never_take_unreadable_tags_for_none(
        controller, paths, monkeypatch):
    set_tags(paths[0], "Family")
    controller.load_image()

    def fail(path, name):
        raise OSError("read error")

    monkeypatch.setattr(
        imagecontroller.XattrManager, "read_attribute", staticmethod(fail))
    with pytest.raises(OSError):
        controller.toggle_tag("Beach", True)
    assert tags_of(paths[0]) == ["Family"]


def test_region_renamed_elsewhere_keeps_its_new_name(controller, paths):
    XmpManager.save_regions(paths[0], [region("Ana", .2), region("Eva", .5)])
    set_tags(paths[0], "Person/Ana", "Person/Eva")
    controller.load_image()

    ana = regions_from_dicts(XmpManager.load_regions(paths[0]))[0]
    regionbrowser.apply_region_rename(
        paths[0], ana, "Person/Ana", "Person/Luis")
    controller.add_region("Person/Juan", .8, .8, .1, .1)

    assert names_of(paths[0]) == ["Eva", "Juan", "Luis"]
    assert [data["name"].rsplit("/", 1)[-1]
            for data in controller.regions] == ["Luis", "Eva", "Juan"]


def test_regions_removed_and_added_elsewhere(controller, paths):
    XmpManager.save_regions(paths[0], [region("Ana", .2), region("Eva", .5)])
    controller.load_image()

    XmpManager.save_regions(paths[0], [region("Eva", .5), region("Luis", .8)])
    controller.remove_region(controller.regions[1])  # Eva
    assert names_of(paths[0]) == ["Luis"]


def test_region_moved_here_wins(controller, paths):
    """The area edited with the mouse is kept, whatever the file has."""
    XmpManager.save_regions(paths[0], [region("Ana", .2), region("Eva", .5)])
    controller.load_image()
    controller.regions[0]["x"] = .3
    XmpManager.save_regions(paths[0], [region("Ana", .2), region("Eve", .5)])
    controller.save_regions()
    assert sorted((data["name"], data["x"])
                  for data in XmpManager.load_regions(paths[0])) == [
                      ("Ana", .3), ("Eve", .5)]


def test_unsaved_regions_are_not_lost_by_a_refresh(controller, paths):
    XmpManager.save_regions(paths[0], [region("Ana", .2)])
    controller.load_image()
    detected = region("", .8)
    controller.regions.append(detected)
    XmpManager.save_regions(paths[0], [region("Ana", .2), region("Luis", .5)])
    assert controller.refresh_metadata(regions=True)
    assert [data["name"] for data in controller.regions] == ["Ana", "", "Luis"]

    # Rejecting the detected one only takes out that one.
    controller.discard_region(detected)
    controller.save_regions()
    assert names_of(paths[0]) == ["Ana", "Luis"]


def test_stepping_back_reads_the_tags_and_the_regions_again(controller, paths):
    XmpManager.save_regions(paths[0], [region("Ana", .2)])
    controller.load_image()
    controller.index = 1
    controller.load_image()

    XmpManager.save_regions(paths[0], [region("Luis", .2)])
    set_tags(paths[0], "Person/Luis")
    os.setxattr(paths[0], RATING_XATTR_NAME, b"8")
    controller.index = 0
    controller.load_image()
    assert controller.regions[0]["name"] == "Person/Luis"
    assert controller._current_tags == ["Person/Luis"]
    assert controller._current_rating == 8


@pytest.mark.parametrize("when", ["shown", "left"])
def test_stepping_back_to_a_changed_image_reads_it_again(
        controller, paths, when):
    controller.load_image()
    if when == "shown":
        replace_image(paths[0], (40, 60))
    controller.index = 1
    controller.load_image()
    if when == "left":
        replace_image(paths[0], (40, 60))
    controller.index = 0
    controller.load_image()
    assert controller.pixmap_original.width() == 40


def test_stepping_back_to_an_unchanged_image_is_instant(
        controller, paths, monkeypatch):
    controller.load_image()
    controller.toggle_tag("Beach", True)  # Keeps the modification time.
    controller.index = 1
    controller.load_image()
    monkeypatch.setattr(imagecontroller, "read_image", None)
    controller.index = 0
    assert controller.load_image() == (True, True)


def test_preloaded_image_of_a_rotated_file_is_not_used(controller, paths):
    controller.load_image()
    old = imagecontroller.read_image(paths[1])
    controller._handle_preloaded_image(
        1, paths[1], old, [], 0, [], imagecontroller._ctime(paths[1]))
    replace_image(paths[1], (40, 60), keep_date=True)
    controller.index = 1
    controller.load_image()
    assert controller.pixmap_original.width() == 40


def test_renamed_image_is_still_the_one_loaded(controller, paths, monkeypatch):
    XmpManager.save_regions(paths[0], [region("Ana", .2)])
    controller.load_image()
    renamed = paths[0].replace("a.jpg", "renamed.jpg")
    os.rename(paths[0], renamed)
    assert controller.rename_path(paths[0], renamed)
    assert controller.image_list[0] == renamed

    XmpManager.save_regions(renamed, [region("Luis", .2)])
    controller.add_region("Eva", .8, .8, .1, .1)
    assert names_of(renamed) == ["Eva", "Luis"]
    monkeypatch.setattr(imagecontroller, "read_image", None)
    assert controller.load_image() == (True, False)


# --- The windows ---

@pytest.fixture
def viewer(paths):
    viewer = ImageViewer(None, list(paths), 0)
    viewer.show()
    QTest.qWait(50)
    yield viewer
    viewer.close()
    QTest.qWait(10)


def sizes(viewer):
    return [pane.controller.pixmap_original.size().toTuple()
            for pane in viewer.panes]


def test_every_pane_reloads_a_changed_image(viewer, paths):
    viewer.set_comparison_mode(2)
    QTest.qWait(50)
    replace_image(paths[1], (40, 60), keep_date=True)
    window = SimpleNamespace(viewers=[viewer])
    app_module._reload_viewers_image(window, [paths[1]])
    assert sizes(viewer) == [(60, 40), (40, 60)]


def test_reloading_keeps_the_view_of_an_image_of_the_same_size(viewer, paths):
    controller = viewer.controller
    controller.zoom_factor = 3.0
    controller.rotation = 90
    set_tags(paths[0], "Family")
    replace_image(paths[0], (60, 40))
    set_tags(paths[0], "Family", "Trip")
    viewer.reload_changed_image(paths[0])
    assert (controller.zoom_factor, controller.rotation) == (3.0, 90)
    assert controller._current_tags == ["Family", "Trip"]
    assert controller.pixmap_original.toImage().pixelColor(5, 5).green() > 90

    replace_image(paths[0], (40, 60))
    viewer.reload_changed_image(paths[0])
    assert controller.rotation == 0


def test_moving_a_region_ends_with_its_image(viewer):
    """The edited region is known by its position in the list."""
    viewer.canvas.editing = True
    viewer.canvas.edit_index = 0
    viewer.next_image()
    assert not viewer.canvas.editing


def test_regions_written_by_others_are_shown(viewer, paths):
    XmpManager.save_regions(paths[0], [region("Ana", .2)])
    assert viewer.controller.regions == []
    QTest.qWait(20)  # Told by a queued signal.
    assert [data["name"] for data in viewer.controller.regions] == ["Ana"]


def test_renaming_an_animated_image(viewer, tmp_path, monkeypatch):
    """It ended in an error and the image was not renamed."""
    path = str(tmp_path / "animated.gif")
    Image.new("RGB", (20, 10), "red").save(
        path, save_all=True, append_images=[Image.new("RGB", (20, 10), "blue")],
        duration=40)
    viewer.update_image_list([path])
    viewer.controller.update_list([path], 0)
    viewer.load_and_fit_image()
    assert viewer.movie is not None
    errors = []
    monkeypatch.setattr(QMessageBox, "critical",
                        lambda *args: errors.append(args))
    monkeypatch.setattr(QInputDialog, "getText",
                        lambda *args, **kwargs: ("renamed", True))
    viewer.rename_current_image()
    renamed = str(tmp_path / "renamed.gif")
    assert not errors
    assert os.path.exists(renamed)
    assert viewer.controller.get_current_path() == renamed
    assert viewer.movie.fileName() == renamed
    assert viewer.movie.isValid()


class Window(QObject):
    """The parts of the main window that keep the metadata of the files."""

    def __init__(self, paths, viewers=()):
        super().__init__()
        self.viewers = list(viewers)
        self.thumbnail_model = QStandardItemModel()
        self._path_to_model_index = {}
        self.cached = {}
        self.cache = SimpleNamespace(set_metadata=self._set_metadata)
        self.proxy_model = SimpleNamespace(add_to_cache=lambda *args: None)
        for path in paths:
            item = QStandardItem(path)
            item.setData([], TAGS_ROLE)
            item.setData(0, RATING_ROLE)
            self.thumbnail_model.appendRow(item)
            self._path_to_model_index[path] = QPersistentModelIndex(
                item.index())

    def _set_metadata(self, _dev, _inode, _ctime, tags, rating, path):
        self.cached[path] = (tags, rating)

    def shown(self, path):
        item = self._model_item_of(path)
        return item.data(TAGS_ROLE), item.data(RATING_ROLE)

    _model_item_of = MainWindow._model_item_of
    on_tags_edited = MainWindow.on_tags_edited
    on_rating_edited = MainWindow.on_rating_edited
    update_metadata_for_path = MainWindow.update_metadata_for_path

    def _update_internal_data(self, *args, **kwargs):
        pass

    _refresh_after_metadata_change = _update_internal_data
    _schedule_tag_regroup = _update_internal_data
    update_tag_list = _update_internal_data
    apply_filters = _update_internal_data


@pytest.mark.parametrize("edit", ["tags", "rating", "viewer"])
def test_cached_metadata_never_mixes_old_values(viewer, paths, edit):
    """The entry is as new as the file: an old value would stay for good."""
    path = paths[0]
    window = Window(paths, [viewer])
    set_tags(path, "Family")
    os.setxattr(path, RATING_XATTR_NAME, b"8")
    # The window still shows no tags and no rating.
    if edit == "tags":
        window.on_tags_edited({path: ["Family"]})
    elif edit == "rating":
        window.on_rating_edited([path])
    else:
        window.update_metadata_for_path(path, {"tags": ["Family"], "rating": 0})
    assert window.cached == {path: (["Family"], 8)}
    assert window.shown(path) == (["Family"], 8)
    # The open viewer follows them too.
    assert viewer.controller._current_tags == ["Family"]
    assert viewer.controller._current_rating == 8
    assert viewer.sb_tags_label.text() == "Family"


def test_metadata_of_a_missing_file_comes_from_the_caller(paths):
    window = Window(paths)
    os.unlink(paths[0])
    window.update_metadata_for_path(paths[0], {"tags": ["Old"], "rating": 2})
    assert window.shown(paths[0]) == (["Old"], 2)
    assert window.cached == {}


@pytest.mark.skipif(not shutil.which("exiftool"), reason="needs exiftool")
def test_rotating_a_file_updates_the_viewer_and_its_regions(
        viewer, paths, monkeypatch):
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: pytest.fail(
        str(args[-1])))
    XmpManager.save_regions(paths[0], [region("Ana", .2, .3)])
    window = SimpleNamespace(
        viewers=[viewer], get_current_selected_path=lambda: paths[0],
        _mark_path_as_app_modified=lambda path: None, _path_to_model_index={},
        cache=SimpleNamespace(invalidate_path=lambda path: None,
                              set_thumbnail=lambda *args, **kwargs: None))
    for name in ("_can_modify_image", "_modify_image_safely"):
        setattr(window, name, getattr(MainWindow, name).__get__(window))
    MainWindow.rotate_current_image(window, 90)
    QTest.qWait(20)
    assert sizes(viewer) == [(40, 60)]
    assert [(data["x"], data["y"]) for data in viewer.controller.regions] == [
        (pytest.approx(.7), pytest.approx(.2))]
