"""The menu of a tag opens Bagheera Manager at it."""
import sys

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtWidgets import QMenu

from bagheerainfo.core import store as store_module
from bagheeraview.core import widgets

ENTRY = "Show in Bagheera Manager"


@pytest.fixture
def tag_widget(tmp_path, monkeypatch):
    path = str(tmp_path / "info")
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH", path)
    monkeypatch.setattr(
        widgets.TagEditWidget, "load_available_tags",
        lambda self: setattr(self, "available_tags", ["People/Ana"]))
    store = store_module.get_store(path)
    store.set_aliases("People/Ana", ["Anita"])
    created = []

    def create(**options):
        widget = widgets.TagEditWidget(**options)
        widget.resize(400, 400)
        widget.set_files_data({})
        widget.tree_view.expandAll()
        created.append(widget)
        return widget

    yield create
    for widget in created:
        widget.deleteLater()
    if store_module._STORES.pop(store.path, None) is not None:
        store.env.close()


def _open_menu(widget, monkeypatch, index, entry=ENTRY):
    """Choose an entry in the menu of an item; returns all the entries."""
    texts = []

    class Menu(QMenu):
        def exec(self, *_args):
            texts.extend(action.text() for action in self.actions())
            return next((action for action in self.actions()
                         if action.text() == entry), None)

    monkeypatch.setattr(widgets, "QMenu", Menu)
    view = widget.tree_view
    monkeypatch.setattr(view, "indexAt", lambda _position: index)
    view.contextMenuEvent(QContextMenuEvent(
        QContextMenuEvent.Reason.Mouse, QPoint(5, 5), QPoint(5, 5)))
    return texts


def _tag_index(widget):
    assert widget.select_tag("People/Ana")
    return widget.tree_view.currentIndex()


@pytest.mark.parametrize("standalone", [False, True])
@pytest.mark.parametrize("alias", [False, True])
def test_the_manager_is_opened_at_the_tag(
        tag_widget, monkeypatch, standalone, alias):
    """In Bagheera Image Viewer and in Bagheera Tags."""
    started = []
    monkeypatch.setattr(
        widgets.QProcess, "startDetached",
        lambda program, arguments: started.append((program, arguments)) or (True, 1))
    widget = tag_widget(standalone=standalone)
    index = _tag_index(widget)
    if alias:
        index = index.model().index(0, 0, index)
        assert index.data(widgets.ALIAS_OF_ROLE)

    assert ENTRY in _open_menu(widget, monkeypatch, index)

    assert started == [
        (sys.executable, ["-m", "bagheeramanager", "--tag=People/Ana"])]


def test_the_manager_does_not_offer_itself(tag_widget, monkeypatch):
    widget = tag_widget(browse=True)
    texts = _open_menu(widget, monkeypatch, _tag_index(widget))
    assert texts and ENTRY not in texts


def test_a_failed_start_is_told(tag_widget, monkeypatch):
    told = []
    monkeypatch.setattr(widgets.QProcess, "startDetached",
                        lambda *_args: (False, 0))
    monkeypatch.setattr(widgets.QMessageBox, "warning",
                        lambda *args: told.append(args[-1]))
    widget = tag_widget()
    widget.show_in_manager(_tag_index(widget))
    assert told == ["Bagheera Manager could not be started."]
