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


def test_thumbnail_memory_is_bounded_least_recently_shown_first(qapp):
    model = FilmstripModel(QIcon())
    model.set_paths(["/a", "/b", "/c", "/d"])
    per_image = _image(Qt.red).sizeInBytes()
    model.max_bytes = 3 * per_image
    evicted = []
    model.dataChanged.connect(
        lambda first, _last, _roles: evicted.append(first.row())
        if not model.is_loaded(first.row()) else None)
    for path in ("/a", "/b", "/c"):
        model.set_thumbnail(path, _image(Qt.red))
    # Painting /a makes it recent, so /b is dropped for /d.
    model.index(0, 0).data(Qt.DecorationRole)
    model.set_thumbnail("/d", _image(Qt.blue))

    assert model.icon_bytes == 3 * per_image
    assert [model.is_loaded(row) for row in range(4)] == [True, False, True, True]
    assert evicted == [1]
    assert model.unloaded_rows() == [(1, "/b")]
    model.discard_thumbnail("/a")
    assert model.icon_bytes == 2 * per_image
    model.set_paths(["/d"])
    assert model.icon_bytes == per_image


def test_unloaded_rows_can_be_limited_to_a_range(qapp):
    model = FilmstripModel(QIcon())
    model.set_paths([f"/{n}" for n in range(10)])
    model.set_thumbnail("/4", _image(Qt.red))
    assert model.unloaded_rows(3, 5) == [(3, "/3"), (5, "/5")]
    assert model.unloaded_rows(-5, 1) == [(0, "/0"), (1, "/1")]
    assert model.unloaded_rows(8, 50) == [(8, "/8"), (9, "/9")]


def test_has_unloaded_rows_matches_unloaded_rows(qapp):
    model = FilmstripModel(QIcon())
    model.set_paths([f"/{n}" for n in range(10)])
    image = QImage(4, 4, QImage.Format_RGB32)
    for n in (2, 3, 4, 7):
        model.set_thumbnail(f"/{n}", image)
    for first, last in ((2, 4), (0, 9), (3, 3), (5, 6), (-5, 1), (8, 50), (7, 7),
                        (6, 5), (12, 20)):
        assert model.has_unloaded_rows(first, last) == bool(
            model.unloaded_rows(first, last)), (first, last)
    assert model.has_unloaded_rows()


def test_model_answers_only_the_roles_it_uses(qapp):
    fallback = QIcon()
    model = FilmstripModel(fallback)
    model.set_paths(["/a"])
    model.set_size_hint(QSize(10, 12))
    index = model.index(0, 0)
    assert model.data(index) is None
    assert model.data(index, Qt.ToolTipRole) is None
    assert model.data(index, Qt.SizeHintRole) == QSize(10, 12)
    assert model.data(index, FILMSTRIP_PATH_ROLE) == "/a"
    assert model.data(index, FILMSTRIP_LOADED_ROLE) is False
    assert model.data(index, Qt.DecorationRole) is fallback
    assert model.data(model.index(5, 0), Qt.DecorationRole) is None
    assert model.flags(index) & Qt.ItemIsSelectable


def test_rows_without_a_thumbnail_yet_are_not_looked_for_again(qapp):
    model = FilmstripModel(QIcon())
    model.set_paths(["/a", "/b", "/c"])
    model.mark_missing("/b")
    model.mark_missing("/unknown")
    assert model.unloaded_rows() == [(0, "/a"), (2, "/c")]
    assert not model.has_unloaded_rows(1, 1)
    assert model.has_unloaded_rows(0, 2)
    # Announced by the cache: looked for again.
    model.forget_missing("/b")
    assert model.has_unloaded_rows(1, 1)
    model.mark_missing("/b")
    # A thumbnail set directly clears the mark too.
    model.set_thumbnail("/b", QImage(4, 4, QImage.Format_RGB32))
    model.discard_thumbnail("/b")
    assert model.unloaded_rows(1, 1) == [(1, "/b")]
    # Paths no longer shown are forgotten.
    model.mark_missing("/c")
    model.set_paths(["/a", "/b"])
    model.set_paths(["/a", "/b", "/c"])
    assert model.unloaded_rows(2, 2) == [(2, "/c")]
