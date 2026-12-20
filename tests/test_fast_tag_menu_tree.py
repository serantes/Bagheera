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


def _show(monkeypatch, tmp_path, plain,
          mru=("tag1/a/c", "tag1/b", "tag1/a/d"), assigned=b"tag1/b"):
    _qt_app()
    monkeypatch.setitem(APP_CONFIG, "plain_tags", plain)
    path = str(tmp_path / "one.jpg")
    open(path, "w").close()
    os.setxattr(path, XATTR_NAME, assigned)
    viewer = QWidget()
    viewer.main_win = _MainWin(list(mru))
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


def _entries(menu):
    return ["-" if a.isSeparator() else a.text() for a in menu.actions()]


def test_grouped_tags_toggle_full_tag(monkeypatch, tmp_path):
    viewer, manager, menu = _show(monkeypatch, tmp_path, False)
    # Latest tags, the groups, "Add tag" and the assigned tag by full name
    assert _entries(menu) == [
        "tag1/a/c\t1", "tag1/a/d\t2", "-", "tag1", "-", "&Add tag\tA", "-",
        "tag1/b"]

    # A submenu entry is not activated: it would open before the menu
    assert menu.activeAction().data() == "tag1/a/c"

    tag1_menu = menu.actions()[3].menu()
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


def test_grouped_menu_sections(monkeypatch, tmp_path):
    mru = ["f", "Group/b", "e", "d", "c", "Group/a", "b", "A"]
    viewer, manager, menu = _show(
        monkeypatch, tmp_path, False, mru=mru, assigned=b"Zeta,beta,e")
    # The 5 latest unassigned tags in MRU order, all of them in alphabetical
    # order, and the assigned ones by name
    assert _entries(menu) == [
        "f\t1", "Group/b\t2", "d\t3", "c\t4", "Group/a\t5", "-",
        "A", "b", "c", "d", "f", "Group", "-",
        "&Add tag\tA", "-",
        "beta", "e", "Zeta"]
    group_menu = menu.actions()[11].menu()
    assert _texts(group_menu) == ["a", "b"]
    assert menu.actions()[1].data() == "Group/b"


def test_grouped_menu_without_quick_tags(monkeypatch, tmp_path):
    viewer, manager, menu = _show(
        monkeypatch, tmp_path, False, mru=["x"], assigned=b"x")
    assert _entries(menu) == ["&Add tag\tA", "-", "x"]


def test_a_key_selects_add_tag(monkeypatch, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    viewer, manager, menu = _show(
        monkeypatch, tmp_path, False, mru=["Ana", "Alpha/x", "tag1/a/c"],
        assigned=b"")
    opened = []
    monkeypatch.setattr(
        manager, "show_quick_tag_add_tag_dialog", lambda: opened.append(1))
    menu.show()
    QTest.keyClick(menu, Qt.Key_A)
    assert opened == [1]
    assert viewer.controller.toggled == []


def test_number_keys_set_the_latest_tags(monkeypatch, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    viewer, manager, menu = _show(monkeypatch, tmp_path, False)
    menu.show()
    # Only two latest tags: 3 does nothing
    QTest.keyClick(menu, Qt.Key_3)
    assert viewer.controller.toggled == []
    assert menu.isVisible()

    QTest.keyClick(menu, Qt.Key_2)
    assert viewer.controller.toggled == [("tag1/a/d", True)]
    assert viewer.main_win.added == ["tag1/a/d"]
    assert not menu.isVisible()


def test_keypad_number_keys(monkeypatch, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    viewer, manager, menu = _show(monkeypatch, tmp_path, False)
    menu.show()
    QTest.keyClick(menu, Qt.Key_1, Qt.KeypadModifier)
    assert viewer.controller.toggled == [("tag1/a/c", True)]


def test_number_keys_without_latest_tags(monkeypatch, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    viewer, manager, menu = _show(
        monkeypatch, tmp_path, False, mru=["x"], assigned=b"x")
    menu.show()
    QTest.keyClick(menu, Qt.Key_1)
    assert viewer.controller.toggled == []


def test_plain_menu_has_no_number_keys(monkeypatch, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    viewer, manager, menu = _show(monkeypatch, tmp_path, True)
    menu.show()
    QTest.keyClick(menu, Qt.Key_1)
    assert viewer.controller.toggled == []


def test_shortcut_column_has_no_ampersand(monkeypatch, tmp_path):
    # Breeze draws the shortcut column as is
    viewer, manager, menu = _show(monkeypatch, tmp_path, False)
    for action in menu.actions():
        assert "&" not in action.text().partition("\t")[2]
