"""_viewport_thumbnail_paths finds the visible rows without sampling the view.

Sampling the viewport every 32 px took about 1,300 indexAt calls, 1.9 s with
10,000 rows; the rows are laid out in order, so the visible ones are found
from the first one.
"""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QApplication, QListView

from bagheeraview.core.app import MainWindow
from bagheeraview.core.constants import ITEM_TYPE_ROLE, PATH_ROLE


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def _view(rows, grouped, item_size=QSize(90, 110), spacing=4):
    """A list view laid out like the thumbnail view, with its rows.

    Args:
        rows (int): Number of thumbnails.
        grouped (bool): Insert a full-width header every 7 thumbnails.
        item_size (QSize): Size of each thumbnail.
        spacing (int): Space around each row.
    """
    model = QStandardItemModel()
    for row in range(rows):
        if grouped and row % 7 == 0:
            header = QStandardItem(f"group {row}")
            header.setData("header", ITEM_TYPE_ROLE)
            header.setSizeHint(QSize(380, 25))
            model.appendRow(header)
        item = QStandardItem(f"{row}.jpg")
        item.setData("thumbnail", ITEM_TYPE_ROLE)
        item.setData(f"/photos/{row:04d}.jpg", PATH_ROLE)
        item.setSizeHint(item_size)
        model.appendRow(item)
    view = QListView()
    view.setViewMode(QListView.IconMode)
    view.setResizeMode(QListView.Adjust)
    view.setMovement(QListView.Static)
    view.setUniformItemSizes(not grouped)
    view.setSpacing(spacing)
    view.setModel(model)
    view.resize(400, 300)
    view.show()
    QApplication.processEvents()
    return view


def _expected(view):
    """Every thumbnail whose rectangle meets the viewport, in row order."""
    model = view.model()
    area = view.viewport().rect()
    paths = []
    for row in range(model.rowCount()):
        index = model.index(row, 0)
        if index.data(ITEM_TYPE_ROLE) == "thumbnail" and \
                view.visualRect(index).intersects(area):
            paths.append(index.data(PATH_ROLE))
    return paths


@pytest.mark.parametrize("grouped", [False, True])
def test_visible_paths_match_every_row_meeting_the_viewport(qapp, grouped):
    view = _view(300, grouped)
    window = SimpleNamespace(thumbnail_view=view)
    bar = view.verticalScrollBar()
    try:
        # Top, an edge that falls in the spacing between rows, the middle
        # and the bottom.
        for value in (0, 3, 117, bar.maximum() // 2, bar.maximum()):
            bar.setValue(value)
            QApplication.processEvents()
            visible = MainWindow._viewport_thumbnail_paths(window)
            assert visible, value
            assert visible == _expected(view), value
    finally:
        view.close()


def test_hidden_or_empty_views_have_no_visible_paths(qapp):
    view = _view(0, False)
    try:
        assert MainWindow._viewport_thumbnail_paths(
            SimpleNamespace(thumbnail_view=view)) == []
        view.hide()
        assert MainWindow._viewport_thumbnail_paths(
            SimpleNamespace(thumbnail_view=view)) == []
    finally:
        view.close()


def test_rows_narrower_than_the_sampling_step_are_all_found(qapp):
    # With 12 px rows and 14 px gaps, the first points sampled on a line
    # can miss its first rows: they are found again from the first hit.
    view = _view(400, False, item_size=QSize(12, 12), spacing=7)
    try:
        for value in (0, 5, view.verticalScrollBar().maximum() // 2):
            view.verticalScrollBar().setValue(value)
            QApplication.processEvents()
            visible = MainWindow._viewport_thumbnail_paths(
                SimpleNamespace(thumbnail_view=view))
            assert visible and visible == _expected(view), value
    finally:
        view.close()
