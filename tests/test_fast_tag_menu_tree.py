import os
from collections import deque

from PySide6.QtWidgets import QApplication, QWidget

from bagheeraview.core import imageviewer
from bagheeraview.core.constants import APP_CONFIG, XATTR_NAME
from bagheeraview.core.imageviewer import FastTagManager, FastTagMenu


def _qt_app():
    return QApplication.instance() or QApplication([])


class _Controller:
    def __init__(self, path):
        self.path = path
        self.toggled = []

    def get_current_path(self):
        return self.path

    def toggle_tag(self, tag, checked):
        self.toggled.append((tag, checked))


class _MainWin:
    def __init__(self, mru):
        self.mru_tags = deque(mru)
        self.added = []

    def add_to_mru_tags(self, tag):
        self.added.append(tag)

    def update_metadata_for_path(self, path):
        pass


def _show(monkeypatch, tmp_path, plain):
    _qt_app()
    monkeypatch.setitem(APP_CONFIG, "plain_tags", plain)
    path = str(tmp_path / "one.jpg")
    open(path, "w").close()
    os.setxattr(path, XATTR_NAME, b"tag1/b")
    viewer = QWidget()
    viewer.main_win = _MainWin(["tag1/a/c", "tag1/b", "tag1/a/d"])
    viewer.controller = _Controller(path)
    viewer.update_status_bar = lambda: None
    shown = []
    monkeypatch.setattr(
        imageviewer.FastTagMenu, "exec", lambda menu, pos: shown.append(menu))
    manager = FastTagManager(viewer)
    manager.show_menu()
    return viewer, manager, shown[0]


def _texts(menu):
    return [a.text() for a in menu.actions() if not a.isSeparator()]


def test_plain_tags_lists_full_names(monkeypatch, tmp_path):
    viewer, _manager, menu = _show(monkeypatch, tmp_path, True)
    assert _texts(menu)[:2] == ["tag1/a/c", "tag1/a/d"]
    assert _texts(menu)[-1] == "tag1/b"


def test_grouped_tags_toggle_full_tag(monkeypatch, tmp_path):
    viewer, manager, menu = _show(monkeypatch, tmp_path, False)
    texts = _texts(menu)
    assert texts[0] == "tag1"
    # The assigned tag keeps its full name
    assert texts[-1] == "tag1/b"

    # A submenu entry is not activated: it would open before the menu
    assert menu.activeAction() is not None
    assert menu.activeAction().menu() is None

    tag1_menu = menu.actions()[0].menu()
    assert isinstance(tag1_menu, FastTagMenu)
    assert _texts(tag1_menu) == ["a"]
    a_menu = tag1_menu.actions()[0].menu()
    assert isinstance(a_menu, FastTagMenu)
    assert _texts(a_menu) == ["c", "d"]

    c_action = a_menu.actions()[0]
    c_action.setChecked(True)
    manager.on_tag_toggled(c_action)
    assert viewer.controller.toggled == [("tag1/a/c", True)]
    assert viewer.main_win.added == ["tag1/a/c"]
