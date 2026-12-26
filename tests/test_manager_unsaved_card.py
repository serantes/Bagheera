"""Bagheera Manager: the card being written is not lost."""
import json

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox

from bagheerainfo.core.catalog import Harvest
from bagheerainfo.core.entities import implicit_person
from bagheerainfo.core.wikidata import WikidataItem
from bagheerainfo.gui.card import CardWidget, EntitySubject
from bagheeramanager.gui import app as manager_app
from bagheeraview.core import widgets
from test_bagheeramanager import _id, manager  # noqa: F401 - fixture

TEXT = "# Being written\n"


def _show(manager, name):  # noqa: F811
    persons = manager.sections[0]
    persons.refresh()
    persons.kind_combo.setCurrentIndex(persons.kind_combo.findData("all"))
    persons.select_entities([_id(persons, name)])
    QApplication.processEvents()
    return manager._card


def _write(manager, name):  # noqa: F811
    card = _show(manager, name)
    card.editor.set_markdown_text(TEXT)
    assert card.has_unsaved_changes()
    return card


@pytest.fixture
def answers(monkeypatch):
    """Answer the question about the card; the answer is set by the test."""
    given = {"answer": "save", "asked": 0}

    def maybe_save(card, *_args):
        if not card.has_unsaved_changes():
            return True
        given["asked"] += 1
        if given["answer"] == "save":
            card._save_tag_info()
            return not card.has_unsaved_changes()
        return given["answer"] == "discard"

    monkeypatch.setattr(CardWidget, "maybe_save", maybe_save)
    monkeypatch.setattr(QInputDialog, "getText",
                        staticmethod(lambda *args, **kwargs: ("Another", True)))
    monkeypatch.setattr(QMessageBox, "question",
                        staticmethod(lambda *args, **kwargs: QMessageBox.Yes))
    yield given
    given["answer"] = "discard"  # The window is closed.


def _stored(manager, name):  # noqa: F811
    found = [entity for entity in manager.store.entity_records()[0]
             if entity.name == name]
    assert len(found) <= 1, "the same person is stored twice"
    return found[0] if found else None


def _actions(manager, monkeypatch):  # noqa: F811
    """Every action of the menus, on an entity."""
    monkeypatch.setattr(manager_app, "choose_entity",
                        lambda *args, **kwargs: manager.index.stored_for_name("Queen")[0].id)
    monkeypatch.setattr(manager_app, "choose_tag",
                        lambda *args, **kwargs: "People/Clarke")
    return {
        "alias": manager.add_alias,
        "kind": lambda entity: manager.set_kind([entity], "group"),
        "real": lambda entity: manager.toggle_real_name(entity, entity.name),
        "tag": manager.link_tag_to,
        "join": manager.make_alias_of,
        "new": lambda _entity: manager.new_person(),
        "from tag": lambda _entity: manager.create_person_from_tag("People/Someone"),
    }


@pytest.mark.parametrize("name", ["Gentry Lee", "Dean Koontz"])
@pytest.mark.parametrize("action", ["alias", "kind", "real", "tag", "join", "new", "from tag"])
def test_actions_keep_what_was_written(manager, monkeypatch, answers, name, action):  # noqa: F811
    if name == "Dean Koontz":  # Already stored: it keeps its identifier.
        manager.store.save_entity(implicit_person(name))
    manager.store.save_entity(implicit_person("Queen"))
    manager.reload()
    _write(manager, name)
    entity = manager._entity(manager._card_key[1])
    _actions(manager, monkeypatch)[action](entity)
    QApplication.processEvents()
    assert answers["asked"] == 1
    kept = _stored(manager, "Queen" if action == "join" else name)
    assert manager.store.get_entity_info(kept) == TEXT
    # And the action was done, on the same person.
    if action == "alias":
        assert kept.aliases == ["Another"]
    elif action == "kind":
        assert kept.kind == "group"
    elif action == "real":
        assert kept.real == name
    elif action == "tag":
        assert kept.tags == ["People/Clarke"]
    elif action == "join":
        assert _stored(manager, name) is None and name in kept.aliases
    elif action == "new":
        assert _stored(manager, "Another") is not None
    else:
        assert _stored(manager, "Someone") is not None
    assert not manager._writing_card()


@pytest.mark.parametrize("action", ["alias", "kind", "tag", "new", "from tag"])
def test_cancelling_leaves_the_card_and_does_nothing(manager, monkeypatch, answers, action):  # noqa: F811
    answers["answer"] = "cancel"
    card = _write(manager, "Gentry Lee")
    actions = _actions(manager, monkeypatch)
    actions[action](manager._entity(manager._card_key[1]))
    QApplication.processEvents()
    assert manager._card is card and card.editor.get_markdown_text() == TEXT
    assert manager.store.entity_records()[0] == []


def test_discarding_goes_on_with_the_action(manager, answers):  # noqa: F811
    answers["answer"] = "discard"
    _write(manager, "Gentry Lee")
    manager.set_kind([manager._entity(manager._card_key[1])], "group")
    assert answers["asked"] == 1
    stored = _stored(manager, "Gentry Lee")
    assert stored.kind == "group" and not stored.info
    # The action can be undone: no card was saved.
    assert manager.undo_stack.canUndo()


def test_the_action_after_saving_the_card_can_be_undone(manager, answers):  # noqa: F811
    _write(manager, "Gentry Lee")
    manager.set_kind([manager._entity(manager._card_key[1])], "group")
    QApplication.processEvents()
    assert manager.undo_stack.count() == 1
    manager.undo()
    stored = _stored(manager, "Gentry Lee")
    assert stored.kind == "" and manager.store.get_entity_info(stored) == TEXT


@pytest.mark.parametrize("name", ["Gentry Lee", "Dean Koontz"])
def test_undo_asks_for_the_card(manager, answers, name):  # noqa: F811
    _show(manager, name)
    manager.set_kind([manager._entity(manager._card_key[1])], "person")
    card = _write(manager, name)
    answers["answer"] = "cancel"
    undo_action = next(action for menu in manager.menuBar().actions()
                       for action in menu.menu().actions()
                       if action.text().startswith("Undo"))
    undo_action.trigger()
    assert manager._card is card and card.editor.get_markdown_text() == TEXT
    assert _stored(manager, name).kind == "person"
    answers["answer"] = "discard"
    undo_action.trigger()
    assert _stored(manager, name) is None
    assert manager.undo_stack.canRedo()


def _item():
    return WikidataItem(id="Q1", names=["Imported"], kind="group", description="Someone")


@pytest.mark.parametrize("stored", [False, True])
def test_wikidata_does_not_disturb_another_card(manager, answers, stored):  # noqa: F811
    if stored:
        manager.store.save_entity(implicit_person("Gentry Lee"))
        manager.reload()
    _show(manager, "Gentry Lee")
    asked_for = manager._entity(manager._card_key[1])
    card = _write(manager, "Dean Koontz")
    answers["answer"] = "cancel"
    answers["asked"] = 0
    manager._apply_wikidata(asked_for, _item())
    QApplication.processEvents()
    assert not answers["asked"]
    assert manager._card is card and card.editor.get_markdown_text() == TEXT
    assert [item.entity_id for item in manager.sections[0].selected()] == [card.subject.key]
    assert _stored(manager, "Gentry Lee").ids["wikidata"] == "Q1"


@pytest.mark.parametrize("kinds", ["all", "people"])
@pytest.mark.parametrize("stored", [False, True])
def test_wikidata_keeps_the_card_of_the_same_person(manager, answers, stored, kinds):  # noqa: F811
    if stored:
        manager.store.save_entity(implicit_person("Gentry Lee"))
        manager.reload()
    card = _write(manager, "Gentry Lee")
    combo = manager.sections[0].kind_combo
    combo.setCurrentIndex(combo.findData(kinds))
    QApplication.processEvents()
    asked_for = manager._entity(manager._card_key[1])
    # It becomes a group, which the list may not show.
    manager._apply_wikidata(asked_for, _item())
    QApplication.processEvents()
    assert manager._card is card and card.editor.get_markdown_text() == TEXT
    card.aliases_edit.setText("Typed")
    card._save_tag_info()
    QApplication.processEvents()
    entity = _stored(manager, "Gentry Lee")
    assert manager.store.get_entity_info(entity) == TEXT
    assert entity.aliases == ["Typed"]
    assert entity.ids["wikidata"] == "Q1" and entity.kind == "group"


def test_wikidata_finds_who_was_stored_or_forgotten_meanwhile(manager):  # noqa: F811
    _show(manager, "Gentry Lee")
    asked_for = manager._entity(manager._card_key[1])
    manager.set_kind([asked_for.copy()], "person")
    manager._apply_wikidata(asked_for, _item())
    entity = _stored(manager, "Gentry Lee")
    assert entity.ids["wikidata"] == "Q1" and entity.kind == "person"
    manager.store.set_entity_aliases(entity, ["Old alias"], None)
    manager.reload()
    asked_for = manager._entity(entity.id)
    manager.store.delete_entity(entity.id)
    manager.reload()
    manager._apply_wikidata(asked_for, _item())
    assert _stored(manager, "Gentry Lee").aliases == []


@pytest.mark.parametrize("tag", [False, True])
def test_reading_the_index_leaves_the_card(manager, answers, tag):  # noqa: F811
    assert manager.tag_section.select_tag("Places/Madrid")
    if tag:
        manager.left_tabs.setCurrentWidget(manager.tag_section)
        QApplication.processEvents()
        card = manager._card
        assert card.tag == "Places/Madrid"
        card.editor.set_markdown_text(TEXT)
    else:
        card = _write(manager, "Gentry Lee")
    manager._on_harvested(Harvest(values={"Author": {"Gentry Lee": [3]}}, tags={}))
    QApplication.processEvents()
    assert not answers["asked"]
    assert manager._card is card and card.editor.get_markdown_text() == TEXT
    assert manager.tag_section.current_tag() == "Places/Madrid"


def test_renaming_a_tag_asks_for_its_card(manager, monkeypatch, answers):  # noqa: F811
    opened = []

    class Dialog:
        def __init__(self, tag, *_args, **_kwargs):
            opened.append(tag)

        def exec(self):
            return 0

        def deleteLater(self):
            pass

    monkeypatch.setattr(widgets, "TagRenameDialog", Dialog)
    manager.left_tabs.setCurrentWidget(manager.tag_section)
    assert manager.tag_section.select_tag("Places/Madrid")
    QApplication.processEvents()
    manager._card.editor.set_markdown_text(TEXT)
    answers["answer"] = "cancel"
    rename = manager.tag_section.tag_widget.on_rename_all_requested
    rename("Places/Madrid")
    assert not opened and manager._writing_card()
    answers["answer"] = "save"
    rename("Places/Madrid")
    assert len(opened) == 1 and manager.store.get_info("Places/Madrid") == TEXT


# --- Changes made by another window ---


def test_aliases_are_saved_on_what_is_stored_now(manager):  # noqa: F811
    store = manager.store
    entity = store.save_entity(implicit_person("Gentry Lee"))
    store.link_tag(entity, "People/Old")
    store.set_entity_aliases(store.get_entity(entity.id), ["One", "Two"], None)
    subject = EntitySubject(store, store.get_entity(entity.id))
    # Another window renames its tag, adds an alias and removes another.
    store.rename_tag_prefix("People/Old", "People/New")
    other = store.get_entity(entity.id)
    other.aliases = ["Two", "Elsewhere"]
    other.kind = "person"
    other.real = "Elsewhere"
    store.save_entity(other)
    assert subject.set_aliases(["One", "Two", "Typed"], None) == [
        "Two", "Typed", "Elsewhere"]
    saved = store.get_entity(entity.id)
    assert saved.tags == ["People/New"] and saved.kind == "person"
    assert saved.real == "Elsewhere"
    # What the user removes or marks is changed.
    subject.set_aliases(["Typed"], "Typed")
    saved = store.get_entity(entity.id)
    assert saved.aliases == ["Typed"] and saved.real == "Typed"


def test_cards_are_removed_and_tags_unlinked_on_what_is_stored(manager):  # noqa: F811
    store = manager.store
    entity = store.save_entity_info(implicit_person("Gentry Lee"), TEXT)
    entity = store.link_tag(entity, "People/Lee")
    old = entity.copy()
    store.set_entity_aliases(entity, ["Elsewhere"], None)
    assert store.unlink_tag(old.copy(), "People/Lee").aliases == ["Elsewhere"]
    removed = store.delete_entity_info(old.copy())
    assert removed.aliases == ["Elsewhere"] and not removed.info
    assert store.delete_entity_info(old.copy()).aliases == ["Elsewhere"]
    store.save_info("People/Other", "# Other\n")
    assert store.associate_entity_info(
        old.copy(), "People/Other").aliases == ["Elsewhere"]


def test_undo_leaves_what_other_windows_changed(manager, monkeypatch):  # noqa: F811
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda *args: warnings.append(args[-1])))
    store = manager.store
    _show(manager, "Gentry Lee")
    manager.set_kind([manager._entity(manager._card_key[1])], "person")
    other = store.save_entity(implicit_person("Queen"))
    store.set_credit("AA. VV.", [])
    manager.undo()
    assert not warnings
    assert [entity.id for entity in store.entity_records()[0]] == [other.id]
    assert store.entity_records()[1]
    manager.redo()
    lee = _stored(manager, "Gentry Lee")
    assert lee.kind == "person" and _stored(manager, "Queen") is not None
    # The same person changed since: it is told, and nothing is written.
    store.set_entity_aliases(lee, ["Elsewhere"], None)
    manager.undo()
    assert len(warnings) == 1 and "Change kind" in warnings[0]
    assert _stored(manager, "Gentry Lee").aliases == ["Elsewhere"]
    assert not manager.undo_stack.canUndo() and not manager.undo_stack.canRedo()


def test_history_only_keeps_the_records_changed(manager):  # noqa: F811
    for number in range(50):
        manager.store.save_entity(implicit_person(f"Someone {number}"))
    manager.reload()
    _show(manager, "Gentry Lee")
    manager.set_kind([manager._entity(manager._card_key[1])], "person")
    changes = manager.undo_stack.command(0).changes
    assert list(changes) == ["entities"] and len(changes["entities"]) == 1


def test_importing_old_names_keeps_the_cards(manager, tmp_path, monkeypatch):  # noqa: F811
    path = str(tmp_path / "names.json")
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *args, **kwargs: (path, "")))
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *args, **kwargs: (path, "")))
    store = manager.store
    entity = store.save_entity(implicit_person("Gentry Lee"))
    manager.export_entities()
    entity = store.save_entity_info(entity, TEXT)
    manager.import_entities()
    assert store.get_entity(entity.id).info == entity.info
    assert not store.check_records()["unreadable"]
    # A card that is not in this store does not replace the one it has.
    with open(path, encoding="utf-8") as file:
        data = json.load(file)
    data["entities"][entity.id]["info"] = "missing"
    with open(path, "w", encoding="utf-8") as file:
        json.dump(data, file)
    manager.import_entities()
    assert store.get_entity(entity.id).info == entity.info
