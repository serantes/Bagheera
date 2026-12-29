"""Two windows open at once share the settings, the history and the bookmarks.

Every image opened from the file manager is another process, with what the
files had when it started.
"""
import json
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QComboBox, QInputDialog, QMessageBox

from bagheeraview.core import app, constants, widgets
from bagheeraview.core.i18n import kli18nc


# --- Settings ---

@pytest.fixture
def settings_file(tmp_path, monkeypatch):
    """The settings saved by an earlier window."""
    path = tmp_path / "bagheeraviewrc"
    path.write_text(json.dumps({
        "thumb_size": 128, "history": ["search:/beach"], "old": 1,
        "library": {"whitelist": ["/photos"]}}))
    monkeypatch.setattr(constants, "CONFIG_PATH", str(path))
    monkeypatch.setattr(constants, "_known_config", {})
    return path


@pytest.fixture
def config(settings_file, monkeypatch):
    """The settings of this window, just opened."""
    result = constants.load_app_config()
    monkeypatch.setattr(constants, "APP_CONFIG", result)
    monkeypatch.setattr(constants, "_SESSION_VALUES", {})
    return result


def change_elsewhere(path, *removed, **changes):
    """Change the settings in the file, as another window does."""
    settings = json.loads(path.read_text())
    settings.update(changes)
    for key in removed:
        del settings[key]
    path.write_text(json.dumps(settings))


def saved(path, *keys):
    settings = json.loads(path.read_text())
    return [settings.get(key) for key in keys]


def test_the_settings_changed_in_each_window_are_kept(settings_file, config):
    change_elsewhere(settings_file, "old", thumb_size=256, new=["a"],
                     library={"whitelist": ["/photos", "/travels"]})
    config["history"].insert(0, "search:/sea")
    config["show_faces"] = True
    constants.save_app_config()
    assert saved(settings_file, "history", "show_faces") == [
        ["search:/sea", "search:/beach"], True]
    assert saved(settings_file, "thumb_size", "new", "old", "library") == [
        256, ["a"], None, {"whitelist": ["/photos", "/travels"]}]

    # The window saves again, without other changes of its own.
    change_elsewhere(settings_file, show_faces=False)
    constants.save_app_config()
    assert saved(settings_file, "show_faces", "thumb_size") == [False, 256]


def test_a_setting_removed_here_is_removed_from_the_file(settings_file, config):
    del config["old"]
    constants.save_app_config()
    assert "old" not in json.loads(settings_file.read_text())


def test_values_that_json_reads_as_others_are_not_changes(settings_file, config):
    shortcut = [[65, 0], ("next", kli18nc("@action:inmenu", "Next Image"))]
    config["viewer_shortcuts"] = (shortcut,)
    constants.save_app_config()
    assert saved(settings_file, "viewer_shortcuts") == [
        [[[65, 0], ["next", "Next Image"]]]]
    change_elsewhere(settings_file, viewer_shortcuts=[])
    constants.save_app_config()
    assert saved(settings_file, "viewer_shortcuts") == [[]]


def test_a_value_of_the_session_does_not_replace_the_saved_one(
        settings_file, config):
    constants.set_session_value("thumb_size", 512)
    change_elsewhere(settings_file, thumb_size=256)
    constants.save_app_config()
    assert saved(settings_file, "thumb_size") == [256]


@pytest.mark.parametrize("text", ("{broken", "[]", None))
def test_all_the_settings_are_saved_without_a_file_to_start_from(
        settings_file, config, text):
    if text is None:
        settings_file.unlink()
    else:
        settings_file.write_text(text)
    constants.save_app_config()
    assert saved(settings_file, "thumb_size", "history", "old") == [
        128, ["search:/beach"], 1]


# --- History ---

class Window:
    """The part of the main window that has the history."""

    load_full_history = app.MainWindow.load_full_history
    save_full_history = app.MainWindow.save_full_history
    add_to_history = app.MainWindow.add_to_history

    def __init__(self):
        self.history = []
        self.full_history = []
        self.load_full_history()

    def save_config(self):
        pass


@pytest.fixture
def history_file(tmp_path, monkeypatch):
    path = tmp_path / "history.json"
    path.write_text(json.dumps([
        {"path": f"search:/{name}", "date": f"2026-12-{day}"}
        for name, day in (("beach", 23), ("hill", 22), ("sea", 21))]))
    monkeypatch.setattr(app, "HISTORY_PATH", str(path))
    return path


def searches(path):
    return [entry["path"][8:] for entry in json.loads(path.read_text())]


def test_the_searches_of_each_window_are_kept(history_file):
    first, second = Window(), Window()
    first.add_to_history("search:/dog")
    second.add_to_history("search:/cat")
    first.add_to_history("search:/hill")
    assert searches(history_file) == ["hill", "cat", "dog", "beach", "sea"]


@pytest.mark.parametrize("action, expected", [
    ("delete_selected", ["dog", "beach", "sea"]),
    ("delete_older", ["dog", "beach"])])
def test_deleting_searches_keeps_those_of_another_window(
        history_file, action, expected):
    window = Window()
    history = widgets.HistoryWidget(window)
    Window().add_to_history("search:/dog")
    history.table.setCurrentCell(1, 0)
    assert history.table.item(1, 0).text() == "hill"
    getattr(history, action)()
    assert searches(history_file) == expected
    assert [history.table.item(row, 0).text()
            for row in range(history.table.rowCount())] == expected


def test_a_history_that_cannot_be_read_is_not_lost(history_file):
    window = Window()
    history_file.write_text("{broken")
    window.add_to_history("search:/dog")
    assert searches(history_file) == ["dog", "beach", "hill", "sea"]


# --- Bookmarks ---

@pytest.fixture
def bookmarks_file(tmp_path, monkeypatch):
    path = tmp_path / "favorites.json"
    path.write_text(json.dumps([
        bookmark("beach"), bookmark("hill"), {"folder": ["Trips"]},
        bookmark("snow", "Trips"), bookmark("lake", "Trips")]))
    monkeypatch.setattr(widgets, "BOOKMARKS_PATH", str(path))
    monkeypatch.setitem(widgets.APP_CONFIG, "bookmarks_collapsed_folders", [])
    monkeypatch.setattr(QInputDialog, "getText", lambda *_args: ("", True))
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    return path


def bookmark(query, *folder):
    record = {"comment": "", "query": query, "shortcut": ""}
    return {**record, "folder": list(folder)} if folder else record


@pytest.fixture
def lists(bookmarks_file):
    """The bookmarks of two windows, opened at the same time."""
    result = []
    for _window in range(2):
        search = QComboBox()
        search.setEditable(True)
        result.append(widgets.BookmarksWidget(SimpleNamespace(
            view_mode_combo=QComboBox(), sort_combo=QComboBox(),
            search_input=search, viewer_shortcuts={})))
    return result


def item_of(bookmarks, name):
    return next(item for item, _path in bookmarks._walk()
                if name in (item.text(0), item.text(1)))


def add(bookmarks, query, folder=None):
    bookmarks.tree.setCurrentItem(folder and item_of(bookmarks, folder))
    bookmarks.main_win.search_input.setEditText(query)
    bookmarks.add_bookmark()


def delete(bookmarks, name):
    bookmarks.tree.setCurrentItem(item_of(bookmarks, name))
    bookmarks.delete_bookmark()


def shown(bookmarks):
    return [record for _item, record in bookmarks._records()]


def names(records):
    return ["/".join((*record.get("folder", ()), record.get("query", "")))
            for record in records]


def test_the_bookmarks_added_in_each_window_are_kept(bookmarks_file, lists):
    first, second = lists
    changes = []
    first.bookmarks_changed.connect(lambda: changes.append(True))
    add(second, "dog")
    add(second, "fjord", folder="Trips")
    add(first, "cat")
    expected = ["beach", "hill", "cat", "dog",
                "Trips/", "Trips/snow", "Trips/lake", "Trips/fjord"]
    in_file = json.loads(bookmarks_file.read_text())
    assert sorted(names(in_file)) == sorted(expected)
    assert sorted(names(shown(first))) == sorted(expected)
    assert changes == [True]
    # The one just added is still selected.
    assert first._selected_item().text(1) == "cat"
    # What each window does next starts from there.
    add(second, "owl")
    in_file = json.loads(bookmarks_file.read_text())
    assert sorted(names(in_file)) == sorted([*expected, "owl"])
    assert len({json.dumps(record) for record in in_file}) == len(in_file)


def test_a_bookmark_deleted_in_a_window_does_not_come_back(
        bookmarks_file, lists):
    first, second = lists
    delete(second, "beach")
    delete(second, "lake")
    add(first, "cat")
    assert sorted(names(json.loads(bookmarks_file.read_text()))) == [
        "Trips/", "Trips/snow", "cat", "hill"]
    delete(second, "hill")
    delete(first, "Trips")
    assert names(json.loads(bookmarks_file.read_text())) == ["cat"]


def test_a_bookmark_added_to_a_folder_deleted_in_another_window_is_kept(
        bookmarks_file, lists):
    first, second = lists
    add(second, "fjord", folder="Trips")
    delete(first, "Trips")
    assert sorted(names(shown(first))) == [
        "Trips/", "Trips/fjord", "beach", "hill"]
    assert "Trips/fjord" in names(json.loads(bookmarks_file.read_text()))


def test_a_bookmark_changed_in_two_windows_is_kept_twice(bookmarks_file, lists):
    for bookmarks, query in zip(lists, ("sand", "dune")):
        bookmarks.tree.setCurrentItem(item_of(bookmarks, "beach"))
        bookmarks.main_win.search_input.setEditText(query)
        bookmarks.overwrite_bookmark()
    in_file = names(json.loads(bookmarks_file.read_text()))
    assert sorted(in_file) == [
        "Trips/", "Trips/lake", "Trips/snow", "dune", "hill", "sand"]


def test_a_tag_renamed_in_the_file_is_not_brought_back(bookmarks_file, lists):
    first, _second = lists
    add(first, "tags=Person/Yamada_Hanako")
    second = widgets.BookmarksWidget(first.main_win)
    widgets.rename_tag_in_bookmarks("Person/Yamada_Hanako", "Person/Hana")
    add(second, "cat")
    in_file = names(json.loads(bookmarks_file.read_text()))
    assert "tags=Person/Hana" in in_file and "cat" in in_file
    assert "tags=Person/Yamada_Hanako" not in in_file
    # The other window is told about the rename.
    first.rename_tag("Person/Yamada_Hanako", "Person/Hana")
    first.save_bookmarks()
    assert sorted(names(json.loads(bookmarks_file.read_text()))) == sorted(in_file)


@pytest.mark.parametrize("text", ("{broken", '{"a": 1}', None))
def test_the_bookmarks_are_not_lost_if_the_file_is_unreadable(
        bookmarks_file, lists, text):
    before = names(shown(lists[0]))
    if text is None:
        bookmarks_file.unlink()
    else:
        bookmarks_file.write_text(text)
    lists[0].tree.setCurrentItem(item_of(lists[0], "hill"))
    lists[0].move_up()
    after = names(json.loads(bookmarks_file.read_text()))
    assert after == ["hill", "beach", *before[2:]]
