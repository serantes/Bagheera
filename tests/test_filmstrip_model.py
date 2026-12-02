import pytest
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QImage
from PySide6.QtWidgets import QApplication

from bagheeraview.core.imageviewer import (
    FILMSTRIP_LOADED_ROLE, FILMSTRIP_PATH_ROLE, FilmstripModel)


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def _image(color):
    image = QImage(8, 8, QImage.Format_RGB32)
    image.fill(color)
    return image


def _color(model, row):
    return model.icon(row).pixmap(8, 8).toImage().pixelColor(4, 4)


def test_append_inserts_rows_and_keeps_thumbnails(qapp):
    model = FilmstripModel(QIcon())
    inserted = []
    model.rowsInserted.connect(lambda _p, first, last: inserted.append((first, last)))
    resets = []
    model.modelReset.connect(lambda: resets.append(True))
    model.set_paths(["/a", "/b"])
    model.set_thumbnail("/a", _image(Qt.red))
    model.set_paths(["/a", "/b", "/c"])

    # The first list resets the model; appending keeps the view position.
    assert inserted == [(2, 2)]
    assert resets == [True]
    assert model.index(2, 0).data(FILMSTRIP_PATH_ROLE) == "/c"
    assert model.rowCount() == 3
    assert model.is_loaded(0) and not model.is_loaded(2)
    assert model.unloaded_rows() == [(1, "/b"), (2, "/c")]


def test_rebuild_keeps_thumbnails_of_remaining_paths(qapp):
    model = FilmstripModel(QIcon())
    model.set_paths(["/a", "/b", "/c"])
    model.set_thumbnail("/a", _image(Qt.red))
    model.set_thumbnail("/c", _image(Qt.blue))
    model.set_paths(["/c", "/d"])

    assert [model.path(row) for row in range(model.rowCount())] == ["/c", "/d"]
    assert _color(model, 0) == Qt.blue
    assert model.unloaded_rows() == [(1, "/d")]
    model.set_paths(["/a"])
    assert model.unloaded_rows() == [(0, "/a")]


def test_thumbnail_updates_every_row_of_a_path(qapp):
    model = FilmstripModel(QIcon())
    model.set_paths(["/a", "/b", "/a"])
    changed = []
    model.dataChanged.connect(lambda first, _last, _roles: changed.append(first.row()))
    model.set_thumbnail("/a", _image(Qt.red))
    model.set_thumbnail("/missing", _image(Qt.blue))

    assert changed == [0, 2]
    assert model.index(2, 0).data(FILMSTRIP_LOADED_ROLE)
    assert model.index(2, 0).data(FILMSTRIP_PATH_ROLE) == "/a"
    assert not model.index(1, 0).data(FILMSTRIP_LOADED_ROLE)
    model.discard_thumbnail("/a")
    assert not model.is_loaded(0) and not model.is_loaded(2)


def test_rows_have_the_icon_size(qapp):
    model = FilmstripModel(QIcon())
    model.set_paths(["/a"])
    model.set_size_hint(QSize(80, 80))
    assert model.index(0, 0).data(Qt.SizeHintRole).width() == 80
    assert model.path(5) is None and model.icon(5) is None


def test_appended_repeated_path_shares_its_thumbnail(qapp):
    model = FilmstripModel(QIcon())
    model.set_paths(["/a", "/b"])
    model.set_paths(["/a", "/b", "/a"])
    model.set_thumbnail("/a", _image(Qt.red))

    assert model.is_loaded(0) and model.is_loaded(2) and not model.is_loaded(1)
    assert _color(model, 2) == Qt.red
