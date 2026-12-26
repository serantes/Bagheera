"""Bagheera Tags: the file list, the tag editor on the checked files and
the window buttons."""
import os
import threading

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, QSettings, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bagheeraview.core import widgets
from bagheeraview.core.constants import XATTR_NAME
from bagheeraview.core.metadatamanager import XattrManager
from bagheeraview.paths import CONFIG_DIR_ENV
from bagheeratags.gui import app as tags_app
from bagheeratags.gui import filelist
from bagheeratags.gui.filelist import (
    CHECK_COLUMN, PATH_COLUMN, TAGS_COLUMN, FileListModel, normalize_path,
    split_existing)


@pytest.fixture
def xattrs(monkeypatch):
    """Keep the tags of the files in a dict instead of their attributes."""
    store = {}

    def get_attribute(path, name, default_value=""):
        return store.get((path, name), default_value)

    def read_attribute(path, name):
        return store.get((path, name))

    def set_attribute(path, name, value):
        if value:
            store[(path, name)] = value
        else:
            store.pop((path, name), None)

    monkeypatch.setattr(XattrManager, "get_attribute", staticmethod(get_attribute))
    monkeypatch.setattr(XattrManager, "read_attribute", staticmethod(read_attribute))
    monkeypatch.setattr(XattrManager, "set_attribute", staticmethod(set_attribute))
    return store


@pytest.fixture
def files(tmp_path, xattrs):
    """Three files with tags, in a dict path -> tags."""
    tags = {"b.jpg": "Places/Beach,Family", "A.jpg": "Family", "c.jpg": ""}
    paths = {}
    for name, value in tags.items():
        path = str(tmp_path / name)
        open(path, "w").close()
        if value:
            xattrs[(path, XATTR_NAME)] = value
        paths[name] = path
    return paths


@pytest.fixture
def window(files, tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    # Not the tags of the user's Baloo index: one that no file has.
    monkeypatch.setattr(widgets.TagEditWidget, "load_available_tags",
                        lambda self: setattr(self, "available_tags", [PARTY]))
    # The files are always read in time, also in a busy computer.
    monkeypatch.setattr(tags_app, "READ_WAIT_SECONDS", 60)
    created = []

    def make(paths=None):
        settings = QSettings(str(tmp_path / "bagheeratagsrc"), QSettings.IniFormat)
        win = tags_app.TagManagerWindow(
            list(files.values()) if paths is None else paths, settings)
        created.append(win)
        return win

    yield make
    for win in created:
        win.close()
        win.deleteLater()
    QApplication.processEvents()


PARTY = "Events/Party"


def _tags(xattrs, path):
    return set(filter(None, xattrs.get((path, XATTR_NAME), "").split(",")))


def _check(tag_widget, tag, checked=True):
    node = tag_widget.item_mapping[tag][0]
    node.setCheckState(Qt.Checked if checked else Qt.Unchecked)


# --- Arguments ---

def test_paths_are_absolute_and_file_urls_are_accepted(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert normalize_path("x.jpg") == str(tmp_path / "x.jpg")
    assert normalize_path("file:///tmp/My%20Photo.jpg") == "/tmp/My Photo.jpg"
    assert normalize_path("~/x.jpg") == os.path.expanduser("~/x.jpg")


@pytest.mark.parametrize("url, path", [
    ("file://localhost/tmp/a.jpg", "/tmp/a.jpg"),
    # Not encoded, as some programs write them.
    ("file:///tmp/Trip #2.jpg", "/tmp/Trip #2.jpg"),
    ("file:///tmp/Where?.jpg", "/tmp/Where?.jpg"),
    ("file:///tmp/a;b.jpg", "/tmp/a;b.jpg"),
    ("file:///tmp/Trip%20%232%3F.jpg", "/tmp/Trip #2?.jpg"),
    ("file:///tmp/%C3%A1rbol.jpg", "/tmp/\u00e1rbol.jpg"),
    ("file:///tmp/\u00e1rbol.jpg", "/tmp/\u00e1rbol.jpg"),
    # A name that is not UTF-8.
    ("file:///tmp/%E1rbol.jpg", os.fsdecode(b"/tmp/\xe1rbol.jpg"))])
def test_file_urls_give_the_name_of_the_file(url, path):
    assert normalize_path(url) == path


def test_missing_and_repeated_files_are_separated(files):
    existing, missing = split_existing(
        [files["b.jpg"], "/does/not/exist.jpg", "file://" + files["b.jpg"], files["A.jpg"]])
    assert existing == [files["b.jpg"], files["A.jpg"]]
    assert missing == ["/does/not/exist.jpg"]


def test_window_settings_follow_the_config_dir(tmp_path, monkeypatch):
    monkeypatch.setenv(CONFIG_DIR_ENV, str(tmp_path / "profile"))
    assert tags_app.settings_path() == str(tmp_path / "profile" / "bagheeratagsrc")


def test_window_settings_without_config_dir(tmp_path, monkeypatch):
    monkeypatch.delenv(CONFIG_DIR_ENV, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert tags_app.settings_path() == str(
        tmp_path / "iserantes" / "bagheera" / "bagheeratagsrc")


# --- File list ---

def test_file_list_is_sorted_by_path_and_checked_by_default():
    QApplication.instance() or QApplication([])
    model = FileListModel()
    model.add_files({"/p/b.jpg": {"x"}, "/p/C.jpg": set()})
    model.add_files({"/p/a.jpg": {"y", "x"}, "/p/b.jpg": {"ignored"}})
    assert model.paths() == ["/p/a.jpg", "/p/b.jpg", "/p/C.jpg"]
    assert model.checked_paths() == model.paths()
    assert model.index(0, CHECK_COLUMN).data(Qt.CheckStateRole) == Qt.Checked
    assert model.index(0, PATH_COLUMN).data() == "/p/a.jpg"
    assert model.index(0, TAGS_COLUMN).data() == "x, y"
    # A file already in the list keeps its tags.
    assert model.tags("/p/b.jpg") == {"x"}


def test_select_none_all_invert_and_one_by_one():
    QApplication.instance() or QApplication([])
    model = FileListModel()
    model.add_files({"/p/a": set(), "/p/b": set(), "/p/c": set()})
    emitted = []
    model.selection_changed.connect(lambda: emitted.append(True))

    model.check_none()
    assert model.checked_paths() == []
    model.setData(model.index(1, CHECK_COLUMN), Qt.Checked.value, Qt.CheckStateRole)
    assert model.checked_paths() == ["/p/b"]
    model.invert_checks()
    assert model.checked_paths() == ["/p/a", "/p/c"]
    model.check_all()
    assert model.checked_paths() == ["/p/a", "/p/b", "/p/c"]
    # One signal per operation; nothing when nothing changes.
    model.check_all()
    assert len(emitted) == 4


def test_removing_files():
    QApplication.instance() or QApplication([])
    model = FileListModel()
    model.add_files({"/p/a": set(), "/p/b": set(), "/p/c": set()})
    model.set_checked([1], False)
    emitted = []
    model.selection_changed.connect(lambda: emitted.append(True))
    # Removing only unchecked files does not change the edited files.
    assert model.remove_rows([1]) == 1
    assert emitted == []
    assert model.remove_rows([0, 1]) == 2
    assert model.paths() == [] and emitted == [True]


# --- Window ---

def test_tags_are_those_of_every_file_at_start(window, files):
    win = window()
    tag_widget = win.tag_widget
    assert sorted(tag_widget.file_paths) == sorted(files.values())
    assert tag_widget.initial_states["Family"] is True
    # Only in some of the files: italic.
    assert tag_widget.item_mapping["Places/Beach"][0].font().italic()
    assert tag_widget.item_mapping["Family"][0].font().italic()
    assert tag_widget.tree_view.standalone
    assert not tag_widget.btn_apply.isVisible()
    assert win.tabs.tabText(1) == "Files (3/3)"


def test_tag_tab_follows_the_checked_files(window, files):
    win = window()
    rows = {path: row for row, path in enumerate(win.files_model.paths())}
    win.files_model.set_checked([rows[files["b.jpg"]]], False)
    win.refresh_tags()  # Instead of waiting for the timer.
    tag_widget = win.tag_widget
    assert sorted(tag_widget.file_paths) == sorted([files["A.jpg"], files["c.jpg"]])
    assert tag_widget.item_mapping["Places/Beach"][0].checkState() == Qt.Unchecked
    assert win.tabs.tabText(1) == "Files (2/3)"
    assert win.lbl_status.text() == "2 of 3 files selected"


def test_pending_changes_survive_a_selection_change(window, files, xattrs):
    win = window()
    _check(win.tag_widget, PARTY)
    assert PARTY in win.tag_widget.manually_changed
    win.files_model.set_checked([0], False)  # A.jpg
    win.refresh_tags()
    assert PARTY in win.tag_widget.manually_changed
    assert win.tag_widget.item_mapping[PARTY][0].checkState() == Qt.Checked
    assert win.apply()
    assert _tags(xattrs, files["c.jpg"]) == {PARTY}
    assert _tags(xattrs, files["b.jpg"]) == {"Family", "Places/Beach", PARTY}
    # The unchecked file is not written.
    assert _tags(xattrs, files["A.jpg"]) == {"Family"}
    # The list shows the new tags.
    row = win.files_model.paths().index(files["c.jpg"])
    assert win.files_model.index(row, TAGS_COLUMN).data() == PARTY


def test_a_change_already_in_every_new_file_is_dropped(window, files):
    win = window()
    # Removing a tag that the new files do not have is no change.
    _check(win.tag_widget, "Places/Beach", False)
    assert "Places/Beach" in win.tag_widget.manually_changed
    model = win.files_model
    model.check_none()
    model.set_checked([model.paths().index(files["c.jpg"])], True)
    win.refresh_tags()
    assert "Places/Beach" not in win.tag_widget.manually_changed


def test_escape_closes_without_writing(window, files, xattrs):
    win = window()
    win.show()
    QTest.qWaitForWindowExposed(win)
    win.activateWindow()
    _check(win.tag_widget, PARTY)
    win.tag_widget.search_bar.setFocus()
    QTest.keyClick(win.tag_widget.search_bar, Qt.Key_Escape)
    QApplication.processEvents()
    assert not win.isVisible()
    assert _tags(xattrs, files["A.jpg"]) == {"Family"}


def test_ok_applies_and_closes(window, files, xattrs):
    win = window()
    win.show()
    _check(win.tag_widget, "Family", False)
    win.btn_ok.click()
    assert not win.isVisible()
    assert _tags(xattrs, files["A.jpg"]) == set()
    assert _tags(xattrs, files["b.jpg"]) == {"Places/Beach"}


def test_apply_keeps_the_window_open(window, files, xattrs):
    win = window()
    win.show()
    _check(win.tag_widget, PARTY)
    win.btn_apply.click()
    assert win.isVisible()
    assert _tags(xattrs, files["A.jpg"]) == {"Family", PARTY}
    assert win.tag_widget.manually_changed == set()


def test_ok_does_not_close_while_a_file_cannot_be_saved(
        window, files, xattrs, monkeypatch):
    win = window()
    win.show()
    shown = []
    monkeypatch.setattr(tags_app.QMessageBox, "warning",
                        lambda _parent, _title, text: shown.append(text))
    write = XattrManager.set_attribute

    def fail(path, name, value):
        if path == files["c.jpg"]:
            raise OSError("Read-only file system")
        write(path, name, value)

    with monkeypatch.context() as patch:
        patch.setattr(XattrManager, "set_attribute", staticmethod(fail))
        _check(win.tag_widget, PARTY)
        for tries in (1, 2):
            win.btn_ok.click()
            assert win.isVisible() and len(shown) == tries
            assert files["c.jpg"] in shown[-1]
    assert PARTY in _tags(xattrs, files["A.jpg"])
    win.btn_ok.click()
    assert not win.isVisible()
    assert _tags(xattrs, files["c.jpg"]) == {PARTY}


def test_ok_without_changes_does_not_touch_the_files(window, monkeypatch):
    win = window()
    win.show()
    monkeypatch.setattr(win.tag_widget, "save_changes",
                        lambda: pytest.fail("Nothing to save"))
    win.btn_ok.click()
    assert not win.isVisible()


def test_ok_without_files_does_not_lose_the_changes(
        window, files, xattrs, monkeypatch):
    win = window()
    win.show()
    shown = []
    monkeypatch.setattr(tags_app.QMessageBox, "warning",
                        lambda _parent, _title, text: shown.append(text))
    _check(win.tag_widget, "Family", False)
    _check(win.tag_widget, PARTY)
    win.files_model.check_none()
    win.btn_ok.click()
    assert win.isVisible()
    assert shown == [
        "The changes have not been applied because no file is selected."]

    win.files_model.check_all()
    win.btn_ok.click()
    assert not win.isVisible() and len(shown) == 1
    assert _tags(xattrs, files["A.jpg"]) == {PARTY}
    assert _tags(xattrs, files["b.jpg"]) == {PARTY, "Places/Beach"}


def test_ok_without_files_nor_changes_closes(window, monkeypatch):
    win = window()
    win.show()
    monkeypatch.setattr(tags_app.QMessageBox, "warning",
                        lambda *_args: pytest.fail("Nothing to tell"))
    win.files_model.check_none()
    win.btn_ok.click()
    assert not win.isVisible()


def test_added_files_are_checked_and_shown(window, files, tmp_path, xattrs):
    win = window([files["A.jpg"]])
    assert win.files_model.paths() == [files["A.jpg"]]
    assert win.add_files([files["c.jpg"], files["b.jpg"], files["A.jpg"]]) == 2
    assert win.files_model.paths() == sorted(files.values(), key=str.casefold)
    assert sorted(win.tag_widget.file_paths) == sorted(files.values())
    assert win.tag_widget.item_mapping["Places/Beach"][0].font().italic()


def _drop(table, urls):
    """Drag URLs over the table and drop them; return whether it took them."""
    mime = QMimeData()
    mime.setUrls(urls)
    actions = Qt.CopyAction | Qt.MoveAction
    enter = QDragEnterEvent(QPoint(5, 5), actions, mime, Qt.LeftButton, Qt.NoModifier)
    enter.ignore()
    QApplication.sendEvent(table.viewport(), enter)
    if not enter.isAccepted():
        return False
    drop = QDropEvent(QPointF(5, 5), actions, mime, Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(table.viewport(), drop)
    assert drop.dropAction() == Qt.CopyAction
    return drop.isAccepted()


def test_dropped_files_are_added_checked_and_only_once(window, files, tmp_path):
    win = window([files["A.jpg"]])
    table = win.files_panel.table
    assert table.viewport().acceptDrops()
    win.files_model.check_none()
    dropped = [files["c.jpg"], files["A.jpg"], files["b.jpg"], files["c.jpg"],
               str(tmp_path), str(tmp_path / "missing.jpg")]
    urls = [QUrl.fromLocalFile(path) for path in dropped]
    assert _drop(table, urls)
    assert win.files_model.paths() == sorted(files.values(), key=str.casefold)
    # The file that was in the list keeps its check.
    assert win.files_model.checked_paths() == [files["b.jpg"], files["c.jpg"]]
    assert sorted(win.tag_widget.file_paths) == [files["b.jpg"], files["c.jpg"]]


def test_drops_without_local_files_are_rejected(window):
    win = window([])
    assert not _drop(win.files_panel.table, [QUrl("https://example.org/a.jpg")])
    assert not _drop(win.files_panel.table, [])
    assert win.files_model.paths() == []


def test_without_files(window):
    win = window([])
    assert win.tag_widget.file_paths == []
    assert win.lbl_status.text() == "No files"
    assert not win.btn_apply.isEnabled()
    assert win.apply()


def test_window_title_shows_the_version(window):
    from bagheeratags import __version__
    assert window([]).windowTitle() == f"Bagheera Tags v{__version__}"


def test_partial_rename_uses_the_edited_files(window, files):
    win = window()
    win.files_model.set_checked([win.files_model.paths().index(files["A.jpg"])], False)
    win.refresh_tags()
    dialog = widgets.TagRenameDialog(
        "Family", None, tag_edit_widget=win.tag_widget, parent=win, all_files=False)
    assert dialog.found_files == [files["b.jpg"]]
    dialog.deleteLater()


def test_window_texts_are_translated(window, ui_language):
    ui_language("es")
    win = window()
    assert win.btn_cancel.text() == "Cancelar"
    assert win.tabs.tabText(1) == "Archivos (3/3)"
    assert win.lbl_status.text() == "3 de 3 archivos seleccionados"


def test_the_list_adds_and_removes_runs_of_files():
    """It behaves as one file at a time, with far fewer changes of the view."""
    from bagheeratags.gui.filelist import TAGS_COLUMN, FileListModel

    model = FileListModel()
    inserted, removed, changed, selections = [], [], [], []
    model.rowsInserted.connect(
        lambda _parent, first, last: inserted.append((first, last)))
    model.rowsRemoved.connect(
        lambda _parent, first, last: removed.append((first, last)))
    model.dataChanged.connect(
        lambda first, last, *_: changed.append(
            (first.row(), last.row(), first.column())))
    model.selection_changed.connect(lambda: selections.append(
        model.checked_count()))

    assert model.add_files({f"/{name}": {name} for name in "gecA"}) == 4
    assert model.paths() == ["/A", "/c", "/e", "/g"]
    assert model.add_files(
        {f"/{name}": {name} for name in "hdbBc"}, checked=False) == 4
    assert model.paths() == ["/A", "/B", "/b", "/c", "/d", "/e", "/g", "/h"]
    assert inserted == [(0, 3), (4, 4), (2, 2), (1, 2)]
    assert model.tags("/c") == {"c"}
    assert model.checked_paths() == ["/A", "/c", "/e", "/g"]
    assert selections == [4]

    model.set_tags({"/b": ["x"], "/e": ["y"], "/unknown": ["z"]})
    assert changed == [(2, 5, TAGS_COLUMN)]
    assert (model.tags("/b"), model.tags("/unknown")) == ({"x"}, set())

    model.set_checked([0, 1], True)
    assert model.checked_count() == len(model.checked_paths()) == 5
    assert model.remove_rows([6, 1, 2, 99, 2]) == 3
    assert removed == [(6, 6), (1, 2)]
    assert model.paths() == ["/A", "/c", "/d", "/e", "/h"]
    assert model.checked_count() == len(model.checked_paths()) == 3
    assert selections == [4, 5, 3]


def test_menu_button_shows_the_handbook_and_about(window, monkeypatch):
    shown, about = [], []
    monkeypatch.setattr(tags_app, "show_manual", lambda *args: shown.append(args[1]))
    monkeypatch.setattr(tags_app, "show_about", lambda *args: about.append(args[1:]))
    win = window()
    assert win.tabs.cornerWidget(Qt.TopRightCorner) is win.menu_button
    actions = win.menu_button.menu().actions()
    assert len(actions) == 2
    assert win.handbook_action in win.actions()
    assert win.handbook_action.shortcut().toString() == "F1"
    for action in actions:
        action.trigger()
    assert shown == [tags_app.TAGS]
    assert about[0][0] == "Bagheera Tags"
    assert about[0][2] == "A tag manager for files, part of the Bagheera Suite."


# --- Tags of the index until the files are read ---

@pytest.fixture
def slow_disk(xattrs, files, monkeypatch):
    """A disk that does not answer until it is told to, and a Baloo index
    where A.jpg has an old tag and c.jpg is missing."""
    disk = threading.Event()
    read = XattrManager.get_attribute

    def get_attribute(path, name, default_value=""):
        value = read(path, name, default_value)
        # The window must not wait for the disk.
        waits = threading.current_thread() is not threading.main_thread()
        assert disk.wait(60 if waits else 0)
        return value

    monkeypatch.setattr(XattrManager, "get_attribute", staticmethod(get_attribute))
    index = {files["A.jpg"]: {"Old"}, files["b.jpg"]: {"Family", "Places/Beach"}}
    monkeypatch.setattr(filelist, "indexed_tags", lambda paths: {
        path: set(index[path]) for path in paths if path in index})
    yield disk
    disk.set()


@pytest.fixture
def slow_window(slow_disk, window, monkeypatch):
    monkeypatch.setattr(tags_app, "READ_WAIT_SECONDS", 0)
    return window


def _read_everything(win, disk):
    disk.set()
    assert all(reading.wait(60) for reading in win._readings)
    win._show_read_tags()  # Instead of waiting for the timer.


def test_the_tags_of_the_index_are_shown_until_the_files_are_read(
        slow_window, slow_disk, files):
    win = slow_window()
    model = win.files_model
    assert model.tags(files["A.jpg"]) == {"Old"}
    assert model.tags(files["c.jpg"]) == set()
    assert set(win.tag_widget.initial_states) == {"Old", "Family", "Places/Beach"}
    assert win._reading_timer.isActive()
    win._show_read_tags()  # Nothing yet.
    assert model.tags(files["A.jpg"]) == {"Old"}

    _read_everything(win, slow_disk)
    assert model.tags(files["A.jpg"]) == {"Family"}
    assert set(win.tag_widget.initial_states) == {"Family", "Places/Beach"}
    assert not win._reading_timer.isActive() and not win._readings


def test_the_tree_is_not_touched_when_the_index_was_right(
        slow_window, slow_disk, files, monkeypatch):
    win = slow_window([files["b.jpg"]])
    monkeypatch.setattr(win.tag_widget, "set_files_data",
                        lambda *_args, **_kwargs: pytest.fail("Nothing changed"))
    _read_everything(win, slow_disk)
    assert not win._readings


def test_changes_made_before_the_files_are_read_are_kept(
        slow_window, slow_disk, files, xattrs):
    win = slow_window()
    xattrs[(files["c.jpg"], XATTR_NAME)] = PARTY  # The index does not know it.
    _check(win.tag_widget, PARTY)
    win.tag_widget.item_mapping["Old"][0].setCheckState(Qt.Unchecked)
    _read_everything(win, slow_disk)
    # It is only in one of the files: adding it to the others is still a change.
    assert win.tag_widget.pending_changes() == {PARTY: True}
    assert win.apply()
    assert _tags(xattrs, files["A.jpg"]) == {"Family", PARTY}
    assert _tags(xattrs, files["b.jpg"]) == {"Family", "Places/Beach", PARTY}


def test_a_file_saved_while_it_was_read_shows_what_was_saved(
        slow_window, slow_disk, files, xattrs):
    win = slow_window()
    _check(win.tag_widget, PARTY)
    assert win.apply()  # Before the tags read earlier are taken.
    for name, tags in (("A.jpg", {"Family", PARTY}), ("c.jpg", {PARTY})):
        assert _tags(xattrs, files[name]) == tags
        assert win.files_model.tags(files[name]) == tags
    _read_everything(win, slow_disk)
    assert win.files_model.tags(files["A.jpg"]) == {"Family", PARTY}
    assert win.tag_widget.item_mapping["Family"][0].font().italic()


def test_a_rename_waits_for_the_files(slow_window, slow_disk, files, monkeypatch):
    win = slow_window()
    seen = []

    class Rename(widgets.TagRenameDialog):
        def exec(self):
            seen.extend(self.found_files)
            return widgets.QDialog.Rejected

    monkeypatch.setattr(widgets, "TagRenameDialog", Rename)
    threading.Timer(0.1, slow_disk.set).start()
    win.tag_widget.on_rename_viewed_requested("Family")
    # The index did not have that tag in A.jpg.
    assert sorted(seen) == sorted([files["A.jpg"], files["b.jpg"]])
    assert not win._readings


def test_closing_does_not_wait_for_the_disk(slow_window, slow_disk):
    win = slow_window()
    reading, = win._readings
    win.show()
    win.close()
    assert not win._reading_timer.isActive()
    assert not reading.is_finished()  # It is waiting for the disk.
    slow_disk.set()
    assert reading.wait(60) and len(reading.take()) == 1  # It reads no more.


def test_files_are_read_without_an_index(window, slow_disk, files, monkeypatch, caplog):
    def broken(_paths):
        raise OSError("There is no index")

    monkeypatch.setattr(filelist, "indexed_tags", broken)
    monkeypatch.setattr(tags_app, "READ_WAIT_SECONDS", 0)
    win = window()
    assert win.tag_widget.initial_states == {}
    _read_everything(win, slow_disk)
    assert set(win.tag_widget.initial_states) == {"Family", "Places/Beach"}


def test_adding_a_tag_that_a_new_file_has_is_still_a_change(window, files, xattrs):
    win = window()
    model = win.files_model
    row = model.paths().index(files["b.jpg"])
    model.set_checked([row], False)
    win.refresh_tags()
    _check(win.tag_widget, "Places/Beach")
    model.set_checked([row], True)  # The only one that has it.
    win.refresh_tags()
    assert win.tag_widget.pending_changes() == {"Places/Beach": True}
    assert not win.tag_widget.item_mapping["Places/Beach"][0].font().italic()
    assert win.apply()
    assert all("Places/Beach" in _tags(xattrs, path) for path in files.values())
