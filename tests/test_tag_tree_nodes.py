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
    assert _tree(tag_widget.root_favs) == [
        ("People", [("Lem", [("Stanislaw", [])]), ("New", [])])]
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


def _states(tag_widget, tag):
    """The check state of a tag under ALL TAGS and USED TAGS."""
    return [None if node is None else node.checkState() == Qt.Checked
            for node in tag_widget.item_mapping[tag]]


def test_a_tag_that_is_only_a_parent_can_be_checked(tag_widget):
    tag_widget.set_files_data({"/1": []})
    tag_widget.item_mapping["Places"][0].setCheckState(Qt.Checked)
    assert tag_widget.pending_changes() == {"Places": True}
    assert _states(tag_widget, "Places") == [True, True]
    # It does not stay checked for other files.
    tag_widget.set_files_data({"/2": []})
    assert tag_widget.pending_changes() == {}
    assert _states(tag_widget, "Places") == [False, None]


@pytest.mark.parametrize("tags", [
    ["Trips", "Trips/Lugo", "Trips/Lugo/Port"],
    ["Trips/Lugo/Port", "Trips/Lugo", "Trips"]])
def test_a_tag_and_its_parents_are_unchecked_in_any_order(tag_widget, tags):
    # None of them is in the index. The tree is already built.
    tag_widget.set_files_data({"/1": []})
    tag_widget.set_files_data({"/2": tags})
    for tag in sorted(tags):
        assert _states(tag_widget, tag) == [True, True]
        tag_widget.item_mapping[tag][1].setCheckState(Qt.Unchecked)
        assert _states(tag_widget, tag) == [False, False]
    assert tag_widget.pending_changes() == dict.fromkeys(tags, False)


def test_used_tags_are_sorted_for_every_selection(tag_widget):
    names = ["Zoo", "Beta", "Sea", "Alfa", "House", "Light", "Moon"]
    for number in range(3):
        tag_widget.set_files_data({f"/{number}": names})
        assert [name for name, _ in _tree(tag_widget.root_favs)] == sorted(names)


def test_other_files_leave_no_marks_of_the_previous_ones(tag_widget):
    def look(tag):
        node = tag_widget.item_mapping[tag][0]
        return (node.checkState() == Qt.Checked, node.font().italic(),
                node.data(Qt.ForegroundRole) is not None,
                [node.child(row, 0).checkState() == Qt.Checked
                 for row in range(node.rowCount())
                 if node.child(row, 0).data(ALIAS_OF_ROLE)])

    tag_widget.tag_info_store.set_aliases("People/Clarke", ["Sir Clarke"])
    tag_widget.set_files_data({"/1": ["People/Clarke"], "/2": ["Places/Madrid"]})
    assert look("People/Clarke") == (True, True, False, [True])
    tag_widget.item_mapping["People"][0].setCheckState(Qt.Checked)
    assert look("People") == (True, False, True, [])

    tag_widget.set_files_data({"/2": ["Places/Madrid"]})
    assert look("People/Clarke") == (False, False, False, [False])
    assert look("People") == (False, False, False, [])
    assert look("Places/Madrid") == (True, False, False, [])
    assert tag_widget.initial_states == {"Places/Madrid": True}


def test_only_the_nodes_that_change_are_visited(tag_widget, monkeypatch):
    tag_widget.set_files_data({"/1": ["People/Clarke"]})
    marked = []
    mark = tag_widget._mark_node
    monkeypatch.setattr(tag_widget, "_mark_node", lambda node, tag, *args: (
        marked.append(tag), mark(node, tag, *args)))
    tag_widget.set_files_data({"/2": ["Places/Madrid"]})
    assert set(marked) == {"People/Clarke", "Places/Madrid"}


def test_the_filter_finds_roots_tags_and_aliases(tag_widget):
    def rows(parent=None):
        model = tag_widget.proxy_model
        parent = parent or tag_widget.tree_view.rootIndex()
        return [(model.index(row, 0, parent).data(),
                 rows(model.index(row, 0, parent)))
                for row in range(model.rowCount(parent))]

    tag_widget.tag_info_store.set_aliases("Places/Madrid", ["Vílla (y corte)"])
    tag_widget.set_files_data({"/1": []})
    tag_widget.search_bar.setText("villa (Y")
    assert rows() == [("📂 ALL TAGS", [
        ("Places", [("Madrid", [("Vílla (y corte)", [])])])])]
    tag_widget.search_bar.setText("used tags")
    assert rows() == [("⭐ USED TAGS", [])]
    tag_widget.search_bar.setText("")
    assert len(rows()[1][1]) == len(ALL)
