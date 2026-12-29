"""Global shortcuts on bare keys wait while a tree or table has the focus."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QShortcut
from PySide6.QtWidgets import (
    QApplication, QListView, QTableWidget, QTreeView, QWidget)

from bagheeraview.core import app, imageviewer


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("view", [QTreeView, QTableWidget])
@pytest.mark.parametrize("key, modifiers, owned", [
    (Qt.Key_S, Qt.NoModifier, True),
    (Qt.Key_Q, Qt.ShiftModifier, True),
    (Qt.Key_Home, Qt.NoModifier, True),
    (Qt.Key_Delete, Qt.ShiftModifier, True),
    (Qt.Key_F5, Qt.NoModifier, False),
    (Qt.Key_A, Qt.ControlModifier, False),
    (Qt.Key_T, Qt.ControlModifier | Qt.ShiftModifier, False),
])
def test_tree_view_owns_bare_keys(qapp, view, key, modifiers, owned):
    assert app._tree_view_owns_key(
        view(), int(key), Qt.KeyboardModifiers(modifiers)) is owned
    assert not app._tree_view_owns_key(
        QListView(), int(key), Qt.KeyboardModifiers(modifiers))


@pytest.mark.parametrize("view", [QTreeView, QTableWidget])
def test_shortcut_does_not_run_while_tree_has_focus(qapp, monkeypatch, view):
    focus = [view()]
    monkeypatch.setattr(QApplication, "focusWidget",
                        staticmethod(lambda: focus[0]))
    triggered = []
    combo = (int(Qt.Key_S), Qt.KeyboardModifiers(Qt.NoModifier))
    controller = SimpleNamespace(
        main_win=None, _bookmark_shortcuts={},
        _shortcuts={combo: ("save_layout", True, "", "")},
        _actions={"save_layout": lambda: triggered.append(True)})

    app.AppShortcutController._activate_shortcut(controller, *combo)
    assert triggered == []

    focus[0] = QListView()
    app.AppShortcutController._activate_shortcut(controller, *combo)
    assert triggered == [True]


@pytest.mark.parametrize("view", [QTreeView, QTableWidget])
def test_bare_native_shortcuts_disabled_in_tree(qapp, monkeypatch, view):
    owner = QWidget()
    bare = QShortcut(owner)
    combined = QShortcut(owner)
    focus = [view()]
    monkeypatch.setattr(QApplication, "focusWidget",
                        staticmethod(lambda: focus[0]))
    controller = SimpleNamespace(
        _native_shortcuts=[bare, combined], _bare_native_shortcuts=[bare])

    app.AppShortcutController._update_shortcut_enabled_state(controller)
    assert not bare.isEnabled()
    assert combined.isEnabled()

    focus[0] = QListView()
    app.AppShortcutController._update_shortcut_enabled_state(controller)
    assert bare.isEnabled()
    assert combined.isEnabled()


def test_filmstrip_never_takes_the_focus(qapp):
    strip = imageviewer.FilmStripWidget(SimpleNamespace())
    assert strip.focusPolicy() == Qt.NoFocus
