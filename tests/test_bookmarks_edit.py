import json
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QInputDialog, QLineEdit, QMessageBox)

from bagheeraview.core import app, widgets


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def bookmarks_fixture(qapp, tmp_path, monkeypatch):
    bookmarks_path = tmp_path / "favorites.json"
    bookmarks_path.write_text(json.dumps([{
        "comment": "Old comment",
        "query": "old query",
        "shortcut": "Ctrl+1",
    }]), encoding="utf-8")
    monkeypatch.setattr(widgets, "BOOKMARKS_PATH", str(bookmarks_path))
    group = QComboBox()
    group.addItem("Flat", "flat")
    group.addItem("Folder", "folder")
    group.addItem("Day", "day")
    sort = QComboBox()
    sort.addItem("Name ascending", "name_asc")
    sort.addItem("Date descending", "date_desc")
    main_win = SimpleNamespace(
        view_mode_combo=group, sort_combo=sort,
        search_input=SimpleNamespace(currentText=lambda: "new query"),
        process_term=lambda term, **_kwargs: None,
        _remember_navigation_state=lambda: None,
        viewer_shortcuts={})
    return widgets.BookmarksWidget(main_win), bookmarks_path


def test_edit_bookmark_updates_comment_and_query(
        bookmarks_fixture, monkeypatch):
    bookmarks_widget, bookmarks_path = bookmarks_fixture
    dialog_minimum_width = []

    def accept_with_edits(dialog):
        dialog_minimum_width.append(dialog.minimumWidth())
        comment_edit, query_edit = dialog.findChildren(QLineEdit)
        comment_edit.setText("Updated comment")
        query_edit.setText("updated query")
        return QDialog.Accepted

    monkeypatch.setattr(QDialog, "exec", accept_with_edits)
    bookmarks_widget.tree.setCurrentItem(bookmarks_widget.tree.topLevelItem(0))

    bookmarks_widget.edit_bookmark()

    assert dialog_minimum_width == [500]
    assert bookmarks_widget.tree.topLevelItem(0).text(0) == "Updated comment"
    assert bookmarks_widget.tree.topLevelItem(0).toolTip(0) == "Updated comment"
    assert bookmarks_widget.tree.topLevelItem(0).text(1) == "updated query"
    assert bookmarks_widget.tree.topLevelItem(0).toolTip(1) == "updated query"
    saved = json.loads(bookmarks_path.read_text(encoding="utf-8"))
    assert saved == [{
        "comment": "Updated comment",
        "query": "updated query",
        "shortcut": "Ctrl+1",
    }]


def test_comment_column_minimum_width(bookmarks_fixture, qapp):
    widget, _path = bookmarks_fixture
    widget.resize(500, 300)
    widget.show()
    qapp.processEvents()
    assert widget.tree.columnWidth(0) >= 250

    widget.tree.setColumnWidth(0, 80)
    assert widget.tree.columnWidth(0) == 250
    widget.tree.setColumnWidth(1, 80)
    assert widget.tree.columnWidth(1) == 80

    widget.resize(1200, 300)
    qapp.processEvents()
    assert widget.tree.columnWidth(0) > 250
    widget.resize(500, 300)
    qapp.processEvents()
    assert widget.tree.columnWidth(0) == 250
    widget.close()


def test_edit_bookmark_cancel_keeps_values(bookmarks_fixture, monkeypatch):
    bookmarks_widget, _bookmarks_path = bookmarks_fixture
    monkeypatch.setattr(QDialog, "exec", lambda _dialog: QDialog.Rejected)
    bookmarks_widget.tree.setCurrentItem(bookmarks_widget.tree.topLevelItem(0))

    bookmarks_widget.edit_bookmark()

    assert bookmarks_widget.tree.topLevelItem(0).text(0) == "Old comment"
    assert bookmarks_widget.tree.topLevelItem(0).text(1) == "old query"


def test_add_overwrite_and_reorder_preserve_view_options(
        bookmarks_fixture, monkeypatch):
    widget, path = bookmarks_fixture
    monkeypatch.setattr(QInputDialog, "getText", lambda *args: ("Comment", True))
    widget.main_win.view_mode_combo.setCurrentIndex(1)
    widget.main_win.sort_combo.setCurrentIndex(1)
    widget.add_bookmark()
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved[1] == {
        "comment": "Comment", "query": "new query", "shortcut": "",
        "group": "folder", "sort": "date_desc",
    }

    widget.main_win.view_mode_combo.setCurrentIndex(2)
    widget.main_win.sort_combo.setCurrentIndex(0)
    widget.overwrite_bookmark()
    widget.move_up()
    widget.refresh_list()
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert (saved[0]["group"], saved[0]["sort"]) == ("day", "name_asc")
    assert widget.tree.topLevelItem(0).text(3) == "Day"
    assert widget.tree.topLevelItem(0).text(4) == "Name ascending"
    assert "group" not in saved[1] and "sort" not in saved[1]


def test_edit_options_can_be_selected_and_cleared_independently(
        bookmarks_fixture, monkeypatch):
    widget, path = bookmarks_fixture
    widget.tree.setCurrentItem(widget.tree.topLevelItem(0))

    def select_options(dialog):
        group, sort = dialog.findChildren(QComboBox)
        assert group.currentData() is None
        assert sort.currentData() is None
        group.setCurrentIndex(group.findData("flat"))
        sort.setCurrentIndex(sort.findData("date_desc"))
        return QDialog.Accepted

    monkeypatch.setattr(QDialog, "exec", select_options)
    widget.edit_bookmark()
    saved = json.loads(path.read_text(encoding="utf-8"))[0]
    assert saved["group"] == "flat"
    assert saved["sort"] == "date_desc"

    def clear_group(dialog):
        group, sort = dialog.findChildren(QComboBox)
        assert group.currentData() == "flat"
        assert sort.currentData() == "date_desc"
        group.setCurrentIndex(0)
        return QDialog.Accepted

    monkeypatch.setattr(QDialog, "exec", clear_group)
    widget.edit_bookmark()
    widget.refresh_list()
    saved = json.loads(path.read_text(encoding="utf-8"))[0]
    assert "group" not in saved
    assert saved["sort"] == "date_desc"
    assert widget.tree.topLevelItem(0).text(3) == ""
    widget.tree.setCurrentItem(widget.tree.topLevelItem(0))
    widget.main_win.view_mode_combo.setCurrentIndex(2)
    widget.main_win.sort_combo.setCurrentIndex(0)
    widget.load_selected()
    assert widget.main_win.view_mode_combo.currentData() == "day"
    assert widget.main_win.sort_combo.currentData() == "date_desc"


def test_load_and_shortcut_apply_bookmark_options(
        bookmarks_fixture, monkeypatch):
    widget, path = bookmarks_fixture
    group = widget.main_win.view_mode_combo
    sort = widget.main_win.sort_combo
    terms = []
    widget.main_win.process_term = lambda term, **_kwargs: terms.append(
        (term, group.currentData(), sort.currentData()))
    widget.tree.setCurrentItem(widget.tree.topLevelItem(0))

    group.setCurrentIndex(1)
    sort.setCurrentIndex(1)
    widget.load_selected()
    assert terms == [("old query", "folder", "date_desc")]
    assert (group.currentData(), sort.currentData()) == ("folder", "date_desc")

    bookmarks = [{
        "query": "other query", "comment": "Other", "shortcut": "Ctrl+1",
        "group": "flat", "sort": "name_asc",
    }]
    path.write_text(json.dumps(bookmarks), encoding="utf-8")
    widget.refresh_list()
    widget.tree.setCurrentItem(widget.tree.topLevelItem(0))
    widget.load_selected()
    assert terms[-1] == ("other query", "flat", "name_asc")
    assert (group.currentData(), sort.currentData()) == ("flat", "name_asc")

    group.setCurrentIndex(1)
    sort.setCurrentIndex(1)
    controller = SimpleNamespace(
        main_win=widget.main_win, _bookmark_shortcuts={}, _shortcuts={},
        _refresh_native_shortcuts=lambda: None)
    monkeypatch.setattr(app, "BOOKMARKS_PATH", str(path))
    app.AppShortcutController.refresh_bookmark_shortcuts(controller)
    sequence = QKeySequence("Ctrl+1")
    key = int(sequence[0].key())
    modifiers = Qt.KeyboardModifiers(sequence[0].keyboardModifiers())
    app.AppShortcutController._activate_shortcut(controller, key, modifiers)
    assert terms[-1] == ("other query", "flat", "name_asc")
    assert (group.currentData(), sort.currentData()) == ("flat", "name_asc")
    assert "other query" in app.AppShortcutController.check_conflict(
        controller, key, modifiers)

    path.write_text(json.dumps([{
        "query": "legacy", "comment": "Old", "shortcut": "Ctrl+1"}]),
        encoding="utf-8")
    app.AppShortcutController.refresh_bookmark_shortcuts(controller)
    group.setCurrentIndex(2)
    sort.setCurrentIndex(1)
    app.AppShortcutController._activate_shortcut(controller, key, modifiers)
    assert terms[-1] == ("legacy", "day", "date_desc")
    assert (group.currentData(), sort.currentData()) == ("day", "date_desc")


def test_layout_bookmark_options_override_restored_layout(bookmarks_fixture):
    widget, _path = bookmarks_fixture
    group = widget.main_win.view_mode_combo
    sort = widget.main_win.sort_combo

    def restore_layout(_term, **_kwargs):
        group.setCurrentIndex(1)
        sort.setCurrentIndex(1)

    widget.main_win.process_term = restore_layout
    widget.run_bookmark({
        "query": "layout:/example", "group": "flat", "sort": "name_asc"})
    assert (group.currentData(), sort.currentData()) == ("flat", "name_asc")


# --- Folders ---

def _bookmark(query, *folder):
    record = {"comment": query.upper(), "query": query, "shortcut": ""}
    return {**record, "folder": list(folder)} if folder else record


TREE = [
    _bookmark("first"),
    {"folder": ["Trips"]},
    _bookmark("rome", "Trips"),
    {"folder": ["Trips", "2024"]},
    _bookmark("oslo", "Trips", "2024"),
    {"folder": ["Empty"]},
    _bookmark("last"),
]


@pytest.fixture
def tree_fixture(bookmarks_fixture, monkeypatch):
    widget, path = bookmarks_fixture
    monkeypatch.setattr(widgets, "APP_CONFIG", {})
    path.write_text(json.dumps(TREE), encoding="utf-8")
    widget.refresh_list()
    return widget, path


def _saved(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _item(widget, name):
    return next(item for item, _path in widget._walk() if item.text(0) == name)


def _select(widget, name):
    widget.tree.setCurrentItem(_item(widget, name))


def _answer(monkeypatch, text):
    monkeypatch.setattr(QInputDialog, "getText", lambda *_args: (text, True))


def test_folders_are_read_and_saved(tree_fixture):
    widget, path = tree_fixture
    assert widget.tree.topLevelItemCount() == 4
    assert _item(widget, "OSLO").parent().parent() is _item(widget, "Trips")
    widget.save_bookmarks()
    assert _saved(path) == TREE


def test_folder_without_record_or_with_invalid_path(tree_fixture):
    widget, path = tree_fixture
    path.write_text(json.dumps([
        _bookmark("a", "New", "Inner"), {**_bookmark("b"), "folder": "x"}]))
    widget.refresh_list()
    widget.save_bookmarks()
    assert _saved(path) == [
        {"folder": ["New"]}, {"folder": ["New", "Inner"]},
        _bookmark("a", "New", "Inner"), _bookmark("b")]


def test_new_items_go_to_the_selected_folder(tree_fixture, monkeypatch):
    widget, path = tree_fixture
    _answer(monkeypatch, "Added")
    _select(widget, "ROME")
    widget.add_bookmark()
    assert [r["folder"] for r in _saved(path)
            if r.get("comment") == "Added"] == [["Trips"]]
    _select(widget, "Empty")
    _answer(monkeypatch, " Sub ")
    widget.add_folder()
    assert {"folder": ["Empty", "Sub"]} in _saved(path)
    assert widget._selected_item() is _item(widget, "Sub")
    widget.tree.setCurrentItem(None)
    _answer(monkeypatch, "Top")
    widget.add_folder()
    assert _saved(path)[-1] == {"folder": ["Top"]}


def test_folder_names_are_not_repeated(tree_fixture, monkeypatch):
    widget, path = tree_fixture
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning",
                        lambda *args: warnings.append(args[2]))
    _answer(monkeypatch, "Trips")
    widget.add_folder()
    _select(widget, "Empty")
    widget.edit_bookmark()
    assert len(warnings) == 2
    _answer(monkeypatch, "Full")
    widget.edit_bookmark()
    assert len(warnings) == 2
    assert _saved(path)[5] == {"folder": ["Full"]}


def test_delete_folder_asks_unless_empty(tree_fixture, monkeypatch):
    widget, path = tree_fixture
    answers = [QMessageBox.No, QMessageBox.Yes]
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_args: answers.pop(0))
    _select(widget, "Empty")
    widget.delete_bookmark()
    assert len(answers) == 2
    _select(widget, "Trips")
    widget.delete_bookmark()
    assert len(_saved(path)) == 6
    _select(widget, "Trips")
    widget.delete_bookmark()
    assert _saved(path) == [_bookmark("first"), _bookmark("last")]


def test_folders_are_not_run_as_bookmarks(tree_fixture):
    widget, _path = tree_fixture
    terms = []
    widget.main_win.process_term = lambda term, **_kwargs: terms.append(term)
    _select(widget, "Trips")
    assert not any(a.isEnabled() for a in widget._bookmark_actions)
    assert all(a.isEnabled() for a in widget._item_actions)
    widget.load_selected()
    widget.overwrite_bookmark()
    widget.edit_shortcut()
    assert terms == []
    _select(widget, "OSLO")
    assert all(a.isEnabled() for a in widget._bookmark_actions)
    widget.load_selected()
    assert terms == ["oslo"]


def test_collapsed_folders_are_remembered(tree_fixture):
    widget, path = tree_fixture
    widget.show()
    _item(widget, "Trips").setExpanded(False)
    key = widget._COLLAPSED_CONFIG_KEY
    assert widgets.APP_CONFIG[key] == [["Trips"]]
    # A search shows what is inside without changing the state.
    widget.search_bar.setText("oslo")
    assert _item(widget, "Trips").isExpanded()
    assert not _item(widget, "OSLO").isHidden()
    assert _item(widget, "ROME").isHidden()
    assert _item(widget, "Empty").isHidden()
    widget.search_bar.setText("trips")
    assert not _item(widget, "OSLO").isHidden()
    widget.search_bar.clear()
    assert not _item(widget, "Trips").isExpanded()
    assert not _item(widget, "Empty").isHidden()
    # Moving the folders does not open nor close them.
    _select(widget, "Trips")
    widget.move_down()
    assert not _item(widget, "Trips").isExpanded()
    assert _item(widget, "2024").isExpanded()
    assert [r["folder"] for r in _saved(path) if "folder" in r][0] == ["Empty"]
    widget.refresh_list()
    assert not _item(widget, "Trips").isExpanded()
    assert _item(widget, "2024").isExpanded()
    assert widgets.APP_CONFIG[key] == [["Trips"]]
    widget.close()


def test_click_outside_the_items_selects_nothing(tree_fixture, qapp):
    widget, _path = tree_fixture
    widget.resize(600, 600)
    widget.show()
    qapp.processEvents()
    _select(widget, "Trips")
    viewport = widget.tree.viewport()
    QTest.mouseClick(viewport, Qt.LeftButton, Qt.NoModifier,
                     QPoint(20, viewport.height() - 5))
    assert widget._selected_item() is None
    widget.close()


def test_only_folders_accept_drops(tree_fixture):
    widget, _path = tree_fixture
    for item, _folder in widget._walk():
        assert bool(item.flags() & Qt.ItemIsDropEnabled) is widget._is_folder(item)


def test_dropped_items_are_saved_and_same_name_folders_joined(tree_fixture):
    widget, path = tree_fixture
    tree = widget.tree
    # What the view does when ROME is dropped in Empty.
    item = _item(widget, "ROME")
    item.parent().removeChild(item)
    _item(widget, "Empty").addChild(item)
    tree.setCurrentItem(item)
    tree.dropped.emit()
    assert _bookmark("rome", "Empty") in _saved(path)

    path.write_text(json.dumps([
        {"folder": ["A"]}, _bookmark("one", "A"), {"folder": ["B"]},
        {"folder": ["B", "A"]}, _bookmark("two", "B", "A")]))
    widget.refresh_list()
    item = _item(widget, "B").child(0)
    item.parent().removeChild(item)
    tree.addTopLevelItem(item)
    tree.setCurrentItem(item)
    tree.dropped.emit()
    assert _saved(path) == [
        {"folder": ["A"]}, _bookmark("one", "A"), _bookmark("two", "A"),
        {"folder": ["B"]}]
