"""What is done from a viewer is done to the image that it shows."""
import os
import sys
from types import SimpleNamespace

import pytest
import shiboken6
from PySide6.QtCore import QEvent, QItemSelectionModel, QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox

from bagheeraview.core import (
    app, filesystemwatcher, imagescanner, imageviewer, metadatamanager)
from bagheeraview.core.imageviewer import ImageViewer


@pytest.fixture
def paths(tmp_path):
    """Six images."""
    folder = tmp_path / "photos"
    folder.mkdir()
    result = []
    for name in "abcdef":
        image = QImage(60, 40, QImage.Format.Format_RGB32)
        image.fill(len(result) * 1000)
        result.append(str(folder / f"{name}.png"))
        assert image.save(result[-1])
    return result


@pytest.fixture
def window(tmp_path, paths, monkeypatch):
    """The main window with the images, shown."""
    monkeypatch.setattr(app, "CONFIG_PATH", str(tmp_path / "config"))
    monkeypatch.setattr(app, "HISTORY_PATH", str(tmp_path / "history"))
    monkeypatch.setattr(app, "BOOKMARKS_PATH", str(tmp_path / "bookmarks"))
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    monkeypatch.setattr(filesystemwatcher, "HAVE_WATCHDOG", False)
    monkeypatch.setattr(metadatamanager, "set_app_modified_callback", lambda _: None)
    monkeypatch.setattr(app.MainWindow, "save_config", lambda self: None)
    win = app.MainWindow(
        imagescanner.ThumbnailCache(), [], imagescanner.ThreadPoolManager(), None)
    load(win, paths)
    win.show()
    try:
        yield win
    finally:
        for viewer in list(win.viewers):
            viewer.close()
        win.perform_shutdown()
        win.deleteLater()
        QApplication.processEvents()


@pytest.fixture
def deleted(monkeypatch):
    """The files deleted, in order; the trash deletes them."""
    result = []
    remove = os.remove

    def delete(path):
        result.append(path)
        remove(path)

    def run(command, **_kwargs):
        assert command[:3] == ["gio", "trash", "--"]
        for path in command[3:]:
            delete(path)
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(app.subprocess, "run", run)
    monkeypatch.setattr(app.os, "remove", delete)
    monkeypatch.setattr(QMessageBox, "exec", lambda _self: QMessageBox.Yes)
    return result


@pytest.fixture
def viewer(paths):
    """A viewer of its own, on the third image."""
    widget = ImageViewer(None, paths, 2)
    widget.show()
    QApplication.processEvents()
    yield widget
    if shiboken6.isValid(widget):
        widget.close()
        QApplication.processEvents()


def load(win, paths):
    """Show some images in the main window."""
    win.found_items_data = []
    for path in paths:
        info = os.stat(path)
        win.found_items_data.append(
            (path, None, info.st_mtime, [], 0, info.st_ino, info.st_dev))
    win._known_paths = set(paths)
    win.rebuild_view(full_reset=True)
    QApplication.processEvents()


def select(win, *paths):
    """Go to the main window and select only these images."""
    activate(win)
    selection = win.thumbnail_view.selectionModel()
    selection.clear()
    for path in paths:
        index = app._model_index(win._path_to_model_index[path])
        selection.setCurrentIndex(
            win.proxy_model.mapFromSource(index), QItemSelectionModel.Select)
    assert sorted(win.get_selected_paths()) == sorted(paths)


def activate(widget):
    widget.show()
    QApplication.processEvents()
    widget.activateWindow()
    assert QTest.qWaitForWindowActive(widget)
    assert QApplication.activeWindow() is widget


def current(viewer):
    return viewer.controller.get_current_path()


# --- Delete ---

@pytest.mark.parametrize("modifiers", (Qt.NoModifier, Qt.ShiftModifier))
@pytest.mark.parametrize("selected", ("a", "abc", "abdefc"))
def test_delete_acts_on_the_image_of_the_viewer(
        window, paths, deleted, selected, modifiers):
    """Also if it is one of several selected in the main window."""
    viewer = window.open_viewer_for_paths(paths, 2)
    activate(viewer)
    select(window, *(paths["abcdef".index(name)] for name in selected))
    activate(viewer)

    QTest.keyClick(viewer, Qt.Key_Delete, modifiers)
    assert deleted == [paths[2]]
    assert current(viewer) == paths[3]

    QTest.keyClick(viewer, Qt.Key_Delete, modifiers)
    assert deleted == paths[2:4]
    assert current(viewer) == paths[4]


def test_delete_acts_on_an_image_that_is_not_in_the_main_window(
        window, paths, deleted):
    viewer = window.open_viewer_for_paths(paths[:3], 1)
    activate(viewer)
    load(window, paths[3:])
    select(window, paths[4])
    activate(viewer)
    assert current(viewer) == paths[1]
    QTest.keyClick(viewer, Qt.Key_Delete)
    assert deleted == [paths[1]]


def test_delete_acts_on_the_active_image_of_a_comparison(window, paths, deleted):
    viewer = window.open_viewer_for_paths(paths, 1)
    activate(viewer)
    viewer.set_comparison_mode(2)
    select(window, paths[5])
    activate(viewer)
    viewer.set_active_pane(viewer.panes[1])
    assert current(viewer) == paths[2]
    QTest.keyClick(viewer, Qt.Key_Delete)
    assert deleted == [paths[2]]


def test_delete_in_the_main_window_acts_on_the_selected_images(
        window, paths, deleted):
    activate(window.open_viewer_for_paths(paths, 2))
    select(window, paths[0], paths[4])
    window.thumbnail_view.setFocus()
    QTest.keyClick(window.thumbnail_view, Qt.Key_Delete)
    assert sorted(deleted) == [paths[0], paths[4]]


def test_delete_in_another_window_does_nothing(window, paths, deleted):
    select(window, paths[0])
    card = QDialog(window)
    activate(card)
    QTest.keyClick(card, Qt.Key_Delete)
    QTest.keyClick(card, Qt.Key_Delete, Qt.ShiftModifier)
    assert deleted == []


def test_delete_in_the_history_does_not_delete_images(window, paths, deleted):
    window.full_history = [{"path": "search:/beach", "date": "2026-12-24"}]
    window.save_full_history()
    select(window, paths[0])
    window.open_sidebar_tab(window.history_tab)
    QApplication.processEvents()
    table = window._sidebar_content[window.history_tab].table
    table.setFocus()
    assert QApplication.focusWidget() is table
    QTest.keyClick(table, Qt.Key_Delete)
    assert deleted == []


# --- The image shown when the list changes ---

@pytest.mark.parametrize("position, gone, expected", [
    (2, "a", "c"), (2, "ab", "c"), (2, "d", "c"), (2, "abdef", "c"),
    (2, "c", "d"), (2, "bc", "d"), (2, "cd", "e"),
    (5, "f", "e"), (5, "af", "e"), (5, "ef", "d"), (0, "a", "b")])
def test_the_viewer_stays_on_its_image_when_others_are_deleted(
        viewer, paths, position, gone, expected):
    viewer.controller.index = position
    remaining = [path for path in paths
                 if os.path.basename(path)[0] not in gone]
    viewer.forget_images(set(paths) - set(remaining))
    assert viewer.controller.image_list == remaining
    assert os.path.basename(current(viewer)) == f"{expected}.png"


def _shown(viewer):
    """The letters of the images that the panes show."""
    for pane in viewer.panes:
        assert pane.controller._loaded_path == pane.controller.get_current_path()
        assert not pane.controller.pixmap_original.isNull()
    return "".join(os.path.basename(pane.controller.get_current_path())[0]
                   for pane in viewer.panes)


@pytest.mark.parametrize("gone, expected", [
    ("c", "bd"), ("b", "cc"), ("bc", "dd"), ("a", "bc"), ("ad", "bc"),
    ("cdef", "bb")])
@pytest.mark.parametrize("active", [0, 1])
def test_every_image_of_a_comparison_follows_the_deletions(
        viewer, paths, gone, expected, active):
    viewer.controller.index = 1
    viewer.load_and_fit_image()
    viewer.set_comparison_mode(2)
    QApplication.processEvents()
    viewer.set_active_pane(viewer.panes[active])
    assert _shown(viewer) == "bc"
    viewer.forget_images(
        {path for path in paths if os.path.basename(path)[0] in gone})
    assert _shown(viewer) == expected
    for pane in viewer.panes:
        assert [os.path.basename(path)[0] for path in pane.controller.image_list
                ] == [letter for letter in "abcdef" if letter not in gone]
    position = viewer.controller.index + 1
    assert viewer.sb_index_label.text() == f"[{position}/{6 - len(gone)}]"
    assert viewer.isVisible()


@pytest.mark.parametrize("active", [0, 1])
def test_an_image_of_a_comparison_without_any_left_shows_another_one(
        viewer, paths, active):
    """A filter only changes the list of the active one."""
    viewer.set_comparison_mode(2)
    QApplication.processEvents()
    viewer.set_active_pane(viewer.panes[active])
    viewer.panes[1].controller.update_list([paths[3]], 0)
    viewer.forget_images([paths[3]])
    assert _shown(viewer) == "cc"
    viewer.panes[1].controller.update_list([paths[4]], 0)
    viewer.panes[1].load_and_fit_image()
    # Every pane shows another image: they are fitted together.
    viewer.forget_images([paths[2], paths[4]])
    assert _shown(viewer) == "ff"
    assert "f.png" in viewer.windowTitle()
    viewer.forget_images(paths)
    assert not viewer.isVisible()


def test_a_deletion_in_the_main_window_changes_every_image_of_a_comparison(
        window, paths, deleted):
    viewer = window.open_viewer_for_paths(paths, 1)
    viewer.set_comparison_mode(2)
    QApplication.processEvents()
    select(window, paths[2])
    window.delete_file_by_path(paths[2], permanent=True)
    assert _shown(viewer) == "bd"


def test_a_filter_does_not_change_the_image_of_a_viewer_of_its_own(
        window, paths):
    """One opened with a file, whose image is not loaded again by the filter."""
    own = window.open_viewer_for_paths(paths, 2)
    own._is_persistent = True
    other = window.open_viewer_for_paths(paths, 2)
    window.update_viewers_filter([paths[0], paths[4], paths[5]])
    assert current(own) == paths[2]
    assert current(other) == paths[5]
    # It goes on with the images of the window.
    own.next_image()
    assert current(own) == paths[0]


# --- What takes a while ---

def test_the_slideshow_waits_for_an_open_menu(viewer, paths):
    slideshow = viewer.slideshow_manager
    menu = QMenu(viewer)
    menu.addAction("Delete region")
    menu.popup(QPoint(5, 5))
    assert QApplication.activePopupWidget() is menu
    slideshow._on_timeout()
    assert current(viewer) == paths[2]
    menu.close()

    dialog = QDialog(viewer)
    dialog.setModal(True)
    dialog.show()
    assert QApplication.activeModalWidget() is dialog
    slideshow._on_timeout()
    assert current(viewer) == paths[2]
    dialog.close()

    slideshow._on_timeout()
    assert current(viewer) == paths[3]


def test_nothing_is_left_to_do_in_a_viewer_already_deleted(
        viewer, paths, monkeypatch):
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *args: errors.append(args))
    viewer.filmstrip.show()
    viewer.populate_filmstrip()
    assert viewer.filmstrip.model().paths == paths
    viewer.close()
    viewer.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QTest.qWait(20)
    assert errors == []


# --- Files that cannot be written ---

@pytest.fixture
def messages(monkeypatch):
    result = []
    monkeypatch.setattr(QMessageBox, "critical", lambda _parent, title, text:
                        result.append((title, text)))
    return result


def test_a_rating_that_cannot_be_saved_is_told(viewer, paths, messages):
    os.remove(paths[2])
    for action in ("rating_5", "delete_rating"):
        messages.clear()
        viewer._execute_action(action)
        (title, text), = messages
        assert title == "Error"
        assert paths[2] in text


def test_a_new_tag_that_cannot_be_saved_is_told(
        viewer, paths, messages, monkeypatch):
    added = []
    viewer.main_win = SimpleNamespace(add_to_mru_tags=added.append)
    monkeypatch.setattr(imageviewer, "TagSelectorDialog", lambda: SimpleNamespace(
        exec=lambda: QDialog.Accepted, get_selected_tag=lambda: "Beach"))
    tags = imageviewer.FastTagManager(viewer)
    try:
        os.remove(paths[2])
        tags.show_quick_tag_add_tag_dialog()
        assert added == []
        (title, text), = messages
        assert title == "Error"
        assert "No such file" in text
    finally:
        viewer.main_win = None
