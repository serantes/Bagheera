"""A tag renamed in another application while the viewer is open: what the
viewer saves later must have the new name."""
import json

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from bagheeraview.core import (
    app, constants, filesystemwatcher, imagescanner, metadatamanager, settings, widgets)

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
    monkeypatch.setattr(app, "BOOKMARKS_PATH", str(tmp_path / "bookmarks"))
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    monkeypatch.setattr(filesystemwatcher, "HAVE_WATCHDOG", False)
    monkeypatch.setattr(metadatamanager, "set_app_modified_callback", lambda _: None)
    win = app.MainWindow(imagescanner.ThumbnailCache(), [],
                         imagescanner.ThreadPoolManager(), None)
    yield win
    win.perform_shutdown()


def rename_elsewhere(old_tag, new_tag):
    """Rename a tag in the saved configuration, as another process does."""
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
    assert constants.tag_renames(config) == [(5, "a", "b")]
    assert constants.tag_renames(config, 5) == []
    assert constants.last_tag_rename({"tag_renames": None}) == 0

    # The numbers go up even if the clock is set back.
    monkeypatch.setattr(constants.time, "time_ns", lambda: 3)
    assert constants.rename_tag_in_config(config, "a", "c") == 6
    assert config == {"mru_tags": ["c"], "tag_renames": [[5, "a", "b"], [6, "a", "c"]]}

    for number in range(constants.MAX_TAG_RENAMES):
        constants.rename_tag_in_config(config, "c", "c")
    assert len(config["tag_renames"]) == constants.MAX_TAG_RENAMES
    assert constants.last_tag_rename(config) == 6 + constants.MAX_TAG_RENAMES
