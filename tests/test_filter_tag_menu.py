"""The context menu of the tags of the Filter tab."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QMenu, QMessageBox, QTableWidget, QTableWidgetItem)

from bagheeraview.core import app as app_module
from bagheeraview.core.app import MainWindow
from bagheeraview.core.constants import REGION_TAG_TYPES

SHOW = "Show Regions of 'Ana'"
FILES = ["Add tag to files", "Remove tag from files"]
SELECTED = ["Add tag to selected files", "Remove tag from selected files"]


class _Window:
    """The part of the main window that the menu uses."""

    _show_tags_list_context_menu = MainWindow._show_tags_list_context_menu
    _shown_paths = MainWindow._shown_paths
    _confirm_tag_files = MainWindow._confirm_tag_files
    _sidebar_selected_paths = MainWindow._sidebar_selected_paths

    def __init__(self, tag, selected, regions):
        self.tags_list = QTableWidget(1, 2)
        item = QTableWidgetItem(f"{tag} (1)")
        item.setData(Qt.UserRole, tag)
        self.tags_list.setItem(0, 0, item)
        self.tags_list.setItem(0, 1, QTableWidgetItem())
        self.region_browser = SimpleNamespace(
            is_active=lambda: regions,
            model=SimpleNamespace(paths=lambda: {"/r/2.jpg", "/r/1.jpg"}),
            selected_paths=lambda: ["/r/2.jpg"])
        self.get_visible_image_paths = lambda: ["/x/a.jpg", "/x/b.jpg"]
        self.get_selected_paths = lambda: selected
        self.applied = []

    def apply_quick_tag_to_selection(self, *args):
        self.applied.append(args)


@pytest.fixture
def open_menu(monkeypatch):
    QApplication.instance() or QApplication([])
    # Not the root tags of the settings of the user.
    for key, root in REGION_TAG_TYPES:
        monkeypatch.setitem(app_module.APP_CONFIG, key, root)

    def open_menu(tag, selected=(), choose=None, regions=False):
        entries = []

        class Menu(QMenu):
            def exec(self, *_args):
                for action in self.actions():
                    entries.append(None if action.isSeparator() else
                                   (action.text(), action.isEnabled()))
                    if choose and action.text() == choose:
                        action.trigger()

        monkeypatch.setattr(app_module, "QMenu", Menu)
        window = _Window(tag, list(selected), regions)
        table = window.tags_list
        window._show_tags_list_context_menu(
            table.visualItemRect(table.item(0, 0)).center())
        return window, entries

    return open_menu


def _names(entries):
    return [entry and entry[0] for entry in entries]


def test_region_entry_is_separated_from_the_others(open_menu):
    assert _names(open_menu("Person/Ana")[1]) == [
        SHOW, None, *FILES, None, *SELECTED]
    assert _names(open_menu("Beach")[1]) == [*FILES, None, *SELECTED]


def test_selection_entries_need_a_selection(open_menu):
    for selected in ([], ["/x/a.jpg"]):
        _window, entries = open_menu("Beach", selected)
        enabled = dict(entry for entry in entries if entry)
        assert all(enabled[name] for name in FILES)
        assert [enabled[name] for name in SELECTED] == [bool(selected)] * 2


@pytest.mark.parametrize("regions, shown, selected", [
    (False, ["/x/a.jpg", "/x/b.jpg"], ["/x/b.jpg"]),
    (True, ["/r/1.jpg", "/r/2.jpg"], ["/r/2.jpg"])])
def test_entries_act_on_the_files_shown_or_selected(
        open_menu, monkeypatch, regions, shown, selected):
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_args: QMessageBox.Yes)
    for names, paths in ((FILES, shown), (SELECTED, selected)):
        for name, add in zip(names, (True, False)):
            window, _entries = open_menu(
                "Trips/Beach", ["/x/b.jpg"], name, regions)
            assert window.applied == [("Trips/Beach", add, paths)]


def test_only_the_files_shown_need_a_confirmation(open_menu, monkeypatch):
    questions = []

    def refuse(_parent, _title, text, _buttons, default):
        questions.append(text.splitlines()[0])
        assert default == QMessageBox.No
        return QMessageBox.No

    monkeypatch.setattr(QMessageBox, "question", refuse)
    for name in FILES:
        assert open_menu("Beach", ["/x/a.jpg"], name)[0].applied == []
    assert questions == ["Do you want to add the tag 'Beach' to 2 files?",
                         "Do you want to remove the tag 'Beach' from 2 files?"]
    for name in SELECTED:
        assert len(open_menu("Beach", ["/x/a.jpg"], name)[0].applied) == 1
    assert len(questions) == 2


def test_failed_files_are_reported_and_the_others_updated(monkeypatch):
    QApplication.instance() or QApplication([])
    tags = {"/x/a.jpg": {"Family"}, "/x/b.jpg": {"Beach"}}

    def change(path, function):
        if path not in tags:
            raise OSError("read error")
        tags[path] = function(tags[path])

    messages, updated, quick = [], [], []
    monkeypatch.setattr(app_module, "change_file_tags", change)
    monkeypatch.setattr(QMessageBox, "critical",
                        lambda _parent, _title, text: messages.append(text))
    window = SimpleNamespace(
        update_metadata_for_path=lambda path, refresh: updated.append(path),
        _refresh_after_metadata_change=lambda: updated.append("refresh"),
        add_to_mru_tags=quick.append)
    paths = ["/x/a.jpg", "/x/gone.jpg", "/x/b.jpg"]

    MainWindow.apply_quick_tag_to_selection(window, "Beach", True, paths)
    assert tags == {"/x/a.jpg": {"Family", "Beach"}, "/x/b.jpg": {"Beach"}}
    assert updated == ["/x/a.jpg", "/x/b.jpg", "refresh"]
    assert quick == ["Beach"]
    assert messages == ["The tags of 1 file could not be saved:\n/x/gone.jpg"]

    MainWindow.apply_quick_tag_to_selection(window, "Beach", False, paths[::2])
    assert tags == {"/x/a.jpg": {"Family"}, "/x/b.jpg": set()}
    assert quick == ["Beach"]
    assert QApplication.overrideCursor() is None
