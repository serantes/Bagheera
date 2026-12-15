"""Tests of the viewer modes that show several images at once."""
import gc
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidgetItem

from bagheeraview.core.app import MainWindow
from bagheeraview.core.constants import DEFAULT_VIEWER_SHORTCUTS
from bagheeraview.core.imageviewer import ImageViewer

ALT = Qt.KeyboardModifiers(Qt.AltModifier)


@pytest.mark.parametrize("index, total, count, expected", [
    (2, 6, 2, [2, 3]),
    (5, 6, 2, [5, 4]),
    (0, 1, 2, [0, 0]),
    (2, 6, 3, [2, 3, 4]),
    (4, 6, 3, [4, 5, 3]),
    (5, 6, 3, [5, 4, 3]),
    (0, 2, 3, [0, 1, 0]),
    (2, 6, 4, [2, 3, 4, 5]),
    (4, 6, 4, [4, 5, 3, 2]),
    (0, 1, 4, [0, 0, 0, 0]),
])
def test_images_shown_by_each_mode(index, total, count, expected):
    assert ImageViewer._comparison_indexes(index, total, count) == expected


@pytest.fixture
def viewer(tmp_path):
    paths = []
    for number in range(6):
        image = QImage(1600, 1000, QImage.Format.Format_RGB32)
        image.fill(number * 1000)
        paths.append(str(tmp_path / f"{number}.png"))
        assert image.save(paths[-1])
    widget = ImageViewer(None, paths, 2)
    widget.show()
    QTest.qWait(50)
    yield widget
    widget.close()
    QTest.qWait(10)


def shown(viewer):
    QTest.qWait(50)
    return [pane.controller.index for pane in viewer.panes]


def test_shortcuts_change_the_number_of_panes(viewer):
    single_size = viewer.size()
    single_zoom = viewer.controller.zoom_factor
    for key, expected in (
            (Qt.Key_F2, [2, 3]), (Qt.Key_F4, [2, 3, 4, 5]),
            (Qt.Key_F3, [2, 3, 4]), (Qt.Key_F1, [2]),
            (Qt.Key_3, [2, 3, 4]), (Qt.Key_1, [2])):
        QTest.keyClick(viewer, key, Qt.AltModifier)
        assert shown(viewer) == expected
    assert viewer.size() == single_size
    assert viewer.controller.zoom_factor == pytest.approx(single_zoom)


def test_every_pane_shows_its_whole_image(viewer):
    viewer.set_comparison_mode(4)
    shown(viewer)
    assert len({pane.size().toTuple() for pane in viewer.panes}) == 1
    for pane in viewer.panes:
        assert not pane.canvas.pixmap().isNull()
        viewport = pane.scroll_area.viewport()
        assert pane.canvas.width() <= viewport.width()
        assert pane.canvas.height() <= viewport.height()


def test_mode_starts_from_the_active_pane(viewer):
    viewer.set_comparison_mode(2)
    viewer.set_active_pane(viewer.panes[1])
    viewer.set_comparison_mode(3)
    assert shown(viewer) == [3, 4, 5]
    assert viewer.active_pane is viewer.panes[0]


def test_changing_the_mode_leaves_no_layout_item_wrappers(viewer):
    """A wrapper of a deleted layout item crashes whoever reuses its address."""
    def wrappers():
        return {id(item) for item in gc.get_objects() if type(item) is QWidgetItem}

    before = wrappers()
    for count in (2, 4, 3, 1):
        viewer.set_comparison_mode(count)
        shown(viewer)
    assert not wrappers() - before


def load_shortcuts(*saved):
    window = SimpleNamespace()
    MainWindow._load_shortcuts_config(window, {"viewer_shortcuts": [
        [[int(key), ALT.value], [action, ""]] for key, action in saved]})
    return {value[0]: key for key, value in window.viewer_shortcuts.items()}


def test_saved_default_shortcuts_are_updated():
    keys = load_shortcuts(
        (Qt.Key_1, "compare_1"), (Qt.Key_X, "compare_2"), (Qt.Key_4, "compare_4"))
    assert keys["compare_1"] == (int(Qt.Key_F1), ALT)
    assert keys["compare_2"] == (int(Qt.Key_X), ALT)
    assert keys["compare_3"] == (int(Qt.Key_F3), ALT)
    assert keys["compare_4"] == (int(Qt.Key_F4), ALT)
    assert DEFAULT_VIEWER_SHORTCUTS["compare_4"] == (Qt.Key_F4, Qt.AltModifier)


def test_shortcuts_chosen_later_are_kept():
    keys = load_shortcuts((Qt.Key_1, "compare_1"), (Qt.Key_F3, "compare_3"))
    assert keys["compare_1"] == (int(Qt.Key_1), ALT)
