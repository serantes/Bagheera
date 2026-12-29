from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtWidgets import QApplication

from bagheeraview.core import imageviewer as imageviewer_module
from bagheeraview.core import app as app_module
from bagheeraview.core.app import MainWindow
from bagheeraview.core.imageviewer import ImageViewer
from bagheeraview.core.i18n import i18nc


@pytest.mark.parametrize("slideshow_running", [False, True])
def test_viewer_context_menu_starts_with_view_and_omits_comparison(
        monkeypatch, slideshow_running):
    app = QApplication.instance() or QApplication([])
    main_window = Mock()
    viewer = SimpleNamespace(
        main_win=main_window,
        controller=SimpleNamespace(
            get_current_path=lambda: "/current/image.png",
            image_list=["/first/image.png", "/current/image.png", "/last/image.png"],
            index=1,
            show_regions=False),
        slideshow_manager=SimpleNamespace(
            is_running=lambda: slideshow_running,
            is_forward=lambda: False,
            is_reverse=lambda: False),
        zoom_manager=SimpleNamespace(toggle_fit_to_screen=Mock()),
        crop_mode=False,
        panes_linked=True,
        movie=None,
        filmstrip=SimpleNamespace(isVisible=lambda: True),
        status_bar_container=SimpleNamespace(isVisible=lambda: True),
        isFullScreen=lambda: False,
        set_slideshow_interval=Mock(),
        _populate_open_with_menu=Mock(),
        _populate_reverse_image_search_menu=Mock(),
    )
    menu_structure = []
    viewer._build_menu_from_data = lambda _menu, items: menu_structure.extend(items)
    viewer._open_current_image_in_viewer = (
        ImageViewer._open_current_image_in_viewer.__get__(viewer))
    monkeypatch.setattr(imageviewer_module, "QMenu", lambda *_args: object())

    ImageViewer._create_viewer_context_menu(viewer)

    assert menu_structure[0]["text"] == i18nc("@action:inmenu", "View")
    assert menu_structure[1] == "separator"

    def contains_comparison_mode(items):
        return any(
            item.get("text") == i18nc("@action:inmenu", "Comparison Mode")
            or contains_comparison_mode(item.get("submenu", []))
            for item in items if isinstance(item, dict))

    assert not contains_comparison_mode(menu_structure)
    menu_structure[0]["slot"]()
    main_window.open_viewer_for_paths.assert_called_once_with(
        viewer.controller.image_list, 1)
    app.processEvents()


def test_open_viewer_for_path_preserves_visible_navigation_list():
    paths = ["/first.png", "/current.png", "/last.png"]
    main_window = SimpleNamespace(
        get_visible_image_paths=lambda: paths,
        open_viewer_for_paths=Mock())

    MainWindow.open_viewer_for_path(main_window, "/current.png")

    main_window.open_viewer_for_paths.assert_called_once_with(paths, 1)


def test_open_viewer_for_paths_starts_at_requested_image(monkeypatch):
    paths = ["/first.png", "/current.png", "/last.png"]
    viewer = Mock()
    main_window = SimpleNamespace(
        cache=Mock(),
        viewers=[],
        _setup_viewer_sync=Mock())
    create_viewer = Mock(return_value=viewer)
    monkeypatch.setattr(app_module, "ImageViewer", create_viewer)

    result = MainWindow.open_viewer_for_paths(main_window, paths, 1)

    assert result is viewer
    create_viewer.assert_called_once_with(
        main_window.cache, paths, 1, None, 0, main_window)
    assert main_window.viewers == [viewer]
    main_window._setup_viewer_sync.assert_called_once_with(viewer)
    viewer.show.assert_called_once_with()


def test_face_context_menu_offers_person_recognition_removal(
        monkeypatch):
    app = QApplication.instance() or QApplication([])
    region = {"type": "Face"}
    viewer = SimpleNamespace(
        controller=SimpleNamespace(show_regions=True),
        canvas=SimpleNamespace(mapFromGlobal=lambda pos: pos),
        active_pane=SimpleNamespace(_get_clicked_face=lambda _pos: region),
        remove_person_recognition_data=Mock(),
        rename_face=Mock(),
        remove_region=Mock(),
    )
    menu_actions = []

    class FakeMenu:
        def __init__(self, *_args):
            pass

        def addAction(self, text):
            action = SimpleNamespace(text=text)
            menu_actions.append(action)
            return action

        def exec(self, *_args):
            return menu_actions[-1]

        def deleteLater(self):
            pass

    monkeypatch.setattr(imageviewer_module, "QMenu", FakeMenu)
    event = Mock()
    event.globalPos.return_value = object()

    assert ImageViewer._show_face_context_menu(viewer, event) is True
    assert menu_actions[-1].text == i18nc("@label", "Delete person recognition data")
    viewer.remove_person_recognition_data.assert_called_once_with(region)
    app.processEvents()


def test_closing_region_menu_does_nothing(monkeypatch):
    """Closing the menu of a non-face region must not act on the region."""
    app = QApplication.instance() or QApplication([])
    region = {"type": "Pet"}
    viewer = SimpleNamespace(
        controller=SimpleNamespace(show_regions=True),
        canvas=SimpleNamespace(mapFromGlobal=lambda pos: pos),
        active_pane=SimpleNamespace(_get_clicked_face=lambda _pos: region),
        remove_person_recognition_data=Mock(),
        rename_face=Mock(),
        remove_region=Mock(),
    )

    class FakeMenu:
        def __init__(self, *_args):
            pass

        def addAction(self, *args):
            return SimpleNamespace(text=args[-1])

        def addSeparator(self):
            pass

        def exec(self, *_args):
            return None

        def deleteLater(self):
            pass

    monkeypatch.setattr(imageviewer_module, "QMenu", FakeMenu)
    event = Mock()
    event.globalPos.return_value = object()

    assert ImageViewer._show_face_context_menu(viewer, event) is True
    viewer.remove_person_recognition_data.assert_not_called()
    viewer.rename_face.assert_not_called()
    viewer.remove_region.assert_not_called()
    app.processEvents()
