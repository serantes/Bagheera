"""Bagheera Manager: sections, card, files tab, actions and undo.

The window works on a store and a names harvest of the test; the Baloo
index is never read.
"""
import json

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QFileDialog

from bagheerainfo.core import store as store_module
from bagheerainfo.core.catalog import AlbumOccurrence, Harvest
from bagheerainfo.gui.card import CardWidget
from bagheeramanager.gui import app as manager_app
from bagheeramanager.gui.app import ManagerWindow, SelectionPanel
from bagheeramanager.gui.model import ENTITY_ROLE
from bagheeraview.core import widgets

TAGS = ["People/Clarke", "Places/Madrid"]


def _harvest():
    return Harvest(
        values={
            "Author": {
                "Arthur C. Clarke": [1, 2],
                "Arthur C. Clarke & Gentry Lee": [3],
                "Stanisław Lem": [4],
                "Stanislaw Lem": [5],
                "Dean Koontz": [6],
                "Dean R. Koontz": [7, 8],
            },
            "Artist": {"Queen": [10, 11], "Freddie Mercury": [12]},
            "Composer": {"Freddie Mercury": [10]},
        },
        albums=[AlbumOccurrence(title="A Kind of Magic", artist="Queen",
                                artist_role="AlbumArtist", files=[10, 11])],
        tags={"People/Clarke": 7})


@pytest.fixture
def manager(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    path = str(tmp_path / "info")
    # The tag tree of the window uses the same store.
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH", path)
    monkeypatch.setattr(widgets.TagEditWidget, "load_available_tags",
                        lambda self: setattr(self, "available_tags", list(TAGS)))
    store = store_module.get_store(path)
    harvest_file = str(tmp_path / "harvest.json")
    _harvest().save(harvest_file)
    settings = QSettings(str(tmp_path / "rc"), QSettings.IniFormat)
    window = ManagerWindow(store=store, settings=settings,
                           harvest_file=harvest_file, harvest_on_start=False)
    window.show()
    QApplication.processEvents()
    yield window
    window.close()
    window.deleteLater()
    QApplication.processEvents()
    if store_module._STORES.pop(store.path, None) is not None:
        store.env.close()


def _rows(section):
    section.refresh()
    proxy = section.proxy
    return {proxy.index(row, 0).data(ENTITY_ROLE): [
        proxy.index(row, column).data() for column in range(proxy.columnCount())]
        for row in range(proxy.rowCount())}


def _id(section, text):
    return next(entity_id for entity_id, cells in _rows(section).items()
                if cells[0].startswith(text))


def test_sections_show_the_names_of_the_harvest(manager):
    persons, authors, musicians, albums = manager.sections
    rows = _rows(persons)
    by_name = {cells[0]: cells[1:] for cells in rows.values()}
    # Credits are split; spellings that only differ in letters are one.
    assert by_name["Arthur C. Clarke"] == ["3", "–", "–", "3"]
    assert by_name["Gentry Lee"] == ["1", "–", "–", "1"]
    assert by_name["Stanislaw Lem"] == ["2", "–", "–", "2"]
    assert by_name["Freddie Mercury"] == ["–", "2", "–", "2"]
    # Possible duplicates are marked.
    assert "Dean Koontz 💡" in by_name
    persons.suggestions_button.setChecked(True)
    assert len(_rows(persons)) == 2
    manager.left_tabs.setCurrentWidget(musicians)
    QApplication.processEvents()
    musicians.refresh()
    headers = [musicians.proxy.headerData(column, Qt.Horizontal)
               for column in range(musicians.proxy.columnCount())]
    assert headers == ["Name", "Artist", "Composer", "Files"]
    assert len(_rows(authors)) == 5
    assert [cells[:2] for cells in _rows(albums).values()] == [
        ["A Kind of Magic", "Queen"]]


def test_selection_shows_card_and_files_only_when_visible(manager):
    persons = manager.sections[0]
    clarke = _id(persons, "Arthur C. Clarke")
    persons.select_entities([clarke])
    QApplication.processEvents()
    assert isinstance(manager.info_stack.currentWidget(), CardWidget)
    assert "Appears as: Author (3)" in manager._card.summary_label.text()
    panel = manager.files_panel
    assert panel.query == 'author:"Arthur C. Clarke"'
    # The Files tab is hidden: nothing is searched.
    assert panel._stale and not panel._workers
    panel._on_found(panel._request, ["/a/b.epub", "/a/c.epub"], False)
    assert manager.right_tabs.tabText(1) == "Files (2)"
    persons.select_entities([clarke, _id(persons, "Gentry Lee")])
    QApplication.processEvents()
    assert isinstance(manager.info_stack.currentWidget(), SelectionPanel)
    assert panel.query == '(author:"Arthur C. Clarke") OR (author:"Gentry Lee")'


def test_actions_are_undone(manager):
    persons = manager.sections[0]
    clarke = manager._entity(_id(persons, "Arthur C. Clarke"))
    clarke.aliases = ["Arthur Clarke"]
    stored = manager.run_action("Add alias",
                                lambda: manager.store.save_entity(clarke))
    assert stored.stored
    # The stored entity stays selected, with its new identifier.
    assert [item.entity_id for item in persons.selected()] == [stored.id]
    assert manager.files_panel.query == 'author:"Arthur C. Clarke"'
    assert manager.undo_stack.count() == 1
    manager.undo_stack.undo()
    assert manager.index.entities() == []
    manager.undo_stack.redo()
    assert manager.index.entities()[0].aliases == ["Arthur Clarke"]

    queen = manager._entity(_id(persons, "Queen"))
    manager.set_kind([queen], "group")
    # Groups are not shown by default in Persons.
    assert not any(cells[0] == "Queen" for cells in _rows(persons).values())
    persons.kind_combo.setCurrentIndex(persons.kind_combo.findData("all"))
    assert any(cells[0] == "Queen" for cells in _rows(persons).values())


def test_join_selected_keeps_the_chosen_name(manager, monkeypatch):
    persons = manager.sections[0]
    ids = [_id(persons, "Dean Koontz"), _id(persons, "Dean R. Koontz")]
    persons.select_entities(ids)
    monkeypatch.setattr(manager_app.MainNameDialog, "exec",
                        lambda self: manager_app.MainNameDialog.Accepted)
    manager.join_selected()
    rows = {cells[0]: cells for cells in _rows(persons).values()}
    assert rows["Dean R. Koontz"][-1] == "3"
    assert "Dean Koontz 💡" not in rows
    entity = manager.index.entities()[0]
    assert entity.name == "Dean R. Koontz" and entity.aliases == ["Dean Koontz"]
    assert manager.files_panel.query == (
        '(author:"Dean R. Koontz" OR author:"Dean Koontz")')


def test_linked_tag_is_searched_and_shown(manager):
    persons = manager.sections[0]
    clarke = manager._entity(_id(persons, "Arthur C. Clarke"))
    manager.link_tag(clarke, "People/Clarke")
    entity = manager.index.entities()[0]
    assert entity.tags == ["People/Clarke"]
    rows = {cells[0]: cells for cells in _rows(persons).values()}
    assert rows["Arthur C. Clarke"][3] == "7"
    assert manager.files_panel.query == (
        '(author:"Arthur C. Clarke" OR tags="People/Clarke")')
    assert manager.index.entities_for_tag("People/Clarke") == [entity]


def test_tags_are_browsed_without_files(manager):
    manager.left_tabs.setCurrentWidget(manager.tag_section)
    QApplication.processEvents()
    QApplication.processEvents()
    tag_widget = manager.tag_section.tag_widget
    assert not tag_widget.btn_apply.isVisible()
    model = tag_widget.source_model
    assert [model.item(row).text() for row in range(model.rowCount())] == [
        "📂 ALL TAGS"]
    node = tag_widget.item_mapping["People/Clarke"][0]
    assert not node.isCheckable()
    assert tag_widget.select_tag("People/Clarke")
    QApplication.processEvents()
    assert manager.files_panel.query == 'tags="People/Clarke"'
    assert manager._card.subject.tag == "People/Clarke"


def test_card_of_an_implicit_entity_stores_it(manager):
    persons = manager.sections[0]
    persons.select_entities([_id(persons, "Gentry Lee")])
    QApplication.processEvents()
    card = manager._card
    card.subject.save_info("# Gentry Lee\n")
    card._saved_text = card.editor.get_markdown_text()
    manager._after_card_saved()
    entity = manager.index.entities()[0]
    assert entity.name == "Gentry Lee" and entity.info
    assert [item.entity_id for item in persons.selected()] == [entity.id]
    assert manager._card.subject.entity.id == entity.id


def test_changes_of_other_windows_are_shown(manager):
    persons = manager.sections[0]
    other = manager._entity(_id(persons, "Queen"))
    other.kind = "group"
    manager.store.save_entity(other)
    assert any(cells[0] == "Queen" for cells in _rows(persons).values())
    manager._check_generation()
    assert not any(cells[0] == "Queen" for cells in _rows(persons).values())


def test_export_and_import(manager, tmp_path, monkeypatch):
    persons = manager.sections[0]
    clarke = manager._entity(_id(persons, "Arthur C. Clarke"))
    clarke.aliases = ["Arthur Clarke"]
    manager.store.save_entity(clarke)
    manager.store.set_credit("Arthur C. Clarke & Gentry Lee", ["Arthur C. Clarke"])
    path = str(tmp_path / "names.json")
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *args, **kwargs: (path, "")))
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *args, **kwargs: (path, "")))
    manager.export_entities()
    with open(path, encoding="utf-8") as file:
        data = json.load(file)
    assert data["credits"] == [{"value": "Arthur C. Clarke & Gentry Lee",
                                "names": ["Arthur C. Clarke"]}]
    snapshot = manager.store.snapshot_entities()
    manager.store.restore_entities({"entities": {}, "credits": {}})
    manager.reload()
    assert manager.index.entities() == []
    manager.import_entities()
    assert manager.store.snapshot_entities() == snapshot
    assert manager.index.entities()[0].aliases == ["Arthur Clarke"]


def test_harvest_worker_saves_and_skips_an_unchanged_index(tmp_path, monkeypatch):
    from bagheerasearch.tools import harvest_tools
    from bagheeramanager.gui.workers import HarvestWorker

    harvest = _harvest()
    harvest.index_mtime = 5.0
    monkeypatch.setattr(harvest_tools, "harvest_baloo",
                        lambda should_stop=None: harvest)
    monkeypatch.setattr(harvest_tools, "baloo_index_mtime", lambda: 5.0)
    path = str(tmp_path / "harvest.json")
    got = []
    worker = HarvestWorker(path)
    worker.harvested.connect(got.append)
    worker.run()
    assert got == [harvest]
    assert Harvest.load(path).values == harvest.values
    # The same index time: not read again.
    worker = HarvestWorker(path, known_mtime=5.0)
    worker.harvested.connect(got.append)
    worker.run()
    assert got == [harvest, None]


def _menu_texts(manager, tag):
    from PySide6.QtWidgets import QMenu
    menu = QMenu()
    manager._extend_tag_menu(menu, tag)
    return [action.text() for action in menu.actions()]


def test_person_created_from_a_tag(manager):
    tag = "People/Clarke"
    manager.store.set_aliases(tag, ["Arthur Charles Clarke"],
                              real_name="Arthur Charles Clarke")
    manager.reload()
    assert "Create Person from Tag" in _menu_texts(manager, tag)
    stored = manager.create_person_from_tag(tag)
    # Named after the real name of the tag, a person linked to it.
    assert (stored.name, stored.kind, stored.tags) == (
        "Arthur Charles Clarke", "person", [tag])
    rows = {cells[0]: cells for cells in _rows(manager.sections[0]).values()}
    assert rows["Arthur Charles Clarke"][1:] == ["–", "–", "7", "–"]
    texts = _menu_texts(manager, tag)
    assert "Create Person from Tag" not in texts
    assert "Show 'Arthur Charles Clarke'" in texts
    manager.undo_stack.undo()
    assert manager.index.entities() == []


def test_person_from_a_tag_with_a_known_name_is_linked(manager, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    asked = []
    monkeypatch.setattr(QMessageBox, "question", staticmethod(
        lambda *args, **kwargs: asked.append(args[2]) or QMessageBox.Yes))
    stored = manager.create_person_from_tag("People/Gentry Lee")
    assert "Gentry Lee (1)" in asked[0]
    assert stored.name == "Gentry Lee" and stored.tags == ["People/Gentry Lee"]
    assert len(manager.index.entities()) == 1
    monkeypatch.setattr(QMessageBox, "question", staticmethod(
        lambda *args, **kwargs: QMessageBox.No))
    assert manager.create_person_from_tag("People/Freddie Mercury") is None
    assert len(manager.index.entities()) == 1
