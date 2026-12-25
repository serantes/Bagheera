"""Tests of the double click on an image with its regions shown."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest

from bagheeraview.core.duplicatedialog import DuplicateManagerDialog
from bagheeraview.core.imageviewer import ImagePane, ImageViewer
from bagheeraview.core.similardialog import SimilarImagesDialog

FACE = {"name": "", "type": "Face", "x": 0.25, "y": 0.25, "w": 0.1, "h": 0.1}


@pytest.fixture
def viewer(tmp_path):
    paths = []
    for number in range(2):
        image = QImage(1600, 1000, QImage.Format.Format_RGB32)
        image.fill(number * 1000)
        paths.append(str(tmp_path / f"{number}.png"))
        assert image.save(paths[-1])
    widget = ImageViewer(None, paths, 0)
    widget.fullscreen_changes = []
    widget.toggle_fullscreen = lambda: widget.fullscreen_changes.append(True)
    widget.show()
    QTest.qWait(50)
    yield widget
    widget.close()
    QTest.qWait(10)


def show_face(pane):
    pane.controller.show_regions = True
    pane.controller.regions = [dict(FACE)]


def double_click(pane, x, y):
    canvas = pane.canvas
    position = QPoint(int(canvas.width() * x), int(canvas.height() * y))
    QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, position)
    QTest.mouseDClick(canvas, Qt.LeftButton, Qt.NoModifier, position)
    QTest.qWait(20)


def test_double_click_on_a_region_zooms_to_it(viewer):
    pane = viewer.active_pane
    show_face(pane)
    zoom = pane.controller.zoom_factor
    double_click(pane, 0.25, 0.25)
    assert pane.controller.zoom_factor > zoom * 2
    assert not viewer.fullscreen_changes


@pytest.mark.parametrize("regions", [True, False])
def test_double_click_outside_the_regions_changes_to_full_screen(viewer, regions):
    pane = viewer.active_pane
    show_face(pane)
    pane.controller.show_regions = regions
    zoom = pane.controller.zoom_factor
    double_click(pane, 0.8, 0.8)
    assert viewer.fullscreen_changes == [True]
    assert pane.controller.zoom_factor == zoom


def test_double_click_looks_for_the_region_in_the_pane_clicked(viewer):
    viewer.set_comparison_mode(2)
    QTest.qWait(50)
    first, second = viewer.panes
    viewer.panes_linked = False
    viewer.set_active_pane(first)
    show_face(second)
    first.controller.regions = []
    zooms = [pane.controller.zoom_factor for pane in viewer.panes]
    double_click(second, 0.25, 0.25)
    assert viewer.active_pane is second
    assert second.controller.zoom_factor > zooms[1] * 2
    assert first.controller.zoom_factor == zooms[0]


@pytest.mark.parametrize("dialog", [DuplicateManagerDialog, SimilarImagesDialog])
def test_the_panes_of_the_dialogs_find_their_regions(dialog):
    rect = SimpleNamespace(contains=lambda pos: pos == (1, 1))
    pane = SimpleNamespace(
        controller=SimpleNamespace(regions=[FACE]),
        canvas=SimpleNamespace(map_from_source=lambda _face: rect))
    pane.viewer = SimpleNamespace(
        _get_clicked_face_for_pane=lambda pane, pos:
        dialog._get_clicked_face_for_pane(None, pane, pos))
    assert ImagePane._get_clicked_face(pane, (1, 1)) is FACE
    assert ImagePane._get_clicked_face(pane, (2, 2)) is None
