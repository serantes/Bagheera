"""The Rescan button searches for the image selected in the main window."""
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QEvent, QItemSelectionModel, Qt
from PySide6.QtGui import QImage, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QApplication, QListView, QWidget

from bagheeraview.core import similardialog
from bagheeraview.core.constants import PATH_ROLE


class _MainWindow(QWidget):
    """The selection of the thumbnail grid, over a plain list."""

    def __init__(self, paths):
        super().__init__()
        self.cache = Mock()
        self.show_faces = False
        self.proxy_model = QStandardItemModel(self)
        self.proxy_model.get_visible_paths = lambda: list(paths)
        self.rows = {}
        for row, path in enumerate(paths):
            item = QStandardItem(path)
            item.setData(path, PATH_ROLE)
            self.proxy_model.appendRow(item)
            self.rows[path] = row
        self.thumbnail_view = QListView(self)
        self.thumbnail_view.setSelectionMode(QListView.ExtendedSelection)
        self.thumbnail_view.setModel(self.proxy_model)

    def get_selected_paths(self):
        return [index.data(PATH_ROLE)
                for index in self.thumbnail_view.selectedIndexes()]

    def select(self, *paths):
        """Select the paths; the last one is the current one."""
        self.thumbnail_view.clearSelection()
        for path in paths:
            self.thumbnail_view.selectionModel().setCurrentIndex(
                self.proxy_model.index(self.rows[path], 0),
                QItemSelectionModel.Select)


@pytest.fixture
def main_window():
    qapp = QApplication.instance() or QApplication([])
    window = _MainWindow(["/a.png", "/b.png", "/c.png"])
    yield window
    window.deleteLater()
    qapp.sendPostedEvents(None, QEvent.DeferredDelete)


@pytest.fixture
def open_dialog(main_window, monkeypatch):
    """Open the dialog; ``searches`` lists the (path, crop) searched for."""
    dialogs = []

    def create(path, query_image=None):
        searches = []

        def worker(target, *_args, query_image=None, **_kwargs):
            searches.append((target, query_image))
            result = Mock()
            result.isRunning.return_value = False
            return result

        monkeypatch.setattr(similardialog, "FAISSSimilarSearchWorker", worker)
        dialog = similardialog.SimilarImagesDialog(
            path, main_window, query_image=query_image)
        dialog.searches = searches
        dialogs.append(dialog)
        return dialog

    yield create
    for dialog in dialogs:
        dialog.worker = None
        dialog.preview_pane.cleanup()
        dialog.close()
        dialog.deleteLater()


def _rescan(dialog):
    dialog.on_finished()
    dialog.btn_search.click()
    return dialog.searches[-1]


def test_rescan_searches_for_the_image_now_selected(main_window, open_dialog):
    main_window.select("/a.png")
    dialog = open_dialog("/a.png")
    assert dialog.searches == [("/a.png", None)]
    assert dialog.windowTitle() == "Similar images to 'a.png'"

    main_window.select("/b.png")
    assert dialog.searches == [("/a.png", None)]  # only with the button
    assert _rescan(dialog) == ("/b.png", None)
    assert dialog.windowTitle() == "Similar images to 'b.png'"
    assert dialog.target_path == "/b.png"  # used by Compare

    main_window.select("/a.png")
    assert _rescan(dialog) == ("/a.png", None)
    assert len(dialog.searches) == 3


def test_rescan_repeats_the_search_without_a_new_selection(
        main_window, open_dialog):
    main_window.select("/a.png")
    dialog = open_dialog("/a.png")
    assert _rescan(dialog) == ("/a.png", None)
    main_window.select()
    assert _rescan(dialog) == ("/a.png", None)


def test_rescan_keeps_the_crop_until_another_image_is_selected(
        main_window, open_dialog):
    crop = QImage(3, 2, QImage.Format_RGB32)
    crop.fill(Qt.red)
    # Cropped in a viewer whose image is not the one selected in the grid.
    main_window.select("/a.png")
    dialog = open_dialog("/outside.png", query_image=crop)
    assert _rescan(dialog) == ("/outside.png", crop)

    main_window.select("/b.png")
    assert _rescan(dialog) == ("/b.png", None)


def test_rescan_keeps_the_crop_of_the_selected_image(main_window, open_dialog):
    crop = QImage(3, 2, QImage.Format_RGB32)
    dialog = open_dialog("/a.png", query_image=crop)
    main_window.select("/a.png")
    assert _rescan(dialog) == ("/a.png", crop)


def test_rescan_uses_the_current_image_of_several_selected(
        main_window, open_dialog):
    main_window.select("/a.png")
    dialog = open_dialog("/a.png")
    main_window.select("/a.png", "/c.png", "/b.png")
    assert _rescan(dialog) == ("/b.png", None)


def test_rescan_is_ignored_while_searching(main_window, open_dialog):
    main_window.select("/a.png")
    dialog = open_dialog("/a.png")
    dialog.worker.isRunning.return_value = True
    main_window.select("/b.png")
    dialog.rescan()
    assert dialog.target_path == "/a.png"
    assert len(dialog.searches) == 1


def test_a_rating_that_cannot_be_saved_is_reported(
        main_window, open_dialog, monkeypatch):
    """Neither the keys nor the menu said anything."""
    dialog = open_dialog("/a.png")
    reported, rated = [], []
    monkeypatch.setattr(similardialog.QMessageBox, "critical",
                        lambda parent, _title, text: reported.append((parent, text)))

    def set_rating(rating):
        rated.append(rating)
        raise PermissionError(13, "Permission denied", "/a.png")

    monkeypatch.setattr(dialog.preview_pane.controller, "set_rating", set_rating)
    for action in ("rating_7", "delete_rating"):
        dialog._menu_handlers[action]()
    assert rated == [7, None]
    assert reported == [
        (dialog, "[Errno 13] Permission denied: '/a.png'")] * 2
