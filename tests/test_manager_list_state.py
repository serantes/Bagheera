"""Bagheera Manager: what the user sees stays after an action or a reading."""
import json

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QMenu, QMessageBox)

from bagheerainfo.core import store as store_module
from bagheerainfo.core.entities import implicit_person
from bagheerainfo.core.store import TagInformationConflict
from bagheerainfo.gui.card import CardWidget
from bagheeramanager.gui import app as manager_app
from bagheeramanager.gui import files as manager_files
from bagheeramanager.gui import pickers as manager_pickers
from bagheeraview.core import widgets
from test_bagheeramanager import _id, _names, _show_tags, manager  # noqa: F401 - fixture

# manager is a fixture and an argument of every test.
# flake8: noqa: F811


def _persons(manager, name=None):
    persons = manager.sections[0]
    persons.refresh()
    if name is not None:
        persons.select_entities([_id(persons, name)])
        QApplication.processEvents()
    return persons


def _selected(section):
    """The texts of the selected rows, from the first to the last."""
    return [index.data().rstrip(" 💡") for index in sorted(
        section.view.selectionModel().selectedRows(0), key=lambda index: index.row())]


def _free_deleted():
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QApplication.processEvents()


# --- What an action changes in the list ---


def _expanded(section):
    return sorted(section.proxy.index(row, 0).data()
                  for row in range(section.proxy.rowCount())
                  if section.view.isExpanded(section.proxy.index(row, 0)))


def test_expanded_names_stay_expanded(manager):
    queen = implicit_person("Queen")
    queen.aliases = ["The Queen"]
    queen = manager.store.save_entity(queen)
    manager.reload()
    persons = _persons(manager)
    persons.kind_combo.setCurrentIndex(persons.kind_combo.findData("all"))
    proxy = persons.proxy
    both = ["Queen", "Stanislaw Lem"]
    for name in both:
        persons.view.expand(proxy.index(_names(persons).index(name), 0))
    assert _expanded(persons) == both
    manager.set_kind([manager._entity(queen.id)], "group")
    assert _expanded(persons) == both
    # The identifier of this one changes when it is stored.
    lem = _id(persons, "Stanislaw Lem")
    manager.set_kind([manager._entity(lem)], "person")
    assert _id(persons, "Stanislaw Lem") != lem
    assert _expanded(persons) == both
    # A filter hides it for a moment.
    persons.filter_edit.setText("queen")
    persons._apply_filter()
    assert _names(persons) == ["Queen"]
    persons.filter_edit.clear()
    persons._apply_filter()
    assert _expanded(persons) == both
    # Collapsed by the user: it stays so.
    persons.view.collapse(proxy.index(_names(persons).index("Queen"), 0))
    manager.set_kind([manager._entity(queen.id)], "person")
    assert _expanded(persons) == ["Stanislaw Lem"]


def test_the_list_does_not_move_after_an_action(manager):
    persons = _persons(manager)
    for number in range(150):
        manager.store.save_entity(implicit_person(f"Somebody {number:03}"))
    manager.reload()
    persons.view.sortByColumn(0, Qt.AscendingOrder)
    persons.select_entities([_id(persons, "Somebody 075")])
    bar = persons.view.verticalScrollBar()
    bar.setValue(bar.value() + (persons.view.sizeHintForRow(0) if bar.singleStep() > 1 else 1) * 3)
    QApplication.processEvents()
    position = bar.value()
    assert position > 0
    manager.set_kind([manager._entity(persons.selected()[0].key)], "person")
    QApplication.processEvents()
    assert bar.value() == position
    # Away from the selection: it is not brought back.
    bar.setValue(0)
    manager.reload()
    assert bar.value() == 0 and _selected(persons) == ["Somebody 075"]


def test_the_next_name_is_selected_when_one_leaves_the_list(manager):
    persons = _persons(manager)
    persons.kind_combo.setCurrentIndex(persons.kind_combo.findData("people"))
    names = _names(persons)
    persons.select_row(1)
    QApplication.processEvents()
    manager.set_kind([manager._entity(persons.selected()[0].key)], "group")
    assert _names(persons) == [names[0], *names[2:]]
    assert _selected(persons) == [names[2].rstrip(" 💡")]
    assert manager._card.subject.entity.name == names[2].rstrip(" 💡")
    # Undone: the name is back, and something is still selected.
    manager.undo()
    assert _names(persons) == names and persons.selected()


def test_an_undone_name_stays_selected(manager):
    # Its first alias stores it, with another identifier; undoing deletes it.
    persons = _persons(manager, "Gentry Lee")
    entity = manager._entity(persons.selected()[0].key)

    def save():
        entity.aliases = ["Lee"]
        return manager.store.save_entity(entity)

    manager.run_action("Add alias", save)
    assert persons.selected()[0].key != entity.id or entity.stored
    manager.undo()
    assert _selected(persons) == ["Gentry Lee"]
    assert manager._card.subject.entity.name == "Gentry Lee"
    assert not manager._card.subject.entity.stored


def test_the_first_row_of_several_is_the_place(manager):
    persons = _show_tags(manager, {"People/A": [31], "People/B": [32], "People/C": [33]})
    assert _names(persons) == ["People/Clarke", "People/A", "People/B", "People/C"]
    persons.view.sortByColumn(0, Qt.AscendingOrder)
    persons.select_entities([("tag", "People/A"), ("tag", "People/B")], ("tag", "People/B"))
    manager.run_action("Link", lambda: [
        manager.store.link_tag(implicit_person(name), f"People/{name}") for name in "AB"])
    assert [item.tag for item in persons.selected()] == ["People/C"]


# --- Names hidden by a filter ---


@pytest.mark.parametrize("hide", ["text", "typing", "suggestions", "kind"])
def test_show_removes_the_filters_that_hide_the_name(manager, hide):
    persons = _persons(manager, "Queen")
    if hide == "suggestions":
        persons.suggestions_button.setChecked(True)
    elif hide == "kind":
        persons.kind_combo.setCurrentIndex(persons.kind_combo.findData("groups"))
    else:
        persons.filter_edit.setText("lem")
        if hide == "text":
            persons._apply_filter()
    manager.show_entity(_id_of(manager, "Gentry Lee"))
    assert _selected(persons) == ["Gentry Lee"]
    assert manager._card.subject.entity.name == "Gentry Lee"
    assert persons.filter_edit.text() == "" and not persons._filter_timer.isActive()


def _id_of(manager, name):
    return manager.catalog.find_persons(name)[0].entity.id


def test_show_keeps_a_filter_that_does_not_hide_the_name(manager):
    persons = _persons(manager, "Queen")
    persons.filter_edit.setText("lee")
    persons._apply_filter()
    manager.show_entity(_id_of(manager, "Gentry Lee"))
    assert _selected(persons) == ["Gentry Lee"]
    assert persons.filter_edit.text() == "lee"


def test_show_an_album_hidden_by_the_filter(manager):
    albums = manager.sections[-1]
    manager.left_tabs.setCurrentWidget(albums)
    albums.refresh()
    albums.filter_edit.setText("nothing")
    albums._apply_filter()
    manager._show_problem_entity(next(iter(manager.catalog.albums)))
    assert _selected(albums) == ["A Kind of Magic"]


def test_a_new_person_is_shown_whatever_is_filtered(manager, monkeypatch):
    persons = _persons(manager, "Queen")
    persons.filter_edit.setText("queen")
    persons._apply_filter()
    monkeypatch.setattr(manager_app.QInputDialog, "getText",
                        lambda *_args: ("Somebody New", True))
    manager.new_person()
    assert _selected(persons) == ["Somebody New"]


# --- The card ---


def test_saving_the_card_does_not_leave_it(manager):
    _persons(manager, "Gentry Lee")
    card = manager._card
    card.editor.set_markdown_text("# Lee\n\nWriter")
    card.aliases_edit.setText("Bert Lee")
    card._save_tag_info()
    QApplication.processEvents()
    entity = card.subject.entity
    assert manager._card is card and not card.has_unsaved_changes()
    assert entity.stored and manager._card_key == ("entity", entity.id)
    assert manager.catalog.person(entity.id).entity.aliases == ["Bert Lee"]
    assert manager.info_stack.currentWidget() is card
    # Saved again, now that it has another identifier; and then an action.
    card.editor.set_markdown_text("# Lee\n\nWriter and engineer")
    card._save_tag_info()
    QApplication.processEvents()
    assert manager._card is card
    manager.set_kind([manager._entity(entity.id)], "person")
    assert manager.store.get_entity_info(manager._entity(entity.id)).endswith("engineer")


def test_a_saved_card_stays_when_its_name_is_filtered_out(manager):
    persons = _persons(manager)
    persons.suggestions_button.setChecked(True)
    assert len(_names(persons)) == 2
    persons = _persons(manager, "Dean Koontz")
    card = manager._card
    # They are the same person now: there is nothing left to suggest.
    card.aliases_edit.setText("Dean R. Koontz")
    card._save_tag_info()
    QApplication.processEvents()
    assert _names(persons) == []
    assert manager._card is card and manager.info_stack.currentWidget() is card
    card.editor.set_markdown_text("# Koontz")
    card._save_tag_info()
    QApplication.processEvents()
    assert manager._card is card
    assert manager.store.get_entity_info(manager.index.entities()[0]) == "# Koontz"


def test_another_card_is_shown_after_saving_the_one_left(manager, monkeypatch):
    persons = _persons(manager, "Gentry Lee")
    manager._card.editor.set_markdown_text("# Lee")
    monkeypatch.setattr(CardWidget, "maybe_save",
                        lambda card, *_args: card._save_tag_info() or True)
    persons.select_entities([_id(persons, "Queen")])
    QApplication.processEvents()
    assert manager._card.subject.entity.name == "Queen"
    assert _selected(persons) == ["Queen"]
    assert manager.index.stored_for_name("Gentry Lee")[0].info


def test_names_read_while_writing_are_shown_when_the_card_is_left(manager, monkeypatch):
    persons = _persons(manager, "Gentry Lee")
    manager._card.editor.set_markdown_text("# Lee")
    harvest = type(manager.harvest).from_json(json.loads(json.dumps(manager.harvest.to_json())))
    harvest.values["Author"]["Somebody New"] = [50]
    manager._on_harvested(harvest)
    assert "Somebody New" not in _names(persons)
    monkeypatch.setattr(CardWidget, "maybe_save", lambda *_args: True)
    persons.select_entities([_id(persons, "Queen")])
    QApplication.processEvents()
    assert "Somebody New" in _names(persons)
    assert _selected(persons) == ["Queen"]


# --- The files ---


@pytest.fixture
def searches(manager, monkeypatch):
    """The queries searched, each one finding three files."""
    done = []

    class Worker(manager_files.FileSearchWorker):
        def run(self):
            done.append(self.query)
            paths = [f"/{number}" for number in range(3)]
            self.found.emit(self.request, paths[:self.limit], len(paths) > self.limit)

    monkeypatch.setattr(manager_files, "FileSearchWorker", Worker)
    monkeypatch.setattr(manager_files, "SEARCH_DELAY_MS", 0)
    manager.files_panel._timer.setInterval(0)
    return done


def _wait_files(manager):
    panel = manager.files_panel
    for _ in range(500):
        QApplication.processEvents()
        if not panel.is_pending():
            return manager.right_tabs.tabText(1)
        for worker in list(panel._workers):
            worker.wait(10)
    raise AssertionError("the search does not end")


def test_files_are_searched_again_when_the_index_is_read(manager, searches):
    manager.right_tabs.setCurrentWidget(manager.files_panel)
    _persons(manager, "Queen")
    assert _wait_files(manager) == "Files (3)"
    assert len(searches) == 1
    manager.reload()
    _wait_files(manager)
    assert len(searches) == 1  # Nothing changed in the files.
    manager._on_harvested(manager.harvest)
    assert _wait_files(manager) == "Files (3)"
    assert len(searches) == 2
    # With the tab hidden it is searched when it is shown.
    manager.right_tabs.setCurrentIndex(0)
    manager._on_harvested(manager.harvest)
    assert _wait_files(manager) == "Files" and len(searches) == 2
    manager.right_tabs.setCurrentWidget(manager.files_panel)
    assert _wait_files(manager) == "Files (3)" and len(searches) == 3


def test_more_files_than_those_listed_are_told(manager, searches, monkeypatch):
    monkeypatch.setattr(manager_files, "FILE_LIMIT", 2)
    manager.right_tabs.setCurrentWidget(manager.files_panel)
    _persons(manager, "Queen")
    assert _wait_files(manager) == "Files (2+)"


def test_the_reason_of_an_empty_list_is_told(manager):
    manager.store.save_entity(implicit_person("Without Files"))
    manager.reload()
    label = manager.files_panel.query_label
    persons = _persons(manager, "Without Files")
    assert label.text() == "No files can be found for the selection."
    persons.select_entities([])
    assert label.text() == "Select a name to see its files."


def test_files_of_many_names_are_searched_when_asked(manager, searches, monkeypatch):
    monkeypatch.setattr(manager_app, "MOST_NAMES_SEARCHED", 3)
    manager.right_tabs.setCurrentWidget(manager.files_panel)
    persons = _persons(manager)
    panel = manager.files_panel
    persons.view.selectAll()
    count = len(persons.selected())
    assert count > 3
    assert _wait_files(manager) == "Files" and searches == []
    assert panel.query == "" and not panel.open_search_button.isEnabled()
    assert panel.query_label.text().startswith(f"{count} names selected.")
    panel.search_button.click()
    assert _wait_files(manager) == "Files (3)"
    assert len(searches) == 1 and searches[0].count(" OR ") >= count - 1
    assert panel.search_button.isHidden()
    # A few names are searched on their own.
    persons.select_entities([_id(persons, "Queen"), _id(persons, "Gentry Lee")])
    _wait_files(manager)
    assert len(searches) == 2 and panel.search_button.isHidden()


def test_opening_too_many_files_is_told(manager, monkeypatch):
    opened = []
    monkeypatch.setattr(manager_files.QDesktopServices, "openUrl", opened.append)
    panel = manager.files_panel
    panel._open_paths([f"/{number}" for number in range(20)])
    assert len(opened) == 20 and "20" not in panel.status_label.text()
    panel._open_paths([f"/{number}" for number in range(21)])
    assert len(opened) == 40
    assert panel.status_label.text() == "Only the first 20 were opened."


# --- Tags ---


def test_renamed_tag_keeps_its_files(manager, monkeypatch):
    manager.harvest.tags.update({"People/Clarke/Young": [30], "People/Clarkes": [31],
                                 "Writers/Clarke": [1, 40]})
    manager.link_tag(manager._entity(_id(_persons(manager), "Arthur C. Clarke")), "People/Clarke")
    assert manager.catalog.find_persons("Arthur C. Clarke")[0].tag_count() == 7

    class Rename(QDialog):
        def __init__(self, tag, *_args, parent=None, **_kwargs):
            super().__init__(parent)
            self.old = tag
            self.edit_path = widgets.QLineEdit("Writers/Clarke", self)

        def exec(self):
            manager.store.rename_tag_prefix(self.old, "Writers/Clarke")
            return QDialog.Accepted

    monkeypatch.setattr(widgets, "TagRenameDialog", Rename)
    manager.tag_section.tag_widget._rename_tag("People/Clarke")
    row = manager.catalog.find_persons("Arthur C. Clarke")[0]
    assert row.entity.tags == ["Writers/Clarke"]
    # Joined with the files that the tag had.
    assert row.tag_files == {"Writers/Clarke": {1, 2, 20, 21, 22, 23, 24, 40}}
    assert manager.harvest.tags["Writers/Clarke/Young"] == [30]
    assert manager.harvest.tags["People/Clarkes"] == [31]
    assert "People/Clarke" not in manager.harvest.tags


def test_reading_the_tags_again_keeps_the_search_and_the_tree(manager):
    section = manager.tag_section
    manager.left_tabs.setCurrentWidget(section)
    QApplication.processEvents()
    section._load()
    tree = section.tag_widget
    tag = next(tag for tag in tree.available_tags if "/" in tag)
    parent = tag.rpartition("/")[0]

    def index_of(text):
        # Every level of the test tags has another text.
        found = tree.proxy_model.match(
            tree.proxy_model.index(0, 0), Qt.DisplayRole, text, 1,
            Qt.MatchExactly | Qt.MatchRecursive)
        return found[0] if found else None

    assert not tree.tree_view.isExpanded(index_of(parent))
    tree.tree_view.expand(index_of(parent))
    section.refresh()
    assert tree.tree_view.isExpanded(index_of(parent))
    tree.search_bar.setText(tag.rpartition("/")[2])
    section.refresh()
    assert tree.search_bar.text() == tag.rpartition("/")[2]
    assert tree.tree_view.isExpanded(index_of(parent))
    others = {known.partition("/")[0] for known in tree.available_tags} - {parent}
    assert others and not any(map(index_of, others))


def test_a_card_written_elsewhere_while_linking_is_asked_for(manager, monkeypatch):
    entity = manager.store.save_entity_info(implicit_person("Gentry Lee"), "# Lee")
    manager.reload()
    real, asked = manager.store.link_tag, []

    def link(entity, tag, information=None):
        if not asked and manager.store.get_info(tag) is None:
            manager.store.save_info(tag, "# Tag")  # Another window.
        return real(entity, tag, information)

    monkeypatch.setattr(manager.store, "link_tag", link)
    monkeypatch.setattr(manager_app, "ask_card_choice",
                        lambda *_args: asked.append(1) or "join")
    stored = manager.link_tag(manager._entity(entity.id), "People/Lee")
    assert asked == [1]
    text = manager.store.get_entity_info(stored)
    assert "# Lee" in text and "# Tag" in text
    with pytest.raises(TagInformationConflict):
        other = manager.store.save_entity_info(implicit_person("Queen"), "# Queen")
        real(other, "People/Lee")


# --- Joining, splitting and importing ---


def test_the_joined_name_with_most_files_is_kept(manager, monkeypatch):
    few = manager.store.save_entity(implicit_person("Dean Koontz"))
    many = implicit_person("Dean R. Koontz")
    many.kind = "person"
    many = manager.store.save_entity(many)
    manager.reload()
    monkeypatch.setattr(manager_app.MainNameDialog, "exec", lambda _dialog: QDialog.Accepted)
    rows = [manager.catalog.person(few.id), manager.catalog.person(many.id)]
    assert rows[0].total_count() < rows[1].total_count()
    manager._join_rows(rows)
    assert [entity.id for entity in manager.index.entities()] == [many.id]


def test_import_tells_what_it_cannot_read(manager, tmp_path, monkeypatch):
    path = tmp_path / "names.json"
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *args, **kwargs: (str(path), "")))
    shown = []
    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda _parent, _title, text: shown.append(text)))
    for data in ({"version": 1, "entities": []}, {"version": 1, "credits": {}},
                 {"version": 2}, [], "text"):
        path.write_text(json.dumps(data))
        manager.import_entities()
        assert shown.pop() == "This is not a file of exported names."
    path.write_text(json.dumps({"version": 1, "entities": {
        "1": {"name": "Good", "aliases": ["Better"]}, "2": [], "3": {"name": ["Bad"]}, "4": {}},
        "credits": [{"value": "A y B", "names": ["A", "B", 3]}, {"value": "C y D"},
                    {"value": "E y F", "names": "EF"}, None, {"value": [], "names": []}]}))
    manager.import_entities()
    assert not shown
    assert [entity.name for entity in manager.index.entities()] == ["Good"]
    assert manager.index.credits() == {"a y b": ("A y B", ["A", "B"])}
    assert manager.status_label.text() == \
        "1 name imported. 7 records could not be read."


ORCHESTRA = "; ".join(f"Músico Número {number}" for number in range(40))


def test_a_very_long_value_can_be_split(manager):
    store = manager.store
    assert len(ORCHESTRA.encode()) > 511
    store.set_credit(ORCHESTRA, ["Orquesta"])
    store.set_credit(ORCHESTRA + "; Otro", [])
    assert store.entity_records()[1][manager_app.name_key(ORCHESTRA)] == (ORCHESTRA, ["Orquesta"])
    manager.harvest.values["Artist"][ORCHESTRA] = [60]
    manager.reload()
    assert manager.catalog.find_persons("Orquesta")[0].files() == {60}
    manager.check_names()
    assert store.check_records()["unreadable"] == []
    assert not [problem for problem in manager.problems if problem.code == "split_key"]
    assert manager_app.name_key(ORCHESTRA) in store.read_all()["credits"]
    # Bagheera Search reads them on its own.
    from bagheerasearch.tools.entity_tools import entity_tools
    store_module._STORES.pop(store.path)
    try:
        store.env.close()
        _entities, credits = entity_tools._read_stored_entities(store.path)
    finally:
        manager.store = store_module.get_store(store.path)
    assert credits[manager_app.name_key(ORCHESTRA)] == (ORCHESTRA, ["Orquesta"])
    manager.store.set_credit(ORCHESTRA, None)
    assert list(manager.store.entity_records()[1]) == [manager_app.name_key(ORCHESTRA + "; Otro")]
    manager._generation = manager.store.generation()


def test_aliases_of_a_linked_tag_find_the_person(manager):
    manager.link_tag(manager._entity(_id_of(manager, "Gentry Lee")), "People/Lee")
    manager.store.set_aliases("People/Lee", ["Bert"])
    manager.reload()
    assert [row.entity.name for row in manager.catalog.find_persons("Bert")] == ["Gentry Lee"]
    persons = _persons(manager)
    persons.filter_edit.setText("bert")
    persons._apply_filter()
    assert _names(persons) == ["Gentry Lee"]


# --- Memory ---


def test_dialogs_and_menus_are_freed(manager, monkeypatch):
    made = []

    class Menu(QMenu):
        def exec(self, *_args):
            made.append(self)

    monkeypatch.setattr(manager_app, "QMenu", Menu)
    monkeypatch.setattr(manager_pickers.FilteredListDialog, "exec",
                        lambda dialog: made.append(dialog) or QDialog.Rejected)
    monkeypatch.setattr(manager_app.MainNameDialog, "exec",
                        lambda dialog: made.append(dialog) or QDialog.Rejected)
    persons = _persons(manager, "Queen")
    children = len(manager.children())
    for _ in range(3):
        manager._show_entity_menu(persons, None)
        manager.make_alias_of(manager._entity(_id_of(manager, "Queen")))
        manager._join_rows(list(manager.catalog.persons.values())[:2])
    assert len(made) == 9
    _free_deleted()
    assert len(manager.children()) == children
