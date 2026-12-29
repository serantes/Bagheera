"""The viewers show what other programs do to the images only they have."""
import os
import shutil
import time

import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from bagheeraview.core import filesystemwatcher
from bagheeraview.core.constants import XATTR_NAME
from bagheeraview.core.imageviewer import ImageViewer
from test_external_changes import _wait
from test_viewer_target import current, load, paths, window  # noqa: F401 - fixtures

# The fixtures of the other file are imported, and each test takes them.
# flake8: noqa: F811

pytestmark = pytest.mark.skipif(
    not filesystemwatcher.HAVE_WATCHDOG, reason="watchdog is not installed")


def watch(window):
    """Watch now the folders of the images shown."""
    watcher = window.viewers_watcher
    watcher.update_folders()
    if watcher._watcher is not None:
        watcher._watcher._debounce_interval = 50
        watcher._watcher.wait_for_jobs()
    return watcher


def save(path, width, height=20):
    """Save an image of another size."""
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(0)
    assert image.save(path)


def width(viewer):
    return viewer.controller.pixmap_original.width()


def settle(seconds=.6):
    """Let all the events arrive."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.01)


@pytest.fixture
def others(window, tmp_path, monkeypatch):
    """Two images of another folder, the one the window goes to."""
    # That of the window was created without watchdog.
    monkeypatch.setattr(filesystemwatcher, "HAVE_WATCHDOG", True)
    window.renewed = []
    monkeypatch.setattr(window, "_queue_thumbnail_refresh",
                        lambda paths: window.renewed.extend(paths))
    folder = tmp_path / "others"
    folder.mkdir()
    result = [str(folder / "x.png"), str(folder / "y.png")]
    for number, path in enumerate(result):
        save(path, 50 + number)
    return result


@pytest.fixture
def viewer(window, paths, others):
    """A viewer on the third image; the window has gone to another folder."""
    viewer = window.open_viewer_for_paths(list(paths), 2)
    load(window, others)
    watch(window)
    # The images of the window, and its own.
    assert viewer.controller.image_list == [*others, paths[2]]
    return viewer


@pytest.fixture
def region_viewer(window, paths, others):
    """A viewer on a region of the third image; it keeps its images."""
    viewer = window.open_viewer_for_paths(
        list(paths), 2, [(path, {}) for path in paths], list("abcdef"))
    load(window, others)
    watch(window)
    assert viewer.controller.image_list == paths
    return viewer


# --- The images that only a viewer has ---

def test_a_deleted_image_is_left(viewer, others, paths):
    os.remove(paths[2])
    _wait(lambda: current(viewer) != paths[2])
    assert viewer.controller.image_list == others
    assert width(viewer) == 50 + others.index(current(viewer))


def test_the_deleted_images_of_a_list_are_left(region_viewer, paths):
    viewer = region_viewer
    os.remove(paths[0])
    os.remove(paths[2])
    _wait(lambda: current(viewer) != paths[2])
    left = [paths[1], *paths[3:]]
    assert (current(viewer), viewer.controller.image_list) == (paths[3], left)
    assert [path for path, _region in viewer.region_focus] == left
    assert viewer.region_keys == list("bdef")


def test_the_viewer_is_closed_when_it_has_no_more_images(region_viewer, window, paths):
    shutil.rmtree(os.path.dirname(paths[0]))
    _wait(lambda: not window.viewers)


def test_a_renamed_image_is_followed(viewer, window, others, paths, monkeypatch):
    moved = []
    monkeypatch.setattr(window.cache, "rename_entry",
                        lambda *names: moved.append(names))
    new_path = paths[2].replace("c.png", "zebra.png")
    os.rename(paths[2], new_path)
    _wait(lambda: current(viewer) != paths[2])
    assert viewer.controller.image_list == [*others, new_path]
    assert current(viewer) == new_path
    assert "zebra.png" in viewer.windowTitle()
    assert width(viewer) == 60
    # So are its faces and its duplicates.
    assert moved == [(paths[2], new_path)]
    settle()
    assert viewer.controller.image_list == [*others, new_path]
    assert [item[0] for item in window.found_items_data] == others


def test_an_image_renamed_like_another_one_replaces_it(region_viewer, paths):
    viewer = region_viewer
    save(paths[2], 33)
    os.replace(paths[2], paths[4])
    _wait(lambda: current(viewer) != paths[2])
    assert viewer.controller.image_list == [*paths[:2], *paths[3:]]
    viewer.controller.index = 3
    viewer.load_and_fit_image()
    assert (current(viewer), width(viewer)) == (paths[4], 33)


@pytest.mark.parametrize("name", ("c.png.trashed", "notes.txt"))
def test_an_image_that_is_no_longer_one_is_left(viewer, others, paths, name):
    os.rename(paths[2], os.path.join(os.path.dirname(paths[2]), name))
    _wait(lambda: current(viewer) in others)


def test_an_image_moved_to_the_trash_is_left(viewer, window, others, paths):
    """The folder of the trash may be watched too."""
    trash = os.path.join(os.path.dirname(paths[2]), ".Trash-1000", "files")
    os.makedirs(trash)
    in_trash = os.path.join(trash, "c.png")
    os.rename(paths[2], in_trash)
    window.viewers_watcher.on_fs_file_moved(paths[2], in_trash)
    _wait(lambda: current(viewer) in others)
    assert viewer.controller.image_list == others


def test_an_image_saved_again_is_loaded(viewer, window, paths):
    viewer.controller.zoom_factor = 3
    save(paths[2], 60, 40)
    _wait(lambda: window.renewed)
    assert viewer.controller.zoom_factor == 3  # The size is the same.
    save(paths[2], 33)
    _wait(lambda: width(viewer) == 33)
    # The filmstrip shows its new thumbnail.
    assert set(window.renewed) == {paths[2]}


def test_an_image_saved_with_the_same_date_is_loaded(viewer, paths):
    info = os.stat(paths[2])
    save(paths[2], 33)
    os.utime(paths[2], ns=(info.st_atime_ns, info.st_mtime_ns))
    _wait(lambda: width(viewer) == 33)


def test_an_image_replaced_by_another_file_is_loaded(viewer, others, paths):
    """Many programs save to a temporary file and rename it."""
    save(paths[2] + ".tmp.png", 33)
    os.replace(paths[2] + ".tmp.png", paths[2])
    _wait(lambda: width(viewer) == 33)
    assert current(viewer) == paths[2]

    os.remove(paths[2])
    save(paths[2], 44)
    _wait(lambda: width(viewer) == 44)
    assert viewer.controller.image_list == [*others, paths[2]]


def test_new_tags_are_shown_without_loading_the_image(
        viewer, window, paths, monkeypatch):
    loaded = []
    monkeypatch.setattr(ImageViewer, "load_and_fit_image_for_pane",
                        lambda *args, **_kwargs: loaded.append(args))
    os.setxattr(paths[2], XATTR_NAME, b"Person/Tanaka Ringo")
    _wait(lambda: viewer.controller._current_tags)
    assert viewer.controller._current_tags == ["Person/Tanaka Ringo"]
    settle()
    assert (loaded, window.renewed) == ([], [])


def test_the_new_images_of_the_folder_are_not_added(viewer, window, others, paths):
    save(os.path.join(os.path.dirname(paths[0]), "new.png"), 33)
    settle()
    assert viewer.controller.image_list == [*others, paths[2]]
    assert [item[0] for item in window.found_items_data] == others
    assert window.renewed == []


def test_the_changes_made_before_watching_the_folder(window, others, paths):
    """The folder is watched a moment after showing the image."""
    viewers = [window.open_viewer_for_paths(list(paths), index)
               for index in (1, 2, 3)]
    load(window, others)
    os.remove(paths[1])
    save(paths[2], 33)
    watch(window)
    _wait(lambda: current(viewers[0]) in others and width(viewers[1]) == 33)
    settle()
    assert set(window.renewed) == {paths[2]}


def test_the_panes_of_a_comparison_have_their_own_images(window, others, paths):
    viewer = window.open_viewer_for_paths(list(paths), 2)
    viewer.set_comparison_mode(2)
    load(window, others)
    first, second = viewer.panes
    assert viewer.active_pane is first
    assert second.controller.get_current_path() == paths[3]
    watch(window)

    os.remove(paths[3])
    _wait(lambda: second.controller.get_current_path() == paths[4])
    assert current(viewer) == paths[2]
    save(paths[4], 33)
    _wait(lambda: second.controller.pixmap_original.width() == 33)


# --- What the application does ---

def test_what_the_application_writes_does_not_load_the_image(
        viewer, window, paths, monkeypatch):
    loaded = []
    load_pane = ImageViewer.load_and_fit_image_for_pane
    monkeypatch.setattr(
        ImageViewer, "load_and_fit_image_for_pane",
        lambda self, *args, **kwargs: loaded.append(1)
        or load_pane(self, *args, **kwargs))
    # The regions, for example: the date of the file is kept.
    info = os.stat(paths[2])
    window._mark_path_as_app_modified(paths[2])
    with open(paths[2], "ab") as file:
        file.write(b"metadata")
    os.utime(paths[2], ns=(info.st_atime_ns, info.st_mtime_ns))
    settle()
    assert (loaded, window.renewed) == ([], [])

    # Another program may write it at the same time.
    save(paths[2], 33)
    _wait(lambda: width(viewer) == 33)


def test_a_rename_made_here_is_not_followed_twice(
        viewer, window, others, paths, monkeypatch):
    new_path = paths[2].replace("c.png", "zebra.png")
    window._mark_path_as_app_modified(paths[2])
    window._mark_path_as_app_modified(new_path)
    os.rename(paths[2], new_path)
    window.propagate_rename(paths[2], new_path)
    monkeypatch.setattr(window, "propagate_rename", None)
    settle()
    assert current(viewer) == new_path
    assert viewer.controller.image_list == [*others, new_path]


# --- The images of a search ---

def test_the_images_of_a_search_are_followed(viewer, window, paths):
    """The folders of a search are not watched, but the window has them."""
    window._scanned_folders = []
    load(window, paths)
    new_path = paths[2].replace("c.png", "zebra.png")
    os.rename(paths[2], new_path)
    os.remove(paths[4])
    _wait(lambda: len(window.found_items_data) == 5)
    left = [*paths[:2], paths[3], paths[5], new_path]  # Sorted by name.
    assert sorted(item[0] for item in window.found_items_data) == left
    assert sorted(viewer.controller.image_list) == left
    assert current(viewer) == new_path

    save(paths[0], 33)
    _wait(lambda: paths[0] in window.renewed)
    # The new images may not be among the results.
    save(os.path.join(os.path.dirname(paths[0]), "new.png"), 33)
    settle()
    assert len(window.found_items_data) == 5


# --- What is watched ---

def test_only_the_folders_that_the_window_does_not_watch(
        viewer, window, others, paths, monkeypatch):
    folder, other = os.path.dirname(paths[0]), os.path.dirname(others[0])
    watcher = window.viewers_watcher
    assert watcher._watched == {folder}

    # The window goes to the folder of the image, and to another one.
    seen = {folder}
    monkeypatch.setattr(window.fs_watcher, "is_watching", seen.__contains__)
    assert watch(window)._watched == set()
    seen.clear()
    assert watch(window)._watched == {folder}

    # Each viewer may show an image of another folder.
    second = window.open_viewer_for_paths([paths[0], others[0]], 0)
    assert watch(window)._watched == {folder}
    second.controller.index = 1
    second.load_and_fit_image()
    assert watcher._folders_timer.isActive()
    assert watch(window)._watched == {folder, other}
    viewer.close()
    assert watch(window)._watched == {other}
    second.close()
    assert watch(window)._watched == set()
    assert not watcher._watcher._watch_handles


def test_nothing_is_created_while_the_window_watches_the_folders(
        window, paths, monkeypatch):
    monkeypatch.setattr(window.fs_watcher, "is_watching", lambda _path: True)
    window.open_viewer_for_paths(paths, 2)
    assert watch(window)._watcher is None


def test_an_image_that_the_window_does_not_have_in_a_folder_it_watches(
        viewer, window, others, paths, monkeypatch):
    """The folder of the image is being loaded, for example."""
    monkeypatch.setattr(window.fs_watcher, "is_watching", lambda _path: True)
    assert watch(window)._watched == set()
    os.remove(paths[2])
    window.fs_watcher.file_deleted.emit(paths[2])
    _wait(lambda: current(viewer) in others)


def test_the_watcher_is_stopped_when_closing(viewer, window):
    watcher = window.viewers_watcher
    window.perform_shutdown()
    settle(.1)
    assert not watcher._folders_timer.isActive()
    assert not watcher._watcher._observer.is_alive()
