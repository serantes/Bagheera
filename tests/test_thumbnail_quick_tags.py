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
    assert i18nc("@label", "Add tag") in actions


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
        menu, ["tag1/a/c", "other", "tag1/b", "tag1", "tag1/a/d"], add_action)

    assert _menu_tree(menu) == [
        ("tag1", ["tag1", ("a", ["c", "d"]), "b"]),
        "other",
    ]
    assert ("c", "tag1/a/c") in added
    assert ("tag1", "tag1") in added


def test_thumbnail_quick_tags_grouped_when_not_plain(monkeypatch, tmp_path):
    _qt_app()
    monkeypatch.setitem(app_module.APP_CONFIG, "plain_tags", False)
    path = str(tmp_path / "one.jpg")
    monkeypatch.setattr(
        app_module, "load_common_metadata",
        lambda path: SimpleNamespace(tags=["tag1/b"]))
    applied = []
    window = SimpleNamespace(
        _path_to_model_index={},
        mru_tags=deque(["tag1/a/c", "tag1/b", "tag1/a/d"]),
        apply_quick_tag_to_selection=lambda tag, checked, paths:
            applied.append((tag, checked)),
    )
    menu = QMenu()
    MainWindow.add_thumbnail_quick_tags_menu(window, menu, [path])

    quick_menu = menu.actions()[0].menu()
    tree = _menu_tree(quick_menu)
    # The assigned tag stays out of the groups, by its full name
    assert tree[0] == ("tag1", [("a", ["c", "d"])])
    assert tree[-1] == "tag1/b"

    c_action = quick_menu.actions()[0].menu().actions()[0].menu().actions()[0]
    c_action.trigger()
    assert applied == [("tag1/a/c", True)]
