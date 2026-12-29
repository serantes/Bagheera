"""A tag renamed in another application while the viewer is open: what the
viewer saves later must have the new name."""
import json
import os

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from bagheerainfo.core import tagrenames
from bagheerasearch.core import savedsearches
from bagheeraview.core import (
    app, constants, filesystemwatcher, imagescanner, metadatamanager, settings, widgets)
from bagheeraview.core.metadatamanager import XattrManager

HANAKO = "Person/Yamada Hanako"
RINGO = "Person/Tanaka Ringo"


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    """The saved configuration, also loaded in memory."""
    path = tmp_path / "bagheeraviewrc"
    path.write_text(json.dumps({
        "person_tags": "Person", "mru_tags": [HANAKO, "Trips"],
        "face_names_history": [HANAKO, RINGO]}))
    monkeypatch.setattr(constants, "CONFIG_PATH", str(path))
    monkeypatch.setattr(app, "CONFIG_PATH", str(path))
    before = dict(constants.APP_CONFIG)
    constants.APP_CONFIG.clear()
    constants.APP_CONFIG.update(constants.load_app_config())
    yield path
    constants.APP_CONFIG.clear()
    constants.APP_CONFIG.update(before)


@pytest.fixture
def window(qapp, tmp_path, config_file, monkeypatch):
    monkeypatch.setattr(app, "HISTORY_PATH", str(tmp_path / "history"))
    monkeypatch.setattr(widgets, "HISTORY_PATH", str(tmp_path / "history"))
    bookmarks = tmp_path / "bookmarks"
    bookmarks.write_text(json.dumps([
        {"comment": "Hanako", "query": f'tags="{HANAKO}"', "shortcut": "Ctrl+Alt+1",
         "group": f"tag:{HANAKO}"},
        {"folder": ["Trips"]},
        {"comment": "Days", "query": "beach", "group": "day", "folder": ["Trips"]}]))
    monkeypatch.setattr(app, "BOOKMARKS_PATH", str(bookmarks))
    monkeypatch.setattr(widgets, "BOOKMARKS_PATH", str(bookmarks))
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    monkeypatch.setattr(filesystemwatcher, "HAVE_WATCHDOG", False)
    monkeypatch.setattr(metadatamanager, "set_app_modified_callback", lambda _: None)
    win = app.MainWindow(imagescanner.ThumbnailCache(), [],
                         imagescanner.ThreadPoolManager(), None)
    yield win
    win.perform_shutdown()


def rename_elsewhere(old_tag, new_tag):
    """Rename a tag in the saved data of the viewer, as another process does."""
    widgets.rename_tag_in_bookmarks(old_tag, new_tag)
    widgets.rename_tag_in_history(old_tag, new_tag)
    assert constants.change_saved_config(
        lambda config: constants.rename_tag_in_config(config, old_tag, new_tag))


def saved(path, *keys):
    config = json.loads(path.read_text())
    return [config[key] for key in keys]


def test_the_viewer_saves_the_new_names(window, config_file):
    window.add_to_mru_tags(f"{HANAKO}/Child")  # Not only what was loaded.
    rename_elsewhere(HANAKO, "Person/Hanako")
    rename_elsewhere("Person/Hanako", "Person/Hanako/2020")
    rename_elsewhere("Person", "People")

    window.perform_shutdown()

    tags = ["People/Hanako/2020/Child", "People/Hanako/2020", "Trips"]
    names = ["People/Hanako/2020", "People/Tanaka Ringo"]
    assert saved(config_file, "mru_tags", "face_names_history", "person_tags") \
        == [tags, names, "People"]
    assert list(window.mru_tags) == tags
    assert window.face_names_history == names
    assert window.session_tags == {"People/Hanako/2020/Child"}

    window.save_config()  # They are applied only once.
    assert saved(config_file, "mru_tags", "face_names_history") == [tags, names]


def test_the_new_names_are_shown_on_coming_back_to_the_viewer(window):
    rename_elsewhere(HANAKO, "Person/Hanako")
    QApplication.instance().applicationStateChanged.emit(Qt.ApplicationInactive)
    assert list(window.mru_tags) == [HANAKO, "Trips"]
    QApplication.instance().applicationStateChanged.emit(Qt.ApplicationActive)
    assert list(window.mru_tags) == ["Person/Hanako", "Trips"]
    assert constants.APP_CONFIG["mru_tags"] == ["Person/Hanako", "Trips"]


def test_saving_only_the_settings_does_not_lose_the_rename(window, config_file):
    """As when the language is changed: the window has not followed it."""
    rename_elsewhere(HANAKO, "Person/Hanako")
    constants.save_app_config()
    assert saved(config_file, "mru_tags") == [["Person/Hanako", "Trips"]]
    window.save_config()
    assert saved(config_file, "mru_tags") == [["Person/Hanako", "Trips"]]


def test_a_rename_in_the_viewer_goes_after_the_ones_made_elsewhere(
        window, config_file):
    rename_elsewhere(HANAKO, "Person/Hanako")
    widgets._update_config_for_tag_rename("Person/Hanako", "Person/Hana", window)
    window.save_config()
    assert saved(config_file, "mru_tags", "face_names_history") == [
        ["Person/Hana", "Trips"], ["Person/Hana", RINGO]]
    # Noted for another viewer that is also open.
    assert [names for _number, *names in saved(config_file, "tag_renames")[0]] == [
        [HANAKO, "Person/Hanako"], ["Person/Hanako", "Person/Hana"]]


@pytest.mark.parametrize("accepted", (True, False))
def test_tags_renamed_with_the_settings_open(
        window, config_file, monkeypatch, accepted):
    def use_dialog(dialog):
        # One that the viewer has already followed, and one that it has not.
        rename_elsewhere(HANAKO, "Person/Hanako")
        widgets.follow_tag_renames(window)
        rename_elsewhere("Person/Hanako", "Person/Hanako/2020")
        rename_elsewhere("Person", "People")
        dialog.quick_tags_list.addItem("Beach")
        dialog.accept() if accepted else dialog.reject()
        return accepted

    monkeypatch.setattr(settings.SettingsDialog, "exec", use_dialog)
    window.show_settings_dialog()
    window.save_config()

    tags = ["People/Hanako/2020", "Trips", *(["Beach"] if accepted else [])]
    assert saved(config_file, "mru_tags", "person_tags") == [tags, "People"]
    assert list(window.mru_tags) == tags


def test_settings_are_saved_over_a_broken_file(window, config_file):
    config_file.write_text("{broken")
    window.save_config()
    assert saved(config_file, "mru_tags") == [[HANAKO, "Trips"]]


def test_noted_renames(monkeypatch):
    config = {"mru_tags": ["a"], "tag_renames": [
        [5, "a", "b"], "x", [6, "a"], ["7", "a", "b"], [8, "b", None]]}
    assert tagrenames.tag_renames(config) == [(5, "a", "b")]
    assert tagrenames.tag_renames(config, 5) == []
    assert tagrenames.last_tag_rename({"tag_renames": None}) == 0

    # The numbers go up even if the clock is set back.
    monkeypatch.setattr(tagrenames.time, "time_ns", lambda: 3)
    assert constants.rename_tag_in_config(config, "a", "c") == 6
    assert config == {"mru_tags": ["c"], "tag_renames": [[5, "a", "b"], [6, "a", "c"]]}

    for number in range(tagrenames.MAX_TAG_RENAMES):
        constants.rename_tag_in_config(config, "c", "c")
    assert len(config["tag_renames"]) == tagrenames.MAX_TAG_RENAMES
    assert tagrenames.last_tag_rename(config) == 6 + tagrenames.MAX_TAG_RENAMES


# --- Thumbnails grouped by a tag ---

def show_photos(window, folder, tags_per_name):
    """Show some files with tags in the window; return their paths."""
    window._is_loading = True  # No thumbnails are generated.
    folder.mkdir()
    paths = []
    for name, tags in tags_per_name.items():
        path = folder / name
        path.write_bytes(b"image")
        XattrManager.set_attribute(str(path), constants.XATTR_NAME, ",".join(tags))
        stat = path.stat()
        window._known_paths.add(str(path))
        window.found_items_data.append(
            (str(path), None, stat.st_mtime, tags, 0, stat.st_ino, stat.st_dev))
        paths.append(str(path))
    window.rebuild_view(full_reset=True)
    return paths


def shown_groups(window):
    """Return the groups shown, after the regrouping asked for, if any."""
    if window.rebuild_timer.isActive():
        window.rebuild_timer.stop()
        window.rebuild_view()
    model = window.thumbnail_model
    items = [model.item(row) for row in range(model.rowCount())]
    return [item.data(constants.GROUP_NAME_ROLE) for item in items
            if item.data(constants.ITEM_TYPE_ROLE) == "header"]


def bookmark_groups(window):
    """Return the groupings of the bookmarks: saved, shown and by shortcut."""
    tab = window._ensure_sidebar_tab(window.bookmarks_tab)
    with open(widgets.BOOKMARKS_PATH) as file:
        saved_groups = [bookmark.get("group") for bookmark in json.load(file)]
    shortcuts = window.shortcut_controller._bookmark_shortcuts.values()
    return (saved_groups, tab.tree.topLevelItem(0).text(3),
            [bookmark["group"] for bookmark in shortcuts])


@pytest.fixture
def grouped(window, tmp_path):
    """The window with its photos grouped by the tags below "Person/Yamada
    Hanako", and a former view grouped by one of them."""
    paths = show_photos(window, tmp_path / "photos", {
        "a.jpg": [HANAKO], "b.jpg": [f"{HANAKO}/Child"], "c.jpg": ["Person/Hana"]})
    bookmark_groups(window)
    widgets.select_view_mode(window, f"tag:{HANAKO}")
    window._navigation_history.append("search:/beach")
    window._navigation_states.append(
        dict(window._capture_navigation_state(), group=f"tag:{HANAKO}/Child"))
    window._navigation_states.append(None)
    assert shown_groups(window) == [HANAKO, f"{HANAKO}/Child", "Unclassified"]
    return window, paths


def check_renamed_grouping(window, config_file, tag):
    combo = window.view_mode_combo
    assert combo.currentData() == f"tag:{tag}"
    assert combo.currentText() == combo.currentData(Qt.ToolTipRole) \
        == f"Separate by Tag '{tag}'"
    window.save_config()
    assert saved(config_file, "view_mode_tag") == [tag]
    assert window._navigation_states[0]["group"] == f"tag:{tag}/Child"
    assert bookmark_groups(window) == (
        [f"tag:{tag}", None, "day"], f"Separate by Tag '{tag}'", [f"tag:{tag}"])


def test_a_rename_in_the_viewer_keeps_the_grouping(
        grouped, config_file, tmp_path, monkeypatch):
    window, paths = grouped
    monkeypatch.setattr("bagheerasearch.core.search_lib.BagheeraSearcher", None)
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH", str(tmp_path / "db"))
    monkeypatch.setattr(widgets, "PERSON_RECOGNITION_PATH", str(tmp_path / "no"))
    dialog = widgets.TagRenameDialog(HANAKO, window)
    dialog.found_files = paths
    dialog.edit_path.setText("Person/Hanako")

    dialog.accept_rename()

    assert shown_groups(window) == [
        "Person/Hanako", "Person/Hanako/Child", "Unclassified"]
    check_renamed_grouping(window, config_file, "Person/Hanako")
    dialog.deleteLater()


def test_joining_two_tags_regroups_the_files_of_the_other(
        grouped, config_file, tmp_path, monkeypatch):
    """No image shown changes, but one of them had the new name already."""
    window, _paths = grouped
    monkeypatch.setattr("bagheerasearch.core.search_lib.BagheeraSearcher", None)
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH", str(tmp_path / "db"))
    monkeypatch.setattr(widgets, "PERSON_RECOGNITION_PATH", str(tmp_path / "no"))
    dialog = widgets.TagRenameDialog(HANAKO, window)
    dialog.found_files = []
    dialog.edit_path.setText("Person/Hana")
    dialog.accept_rename()
    assert shown_groups(window) == ["Person/Hana", "Unclassified"]
    dialog.deleteLater()


def test_a_rename_elsewhere_keeps_the_grouping(grouped, config_file):
    window, paths = grouped
    for path, tag in zip(paths, ("Person/Hanako", "Person/Hanako/Child")):
        XattrManager.set_attribute(path, constants.XATTR_NAME, tag)
        window.update_metadata_for_path(path)
    assert shown_groups(window) == ["Unclassified"]
    rename_elsewhere(HANAKO, "Person/Hanako")

    QApplication.instance().applicationStateChanged.emit(Qt.ApplicationActive)

    assert shown_groups(window) == [
        "Person/Hanako", "Person/Hanako/Child", "Unclassified"]
    check_renamed_grouping(window, config_file, "Person/Hanako")


def test_the_saved_grouping_is_renamed_without_a_viewer(config_file):
    config = json.loads(config_file.read_text())
    config_file.write_text(json.dumps(
        {**config, "view_mode": 12, "view_mode_tag": f"{HANAKO}/Child"}))
    rename_elsewhere(HANAKO, "Person/Hanako")
    assert saved(config_file, "view_mode", "view_mode_tag") == [
        12, "Person/Hanako/Child"]


def test_other_groupings_are_left_alone(window, config_file):
    widgets.select_view_mode(window, "tag:Person/Yamada Hanako 2")
    bookmarks = open(widgets.BOOKMARKS_PATH).read()
    rename_elsewhere("Person/Tanaka Ringo", "Person/Ringo")
    rename_elsewhere("day", "Day")  # Not the grouping by day.
    widgets.follow_tag_renames(window)
    assert window.view_mode_combo.currentData() == "tag:Person/Yamada Hanako 2"
    assert open(widgets.BOOKMARKS_PATH).read() == bookmarks


@pytest.mark.parametrize("text", ("{broken", '{"a": 1}', '["x", 1, {}]', None))
def test_bookmarks_that_cannot_be_read_are_left_alone(tmp_path, monkeypatch, text):
    path = tmp_path / "bookmarks"
    if text is not None:
        path.write_text(text)
    monkeypatch.setattr(widgets, "BOOKMARKS_PATH", str(path))
    widgets.rename_tag_in_bookmarks(HANAKO, "Person/Hanako")
    assert (path.read_text() if path.exists() else None) == text


# --- Saved searches ---

def searches(window, config_file):
    """Return the searches of the window: the history, saved and in its tab,
    the recent ones, saved and in the search bar, and the bookmarks, saved, in
    their tab and with a shortcut."""
    table = window._ensure_sidebar_tab(window.history_tab).table
    tree = window._ensure_sidebar_tab(window.bookmarks_tab).tree
    combo = window.search_input
    with open(widgets.HISTORY_PATH) as history, \
            open(widgets.BOOKMARKS_PATH) as bookmarks:
        return {
            "history": [(entry["path"], entry["date"][-2:])
                        for entry in json.load(history)],
            "history tab": [table.item(row, 0).text()
                            for row in range(table.rowCount())],
            "recent": saved(config_file, "history")[0],
            "search bar": [combo.itemData(index) for index in range(combo.count())],
            "bookmarks": [bookmark.get("query") for bookmark in json.load(bookmarks)],
            "bookmarks tab": tree.topLevelItem(0).text(1),
            "shortcuts": [bookmark["query"] for bookmark in
                          window.shortcut_controller._bookmark_shortcuts.values()]}


def renamed_searches(tag, folder):
    search = f'search:/tags="{tag}" beach'
    return {
        "history": [(search, "24"), ("file:/photos", "23"), ("search:/beach", "21")],
        "history tab": [search[8:], "photos", "beach"],
        "recent": [search, f"file:/{folder}", "search:/beach"],
        "search bar": [search, f"file:/{folder}", "search:/beach"],
        "bookmarks": [f'tags="{tag}"', None, "beach"],
        "bookmarks tab": f'tags="{tag}"',
        "shortcuts": [f'tags="{tag}"']}


@pytest.fixture
def searched(window, config_file, tmp_path):
    """The window after a search for a tag and another one."""
    # Not when it is created: it repeats the last search.
    window.full_history = [
        {"path": path, "date": f"2026-12-{day}"} for day, path in (
            (24, f'search:/tags="{HANAKO}" beach'), (23, "file:/photos"),
            (22, 'search:/tags="Person/Hanako" beach'), (21, "search:/beach"))]
    window.save_full_history()
    window.history = [f'search:/tags="{HANAKO}" beach', f"file:/{tmp_path}",
                      "search:/beach"]
    window.save_config()
    window.update_search_input()
    window._navigation_history = [f'search:/tags="{HANAKO}"', "search:/beach"]
    window._navigation_states = [None, None]
    window._navigation_index = 1
    window._show_search_term("search:/beach")
    before = searches(window, config_file)
    assert before["history tab"][0] == before["search bar"][0][8:] \
        == f'tags="{HANAKO}" beach'
    return window


def test_a_rename_in_the_viewer_renames_the_searches(
        searched, config_file, tmp_path, monkeypatch):
    monkeypatch.setattr("bagheerasearch.core.search_lib.BagheeraSearcher", None)
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH", str(tmp_path / "db"))
    monkeypatch.setattr(widgets, "PERSON_RECOGNITION_PATH", str(tmp_path / "no"))
    dialog = widgets.TagRenameDialog(HANAKO, searched)
    dialog.found_files = []
    dialog.edit_path.setText("Person/Hanako")

    dialog.accept_rename()

    assert searches(searched, config_file) == renamed_searches(
        "Person/Hanako", tmp_path)
    assert searched._navigation_history == [
        'search:/tags="Person/Hanako"', "search:/beach"]
    assert searched.search_input.currentText() == "beach"
    dialog.deleteLater()


def test_a_rename_elsewhere_renames_the_searches(searched, config_file, tmp_path):
    rename_elsewhere(HANAKO, "Person/Hanako")
    QApplication.instance().applicationStateChanged.emit(Qt.ApplicationActive)
    searched.save_config()
    expected = renamed_searches("Person/Hanako", tmp_path)
    assert searches(searched, config_file) == expected
    # What the window saves later has the new name too.
    searched.add_to_history("search:/sea")
    after = searches(searched, config_file)
    assert after["history"][1:] == expected["history"]
    assert after["recent"][1:] == expected["recent"]


def test_the_search_shown_has_the_new_name(searched):
    searched._show_search_term(f'search:/tags="{HANAKO}" beach')
    searched.rename_tag_in_searches(HANAKO, "Person/Hana")
    assert searched.search_input.currentText() == 'tags="Person/Hana" beach'
    assert searched.search_input.currentIndex() == 0
    # Written, but not searched for yet.
    searched.search_input.setEditText("tags=Person/Hana sea")
    searched.rename_tag_in_searches("Person/Hana", "Person/Hanako")
    assert searched.search_input.currentText() == "tags=Person/Hanako sea"
    searched.history = []
    searched.rename_tag_in_searches("Person/Hanako", "Person/Hana")
    assert searched.search_input.currentText() == "tags=Person/Hana sea"


def test_a_search_for_the_last_level_is_renamed(searched, config_file, monkeypatch):
    monkeypatch.setattr(savedsearches, "_indexed_tags", lambda: [HANAKO, RINGO])
    searched.add_to_history('search:/tags="Yamada Hanako"')
    rename_elsewhere(HANAKO, "Person/Hana")
    widgets.follow_tag_renames(searched)
    searched.save_config()
    after = searches(searched, config_file)
    assert after["history"][0][0] == after["recent"][0] == 'search:/tags="Hana"'


def test_the_searches_are_not_saved_if_they_do_not_change(searched, monkeypatch):
    before = open(widgets.HISTORY_PATH).read(), open(widgets.BOOKMARKS_PATH).read()
    monkeypatch.setattr(searched, "save_full_history", None)
    monkeypatch.setattr(widgets, "replace_file", None)
    rename_elsewhere(RINGO, "Person/Ringo")
    widgets.follow_tag_renames(searched)
    assert before == (
        open(widgets.HISTORY_PATH).read(), open(widgets.BOOKMARKS_PATH).read())


def test_the_newest_of_two_equal_searches_is_kept():
    entries = [{"path": path, "date": day} for day, path in enumerate((
        "tags=Person/Hana", "beach", "tags=Person/Yamada_Hanako", "beach"))]
    renamed = widgets.renamed_history([*entries, "x", {}], HANAKO, "Person/Hana")
    assert renamed == [entries[0], entries[1], entries[3], "x", {}]
    assert widgets.renamed_history(entries, RINGO, "Person/Hana") is None


@pytest.mark.parametrize("text", ("{broken", '{"a": 1}', '["x", 1, {}]', None))
def test_a_history_that_cannot_be_read_is_left_alone(tmp_path, monkeypatch, text):
    path = tmp_path / "history"
    if text is not None:
        path.write_text(text)
    monkeypatch.setattr(widgets, "HISTORY_PATH", str(path))
    widgets.rename_tag_in_history(HANAKO, "Person/Hanako")
    assert (path.read_text() if path.exists() else None) == text


# --- Layouts ---

@pytest.fixture
def layouts(tmp_path, monkeypatch):
    """Save some layouts, with the text of their search bars."""
    folder = tmp_path / "layouts [1]"
    folder.mkdir()
    monkeypatch.setattr(widgets, "LAYOUTS_DIR", str(folder))
    monkeypatch.setattr(app, "LAYOUTS_DIR", str(folder))

    def save(**texts):
        for name, text in texts.items():
            path = folder / f"{name}.layout"
            path.write_text(text if name.startswith("bad") else json.dumps({
                "created_at": 5, "main_window": {"visible": True, "search_text": text},
                "viewers": [{"path": f"/{HANAKO}.jpg"}]}))
            os.utime(path, ns=(10**18, 10**18 + 1))
        return folder
    return save


def test_the_searches_of_the_layouts_are_renamed(layouts, caplog):
    folder = layouts(
        hanako=f'tags="{HANAKO}/Child" beach', trips="tags=Trips",
        folder=f"/photos/{HANAKO}", bad_text="{broken", bad_list='[{"main_window": 1}]',
        bad_window='{"main_window": ["search_text"]}', bad_search='{"main_window": {}}')
    before = {path.name: (path.read_bytes(), path.stat().st_ino)
              for path in folder.iterdir()}

    widgets.rename_tag_in_layouts(HANAKO, "Person/Hanako")

    after = {path.name: (path.read_bytes(), path.stat().st_ino)
             for path in folder.iterdir()}
    assert json.loads(after.pop("hanako.layout")[0]) == {
        "created_at": 5, "viewers": [{"path": f"/{HANAKO}.jpg"}],
        "main_window": {"visible": True,
                        "search_text": 'tags="Person/Hanako/Child" beach'}}
    del before["hanako.layout"]
    assert after == before  # The others are not even written.
    assert [record.args[0] for record in caplog.records] == [
        str(folder / "bad_text.layout")]
    # Their list shows when they were saved or used.
    assert {path.stat().st_mtime_ns for path in folder.iterdir()} == {10**18 + 1}


def test_a_rename_in_the_viewer_renames_the_layouts_and_bagheera_search(
        searched, layouts, tmp_path, monkeypatch):
    folder = layouts(hanako=f'tags="{HANAKO}"')
    settings_file = tmp_path / "bagheeraguirc"
    settings_file.write_text(json.dumps({"query_history": [f'tags="{HANAKO}"']}))
    monkeypatch.setattr(widgets, "SEARCH_CONFIG_PATH", str(settings_file))
    monkeypatch.setattr("bagheerasearch.core.search_lib.BagheeraSearcher", None)
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH", str(tmp_path / "db"))
    monkeypatch.setattr(widgets, "PERSON_RECOGNITION_PATH", str(tmp_path / "no"))
    dialog = widgets.TagRenameDialog(HANAKO, searched)
    dialog.found_files = []
    dialog.edit_path.setText("Person/Hanako")

    dialog.accept_rename()

    layout = json.loads((folder / "hanako.layout").read_text())
    assert layout["main_window"]["search_text"] == 'tags="Person/Hanako"'
    assert json.loads(settings_file.read_text()) == {
        "query_history": ['tags="Person/Hanako"'],
        "tag_renames": constants.APP_CONFIG["tag_renames"]}
    dialog.deleteLater()
