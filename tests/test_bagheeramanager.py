"""Bagheera Manager: sections, card, files tab, actions and undo.

The window works on a store and a names harvest of the test; the Baloo
index is never read.
"""
import json
import time

import pytest
from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QHeaderView, QMenu

from bagheerainfo.core import store as store_module
from bagheerainfo.core.catalog import AlbumOccurrence, Catalog, Harvest
from bagheerainfo.gui.card import CardWidget
from bagheeramanager.gui import app as manager_app
from bagheeramanager.gui import files as manager_files
from bagheeramanager.gui import pickers as manager_pickers
from bagheeramanager.gui.app import ManagerWindow, SelectionPanel
from bagheeramanager.gui.model import ENTITY_ROLE, TAG_ROLE, leaf_tags
from bagheeramanager.gui.pickers import PersonsFromTagsDialog, person_tag_roots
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
        # Two files of Clarke as author, and five only tagged.
        tags={"People/Clarke": [1, 2, 20, 21, 22, 23, 24]},
        # File 7 is an audiobook; 8 is neither a document nor an audio.
        kinds={"document": [1, 2, 3, 4, 5, 6], "audio": [7, 10, 11, 12]})


@pytest.fixture
def manager(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    path = str(tmp_path / "info")
    # The tag tree of the window uses the same store.
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH", path)
    monkeypatch.setattr(widgets.TagEditWidget, "load_available_tags",
                        lambda self: setattr(self, "available_tags", list(TAGS)))
    # Not the person roots of the user's settings.
    monkeypatch.setattr(manager_app, "person_tag_roots", lambda: ("People",))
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


def _headers(section):
    return [section.proxy.headerData(column, Qt.Horizontal)
            for column in range(section.proxy.columnCount())]


def _names(section):
    proxy = section.proxy
    return [proxy.index(row, 0).data() for row in range(proxy.rowCount())]


def _id(section, text):
    return next(entity_id for entity_id, cells in _rows(section).items()
                if cells[0].startswith(text))


def test_window_title_shows_the_version(manager):
    from bagheeramanager import __version__
    assert manager.windowTitle() == f"Bagheera Manager v{__version__}"


def test_sections_show_the_names_of_the_harvest(manager):
    persons, authors, musicians, albums = manager.sections
    rows = _rows(persons)
    by_name = {cells[0]: cells[1:] for cells in rows.values()}
    # Credits are split; spellings that only differ in letters are one.
    assert by_name["Arthur C. Clarke"] == ["3", "–", "–", "3"]
    assert by_name["Gentry Lee"] == ["1", "–", "–", "1"]
    assert by_name["Stanislaw Lem"] == ["2", "–", "–", "2"]
    assert by_name["Freddie Mercury"] == ["–", "2", "–", "2"]
    assert _headers(persons) == ["Name", "As author", "As musician", "Tagged", "Total files"]
    # Possible duplicates are marked.
    assert "Dean Koontz 💡" in by_name
    persons.suggestions_button.setChecked(True)
    assert len(_rows(persons)) == 2
    manager.left_tabs.setCurrentWidget(musicians)
    QApplication.processEvents()
    musicians.refresh()
    assert _headers(musicians) == ["Name", "Artist", "Composer", "Files"]
    assert len(_rows(authors)) == 5
    # Authors also counts the files by kind: only the kinds with files.
    manager.left_tabs.setCurrentWidget(authors)
    QApplication.processEvents()
    authors.refresh()
    assert _headers(authors) == ["Name", "Audio", "Documents", "Others", "Files"]
    by_name = {cells[0]: cells[1:] for cells in _rows(authors).values()}
    assert by_name["Arthur C. Clarke"] == ["–", "3", "–", "3"]
    assert by_name["Dean R. Koontz 💡"] == ["1", "–", "1", "2"]
    assert [cells[:2] for cells in _rows(albums).values()] == [
        ["A Kind of Magic", "Queen"]]


def test_every_kind_is_shown_at_start(manager):
    _store_queen(manager, kind="group")
    persons = manager.sections[0]
    persons.refresh()
    assert persons.kind_combo.currentText() == "All"
    assert "Queen" in _names(persons)
    total = len(_names(persons))
    assert persons.count_label.text() == f"{total} of {total} names"


def test_counts_are_sorted_largest_first_and_columns_kept(manager):
    authors = manager.sections[1]
    manager.left_tabs.setCurrentWidget(authors)
    QApplication.processEvents()
    authors.refresh()
    header = authors.view.header()
    # A count column sorts from the largest on its first click.
    assert header.model().headerData(0, Qt.Horizontal,
                                     Qt.InitialSortOrderRole) is None
    for column in range(1, len(_headers(authors))):
        assert header.model().headerData(
            column, Qt.Horizontal,
            Qt.InitialSortOrderRole) == Qt.DescendingOrder
    authors.view.sortByColumn(1, Qt.DescendingOrder)  # Audio
    assert _names(authors)[0] == "Dean R. Koontz 💡"
    authors.view.sortByColumn(2, Qt.DescendingOrder)  # Documents
    assert _names(authors)[0] == "Arthur C. Clarke"
    # A saved state of other columns is not restored on them.
    harvest = manager.catalog.harvest
    harvest.kinds["video"] = [8]
    authors.set_catalog(Catalog(harvest, manager.index))
    authors.refresh()
    assert _headers(authors) == [
        "Name", "Audio", "Documents", "Videos", "Files"]
    authors.view.sortByColumn(3, Qt.DescendingOrder)  # Videos
    QApplication.processEvents()
    authors.save_state()
    assert manager.settings.value("sections/authors/columns") == (
        "Name\nAudio\nDocuments\nVideos\nFiles")
    del harvest.kinds["video"]
    other = type(authors)(authors.section, manager.settings)
    other.set_catalog(Catalog(harvest, manager.index))
    other.refresh()
    header = other.view.header()
    assert _headers(other) == ["Name", "Audio", "Documents", "Others", "Files"]
    # Not Others, where Videos was: the entities with most files first.
    assert header.sortIndicatorSection() == 4
    assert header.sortIndicatorOrder() == Qt.DescendingOrder
    # The sort column is found again by its title when the columns change.
    other.view.sortByColumn(3, Qt.DescendingOrder)  # Others
    harvest.kinds["video"] = [6]
    other.set_catalog(Catalog(harvest, manager.index))
    other.refresh()
    assert _headers(other) == [
        "Name", "Audio", "Documents", "Videos", "Others", "Files"]
    assert header.sortIndicatorSection() == 4
    # When it is gone, the entities with most files first.
    harvest.kinds["video"] = [8]
    other.set_catalog(Catalog(harvest, manager.index))
    other.refresh()
    assert _headers(other) == [
        "Name", "Audio", "Documents", "Videos", "Files"]
    assert header.sortIndicatorSection() == 4
    other.deleteLater()


def test_names_are_counted_without_the_tags_of_other_sections(manager):
    """The person tags linked to nobody are rows of Persons only."""
    assert manager.person_tags
    counts = {}
    for section in manager.sections:
        manager.left_tabs.setCurrentWidget(section)
        QApplication.processEvents()
        section.refresh()
        counts[section.section.key] = section.count_label.text()
    assert counts == {"persons": "7 of 7 names", "authors": "5 of 5 names",
                      "musicians": "2 of 2 names", "albums": "1 of 1 names"}


def test_album_artist_shares_the_width_with_the_album(manager):
    albums = manager.sections[3]
    manager.left_tabs.setCurrentWidget(albums)
    QApplication.processEvents()
    albums.refresh()
    header = albums.view.header()
    modes = [QHeaderView.Stretch, QHeaderView.Stretch,
             QHeaderView.ResizeToContents, QHeaderView.ResizeToContents]
    assert [header.sectionResizeMode(column) for column in range(4)] == modes
    assert abs(header.sectionSize(0) - header.sectionSize(1)) <= 1
    # The columns saved by an older version keep the rest of their state.
    header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
    header.setSectionHidden(2, True)
    albums.save_state()
    other = type(albums)(albums.section, manager.settings)
    other.set_catalog(manager.catalog)
    other.refresh()
    header = other.view.header()
    assert [header.sectionResizeMode(column) for column in range(4)] == modes
    assert header.isSectionHidden(2)
    other.deleteLater()


def test_selection_shows_card_and_files_only_when_visible(manager):
    persons = manager.sections[0]
    clarke = _id(persons, "Arthur C. Clarke")
    persons.select_entities([clarke])
    QApplication.processEvents()
    assert isinstance(manager.info_stack.currentWidget(), CardWidget)
    assert "Appears as: Author (3)" in manager._card.summary_label.text()
    panel = manager.files_panel
    assert panel.query == 'author="Arthur C. Clarke"'
    # The Files tab is hidden: nothing is searched.
    assert panel._stale and not panel._workers
    panel._on_found(panel._request, ["/a/b.epub", "/a/c.epub"], False)
    assert manager.right_tabs.tabText(1) == "Files (2)"
    persons.select_entities([clarke, _id(persons, "Gentry Lee")])
    QApplication.processEvents()
    assert isinstance(manager.info_stack.currentWidget(), SelectionPanel)
    assert panel.query == '(author="Arthur C. Clarke") OR (author="Gentry Lee")'
    assert manager_app.grouped('(a:"x") AND b:"(y)"') == '((a:"x") AND b:"(y)")'
    assert manager_app.grouped('(a:"x" OR tags="P (y)")') == '(a:"x" OR tags="P (y)")'


def test_actions_are_undone(manager):
    persons = manager.sections[0]
    clarke = manager._entity(_id(persons, "Arthur C. Clarke"))
    clarke.aliases = ["Arthur Clarke"]
    stored = manager.run_action("Add alias",
                                lambda: manager.store.save_entity(clarke))
    assert stored.stored
    # The stored entity stays selected, with its new identifier.
    assert [item.entity_id for item in persons.selected()] == [stored.id]
    assert manager.files_panel.query == 'author="Arthur C. Clarke"'
    assert manager.undo_stack.count() == 1
    manager.undo_stack.undo()
    assert manager.index.entities() == []
    manager.undo_stack.redo()
    assert manager.index.entities()[0].aliases == ["Arthur Clarke"]

    queen = manager._entity(_id(persons, "Queen"))
    manager.set_kind([queen], "group")
    assert any(cells[0] == "Queen" for cells in _rows(persons).values())
    persons.kind_combo.setCurrentIndex(persons.kind_combo.findData("people"))
    assert not any(cells[0] == "Queen" for cells in _rows(persons).values())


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
        '(author="Dean R. Koontz" OR author="Dean Koontz")')


def test_linked_tag_is_searched_and_shown(manager):
    persons = manager.sections[0]
    clarke = manager._entity(_id(persons, "Arthur C. Clarke"))
    manager.link_tag(clarke, "People/Clarke")
    entity = manager.index.entities()[0]
    assert entity.tags == ["People/Clarke"]
    rows = {cells[0]: cells for cells in _rows(persons).values()}
    # 3 files as author and 7 tagged, 2 of them the same.
    assert rows["Arthur C. Clarke"][1:] == ["3", "–", "7", "8"]
    assert manager.files_panel.query == (
        '(author="Arthur C. Clarke" OR tags="People/Clarke")')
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
    # Not a check box either: a state is enough to show one.
    assert node.data(Qt.CheckStateRole) is None
    assert tag_widget.btn_add_tag.isHidden()

    def expanded():
        proxy, view = tag_widget.proxy_model, tag_widget.tree_view
        root = proxy.index(0, 0)
        return view.isExpanded(root), [
            view.isExpanded(proxy.index(row, 0, root)) for row in range(proxy.rowCount(root))]

    # The first level of tags is always shown.
    assert expanded() == (True, [False, False])
    tag_widget.search_bar.setText("clarke")
    assert expanded() == (True, [True])
    tag_widget.search_bar.clear()
    assert expanded() == (True, [False, False])
    tag_widget.tree_view.collapseAll()
    manager.tag_section.refresh()
    assert expanded() == (True, [False, False])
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
    persons.kind_combo.setCurrentIndex(persons.kind_combo.findData("people"))
    other = manager._entity(_id(persons, "Queen"))
    other.kind = "group"
    manager.store.save_entity(other)
    assert any(cells[0] == "Queen" for cells in _rows(persons).values())
    manager._check_generation()
    assert not any(cells[0] == "Queen" for cells in _rows(persons).values())


def _split(monkeypatch, text=None, button=None):
    """Answer the next split dialogs with some names or with a button."""
    def answer(dialog):
        if button:
            getattr(dialog, button).click()
        else:
            dialog.names_edit.setText(text)
            dialog._accept_names()
        return QDialog.Accepted
    monkeypatch.setattr(manager_app.CreditsDialog, "exec", answer)


def _person(manager, name):
    found = manager.catalog.find_persons(name)
    return found[0] if found else None


def _store_queen(manager, **values):
    entity = manager._entity(_person(manager, "Queen").entity.id)
    for key, value in values.items():
        setattr(entity, key, value)
    manager.store.save_entity(entity)
    manager.reload()
    return _person(manager, "Queen")


def test_split_removes_the_original_with_only_a_kind(manager, monkeypatch):
    row = _store_queen(manager, kind="person")
    _split(monkeypatch, "Brian May; Freddie Mercury")
    manager.edit_credits(row)
    assert _person(manager, "Queen") is None
    assert _person(manager, "Brian May").count() == 2
    assert _person(manager, "Freddie Mercury").count() == 3
    # One undo puts back both the split and the name.
    manager.undo_stack.undo()
    assert _person(manager, "Queen").entity.kind == "person"
    assert _person(manager, "Queen").count() == 2
    assert _person(manager, "Brian May") is None


def test_split_keeps_the_original_with_more_information(manager, monkeypatch):
    row = _store_queen(manager, kind="group", aliases=["Smile"])
    _split(monkeypatch, "Brian May; Freddie Mercury")
    manager.edit_credits(row)
    assert _person(manager, "Queen").entity.aliases == ["Smile"]
    assert "Queen" in manager.status_label.text()


def test_split_keeps_the_original_still_credited(manager, monkeypatch):
    row = _store_queen(manager, kind="group")
    _split(monkeypatch, "Queen; Freddie Mercury")
    manager.edit_credits(row)
    assert _person(manager, "Queen").entity.kind == "group"
    # Credited by another value too.
    manager.harvest.values["Artist"]["Queen; David Bowie"] = [13]
    manager.store.set_credit("Queen", None)
    manager.reload()
    _split(monkeypatch, "Brian May")
    row = _person(manager, "Queen")
    values = [("Queen", "Artist")]
    manager._edit_credit_values(values)
    assert _person(manager, "Queen").entity.id == row.entity.id
    assert _person(manager, "Queen").count() == 1


def test_default_split_keeps_the_original(manager, monkeypatch):
    row = _store_queen(manager, kind="group")
    manager.store.set_credit("Queen", ["Queen", "Brian May"])
    manager.reload()
    _split(monkeypatch, button="default_button")
    manager.edit_credits(row)
    assert manager.index.credit_record("Queen") is None
    assert _person(manager, "Queen").entity.kind == "group"


def test_ignored_values_can_be_recovered(manager, monkeypatch):
    _split(monkeypatch, button="ignore_button")
    manager.edit_credits(_person(manager, "Queen"))
    assert _person(manager, "Queen") is None
    manager.store.set_credit("Nobody", [])  # Without files.
    manager.reload()
    offered = []

    def choose(dialog):
        offered.extend(dialog.list.item(row).text()
                       for row in range(dialog.list.count()))
        dialog.set_filter("queen")
        return QDialog.Accepted
    monkeypatch.setattr(manager_pickers.FilteredListDialog, "exec", choose)
    _split(monkeypatch, button="default_button")
    manager.edit_ignored_value()
    assert offered == ["Nobody", "Queen (2)"]
    assert _person(manager, "Queen").count() == 2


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
    manager.store.put_entity_changes(store_module.entity_changes(
        manager.store.snapshot_entities(),
        {"entities": {}, "credits": {}, "aliases": {}}))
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


def test_linking_a_tag_shares_the_aliases_and_can_be_undone(manager):
    persons, store = manager.sections[0], manager.store
    store.set_aliases("People/Lee", ["Bert"])
    manager.reload()
    lee = manager._entity(_id(persons, "Gentry Lee"))
    manager.link_tag(lee, "People/Lee")
    lee = manager._entity(_id(persons, "Gentry Lee"))
    assert lee.aliases == ["Bert"]
    assert manager.alias_index.aliases("People/Lee") == ["Bert", "Gentry Lee"]
    manager.remove_alias(lee, "Bert")
    assert manager.alias_index.aliases("People/Lee") == ["Gentry Lee"]
    manager.undo_stack.undo()
    assert manager.alias_index.aliases("People/Lee") == ["Bert", "Gentry Lee"]
    manager.undo_stack.undo()
    assert manager.alias_index.aliases("People/Lee") == ["Bert"]
    assert not manager._entity(_id(persons, "Gentry Lee")).aliases


def test_files_with_several_tags_of_a_person_are_counted_once(manager):
    persons = manager.sections[0]
    # Queen has the audios 10 and 11; 40 is a photo with both tags.
    manager.harvest.tags.update({"People/Queen": [40], "Bands/Queen": [11, 40]})
    queen = manager._entity(_id(persons, "Queen"))
    manager.link_tag(queen, "People/Queen")
    rows = {cells[0]: cells for cells in _rows(persons).values()}
    assert rows["Queen"][1:] == ["–", "2", "1", "3"]
    queen = manager._entity(_id(persons, "Queen"))
    manager.link_tag(queen, "Bands/Queen")
    rows = {cells[0]: cells for cells in _rows(persons).values()}
    assert rows["Queen"][1:] == ["–", "2", "2", "3"]


def test_dialogs_count_the_tagged_files_of_a_person(manager, monkeypatch):
    persons = manager.sections[0]
    # More files than Clarke (3), but only with the tag.
    manager.harvest.tags.update({"People/Lee": [40, 41, 42, 43],
                                 "Work/Gentry Lee": [44]})
    manager.link_tag(manager._entity(_id(persons, "Gentry Lee")), "People/Lee")
    shown = []

    def reject(dialog):
        shown.append([text for text, _value, _names in dialog.items])
        return QDialog.Rejected

    class Dialog:
        def __init__(self, _title, _label, items, _parent):
            self.items = items

        exec = reject

        def deleteLater(self):
            pass

    monkeypatch.setattr(manager_pickers, "FilteredListDialog", Dialog)
    assert manager_pickers.choose_entity(manager, manager.catalog, "Title") is None
    # One file as author and four tagged: the first of the list.
    assert shown[0][:2] == ["Gentry Lee (5)", "Arthur C. Clarke (3)"]

    questions = []
    monkeypatch.setattr(manager_app.QMessageBox, "question",
                        lambda _parent, _title, text, *_args: questions.append(text))
    assert manager.create_person_from_tag("Work/Gentry Lee") is None
    monkeypatch.setattr(manager_app.QInputDialog, "getText",
                        lambda *_args: ("Gentry Lee", True))
    assert manager.new_person() is None
    assert len(questions) == 2
    assert all("Gentry Lee (5)" in text for text in questions)

    candidates = []

    class TagsDialog:
        def __init__(self, found, _parent):
            candidates.extend(found)

        def exec(self):
            return QDialog.Rejected

        def deleteLater(self):
            pass

    monkeypatch.setattr(manager_app, "PersonsFromTagsDialog", TagsDialog)
    assert manager.create_persons_for_tags(["Work/Gentry Lee"]) is None
    assert [match[1:] for match in candidates[0].matches] == [("Gentry Lee", 5)]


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
    assert rows["Arthur Charles Clarke"][1:] == ["–", "–", "7", "7"]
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


def _tag_rows(section):
    section.refresh()
    proxy = section.proxy
    return {proxy.index(row, 0).data(TAG_ROLE): [
        proxy.index(row, column).data() for column in range(proxy.columnCount())]
        for row in range(proxy.rowCount())}


def _show_tags(manager, tags):
    manager.harvest.tags.update(tags)
    manager.reload()
    persons = manager.sections[0]
    persons.kind_combo.setCurrentIndex(persons.kind_combo.findData("tags"))
    return persons


def test_leaf_tags_and_person_tag_roots(monkeypatch):
    tags = ["People", "People/Family", "People/Family/John", "People/Clarke",
            "Places/Madrid", "Person"]
    assert leaf_tags(tags, ["People"]) == ["People/Clarke", "People/Family/John"]
    assert leaf_tags(tags) == ["People/Clarke", "People/Family/John", "Places/Madrid"]
    from bagheeraview.core.constants import APP_CONFIG
    monkeypatch.setitem(APP_CONFIG, "person_tags", "Gente/Familia, People")
    monkeypatch.setitem(APP_CONFIG, "pet_tags", "Persons")
    for key in ("body_tags", "object_tags", "landmark_tags"):
        monkeypatch.setitem(APP_CONFIG, key, "")
    # The roots of the settings, then the usual ones not used by other regions.
    assert person_tag_roots() == ("Gente", "People", "Person")


def test_unlinked_person_tags_are_listed_and_gone_through(manager):
    persons = _show_tags(manager, {"People/Family": [30], "People/Family/John Doe": [31, 32],
                                   "People/Gentry Lee": [33]})
    rows = _tag_rows(persons)
    # Leaf tags below the person roots; the one named like a person is marked.
    assert list(rows) == ["People/Clarke", "People/Family/John Doe", "People/Gentry Lee"]
    assert rows["People/Clarke"] == ["People/Clarke", "–", "–", "7", "7"]
    assert rows["People/Gentry Lee"][0] == "People/Gentry Lee 💡"
    assert persons.count_label.text() == "3 of 3 tags"
    persons.select_entities([("tag", "People/Family/John Doe")])
    QApplication.processEvents()
    assert manager._card.subject.tag == "People/Family/John Doe"
    assert manager.files_panel.query == 'tags="People/Family/John Doe"'
    manager.create_person_from_tag("People/Family/John Doe")
    # The tag leaves the list and the next one is selected.
    assert list(_tag_rows(persons)) == ["People/Clarke", "People/Gentry Lee"]
    assert [item.tag for item in persons.selected()] == ["People/Gentry Lee"]
    persons.kind_combo.setCurrentIndex(persons.kind_combo.findData("all"))
    names = [cells[0] for cells in _rows(persons).values()]
    assert "John Doe" in names and "People/Clarke" not in names
    assert persons.count_label.text() == "8 of 8 names"


def test_persons_created_for_the_subtags(manager, monkeypatch):
    for _copy in range(2):
        smith = manager_app.implicit_person("Smith")
        manager.store.save_entity(smith)
    manager.harvest.tags.update({
        "People/Family/John Doe": [31, 32], "People/Work/John Doe": [33],
        "People/Family/Gentry Lee": [34], "People/Smith": [35]})
    manager.reload()
    assert "Create Persons for the Subtags…" in _menu_texts(manager, "People")
    assert "Create Persons for the Subtags…" not in _menu_texts(manager, "People/Clarke")
    shown = []

    def accept(dialog):
        shown.append({dialog.tree.topLevelItem(row).text(0): (
            dialog.tree.topLevelItem(row).text(2),
            bool(dialog.tree.topLevelItem(row).flags() & Qt.ItemIsEnabled))
            for row in range(dialog.tree.topLevelItemCount())})
        return QDialog.Accepted

    monkeypatch.setattr(PersonsFromTagsDialog, "exec", accept)
    result = manager.create_persons_for_tags(manager._unlinked_subtags("People"))
    assert shown[0] == {
        "People/Clarke": ("New person: Clarke", True),
        "People/Family/Gentry Lee": ("Link to Gentry Lee (1)", True),
        "People/Family/John Doe": ("New person: John Doe", True),
        "People/Smith": ("Several people are called Smith", False),
        "People/Work/John Doe": ("New person: John Doe", True),
    }
    by_name = {entity.name: sorted(entity.tags) for entity in result}
    # Tags with the same name share their new person.
    assert by_name == {"Clarke": ["People/Clarke"],
                       "Gentry Lee": ["People/Family/Gentry Lee"],
                       "John Doe": ["People/Family/John Doe", "People/Work/John Doe"]}
    assert manager.status_label.text() == (
        "2 persons created. 1 tag linked to a known person.")
    assert manager._unlinked_subtags("People") == ["People/Smith"]
    manager.undo_stack.undo()
    assert sorted(entity.name for entity in manager.index.entities()) == ["Smith", "Smith"]


def test_new_person_without_files_nor_tags(manager, monkeypatch):
    from PySide6.QtWidgets import QInputDialog, QMessageBox
    manager.left_tabs.setCurrentWidget(manager.sections[1])
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(
        lambda *args, **kwargs: ("  Ada   Lovelace ", True)))
    stored = manager.new_person()
    assert (stored.name, stored.kind, stored.tags) == ("Ada Lovelace", "person", [])
    persons = manager.sections[0]
    # Shown and selected in Persons.
    assert manager.left_tabs.currentWidget() is persons
    assert [item.entity_id for item in persons.selected()] == [stored.id]
    assert _rows(persons)[stored.id] == ["Ada Lovelace", "–", "–", "–", "–"]
    # A known name is shown instead of creating someone else.
    asked = []
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(
        lambda *args, **kwargs: ("Gentry Lee", True)))
    monkeypatch.setattr(QMessageBox, "question", staticmethod(
        lambda *args, **kwargs: asked.append(args[2]) or QMessageBox.Yes))
    assert manager.new_person() is None
    assert "Gentry Lee (1)" in asked[0]
    assert persons.selected()[0].entity_id == _id(persons, "Gentry Lee")
    assert len(manager.index.entities()) == 1
    manager.undo_stack.undo()
    assert manager.index.entities() == []


def test_files_are_searched_as_in_bagheera_search(monkeypatch):
    import importlib
    from bagheeramanager.gui.workers import FileSearchWorker
    # The package exports a search function with the name of the module.
    search_module = importlib.import_module("bagheerasearch.core.search_lib.search")
    created = []

    class FakeSearcher:
        def __init__(self, **kwargs):
            created.append(kwargs)

        def search(self, query, main_options, options):
            yield {"path": "/m/a.mp3", "id": "1"}

    monkeypatch.setattr(search_module, "BagheeraSearcher", FakeSearcher)
    worker = FileSearchWorker(3, 'artist:"홍길동"', None, 10, "aliases",
                              entity_index="index", entity_catalog="catalog")
    found = []
    worker.found.connect(lambda *args: found.append(args))
    worker.run()
    # The same names and aliases as Bagheera Search GUI.
    assert created == [{"alias_index": "aliases", "entity_index": "index",
                        "entity_catalog": "catalog"}]
    assert found == [(3, ["/m/a.mp3"], False)]


def test_bagheera_search_is_the_one_of_this_environment(monkeypatch):
    import sys
    from bagheerainfo.core import programs
    from bagheeramanager.gui import files
    # Another one in the PATH may be an older version.
    monkeypatch.setattr(programs.shutil, "which", lambda name: "/usr/bin/bagheeragui")
    assert files.bagheera_search_command() == (sys.executable, ["-m", "bagheeragui"])


def test_show_tag_selects_the_linked_persons(manager):
    persons = manager.sections[0]
    for name in ("Arthur C. Clarke", "Gentry Lee"):
        entity = manager._entity(_id(persons, name))
        manager.link_tag(entity, "People/Clarke")
    manager.left_tabs.setCurrentWidget(manager.tag_section)

    manager.show_tag("People/Clarke")

    assert manager.left_tabs.currentWidget() is persons
    names = {row.entity.name for _section, row in manager._selected_items()}
    assert names == {"Arthur C. Clarke", "Gentry Lee"}


def test_show_tag_selects_a_tag_linked_to_nobody(manager):
    manager.show_tag("Places/Madrid")
    assert manager.left_tabs.currentWidget() is manager.tag_section
    assert manager._selected_items() == [("tag", "Places/Madrid")]
    QApplication.processEvents()
    # It stays when the index is read again after the start.
    manager._on_harvested(_harvest())
    QApplication.processEvents()
    assert manager._selected_items() == [("tag", "Places/Madrid")]


def test_show_tag_tells_when_the_tag_is_unknown(manager):
    manager.show_tag("Places/Nowhere")
    assert manager.status_label.text() == "The tag 'Places/Nowhere' is not in the list."


def test_tag_option():
    from bagheeramanager.gui.main import build_parser
    assert build_parser().parse_args(["--tag=-odd/tag"]).tag == "-odd/tag"
    assert build_parser().parse_args([]).tag is None


def test_filtering_rows_away_keeps_the_card_of_the_selection(manager):
    # Removing the rows above an expanded selected row used to emit
    # selectionChanged once per range, each rebuilding the card.
    persons = manager.sections[0]
    persons.refresh()
    persons.view.sortByColumn(0, Qt.AscendingOrder)
    lem = _id(persons, "Stanislaw Lem")
    persons.select_entities([lem])
    QApplication.processEvents()
    card = manager._card
    index = persons.view.currentIndex()
    assert persons.proxy.rowCount(index) and index.row() > 0
    persons.view.expand(index)
    emitted = []
    persons.selection_changed.connect(lambda: emitted.append(True))
    persons.filter_edit.setText("lem")
    persons._apply_filter()
    QApplication.processEvents()
    assert _names(persons) == ["Stanislaw Lem"]
    assert not emitted and manager._card is card
    # A selection filtered out is still told.
    persons.filter_edit.setText("koontz")
    persons._apply_filter()
    QApplication.processEvents()
    assert emitted and manager._card is None


def test_baloo_information_of_a_file(manager, monkeypatch):
    """The entry of Bagheera Search GUI, with its window."""
    panel = manager.files_panel
    panel._on_found(panel._request, ["/a/b.epub", "/a/c.epub"], False)
    menus = []

    class Menu(QMenu):
        def exec(self, *args):
            action = next(action for action in self.actions()
                          if action.text() == "Baloo Information…")
            menus.append(action.isEnabled())
            return action if action.isEnabled() else None

    opened = []

    class Dialog:
        def __init__(self, path, parent):
            opened.append((path, parent))

        def show(self):
            opened.append("shown")

    monkeypatch.setattr(manager_files, "QMenu", Menu)
    monkeypatch.setattr(manager_files, "BalooInfoDialog", Dialog)
    position = panel.list.visualItemRect(panel.list.topLevelItem(0)).center()
    panel.list.selectAll()
    panel._on_context_menu(position)
    assert menus == [False] and opened == []
    panel.list.clearSelection()
    item = panel.list.topLevelItem(0)
    item.setSelected(True)
    panel._on_context_menu(position)
    assert menus == [False, True]
    assert opened == [(item.data(0, Qt.UserRole), manager), "shown"]
    # Without Bagheera Search GUI the menu does not have it.
    monkeypatch.setattr(manager_files, "BalooInfoDialog", None)
    with pytest.raises(StopIteration):
        panel._on_context_menu(position)


def _dialog_texts(dialog):
    tree = dialog.tree
    return {tree.topLevelItem(row).text(0): [
        tree.topLevelItem(row).child(child).text(0)
        for child in range(tree.topLevelItem(row).childCount())]
        for row in range(tree.topLevelItemCount())}


def _select_problems(dialog, code):
    dialog.tree.clearSelection()
    for row in range(dialog.tree.topLevelItemCount()):
        group = dialog.tree.topLevelItem(row)
        for child in range(group.childCount()):
            item = group.child(child)
            item.setSelected(item.data(0, Qt.UserRole).code == code)


def test_problems_are_told_fixed_and_undone(manager):
    manager.check_names()
    assert manager.problems == [] and not manager.problems_button.isVisible()
    store = manager.store
    for value in ("Lee y Mora", "Ruiz y Sanz"):
        store.set_credit(value, value.split(" y "))
        entity = manager_app.implicit_person(value)
        entity.kind = "person"
        store.save_entity(entity)
    manager.reload()
    # The check comes with any change, a moment later.
    assert manager._integrity_timer.isActive()
    manager.check_names()
    assert manager.problems_button.isVisible()
    assert manager.problems_button.text() == "2 problems"  # Notes are not counted.

    manager.show_problems()
    dialog = manager._integrity_dialog
    assert _dialog_texts(dialog)["Names that are split or ignored (2)"] == [
        "Lee y Mora → Lee; Mora", "Ruiz y Sanz → Ruiz; Sanz"]
    _select_problems(dialog, "split_name")
    [action] = dialog.fix_menu.actions()
    assert action.text() == "Fix the 2 Selected"
    action.trigger()
    assert store.entity_records()[0] == []
    assert not manager.problems_button.isVisible()
    assert list(_dialog_texts(dialog)) == ["Splits of missing values (2)"]
    manager.undo_stack.undo()
    manager.check_names()
    assert len(store.entity_records()[0]) == 2
    assert manager.problems_button.isVisible()


def test_dismissed_problems_are_remembered(manager):
    store = manager.store
    for name in ("Stephen King", "Richard Bachman"):
        entity = manager_app.implicit_person(name)
        entity.aliases = ["Bachman & Co"]
        store.save_entity(entity)
    manager.reload()
    manager.show_problems()
    dialog = manager._integrity_dialog
    _select_problems(dialog, "shared_name")
    # The ampersand of a name is not a shortcut.
    assert any("Bachman && Co" in action.text()
               for action in dialog.fix_menu.actions())
    dialog.dismiss_button.click()
    assert not manager.problems_button.isVisible()
    assert _dialog_texts(dialog) == {}
    assert manager._load_dismissed() == {manager.problems[0].key}
    dialog.dismissed_check.setChecked(True)
    _select_problems(dialog, "shared_name")
    assert dialog.dismiss_button.text() == "Tell Again"
    dialog.dismiss_button.click()
    assert manager.problems_button.isVisible() and not manager._load_dismissed()


def test_join_from_a_problem(manager, monkeypatch):
    store = manager.store
    for name in ("Stephen King", "Richard Bachman"):
        entity = manager_app.implicit_person(name)
        entity.aliases = ["Bachman"]
        store.save_entity(entity)
    manager.reload()
    manager.show_problems()
    dialog = manager._integrity_dialog
    _select_problems(dialog, "shared_name")
    shown = manager.problems[0].entity_ids[0]
    dialog.show_button.click()
    assert manager._card.subject.entity.id == shown
    monkeypatch.setattr(manager_app.MainNameDialog, "exec",
                        lambda self: QDialog.Accepted)
    monkeypatch.setattr(manager_app.MainNameDialog, "name",
                        lambda self: "Stephen King")
    dialog.fix_menu.actions()[0].trigger()
    [entity] = store.entity_records()[0]
    assert entity.name == "Stephen King" and "Richard Bachman" in entity.aliases
    assert manager.problems == []


def test_help_menu_shows_the_handbook_and_about(manager, monkeypatch):
    shown, about = [], []
    monkeypatch.setattr(manager_app, "show_manual",
                        lambda *args: shown.append(args[1:3]))
    monkeypatch.setattr(manager_app.QMessageBox, "about",
                        lambda parent, title, text: about.append(text))
    menus = {action.text(): action.menu() for action in manager.menuBar().actions()}
    actions = [action for action in menus["&Help"].actions() if not action.isSeparator()]
    assert len(actions) == 2
    assert actions[0].shortcut().toString() == "F1"
    for action in actions:
        action.trigger()
    assert shown == [(manager_app.MANAGER, manager_app.current_language())]
    assert "Bagheera Manager" in about[0]


def _wait_loading(window, timeout=10):
    """Process the events until the window has loaded its data."""
    deadline = time.monotonic() + timeout
    while window.is_loading() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    return not window.is_loading()


def _restart_loading(window):
    window._loading = True
    window._loading_since = None


def test_loading_waits_for_the_names_and_their_check(manager):
    """The window of the fixture does not read the Baloo index."""
    assert _wait_loading(manager)
    assert not manager.sections[0].is_pending()
    assert not manager._integrity_timer.isActive()


def test_loading_waits_for_the_tabs_shown(manager):
    finished = []
    manager.loading_finished.connect(lambda: finished.append(True))
    _restart_loading(manager)
    section = manager.sections[0]
    section._dirty = True
    manager._finish_loading()
    assert manager.is_loading() and not finished
    # The section is rebuilt when the event loop runs again.
    QTimer.singleShot(0, section.refresh)
    assert _wait_loading(manager)
    assert finished == [True]


def test_loading_waits_for_the_reading_of_the_index(manager):
    finished, statuses = [], []
    _restart_loading(manager)
    manager.loading_finished.connect(lambda: finished.append(True))
    manager.status_changed.connect(statuses.append)
    manager._harvest_worker = object()  # A reading is running.
    manager._set_status("Reading")
    manager._finish_loading()
    QApplication.processEvents()
    assert manager.is_loading()
    manager._harvest_worker = None
    manager._on_harvest_finished()
    assert _wait_loading(manager)
    manager._on_harvest_finished()
    QApplication.processEvents()
    assert finished == [True] and statuses == ["Reading"]


def test_loading_gives_up_waiting_for_the_tabs(manager, monkeypatch):
    monkeypatch.setattr(manager_app, "LOADING_WAIT_MS", 0)
    _restart_loading(manager)
    monkeypatch.setattr(manager, "_loading_pending", lambda: True)
    manager._finish_loading()
    assert not manager.is_loading()


def test_splash_follows_the_window_until_it_has_its_data(manager):
    from bagheeramanager.gui.splash import StartupSplash
    _restart_loading(manager)
    # A reading is running; set first, as set_step processes the events.
    manager._harvest_worker = object()
    splash = StartupSplash("Bagheera Manager", "1.0", manager.windowIcon(), 3)
    splash.show()
    splash.set_step(1, "Step")
    assert splash._message == "Step"
    splash.set_busy()
    splash.wait_for(manager)
    assert splash._busy_timer.isActive()
    manager._set_status("Reading the names of the files")
    assert splash._message == "Reading the names of the files"
    manager._finish_loading()
    QApplication.processEvents()
    assert splash.isVisible()
    manager._harvest_worker = None
    manager._on_harvest_finished()
    assert _wait_loading(manager)
    QApplication.processEvents()
    assert not splash.isVisible() and not splash._busy_timer.isActive()
    # Not following the window any more.
    manager._set_status("Later")
    assert splash._message == "Reading the names of the files"
    splash.deleteLater()


def test_splash_closes_with_the_window(manager):
    from bagheeramanager.gui.splash import StartupSplash
    _restart_loading(manager)
    manager._harvest_worker = object()
    splash = StartupSplash("Bagheera Manager", "1.0", manager.windowIcon(), 3)
    splash.show()
    splash.wait_for(manager)
    manager._harvest_worker = None
    manager.close()
    QApplication.processEvents()
    assert not splash.isVisible()
    splash.deleteLater()


def test_count_columns_measure_only_the_rows_shown(manager):
    """Measuring every row took seconds; restoreState() must not undo it."""
    section = manager.sections[0]
    section.refresh()
    assert section.view.header().resizeContentsPrecision() == 0
