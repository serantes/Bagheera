"""Person aliases in the tag tree, face naming, regions and the tag editor."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from bagheerainfo.core.entities import implicit_person
from bagheerainfo.gui import card as card_module
from bagheeraview.core import aliasui, regionbrowser, tag_information, widgets
from bagheeraview.core.constants import (
    ALIAS_OF_ROLE, NORMALIZED_TEXT_ROLE, REAL_NAME_ROLE)
from bagheeraview.core.tag_information import get_tag_information_store
from bagheeraview.core.tag_information_editor import TagInformationEditor

HANAKO = "Person/Yamada Hanako"
RINGO = "Person/Tanaka Ringo"


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A store of its own, used by every part of the interface."""
    path = str(tmp_path / "tag-info")
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH", path)
    monkeypatch.setattr(tag_information, "TAG_INFO_DB_PATH", path)
    database = get_tag_information_store(path)
    database.set_aliases(HANAKO, ["山田はなこ"], real_name="山田はなこ")
    database.set_aliases(RINGO, ["田中りんご", "佐藤こむぎ"], real_name="佐藤こむぎ")
    return database


@pytest.fixture
def tree(store, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(widgets.TagEditWidget, "load_available_tags", lambda self: None)
    # The user's configuration could hide some tags (conftest empties the
    # library settings, visible tag filters included).
    tag_widget = widgets.TagEditWidget()
    tag_widget.available_tags = [HANAKO, RINGO, "Person/Kōno Dareka", "Places/Beach"]
    tag_widget.set_files_data({"/photos/a.jpg": {HANAKO}})
    return tag_widget


def _children(node):
    return [node.child(row, 0) for row in range(node.rowCount())]


def _visible_names(tag_widget):
    names = []

    def visit(parent):
        for row in range(tag_widget.proxy_model.rowCount(parent)):
            index = tag_widget.proxy_model.index(row, 0, parent)
            names.append(index.data())
            visit(index)

    visit(tag_widget.proxy_model.mapFromSource(tag_widget.root_all.index()))
    return names


def test_aliases_are_children_of_their_tag(tree):
    node = tree.item_mapping[RINGO][0]
    aliases = [child for child in _children(node) if child.data(ALIAS_OF_ROLE)]

    assert [child.text() for child in aliases] == ["田中りんご", "佐藤こむぎ"]
    assert all(child.data(ALIAS_OF_ROLE) == RINGO for child in aliases)
    assert [bool(child.data(REAL_NAME_ROLE)) for child in aliases] == [False, True]
    assert not node.data(REAL_NAME_ROLE)
    assert tree.reconstruct_path(aliases[0]) == RINGO
    # The used tags show the aliases too.
    used = tree.item_mapping[HANAKO][1]
    assert [child.text() for child in _children(used)] == ["山田はなこ"]
    assert _children(used)[0].checkState() == Qt.Checked


def test_checking_an_alias_applies_its_tag(tree):
    alias = _children(tree.item_mapping[RINGO][0])[0]

    alias.setCheckState(Qt.Checked)

    assert RINGO in tree.manually_changed
    assert tree.item_mapping[RINGO][0].checkState() == Qt.Checked
    assert all(child.checkState() == Qt.Checked
               for child in _children(tree.item_mapping[RINGO][0]))


def test_filter_finds_aliases_ignoring_accents_and_kana(tree):
    tree.handle_search("山田ハナコ")
    assert "山田はなこ" in _visible_names(tree) and "Yamada Hanako" in _visible_names(tree)
    assert "Tanaka Ringo" not in _visible_names(tree)

    tree.handle_search("kono")
    assert "Kōno Dareka" in _visible_names(tree)

    tree.handle_search("")
    assert "Beach" in _visible_names(tree)


def test_alias_actions(tree, store, monkeypatch):
    answers = iter(["Hana-chan", "Hana chan"])
    monkeypatch.setattr(widgets, "ask_alias", lambda *_args: next(answers))

    tree.on_add_alias_requested(HANAKO)
    assert store.get_aliases(HANAKO) == ["山田はなこ", "Hana-chan"]
    added = [child for child in _children(tree.item_mapping[HANAKO][0])
             if child.text() == "Hana-chan"]
    assert added

    tree.on_rename_alias_requested(HANAKO, "Hana-chan")
    assert store.get_aliases(HANAKO) == ["山田はなこ", "Hana chan"]

    real = _children(tree.item_mapping[HANAKO][0])[0]
    tree.on_delete_alias_requested(HANAKO, real.text())
    assert store.get_aliases(HANAKO) == ["Hana chan"]
    assert store.get_real_name(HANAKO) is None

    tree.on_real_name_requested(HANAKO, "")
    assert store.get_real_name(HANAKO) == "Yamada Hanako"
    assert tree.item_mapping[HANAKO][0].data(REAL_NAME_ROLE)
    tree.on_real_name_requested(HANAKO, "")
    assert store.get_real_name(HANAKO) is None


def test_renaming_alias_keeps_it_as_the_real_name(tree, store, monkeypatch):
    monkeypatch.setattr(widgets, "ask_alias", lambda *_args: "Sato Komugi")

    tree.on_rename_alias_requested(RINGO, "佐藤こむぎ")

    assert store.get_aliases(RINGO) == ["田中りんご", "Sato Komugi"]
    assert store.get_real_name(RINGO) == "Sato Komugi"


def test_alias_as_tag_name_and_convert_open_the_rename_dialog(tree, monkeypatch):
    calls = []
    monkeypatch.setattr(tree, "_rename_tag", lambda tag, **kwargs: calls.append((tag, kwargs)))
    alias = _children(tree.item_mapping[RINGO][0])[1]

    tree.on_alias_as_tag_name_requested(RINGO, alias.text())
    tree.on_convert_to_alias_requested(HANAKO)

    assert calls[0] == (RINGO, {"new_tag": "Person/佐藤こむぎ", "keep_old_name": True})
    assert calls[1][0] == HANAKO
    assert calls[1][1]["keep_old_name"] is True and calls[1][1]["new_tag"] == ""


def test_rename_entries_merge_into_a_documented_tag(store):
    store.save_info("Person/Ana García", "# Ana")
    store.associate("Person/Anita", "Person/Ana García")

    widgets._rename_tag_info_entries(
        "Person/Anita", "Person/Ana García", store,
        keep_old_name=True)
    widgets._rename_tag_info_entries(
        "Person/Nita", "Person/Ana García", store,
        keep_old_name=True)
    widgets._rename_tag_info_entries(
        "Person/Annabel", "Person/Anna Bel", store, keep_old_name=False)

    assert store.get_aliases("Person/Ana García") == ["Anita", "Nita"]
    assert store.get_info("Person/Ana García") == "# Ana"
    assert not store.has_info("Person/Anita")
    assert store.get_aliases("Person/Anna Bel") == []


def test_rename_dialog_options(tree, store, monkeypatch):
    monkeypatch.setattr(widgets.TagRenameDialog, "load_matching_files", lambda self: None)
    dialog = widgets.TagRenameDialog(RINGO, tag_edit_widget=tree,
                                     new_tag="Person/佐藤こむぎ", keep_old_name=True,
                                     title="Convert")

    assert dialog.windowTitle() == "Convert"
    assert dialog.edit_path.text() == "Person/佐藤こむぎ"
    assert dialog.keep_alias_check.isChecked()
    assert dialog.edit_path.completer() is not None
    # No document on either side: nothing to ask.
    assert dialog._ask_information_choice(RINGO, "Person/佐藤こむぎ") is None


def test_face_names_resolve_aliases(store, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setitem(widgets.APP_CONFIG, "person_tags", "Person")
    main_win = SimpleNamespace(get_available_tags=lambda: [HANAKO, RINGO])
    names = widgets.FaceNameInputWidget(main_win)
    names.load_data([])
    accepted = []
    names.name_accepted.connect(accepted.append)

    assert names.name_to_tags_map["山田はなこ"] == [HANAKO]
    assert names.name_to_tags_map["★ 山田はなこ → Yamada Hanako"] == [HANAKO]
    assert "田中りんご → Tanaka Ringo" in names.model.stringList()

    for typed in ("山田はなこ", "山田ハナコ", "TANAKA RINGO", "★ 佐藤こむぎ → Tanaka Ringo"):
        names.name_combo.setEditText(typed)
        names._on_accept()

    assert accepted == [HANAKO, HANAKO, RINGO, RINGO]


def test_region_tree_shows_aliases(store):
    QApplication.instance() or QApplication([])
    panel = regionbrowser.RegionTreeWidget()
    panel.set_data({"Face": {"total": 3, "unnamed": 0, "tags": {
        "Person": 3, HANAKO: 2, RINGO: 1}}})
    selected = []
    panel.selection_requested.connect(selected.append)

    hanako = panel._items[("Face", HANAKO, False)]
    aliases = [hanako.child(position) for position in range(hanako.childCount())]
    assert [item.text(0) for item in aliases] == ["山田はなこ"]
    assert aliases[0].data(0, ALIAS_OF_ROLE) == HANAKO
    assert aliases[0].data(0, REAL_NAME_ROLE)
    assert aliases[0].data(0, NORMALIZED_TEXT_ROLE) == "山田はなこ"

    panel._on_item_clicked(aliases[0], 0)
    assert selected and selected[-1].tag == HANAKO

    panel._apply_filter("こむぎ")
    ringo = panel._items[("Face", RINGO, False)]
    assert not ringo.isHidden() and hanako.isHidden()


def test_delegate_adds_the_marks(tree):
    delegate = aliasui.AliasDelegate()
    alias = _children(tree.item_mapping[RINGO][0])[1]
    from PySide6.QtWidgets import QStyleOptionViewItem
    option = QStyleOptionViewItem()

    delegate.initStyleOption(option, alias.index())

    assert option.text == "↪ ★ 佐藤こむぎ"


def test_editor_edits_aliases_and_real_name(store):
    QApplication.instance() or QApplication([])
    editor = TagInformationEditor(RINGO, store)
    changed = []
    editor.aliases_changed.connect(changed.append)

    # Aliases are separated by semicolons, as those of the entities.
    assert editor.aliases_edit.text() == "田中りんご; 佐藤こむぎ"
    assert editor.real_name_combo.currentData() == "佐藤こむぎ"
    assert editor.editor.wikipedia_query == "佐藤こむぎ"
    assert not editor._has_unsaved_changes()

    editor.aliases_edit.setText("田中りんご; 佐藤こむぎ; Sato Komugi")
    editor.real_name_combo.setCurrentIndex(editor.real_name_combo.findData("Sato Komugi"))
    assert editor._has_unsaved_changes()
    editor._save_tag_info()

    assert store.get_aliases(RINGO) == ["田中りんご", "佐藤こむぎ", "Sato Komugi"]
    assert store.get_real_name(RINGO) == "Sato Komugi"
    assert changed == [RINGO]
    # Editing only the aliases creates no empty document.
    assert not store.has_info(RINGO)
    assert not editor._has_unsaved_changes()

    editor._populate_web_search_menu(editor.web_search_button.menu())
    names = [action.text() for action in editor.web_search_button.menu().actions()
             if action.isCheckable()]
    assert names == ["Tanaka Ringo", "田中りんご", "佐藤こむぎ", "Sato Komugi"]
    editor._set_search_name("田中りんご")
    assert editor.editor.wikipedia_query == "田中りんご"
    editor.close()


def test_editor_rejects_aliases_separated_by_commas(store, monkeypatch):
    QApplication.instance() or QApplication([])
    editor = TagInformationEditor(RINGO, store)
    warnings = []
    monkeypatch.setattr(card_module.QMessageBox, "warning",
                        lambda _parent, _title, text: warnings.append(text))

    editor.aliases_edit.setText("田中りんご, 佐藤こむぎ")
    editor._save_tag_info()

    # A tag cannot contain a comma: the message tells the separator.
    assert warnings and "semicolons" in warnings[0]
    assert store.get_aliases(RINGO) == ["田中りんご", "佐藤こむぎ"]
    # Nothing left to save: closing does not ask.
    editor.aliases_edit.setText("田中りんご; 佐藤こむぎ")
    editor.real_name_combo.setCurrentIndex(editor.real_name_combo.findData("佐藤こむぎ"))
    assert not editor._has_unsaved_changes()
    editor.close()


def test_changing_an_alias_keeps_those_given_to_the_person_meanwhile(
        tree, store, monkeypatch):
    person = store.link_tag(implicit_person("Yamada Hanako"), HANAKO)
    # Bagheera Manager gives the person another alias; the tree does not know.
    person.aliases = [*person.aliases, "Hana-chan"]
    store.save_entity(person)
    monkeypatch.setattr(widgets, "ask_alias", lambda *_args: "Hanako")
    tree.on_add_alias_requested(HANAKO)
    assert store.get_entity(person.id).aliases == [
        "山田はなこ", "Hana-chan", "Hanako"]
    tree.on_real_name_requested(HANAKO, "山田はなこ")  # It had the mark.
    tree.on_delete_alias_requested(HANAKO, "Hanako")
    stored = store.get_entity(person.id)
    assert stored.aliases == store.get_aliases(HANAKO) == ["山田はなこ", "Hana-chan"]
    assert stored.real is None
