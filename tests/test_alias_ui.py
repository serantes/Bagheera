"""Person aliases in the tag tree, face naming, regions and the tag editor."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from bagheerainfo.gui import card as card_module
from bagheeraview.core import aliasui, regionbrowser, tag_information, widgets
from bagheeraview.core.constants import (
    ALIAS_OF_ROLE, NORMALIZED_TEXT_ROLE, REAL_NAME_ROLE)
from bagheeraview.core.tag_information import get_tag_information_store
from bagheeraview.core.tag_information_editor import TagInformationEditor

IORI = "Gals/Asian/Iori Io"
KUREA = "Gals/Asian/Takanashi Kurea"


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A store of its own, used by every part of the interface."""
    path = str(tmp_path / "tag-info")
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH", path)
    monkeypatch.setattr(tag_information, "TAG_INFO_DB_PATH", path)
    database = get_tag_information_store(path)
    database.set_aliases(IORI, ["伊織いお"], real_name="伊織いお")
    database.set_aliases(KUREA, ["小鳥遊くれあ", "藤崎ことり"], real_name="藤崎ことり")
    return database


@pytest.fixture
def tree(store, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(widgets.TagEditWidget, "load_available_tags", lambda self: None)
    # The user's configuration could hide some tags (conftest empties the
    # library settings, visible tag filters included).
    tag_widget = widgets.TagEditWidget()
    tag_widget.available_tags = [IORI, KUREA, "Gals/Asian/Kōno Yui", "Places/Beach"]
    tag_widget.set_files_data({"/photos/a.jpg": {IORI}})
    return tag_widget


def _children(node):
    return [node.child(row, 0) for row in range(node.rowCount())]


def _proxy_index(tag_widget, item):
    return tag_widget.proxy_model.mapFromSource(item.index())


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
    node = tree.item_mapping[KUREA][0]
    aliases = [child for child in _children(node) if child.data(ALIAS_OF_ROLE)]

    assert [child.text() for child in aliases] == ["小鳥遊くれあ", "藤崎ことり"]
    assert all(child.data(ALIAS_OF_ROLE) == KUREA for child in aliases)
    assert [bool(child.data(REAL_NAME_ROLE)) for child in aliases] == [False, True]
    assert not node.data(REAL_NAME_ROLE)
    assert tree.reconstruct_path(aliases[0]) == KUREA
    # The used tags show the aliases too.
    used = tree.item_mapping[IORI][1]
    assert [child.text() for child in _children(used)] == ["伊織いお"]
    assert _children(used)[0].checkState() == Qt.Checked


def test_checking_an_alias_applies_its_tag(tree):
    alias = _children(tree.item_mapping[KUREA][0])[0]

    alias.setCheckState(Qt.Checked)

    assert KUREA in tree.manually_changed
    assert tree.item_mapping[KUREA][0].checkState() == Qt.Checked
    assert all(child.checkState() == Qt.Checked
               for child in _children(tree.item_mapping[KUREA][0]))


def test_filter_finds_aliases_ignoring_accents_and_kana(tree):
    tree.handle_search("伊織イオ")
    assert "伊織いお" in _visible_names(tree) and "Iori Io" in _visible_names(tree)
    assert "Takanashi Kurea" not in _visible_names(tree)

    tree.handle_search("kono")
    assert "Kōno Yui" in _visible_names(tree)

    tree.handle_search("")
    assert "Beach" in _visible_names(tree)


def test_alias_actions(tree, store, monkeypatch):
    node = tree.item_mapping[IORI][0]
    answers = iter(["Io-chan", "Io chan"])
    monkeypatch.setattr(widgets, "ask_alias", lambda *_args: next(answers))

    tree.on_add_alias_requested(_proxy_index(tree, node))
    assert store.get_aliases(IORI) == ["伊織いお", "Io-chan"]
    added = [child for child in _children(tree.item_mapping[IORI][0])
             if child.text() == "Io-chan"]
    assert added

    tree.on_rename_alias_requested(_proxy_index(tree, added[0]))
    assert store.get_aliases(IORI) == ["伊織いお", "Io chan"]

    real = _children(tree.item_mapping[IORI][0])[0]
    tree.on_delete_alias_requested(_proxy_index(tree, real))
    assert store.get_aliases(IORI) == ["Io chan"]
    assert store.get_real_name(IORI) is None

    tree.on_real_name_requested(_proxy_index(tree, tree.item_mapping[IORI][0]))
    assert store.get_real_name(IORI) == "Iori Io"
    assert tree.item_mapping[IORI][0].data(REAL_NAME_ROLE)
    tree.on_real_name_requested(_proxy_index(tree, tree.item_mapping[IORI][0]))
    assert store.get_real_name(IORI) is None


def test_renaming_alias_keeps_it_as_the_real_name(tree, store, monkeypatch):
    monkeypatch.setattr(widgets, "ask_alias", lambda *_args: "Fujisaki Kotori")
    real = [child for child in _children(tree.item_mapping[KUREA][0])
            if child.text() == "藤崎ことり"][0]

    tree.on_rename_alias_requested(_proxy_index(tree, real))

    assert store.get_aliases(KUREA) == ["小鳥遊くれあ", "Fujisaki Kotori"]
    assert store.get_real_name(KUREA) == "Fujisaki Kotori"


def test_alias_as_tag_name_and_convert_open_the_rename_dialog(tree, monkeypatch):
    calls = []
    monkeypatch.setattr(tree, "_rename_tag", lambda tag, **kwargs: calls.append((tag, kwargs)))
    alias = _children(tree.item_mapping[KUREA][0])[1]

    tree.on_alias_as_tag_name_requested(_proxy_index(tree, alias))
    tree.on_convert_to_alias_requested(_proxy_index(tree, tree.item_mapping[IORI][0]))

    assert calls[0] == (KUREA, {"new_tag": "Gals/Asian/藤崎ことり", "keep_old_name": True})
    assert calls[1][0] == IORI
    assert calls[1][1]["keep_old_name"] is True and calls[1][1]["new_tag"] == ""


def test_rename_entries_merge_into_a_documented_tag(store):
    store.save_info("Gals/Asian/Mizukawa Sumire", "# Sumire")
    store.associate("Gals/Asian/Mizuki Miri", "Gals/Asian/Mizukawa Sumire")

    widgets._rename_tag_info_entries(
        "Gals/Asian/Mizuki Miri", "Gals/Asian/Mizukawa Sumire", store,
        keep_old_name=True)
    widgets._rename_tag_info_entries(
        "Gals/Asian/Momota Emiri", "Gals/Asian/Mizukawa Sumire", store,
        keep_old_name=True)
    widgets._rename_tag_info_entries(
        "Gals/Asian/Habin", "Gals/Asian/Ha Bin", store, keep_old_name=False)

    assert store.get_aliases("Gals/Asian/Mizukawa Sumire") == ["Mizuki Miri", "Momota Emiri"]
    assert store.get_info("Gals/Asian/Mizukawa Sumire") == "# Sumire"
    assert not store.has_info("Gals/Asian/Mizuki Miri")
    assert store.get_aliases("Gals/Asian/Ha Bin") == []


def test_rename_dialog_options(tree, store, monkeypatch):
    monkeypatch.setattr(widgets.TagRenameDialog, "load_matching_files", lambda self: None)
    dialog = widgets.TagRenameDialog(KUREA, tag_edit_widget=tree,
                                     new_tag="Gals/Asian/藤崎ことり", keep_old_name=True,
                                     title="Convert")

    assert dialog.windowTitle() == "Convert"
    assert dialog.edit_path.text() == "Gals/Asian/藤崎ことり"
    assert dialog.keep_alias_check.isChecked()
    assert dialog.edit_path.completer() is not None
    # No document on either side: nothing to ask.
    assert dialog._ask_information_choice(KUREA, "Gals/Asian/藤崎ことり") is None


def test_face_names_resolve_aliases(store, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setitem(widgets.APP_CONFIG, "person_tags", "Gals")
    main_win = SimpleNamespace(get_available_tags=lambda: [IORI, KUREA])
    names = widgets.FaceNameInputWidget(main_win)
    names.load_data([])
    accepted = []
    names.name_accepted.connect(accepted.append)

    assert names.name_to_tags_map["伊織いお"] == [IORI]
    assert names.name_to_tags_map["★ 伊織いお → Iori Io"] == [IORI]
    assert "小鳥遊くれあ → Takanashi Kurea" in names.model.stringList()

    for typed in ("伊織いお", "伊織イオ", "TAKANASHI KUREA", "★ 藤崎ことり → Takanashi Kurea"):
        names.name_combo.setEditText(typed)
        names._on_accept()

    assert accepted == [IORI, IORI, KUREA, KUREA]


def test_region_tree_shows_aliases(store):
    QApplication.instance() or QApplication([])
    panel = regionbrowser.RegionTreeWidget()
    panel.set_data({"Face": {"total": 3, "unnamed": 0, "tags": {
        "Gals": 3, "Gals/Asian": 3, IORI: 2, KUREA: 1}}})
    selected = []
    panel.selection_requested.connect(selected.append)

    iori = panel._items[("Face", IORI, False)]
    aliases = [iori.child(position) for position in range(iori.childCount())]
    assert [item.text(0) for item in aliases] == ["伊織いお"]
    assert aliases[0].data(0, ALIAS_OF_ROLE) == IORI
    assert aliases[0].data(0, REAL_NAME_ROLE)
    assert aliases[0].data(0, NORMALIZED_TEXT_ROLE) == "伊織いお"

    panel._on_item_clicked(aliases[0], 0)
    assert selected and selected[-1].tag == IORI

    panel._apply_filter("ことり")
    kurea = panel._items[("Face", KUREA, False)]
    assert not kurea.isHidden() and iori.isHidden()


def test_delegate_adds_the_marks(tree):
    delegate = aliasui.AliasDelegate()
    alias = _children(tree.item_mapping[KUREA][0])[1]
    from PySide6.QtWidgets import QStyleOptionViewItem
    option = QStyleOptionViewItem()

    delegate.initStyleOption(option, alias.index())

    assert option.text == "↪ ★ 藤崎ことり"


def test_editor_edits_aliases_and_real_name(store):
    QApplication.instance() or QApplication([])
    editor = TagInformationEditor(KUREA, store)
    changed = []
    editor.aliases_changed.connect(changed.append)

    # Aliases are separated by semicolons, as those of the entities.
    assert editor.aliases_edit.text() == "小鳥遊くれあ; 藤崎ことり"
    assert editor.real_name_combo.currentData() == "藤崎ことり"
    assert editor.editor.wikipedia_query == "藤崎ことり"
    assert not editor._has_unsaved_changes()

    editor.aliases_edit.setText("小鳥遊くれあ; 藤崎ことり; Fujisaki Kotori")
    editor.real_name_combo.setCurrentIndex(editor.real_name_combo.findData("Fujisaki Kotori"))
    assert editor._has_unsaved_changes()
    editor._save_tag_info()

    assert store.get_aliases(KUREA) == ["小鳥遊くれあ", "藤崎ことり", "Fujisaki Kotori"]
    assert store.get_real_name(KUREA) == "Fujisaki Kotori"
    assert changed == [KUREA]
    # Editing only the aliases creates no empty document.
    assert not store.has_info(KUREA)
    assert not editor._has_unsaved_changes()

    editor._populate_web_search_menu(editor.web_search_button.menu())
    names = [action.text() for action in editor.web_search_button.menu().actions()
             if action.isCheckable()]
    assert names == ["Takanashi Kurea", "小鳥遊くれあ", "藤崎ことり", "Fujisaki Kotori"]
    editor._set_search_name("小鳥遊くれあ")
    assert editor.editor.wikipedia_query == "小鳥遊くれあ"
    editor.close()


def test_editor_rejects_aliases_separated_by_commas(store, monkeypatch):
    QApplication.instance() or QApplication([])
    editor = TagInformationEditor(KUREA, store)
    warnings = []
    monkeypatch.setattr(card_module.QMessageBox, "warning",
                        lambda _parent, _title, text: warnings.append(text))

    editor.aliases_edit.setText("小鳥遊くれあ, 藤崎ことり")
    editor._save_tag_info()

    # A tag cannot contain a comma: the message tells the separator.
    assert warnings and "semicolons" in warnings[0]
    assert store.get_aliases(KUREA) == ["小鳥遊くれあ", "藤崎ことり"]
    # Nothing left to save: closing does not ask.
    editor.aliases_edit.setText("小鳥遊くれあ; 藤崎ことり")
    editor.real_name_combo.setCurrentIndex(editor.real_name_combo.findData("藤崎ことり"))
    assert not editor._has_unsaved_changes()
    editor.close()
