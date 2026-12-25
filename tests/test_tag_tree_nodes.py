"""Building of the tag tree: each tag has one node in each branch."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from bagheerainfo.core import store as store_module
from bagheeraview.core import widgets
from bagheeraview.core.aliasui import ALIAS_OF_ROLE

TAGS = ["People", "People/Clarke", "People/Lem/Stanislaw", "Places/Madrid",
        "Clarke/People", "a//b"]


@pytest.fixture
def tag_widget(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    path = str(tmp_path / "info")
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH", path)
    monkeypatch.setattr(widgets, "visible_tag_filters", lambda: ([], []))
    monkeypatch.setattr(widgets.TagEditWidget, "load_available_tags",
                        lambda self: setattr(self, "available_tags", list(TAGS)))
    widget = widgets.TagEditWidget()
    yield widget
    widget.deleteLater()
    QApplication.processEvents()
    store = store_module._STORES.pop(str(path), None)
    if store is not None:
        store.env.close()


def _tree(root):
    """The texts below a node, with the aliases marked."""
    result = []
    for row in range(root.rowCount()):
        child = root.child(row, 0)
        text = child.text()
        result.append((f"={text}" if child.data(ALIAS_OF_ROLE) else text,
                       _tree(child)))
    return result


ALL = [("Clarke", [("People", [])]),
       ("People", [("Clarke", []), ("Lem", [("Stanislaw", [])])]),
       ("Places", [("Madrid", [])]),
       ("a", [("", [("b", [])])])]


def test_nodes_are_not_repeated(tag_widget):
    tag_widget.set_files_data({"/1": ["People/Clarke"]})
    assert _tree(tag_widget.root_all) == ALL
    assert _tree(tag_widget.root_favs) == [("People", [("Clarke", [])])]
    # Other files, a new tag, everything again and the filters.
    tag_widget.set_files_data({"/2": ["People/Lem/Stanislaw", "People/New"]})
    (name, used), = _tree(tag_widget.root_favs)  # In no order.
    assert name == "People"
    assert sorted(used) == [("Lem", [("Stanislaw", [])]), ("New", [])]
    assert _tree(tag_widget.root_all)[1] == (
        "People", [("Clarke", []), ("Lem", [("Stanislaw", [])]), ("New", [])])
    tag_widget.refresh_available_tags()
    (name, used), = _tree(tag_widget.root_favs)
    assert sorted(used) == [("Lem", [("Stanislaw", [])]), ("New", [])]
    assert len(_tree(tag_widget.root_all)) == len(ALL)


def test_nodes_are_made_again_after_filtering_the_tags(tag_widget, monkeypatch):
    tag_widget.set_files_data({"/1": ["People/Clarke"]})
    monkeypatch.setattr(widgets, "visible_tag_filters", lambda: (["^People"], []))
    tag_widget.refresh_visible_tag_filters()
    assert _tree(tag_widget.root_all) == [ALL[1]]
    monkeypatch.setattr(widgets, "visible_tag_filters", lambda: ([], []))
    tag_widget.refresh_visible_tag_filters()
    assert _tree(tag_widget.root_all) == ALL
    assert _tree(tag_widget.root_favs) == [("People", [("Clarke", [])])]


def test_an_alias_is_not_taken_for_a_tag(tag_widget):
    # The alias of People is named like a tag that appears below it later.
    tag_widget.tag_info_store.set_aliases("People", ["New"])
    tag_widget.set_files_data({"/1": []})
    assert _tree(tag_widget.root_all)[1][1][0] == ("=New", [])
    tag_widget.set_files_data({"/1": ["People/New"]})
    names = [name for name, _children in _tree(tag_widget.root_all)[1][1]]
    assert names == ["=New", "Clarke", "Lem", "New"]
    node = tag_widget.item_mapping["People/New"][0]
    assert node.data(ALIAS_OF_ROLE) is None and node.checkState() == Qt.Checked
