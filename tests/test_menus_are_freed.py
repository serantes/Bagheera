"""The menus that are made each time they are shown go away when they close."""
import ast
import os
from pathlib import Path

import pytest
import shiboken6
from PySide6.QtCore import QEvent, QItemSelectionModel, QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QContextMenuEvent, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from bagheeraview.core import (
    app, filesystemwatcher, imagescanner, imageviewer, metadatamanager)
from bagheeraview.core.i18n import i18nc

SOURCES = Path(app.__file__).parents[2]


@pytest.fixture
def paths(tmp_path):
    """Three images."""
    folder = tmp_path / "photos"
    folder.mkdir()
    result = []
    for name in "abc":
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
    # It asks the desktop for the programs of each type of file.
    monkeypatch.setattr(
        app.MainWindow, "populate_open_with_submenu",
        lambda _self, menu, *_args, **_kwargs: menu.addAction("Program"))
    win = app.MainWindow(
        imagescanner.ThumbnailCache(), [], imagescanner.ThreadPoolManager(), None)
    win.found_items_data = []
    for path in paths:
        info = os.stat(path)
        win.found_items_data.append(
            (path, None, info.st_mtime, [], 0, info.st_ino, info.st_dev))
    win._known_paths = set(paths)
    win.rebuild_view(full_reset=True)
    win.show()
    QApplication.processEvents()
    try:
        yield win
    finally:
        for viewer in list(win.viewers):
            viewer.close()
        win.perform_shutdown()
        win.deleteLater()
        QApplication.processEvents()


@pytest.fixture
def shown(monkeypatch):
    """The entries of each menu shown; the menus close with no choice."""
    menus = []

    class Menu(QMenu):
        def exec(self, *_args):
            menus.append([action.text() for action in self.actions()])

    monkeypatch.setattr(app, "QMenu", Menu)
    monkeypatch.setattr(imageviewer, "QMenu", Menu)
    monkeypatch.setattr(imageviewer.FastTagMenu, "exec", Menu.exec)
    return menus


def _select(window, path):
    index = window.proxy_model.mapFromSource(
        app._model_index(window._path_to_model_index[path]))
    window.thumbnail_view.selectionModel().setCurrentIndex(
        index, QItemSelectionModel.ClearAndSelect)
    return index


def _context_menu_event():
    return QContextMenuEvent(
        QContextMenuEvent.Reason.Mouse, QPoint(5, 5), QPoint(5, 5))


def _main_menu(window, _paths):
    return window, window.show_main_menu


def _image_menu(window, paths):
    index = _select(window, paths[1])
    position = window.thumbnail_view.visualRect(index).center()
    return window, lambda: window.show_context_menu(position)


def _folder_menu(window, paths):
    index = _select(window, paths[1])
    return window, lambda: window.show_directory_context_menu(index, QPoint())


def _viewer_menu(window, paths):
    viewer = window.open_viewer_for_paths(paths, 1)
    return viewer, lambda: viewer.contextMenuEvent(_context_menu_event())


def _crop_menu(window, paths):
    viewer = window.open_viewer_for_paths(paths, 1)
    return viewer, lambda: viewer.show_crop_menu(QPoint())


def _quick_tags_menu(window, paths):
    window.mru_tags.extend(["Beach", "Person/Ana", "Person/Friends/Eva"])
    viewer = window.open_viewer_for_paths(paths, 1)
    return viewer, viewer.fast_tag_manager.show_menu


def _filmstrip_menu(window, paths):
    window.show_filmstrip = True
    viewer = window.open_viewer_for_paths(paths, 1)
    strip = viewer.filmstrip
    strip.setCurrentIndex(strip.model().index(1, 0))
    return viewer, lambda: strip.contextMenuEvent(_context_menu_event())


def _menu_parts(window):
    """Count what the menus have left in a window."""
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    return {kind.__name__: len(window.findChildren(kind))
            for kind in (QMenu, QAction, QActionGroup)}


@pytest.mark.parametrize("prepare", [
    _main_menu, _image_menu, _folder_menu, _viewer_menu, _crop_menu,
    _quick_tags_menu, _filmstrip_menu])
def test_a_menu_leaves_nothing_when_it_closes(window, paths, shown, prepare):
    """Each one used to stay in its window, with its entries, until it closed."""
    parent, open_menu = prepare(window, paths)
    before = _menu_parts(parent)
    for _ in range(3):
        open_menu()
    assert _menu_parts(parent) == before
    # And it was the same menu, with all its entries, each time.
    assert len(shown) == 3
    assert shown[0] and shown[0] == shown[1] == shown[2]


def test_no_menu_is_made_when_nothing_is_selected(window, shown):
    before = _menu_parts(window)
    window.thumbnail_view.clearSelection()
    window.show_context_menu(QPoint(-1, -1))
    assert shown == []
    assert _menu_parts(window) == before


def test_the_language_can_still_be_chosen(window, monkeypatch):
    """Its entries go now with the menu, not with the window."""
    chosen = []
    monkeypatch.setattr(app.MainWindow, "_on_language_changed",
                        lambda _self, action: chosen.append(action.data()))

    class Menu(QMenu):
        def exec(self, *_args):
            languages = next(
                action.menu() for action in self.actions()
                if action.text() == i18nc("@title:menu", "Language"))
            actions = languages.actions()
            assert [action.data() for action in actions] == list(
                app.SUPPORTED_LANGUAGES)
            assert sum(action.isChecked() for action in actions) == 1
            other = next(
                action for action in actions if not action.isChecked())
            other.trigger()
            # They exclude one another.
            assert [action for action in actions if action.isChecked()] == [other]
            chosen.append(other.data())

    monkeypatch.setattr(app, "QMenu", Menu)
    window.show_main_menu()
    assert len(chosen) == 2 and chosen[0] == chosen[1]


def test_the_window_can_be_closed_with_its_menu_open(
        window, paths, monkeypatch):
    """The window waits for the menu, which has an event loop of its own."""
    errors = []
    monkeypatch.setattr("sys.excepthook", lambda *error: errors.append(error))
    viewer = window.open_viewer_for_paths(paths, 1)
    QApplication.processEvents()
    menus = []

    def close():
        menus.append(QApplication.activePopupWidget())
        viewer.close()
        QTest.keyClick(menus[0], Qt.Key_Escape)

    QTimer.singleShot(0, close)
    viewer.contextMenuEvent(_context_menu_event())
    assert menus and errors == []

    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QApplication.processEvents()
    assert not shiboken6.isValid(menus[0])
    assert not shiboken6.isValid(viewer)


# --- Every menu of the suite ---

def _called_menu(statement, method):
    """Return the name of the menu on which a statement calls a method."""
    for node in ast.walk(statement):
        if isinstance(node, ast.Call) \
                and isinstance(node.func, ast.Attribute) \
                and node.func.attr == method \
                and isinstance(node.func.value, ast.Name) \
                and "menu" in node.func.value.id:
            return node.func.value.id
    return None


def _menus_of_python(function):
    """Return the menus with no parent, which go away with their variable."""
    return {
        node.targets[0].id for node in ast.walk(function)
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
        and isinstance(node.targets[0], ast.Name)
        and getattr(node.value.func, "id", None) == "QMenu"
        and not node.value.args and not node.value.keywords}


def _blocks(function):
    """Yield each list of consecutive statements of a function."""
    for node in ast.walk(function):
        for field in ("body", "orelse", "finalbody"):
            block = getattr(node, field, None)
            if isinstance(block, list):
                yield block


def _shown_menus(path):
    """Yield the line that shows each menu of a module, and if it is freed."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef):
            continue
        freed_by_python = _menus_of_python(function)
        for block in _blocks(function):
            for number, statement in enumerate(block):
                if not isinstance(statement, (ast.Assign, ast.Expr, ast.Return)):
                    continue
                menu = _called_menu(statement, "exec")
                if menu is None:
                    continue
                following = block[number + 1:number + 2]
                yield statement.lineno, menu in freed_by_python or (
                    bool(following)
                    and _called_menu(following[0], "deleteLater") == menu)


def test_every_menu_is_freed_after_it_is_shown():
    """A menu made to be shown once ends with ``menu.deleteLater()``."""
    menus = {
        f"{path.relative_to(SOURCES)}:{line}": freed
        for path in sorted(SOURCES.rglob("*.py"))
        for line, freed in _shown_menus(path)}
    assert len(menus) > 20
    assert [place for place, freed in menus.items() if not freed] == []


def test_the_menu_of_an_image_exports_the_metadata_of_the_selected_ones(
        window, paths, monkeypatch):
    class Menu(QMenu):
        def exec(self, *_args):
            [modify] = [action.menu() for action in self.actions()
                        if action.text() == "Modify Image"]
            modify.actions()[-1].trigger()

    monkeypatch.setattr(app, "QMenu", Menu)
    index = _select(window, paths[1])
    other = window.proxy_model.mapFromSource(
        app._model_index(window._path_to_model_index[paths[2]]))
    window.thumbnail_view.selectionModel().select(other, QItemSelectionModel.Select)
    window.show_context_menu(window.thumbnail_view.visualRect(index).center())
    dialog = window.export_metadata_dialog
    assert dialog.isVisible()
    assert sorted(dialog._paths) == paths[1:]
    dialog.reject()
