"""Tests for the comparison of two images chosen by the user."""
import os
import shutil
from unittest.mock import MagicMock, Mock, patch

import pytest
import shiboken6
from PySide6.QtCore import QEvent, QItemSelectionModel, QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QMenu, QMessageBox, QWidget)

from bagheeraview.core import app as app_module
from bagheeraview.core import comparedialog, constants
from bagheeraview.core import similardialog as similar_module
from bagheeraview.core.app import MainWindow
from bagheeraview.core.comparedialog import ImageCompareDialog
from test_context_menu_rebuild import _Window
from test_duplicate_integration import _make_cache


class FakeMainWindow(QWidget):
    """The part of the main window that the dialog uses, with a trash."""

    def __init__(self, duplicate_cache, trash):
        super().__init__()
        self.cache = MagicMock()
        self.duplicate_cache = duplicate_cache
        self.shortcut_controller = None
        self.show_faces = False
        self.trash = trash

    def update_metadata_for_path(self, path, metadata=None):
        pass

    def delete_file_by_path(self, path, permanent=None, keep_ignored=False):
        stat = os.stat(path)
        shutil.move(path, self.trash)
        self.duplicate_cache.forget_files(
            {path: (stat.st_dev, stat.st_ino)}, keep_ignored=keep_ignored)

    def restore_trashed_file(self, path):
        shutil.move(os.path.join(self.trash, os.path.basename(path)), path)

    def overwrite_image_file(self, source, target):
        self.delete_file_by_path(target)
        os.replace(source, target)
        return "renamed"

    def undo_overwrite(self, source, target, final, mode):
        os.replace(final, source)
        self.restore_trashed_file(target)


@pytest.fixture
def paths(tmp_path):
    result = []
    for name, color, width in (("a.png", "#ff0000", 120), ("b.png", "#0000ff", 60)):
        image = QImage(width, 80, QImage.Format_RGB32)
        image.fill(color)
        assert image.save(str(tmp_path / name))
        result.append(str(tmp_path / name))
    return result


@pytest.fixture
def cache(tmp_path):
    result = _make_cache(tmp_path)
    yield result
    result.lmdb_close()


@pytest.fixture
def compare(tmp_path, paths, cache, monkeypatch):
    """Return a function that opens the dialog on the two images."""
    monkeypatch.setitem(constants.APP_CONFIG, "duplicate_confirm_delete", False)
    trash = tmp_path / "trash"
    trash.mkdir()
    window = FakeMainWindow(cache, str(trash))
    dialogs = []

    def _open():
        dialog = ImageCompareDialog(*paths, cache, window)
        dialogs.append(dialog)
        dialog.show()
        QApplication.processEvents()
        return dialog

    yield _open
    for dialog in dialogs:
        if shiboken6.isValid(dialog):
            dialog.done(0)
    window.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def _shown(dialog):
    return {pane.controller.get_current_path()
            for pane in (dialog.left_pane, dialog.right_pane)}


def test_only_the_comparison_is_shown(compare, paths):
    dialog = compare()

    assert dialog.windowTitle() == "Compare Images"
    assert _shown(dialog) == set(paths)
    assert not dialog.table_widget.isVisible()
    assert not dialog.counter_lbl.isVisible()
    assert not dialog.filter_combo.isVisible()
    assert not dialog.btn_keep_both.isVisible()
    assert not dialog.btn_keep_group.isVisible()
    for button in (dialog.btn_link_panes, dialog.btn_del_left, dialog.btn_del_right,
                   dialog.btn_overwrite):
        assert button.isVisible() and button.isEnabled()
    assert dialog.btn_skip.text() == "Undo"
    assert dialog.btn_skip.menu() is None
    assert not dialog.btn_skip.isEnabled()

    dialog.main_tabs.setCurrentIndex(1)
    assert dialog.overlay_canvas.isVisible()


def test_images_fit_their_panes_when_opened(compare, paths):
    image = QImage(1200, 800, QImage.Format_RGB32)
    image.fill("#00ff00")
    assert image.save(paths[0])
    dialog = compare()
    QApplication.processEvents()
    pane = next(pane for pane in (dialog.left_pane, dialog.right_pane)
                if pane.controller.get_current_path() == paths[0])
    assert abs(pane.canvas.width() - pane.scroll_area.viewport().width()) <= 1


def test_review_keys_do_nothing(compare, paths, cache):
    dialog = compare()
    for key in (Qt.Key_O, Qt.Key_P, Qt.Key_G):
        QTest.keyClick(dialog, key)
    assert _shown(dialog) == set(paths)
    assert not dialog._undo_history
    assert cache.get_stored_pair(*paths) == (None, None)


def _trash(dialog):
    dialog.btn_del_left.click()


def _overwrite(dialog):
    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        dialog.btn_overwrite.click()


ACTIONS = {_trash: "Undo Trash", _overwrite: "Undo Overwrite"}


@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("stored", ["nothing", "pending", "ignored"])
def test_undo_leaves_everything_as_it_was(compare, paths, cache, action, stored):
    if stored == "pending":
        cache.mark_as_pending(*paths, True, similarity=91, timestamp=1000,
                              method="both", ai_similarity=88)
    elif stored == "ignored":
        cache.mark_as_exception(*paths, True, similarity=93, timestamp=2000)
    before = cache.get_stored_pair(*paths)
    assert [entry is not None for entry in before] == [
        stored == "pending", stored == "ignored"]
    contents = [open(path, "rb").read() for path in paths]
    dialog = compare()

    action(dialog)
    assert _shown(dialog) == {None}
    assert dialog.btn_skip.text() == ACTIONS[action]
    assert cache.get_stored_pair(*paths) == (None, None)

    dialog.btn_skip.click()
    assert _shown(dialog) == set(paths)
    assert [open(path, "rb").read() for path in paths] == contents
    assert cache.get_stored_pair(*paths) == before
    assert not dialog.btn_skip.isEnabled()


def test_unreadable_stored_pair_is_still_a_pair(paths, cache):
    key = cache._get_pair_lmdb_key(*paths)
    with cache._lmdb_env.begin(write=True) as txn:
        for db in (cache._pending_db, cache._exceptions_db):
            txn.put(key, b"damaged", db=db)
    for entry in cache.get_stored_pair(*paths):
        assert (entry.path1, entry.path2) == tuple(paths)
        assert entry.similarity is None


@pytest.mark.parametrize("close", ["close", "reject"])
def test_closing_deletes_the_dialog(compare, close):
    dialog = compare()
    preloaders = [pane.controller.preloader
                  for pane in (dialog.left_pane, dialog.right_pane)]
    assert all(preloader.isRunning() for preloader in preloaders)
    getattr(dialog, close)()
    assert not any(preloader.isRunning() for preloader in preloaders)
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not shiboken6.isValid(dialog)


def _recording_menu(menus):
    """Return a QMenu class that records its entries instead of opening."""

    class Menu(QMenu):
        def exec(self, *_args):
            menus.append([action.text() for action in self.actions()])
            for action in self.actions():
                if action.text() == "Compare":
                    action.trigger()

    return Menu


@pytest.mark.parametrize("names, compared", [
    (["a.jpg"], False),
    (["a.jpg", "b.jpg"], True),
    (["a.jpg", "a.jpg"], False),
    (["a.jpg", "b.jpg", "a.jpg"], True),
    (["a.jpg", "b.txt"], False),
    (["a.jpg", "b.jpg", "c.txt"], False),
    (["a.jpg", "b.jpg", "c.jpg"], False)])
def test_thumbnail_menu_compares_two_images(monkeypatch, names, compared):
    window = _Window()
    window.compare_images = Mock()
    window.fill([f"/x/{name}" for name in [*names, "other.jpg"]])
    window.thumbnail_view.setSelectionMode(QAbstractItemView.ExtendedSelection)
    for row in range(len(names)):
        window.thumbnail_view.selectionModel().select(
            window.proxy_model.index(row, 0), QItemSelectionModel.Select)
    menus = []
    monkeypatch.setattr(app_module, "QMenu", _recording_menu(menus))

    MainWindow.show_context_menu(window, QPoint(-1, -1))

    assert ("Compare" in menus[0]) == compared
    if compared:
        position = menus[0].index("Compare")
        assert menus[0][position + 1] == "Find similar images"
        window.compare_images.assert_called_once()
        assert set(window.compare_images.call_args.args) == {"/x/a.jpg", "/x/b.jpg"}
    window.deleteLater()


def test_similar_images_menu_compares_with_the_searched_image(monkeypatch, paths):
    target, result = paths
    window = QWidget()
    window.cache = Mock()
    window.show_faces = False
    window.populate_open_with_submenu = Mock()
    window.compare_images = Mock()
    monkeypatch.setattr(similar_module.SimilarImagesDialog, "start_search",
                        lambda _self: None)
    menus = []
    monkeypatch.setattr(similar_module, "QMenu", _recording_menu(menus))
    dialog = similar_module.SimilarImagesDialog(target, window)

    dialog._update_preview(result)
    dialog._show_pane_context_menu(QPoint(1, 1))
    window.compare_images.assert_called_once_with(target, result)

    dialog._update_preview(target)
    dialog._show_pane_context_menu(QPoint(1, 1))
    os.remove(target)
    dialog._update_preview(result)
    dialog._show_pane_context_menu(QPoint(1, 1))
    assert ["Compare" in entries for entries in menus] == [True, False, False]

    dialog.done(0)
    window.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def test_main_window_opens_the_dialog(monkeypatch):
    dialog = Mock()
    monkeypatch.setattr(app_module, "ImageCompareDialog", dialog)
    window = Mock()
    MainWindow.compare_images(window, "/a.jpg", "/b.jpg")
    dialog.assert_called_once_with(
        "/a.jpg", "/b.jpg", window.duplicate_cache, window)
    dialog.return_value.show.assert_called_once_with()
    assert app_module.DuplicateManagerDialog in comparedialog.ImageCompareDialog.__mro__
