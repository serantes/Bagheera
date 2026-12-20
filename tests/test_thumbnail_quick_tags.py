import os
from collections import deque
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication, QMenu

from bagheeraview.core import app as app_module
from bagheeraview.core.app import MainWindow
from bagheeraview.core.constants import XATTR_NAME
from bagheeraview.core.i18n import i18nc


def _qt_app():
    return QApplication.instance() or QApplication([])


def test_thumbnail_quick_tags_menu_shows_mru_and_selected_tags(monkeypatch):
    _qt_app()
    tags_by_path = {
        "/images/one.jpg": ["shared", "only-one"],
        "/images/two.jpg": ["shared"],
    }
    monkeypatch.setattr(
        app_module, "load_common_metadata",
        lambda path: SimpleNamespace(tags=tags_by_path[path]))

    window = SimpleNamespace(
        _path_to_model_index={},
        mru_tags=deque(["recent", "shared"]),
    )
    menu = QMenu()
    MainWindow.add_thumbnail_quick_tags_menu(
        window, menu, list(tags_by_path))

    quick_menu = menu.actions()[0].menu()
    assert menu.actions()[0].text() == i18nc("@label", "Quick Tags")
    actions = {
        action.text(): action
        for action in quick_menu.actions()
        if not action.isSeparator()
    }
    assert actions["recent"].isCheckable()
    assert not actions["recent"].isChecked()
    assert actions["shared"].isChecked()
    assert actions["only-one"].isCheckable()
    assert "&Add tag\tA" in actions


def test_thumbnail_quick_tag_applies_to_all_selected_images(tmp_path):
    refreshed = []
    mru = []
    window = SimpleNamespace(
        add_to_mru_tags=mru.append,
        update_metadata_for_path=lambda path, refresh=True: refreshed.append(path),
        _refresh_after_metadata_change=lambda: refreshed.append("refresh"),
    )
    paths = [str(tmp_path / name) for name in ("one.jpg", "two.jpg")]
    for path in paths:
        open(path, "w").close()
        os.setxattr(path, XATTR_NAME, b"existing")
    MainWindow.apply_quick_tag_to_selection(window, "new", True, paths)

    assert [os.getxattr(path, XATTR_NAME) for path in paths] == [
        b"existing,new", b"existing,new"]
    # Per-path updates, then a single sidebar/filter refresh
    assert refreshed == paths + ["refresh"]
    assert mru == ["new"]


def _menu_tree(menu):
    """Entries of ``menu`` as text, with submenus as (title, entries)."""
    tree = []
    for action in menu.actions():
        if action.isSeparator():
            continue
        if action.menu():
            tree.append((action.text(), _menu_tree(action.menu())))
        else:
            tree.append(action.text())
    return tree


def test_quick_tag_tree_groups_tags_by_level():
    from bagheeraview.core.widgets import add_quick_tag_tree
    _qt_app()
    added = {}

    def add_action(target, label, tag):
        added[label, tag] = target
        return target.addAction(label)

    menu = QMenu()
    add_quick_tag_tree(
        menu, ["tag1/a/c", "other", "tag1/b", "tag1", "tag1/a/d", "Beta/x",
               "R&D"],
        add_action)

    # Alphabetical at every level, ignoring case
    assert _menu_tree(menu) == [
        ("Beta", ["x"]),
        "other",
        "R&&D",
        ("tag1", ["tag1", ("a", ["c", "d"]), "b"]),
    ]
    assert ("c", "tag1/a/c") in added
    assert ("tag1", "tag1") in added
    assert ("R&&D", "R&D") in added


def test_thumbnail_quick_tags_grouped_when_not_plain(monkeypatch, tmp_path):
    _qt_app()
    monkeypatch.setitem(app_module.APP_CONFIG, "plain_tags", False)
    path = str(tmp_path / "one.jpg")
    monkeypatch.setattr(
        app_module, "load_common_metadata",
        lambda path: SimpleNamespace(tags=["tag1/b", "Zeta", "alpha"]))
    applied = []
    mru = ["m6/x", "tag1/a/c", "tag1/b", "m5", "m4", "tag1/a/d", "m3"]
    window = SimpleNamespace(
        _path_to_model_index={},
        mru_tags=deque(mru),
        apply_quick_tag_to_selection=lambda tag, checked, paths:
            applied.append((tag, checked)),
    )
    menu = QMenu()
    MainWindow.add_thumbnail_quick_tags_menu(window, menu, [path])

    quick_menu = menu.actions()[0].menu()
    entries = [a for a in quick_menu.actions()]
    kinds = ["-" if a.isSeparator() else a.text() for a in entries]
    # The 5 latest unassigned tags, all of them grouped, "Add tag" and
    # the assigned tags by name
    assert kinds[:6] == [
        "m6/x\t1", "tag1/a/c\t2", "m5\t3", "m4\t4", "tag1/a/d\t5", "-"]
    assert _menu_tree(quick_menu) == [
        "m6/x\t1", "tag1/a/c\t2", "m5\t3", "m4\t4", "tag1/a/d\t5",
        "m3", "m4", "m5", ("m6", ["x"]), ("tag1", [("a", ["c", "d"])]),
        "&Add tag\tA",
        "alpha", "tag1/b", "Zeta",
    ]
    assert kinds.count("-") == 3

    tag1_action = next(a for a in entries if a.text() == "tag1")
    c_action = tag1_action.menu().actions()[0].menu().actions()[0]
    c_action.trigger()
    assert applied == [("tag1/a/c", True)]

    # The keys 1 to 5 set the latest tags
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    quick_menu.show()
    QTest.keyClick(quick_menu, Qt.Key_3)
    assert applied[-1] == ("m5", True)
    assert not quick_menu.isVisible()


def test_mnemonic_hint_shows_the_key_of_the_mnemonic():
    from bagheeraview.core.widgets import with_mnemonic_hint
    assert with_mnemonic_hint("&Add tag") == "&Add tag\tA"
    assert with_mnemonic_hint("Eng&adir etiqueta") == "Eng&adir etiqueta\tA"
    assert with_mnemonic_hint("R&&D &tags") == "R&&D &tags\tT"
    assert with_mnemonic_hint("R&&D") == "R&&D"
    assert with_mnemonic_hint("Add tag") == "Add tag"
