"""The context menus act on what was clicked, not on a stale model index."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, QSortFilterProxyModel
from PySide6.QtGui import QContextMenuEvent, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QListView, QMenu, QWidget

from bagheerainfo.core import store as store_module
from bagheeraview.core import app as app_module
from bagheeraview.core import widgets
from bagheeraview.core.app import MainWindow, _RowRef
from bagheeraview.core.constants import ITEM_TYPE_ROLE, PATH_ROLE

TAG = "People/Ana"
ALIAS = "Anita"
SEARCH = 'search:/tags="People/Ana"'


def _choosing_menu(entry, while_open):
    """Return a QMenu class whose menus choose an entry without a user."""

    class Menu(QMenu):
        def exec(self, *_args):
            while_open()
            action = next(action for action in self.actions()
                          if action.text() == entry)
            action.trigger()
            return action

    return Menu


@pytest.fixture
def tag_tree(tmp_path, monkeypatch):
    """Return the tag tree, and the list where its handlers leave a trace."""
    path = str(tmp_path / "info")
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH", path)
    monkeypatch.setattr(
        widgets.TagEditWidget, "load_available_tags",
        lambda self: setattr(self, "available_tags", [TAG]))
    store = store_module.get_store(path)
    store.set_aliases(TAG, [ALIAS])
    calls = []

    def recorder(name):
        return lambda *args, **kwargs: calls.append((name, args, kwargs))

    widget = widgets.TagEditWidget()
    widget.main_win = SimpleNamespace(
        process_term=recorder("search"),
        search_input=SimpleNamespace(currentText=lambda: ""),
        add_to_mru_tags=recorder("add quick tag"),
        mru_tags=[TAG], save_config=recorder("save config"))
    monkeypatch.setattr(widget, "_rename_tag", recorder("rename"))
    monkeypatch.setattr(widget, "_store_aliases", recorder("aliases"))
    monkeypatch.setattr(widgets, "ask_alias", lambda *_args: "New")
    monkeypatch.setattr(widgets, "select_view_mode", recorder("group"))
    monkeypatch.setattr("subprocess.Popen", recorder("process"))

    class Editor:
        def __init__(self, tag, *_args, **_kwargs):
            calls.append(("information", (tag,), {}))
            self.information_changed = self.aliases_changed = \
                SimpleNamespace(connect=lambda _slot: None)
            self.editor = None

        def setAttribute(self, *_args):
            pass

        def show(self):
            pass

    monkeypatch.setattr("bagheerainfo.gui.card.TagInformationEditor", Editor)
    yield widget, calls
    widget.deleteLater()
    if store_module._STORES.pop(store.path, None) is not None:
        store.env.close()


TAG_ENTRIES = {
    "Search by this tag": ("search", (SEARCH,), {}),
    "Add AND this tag to search": ("search", (SEARCH,), {}),
    "Add OR this tag to search": ("search", (SEARCH,), {}),
    "Search by this tag on a new session": (
        "process", ([widgets.PROG_FILE_NAME, SEARCH],), {}),
    "Separate by this tag": ("group", None, {}),
    "Add tag to quick tags": ("add quick tag", (TAG,), {}),
    "Remove tag from quick tags": ("save config", (), {}),
    "Rename tag in all files": ("rename", (TAG,), {"all_files": True}),
    "Rename tag in viewed files only": ("rename", (TAG,), {"all_files": False}),
    "Add alias...": ("aliases", (TAG, [ALIAS, "New"]), {}),
    "Mark as real name": ("aliases", (TAG, [ALIAS]), {"real_name": "Ana"}),
    "Convert into alias of...": ("rename", (TAG,), None),
    "Edit tag information": ("information", (TAG,), {}),
}
ALIAS_ENTRIES = {
    "Search by this tag": ("search", (SEARCH,), {}),
    "Add AND this tag to search": ("search", (SEARCH,), {}),
    "Add OR this tag to search": ("search", (SEARCH,), {}),
    "Rename alias...": ("aliases", (TAG, ["New"]), {}),
    "Delete alias": ("aliases", (TAG, []), {}),
    "Mark as real name": ("aliases", (TAG, [ALIAS]), {"real_name": ALIAS}),
    "Use as tag name...": (
        "rename", (TAG,), {"new_tag": "People/Anita", "keep_old_name": True}),
    "Edit tag information": ("information", (TAG,), {}),
}


@pytest.mark.parametrize("on_alias, entry", [
    *((False, entry) for entry in TAG_ENTRIES),
    *((True, entry) for entry in ALIAS_ENTRIES)])
def test_tag_entries_work_after_the_tree_is_rebuilt(
        tag_tree, monkeypatch, on_alias, entry):
    widget, calls = tag_tree
    widget.set_files_data({"/x/a.jpg": [TAG]})
    # The branch of used tags is made again each time the selection changes.
    index = widget.proxy_model.mapFromSource(widget.item_mapping[TAG][1].index())
    if on_alias:
        index = index.model().index(0, 0, index)
        assert index.data() == ALIAS

    monkeypatch.setattr(widgets, "QMenu", _choosing_menu(
        entry, lambda: widget.set_files_data({"/x/b.jpg": ["Places/Home"]})))
    monkeypatch.setattr(widget.tree_view, "indexAt", lambda _position: index)
    widget.tree_view.contextMenuEvent(QContextMenuEvent(
        QContextMenuEvent.Reason.Mouse, QPoint(5, 5), QPoint(5, 5)))

    name, args, kwargs = (ALIAS_ENTRIES if on_alias else TAG_ENTRIES)[entry]
    assert len(calls) == 1
    assert calls[0][0] == name
    if args is not None:
        assert calls[0][1] == args
    if kwargs is not None:
        assert calls[0][2] == kwargs


class _Window(QWidget):
    """The part of the main window that the menu of a thumbnail uses."""

    _proxy_index_of_path = MainWindow._proxy_index_of_path

    def __init__(self):
        super().__init__()
        self.thumbnail_model = QStandardItemModel(self)
        self.proxy_model = QSortFilterProxyModel(self)
        self.proxy_model.setSourceModel(self.thumbnail_model)
        self.thumbnail_view = QListView(self)
        self.thumbnail_view.setModel(self.proxy_model)
        self.opened = []

    def __getattr__(self, name):
        # Every other method of the window is only connected to an entry.
        if name.startswith("__") or name == "shortcut_controller":
            raise AttributeError(name)
        return lambda *_args, **_kwargs: None

    def fill(self, paths):
        self.thumbnail_model.clear()
        self._path_to_model_index = {}
        for path in paths:
            item = QStandardItem(path)
            item.setData(path, PATH_ROLE)
            item.setData("thumbnail", ITEM_TYPE_ROLE)
            self.thumbnail_model.appendRow([item])
            self._path_to_model_index[path] = _RowRef(item)

    def open_viewer(self, proxy_index):
        self.opened.append(self.proxy_model.data(proxy_index, PATH_ROLE)
                           if proxy_index.isValid() else None)

    open_in_fullscreen_viewer = open_viewer


@pytest.mark.parametrize("entry", ["View", "Open in Fullscreen Viewer"])
@pytest.mark.parametrize("still_there", [True, False])
def test_thumbnail_entries_work_after_the_view_is_rebuilt(
        monkeypatch, entry, still_there):
    window = _Window()
    window.fill([f"/x/{number}.jpg" for number in range(100)])
    window.thumbnail_view.setCurrentIndex(window.proxy_model.index(70, 0))
    paths = [f"/y/{number}.jpg" for number in range(20)]
    if still_there:
        paths.append("/x/70.jpg")
    monkeypatch.setattr(app_module, "QMenu", _choosing_menu(
        entry, lambda: window.fill(paths)))

    MainWindow.show_context_menu(window, QPoint(-1, -1))

    assert window.opened == ["/x/70.jpg" if still_there else None]
    window.deleteLater()
