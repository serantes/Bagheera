"""Named library scopes: the active one replaces the full library."""
import os
from types import SimpleNamespace

import pytest

from bagheeraview.core import app, imagelibrary, settings
from bagheeraview.core.constants import APP_CONFIG
from bagheeraview.core.imagelibrary import (
    FULL_LIBRARY, active_scope, library_settings, scope_lists, scope_names,
    set_active_scope, set_scopes)
from bagheeraview.core.settings import SettingsDialog


def _config(**extra):
    config = {"duplicate_whitelist": "/photos", "duplicate_blacklist": "/photos/tmp",
              "library_scopes": {
                  "trips": {"whitelist": "/photos/trips", "blacklist": ""},
                  "Family": {"whitelist": "/photos/family,/scans",
                             "blacklist": "/scans/old"}}}
    config.update(extra)
    return config


def test_scope_names_are_sorted_without_case():
    assert scope_names(_config()) == ["Family", "trips"]
    assert scope_names({}) == []
    assert scope_names({"library_scopes": "broken"}) == []


def test_full_library_is_active_by_default_and_for_unknown_names():
    assert active_scope(_config()) == FULL_LIBRARY
    assert active_scope(_config(library_scope="gone")) == FULL_LIBRARY
    assert active_scope(_config(library_scope="trips")) == "trips"


def test_library_settings_follow_the_active_scope():
    config = _config(scan_hidden_dirs=False, scan_hidden_files=False)
    assert library_settings(config)[:2] == (("/photos",), ("/photos/tmp",))
    set_active_scope("Family", config)
    assert library_settings(config) == (
        ("/photos/family", "/scans"), ("/scans/old",), False, False)


def test_scope_lists_of_unknown_scope_are_empty():
    assert scope_lists("gone", _config()) == ("", "")
    assert scope_lists(FULL_LIBRARY, _config()) == ("/photos", "/photos/tmp")


def test_set_active_scope_rejects_unknown_names():
    config = _config(library_scope="trips")
    set_active_scope("gone", config)
    assert config["library_scope"] == FULL_LIBRARY


def test_set_scopes_replaces_scopes_and_full_library_lists():
    config = _config(library_scope="trips")
    set_scopes({FULL_LIBRARY: (["/new", "/new"], []),
                "Family": ("/a,/b", ["/a/x"])}, config)
    assert config["duplicate_whitelist"] == "/new"
    assert config["duplicate_blacklist"] == ""
    assert config["library_scopes"] == {
        "Family": {"whitelist": "/a,/b", "blacklist": "/a/x"}}
    # The active scope was removed: the full library is active again.
    assert config["library_scope"] == FULL_LIBRARY


@pytest.fixture
def restore_config():
    saved = dict(APP_CONFIG)
    yield
    APP_CONFIG.clear()
    APP_CONFIG.update(saved)


@pytest.fixture
def dialog(qapp, tmp_path, monkeypatch, restore_config):
    for name in ("full", "trips", "extra"):
        (tmp_path / name).mkdir()
    APP_CONFIG["duplicate_whitelist"] = str(tmp_path / "full")
    APP_CONFIG["duplicate_blacklist"] = ""
    APP_CONFIG["library_scopes"] = {
        "trips": {"whitelist": str(tmp_path / "trips"), "blacklist": ""}}
    APP_CONFIG["library_scope"] = "trips"
    monkeypatch.setattr(settings, "save_app_config", lambda: None)
    # The image count would walk the folders in a thread.
    monkeypatch.setattr(SettingsDialog, "update_duplicate_scan_count",
                        lambda self: None)
    dlg = SettingsDialog()
    yield dlg
    dlg.count_update_timer.stop()
    dlg.close()


def _paths(list_widget):
    return [list_widget.item(i).text() for i in range(list_widget.count())]


def _select(dlg, name):
    combo = dlg.library_scope_combo
    combo.setCurrentIndex(combo.findData(name))


def test_dialog_shows_the_active_scope(dialog, tmp_path):
    combo = dialog.library_scope_combo
    assert [combo.itemData(i) for i in range(combo.count())] == [
        FULL_LIBRARY, "trips"]
    assert combo.currentData() == "trips"
    assert _paths(dialog.duplicate_whitelist_list) == [str(tmp_path / "trips")]
    assert dialog.library_scope_remove_btn.isEnabled()


def test_dialog_keeps_the_edits_of_each_scope(dialog, tmp_path):
    dialog._add_path_to_list(dialog.duplicate_whitelist_list,
                             str(tmp_path / "extra"))
    _select(dialog, FULL_LIBRARY)
    assert _paths(dialog.duplicate_whitelist_list) == [str(tmp_path / "full")]
    assert not dialog.library_scope_rename_btn.isEnabled()
    _select(dialog, "trips")
    assert _paths(dialog.duplicate_whitelist_list) == [
        str(tmp_path / "trips"), str(tmp_path / "extra")]


def test_new_scope_starts_with_the_lists_shown(dialog, tmp_path, monkeypatch):
    monkeypatch.setattr(settings.QInputDialog, "getText",
                        lambda *args: ("  Work ", True))
    _select(dialog, FULL_LIBRARY)
    dialog.add_library_scope()
    assert dialog.library_scope_combo.currentData() == "Work"
    assert _paths(dialog.duplicate_whitelist_list) == [str(tmp_path / "full")]


def test_new_scope_name_must_be_new(dialog, monkeypatch):
    answers = iter([("trips", True), ("", False)])
    warnings = []
    monkeypatch.setattr(settings.QInputDialog, "getText",
                        lambda *args: next(answers))
    monkeypatch.setattr(settings.QMessageBox, "warning",
                        lambda *args: warnings.append(args))
    dialog.add_library_scope()
    assert len(warnings) == 1
    assert dialog.library_scope_combo.count() == 2


def test_rename_and_remove_scope(dialog, tmp_path, monkeypatch):
    monkeypatch.setattr(settings.QInputDialog, "getText",
                        lambda *args: ("Holidays", True))
    dialog.rename_library_scope()
    assert dialog.library_scope_combo.currentData() == "Holidays"
    assert _paths(dialog.duplicate_whitelist_list) == [str(tmp_path / "trips")]

    monkeypatch.setattr(settings.QMessageBox, "question",
                        lambda *args: settings.QMessageBox.Yes)
    dialog.remove_library_scope()
    assert dialog.library_scope_combo.count() == 1
    assert _paths(dialog.duplicate_whitelist_list) == [str(tmp_path / "full")]


def test_accept_saves_scopes_and_activates_the_selected_one(
        dialog, tmp_path, monkeypatch):
    monkeypatch.setattr(settings.QInputDialog, "getText",
                        lambda *args: ("Work", True))
    dialog.add_library_scope()
    dialog._add_path_to_list(dialog.duplicate_blacklist_list,
                             str(tmp_path / "trips"))
    dialog.accept()
    assert APP_CONFIG["library_scope"] == "Work"
    assert APP_CONFIG["library_scopes"] == {
        "trips": {"whitelist": str(tmp_path / "trips"), "blacklist": ""},
        "Work": {"whitelist": str(tmp_path / "trips"),
                 "blacklist": str(tmp_path / "trips")}}
    assert APP_CONFIG["duplicate_whitelist"] == str(tmp_path / "full")


def test_set_library_scope_refreshes_the_library(restore_config, monkeypatch):
    APP_CONFIG["library_scopes"] = {"trips": {"whitelist": "/t",
                                              "blacklist": ""}}
    APP_CONFIG["library_scope"] = FULL_LIBRARY
    monkeypatch.setattr(app, "save_app_config", lambda: None)
    calls = []
    window = SimpleNamespace(
        region_browser=SimpleNamespace(
            on_settings_changed=lambda: calls.append("browser")),
        batch_regions_dialog=SimpleNamespace(
            isVisible=lambda: True,
            update_paths=lambda: calls.append("batch")),
        status_lbl=SimpleNamespace(setText=calls.append))
    window._library_changed = lambda: app.MainWindow._library_changed(window)

    app.MainWindow.set_library_scope(window, "trips")
    assert APP_CONFIG["library_scope"] == "trips"
    assert calls[:2] == ["browser", "batch"]
    assert "trips" in calls[2]

    calls.clear()
    app.MainWindow.set_library_scope(window, "trips")
    assert calls == []


def test_library_walk_uses_the_active_scope(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    (tmp_path / "a" / "1.jpg").touch()
    (tmp_path / "b" / "2.jpg").touch()
    config = {"duplicate_whitelist": f"{tmp_path / 'a'},{tmp_path / 'b'}",
              "library_scopes": {"only b": {"whitelist": str(tmp_path / "b")}},
              "library_scope": "only b"}
    images = list(imagelibrary.iter_library_images(library_settings(config)))
    assert images == [os.path.join(tmp_path, "b", "2.jpg")]


def test_find_scope_matches_exactly_or_without_case():
    config = _config()
    config["library_scopes"]["TRIPS"] = {"whitelist": "/x"}
    assert imagelibrary.find_scope("Family", config) == "Family"
    assert imagelibrary.find_scope("family", config) == "Family"
    assert imagelibrary.find_scope("trips", config) == "trips"
    assert imagelibrary.find_scope("Trips", config) is None  # ambiguous
    assert imagelibrary.find_scope("  ", config) == FULL_LIBRARY
    assert imagelibrary.find_scope("gone", config) is None


@pytest.mark.parametrize(("args", "expected"), [
    (["--library", "trips", "/photos"], (["/photos"], "trips")),
    (["/photos", "--library=Family"], (["/photos"], "Family")),
    (["--library="], ([], "")),
    (["/photos"], (["/photos"], None)),
])
def test_extract_library(args, expected):
    assert app._extract_library(args) == expected


def test_extract_library_requires_a_value(capsys):
    with pytest.raises(SystemExit) as exit_info:
        app._extract_library(["--library"])
    assert exit_info.value.code == 2
    assert "--library requires" in capsys.readouterr().err


def test_unknown_library_lists_the_scopes(restore_config, capsys):
    APP_CONFIG["library_scopes"] = {"trips": {"whitelist": "/t"}}
    with pytest.raises(SystemExit) as exit_info:
        app._apply_library_option("gone")
    assert exit_info.value.code == 2
    assert "Available scopes: trips" in capsys.readouterr().err


@pytest.fixture
def saved_config(restore_config, tmp_path, monkeypatch):
    """Save the configuration to a temporary file and read it back."""
    import json
    from bagheeraview.core import constants

    path = tmp_path / "bagheeraviewrc"
    monkeypatch.setattr(constants, "CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(constants, "CONFIG_PATH", str(path))
    monkeypatch.setattr(constants, "_SESSION_VALUES", {})

    def read():
        constants.save_app_config()
        return json.loads(path.read_text())
    return read


def test_library_option_is_not_saved(saved_config):
    APP_CONFIG["library_scopes"] = {"trips": {"whitelist": "/t"},
                                    "Family": {"whitelist": "/f"}}
    APP_CONFIG["library_scope"] = "Family"
    app._apply_library_option("TRIPS")
    assert active_scope() == "trips"
    assert saved_config()["library_scope"] == "Family"


def test_library_option_without_saved_scope_is_not_saved(saved_config):
    APP_CONFIG["library_scopes"] = {"trips": {"whitelist": "/t"}}
    APP_CONFIG.pop("library_scope", None)
    app._apply_library_option("trips")
    assert "library_scope" not in saved_config()


def test_scope_chosen_later_is_saved(saved_config, monkeypatch):
    APP_CONFIG["library_scopes"] = {"trips": {"whitelist": "/t"},
                                    "Family": {"whitelist": "/f"}}
    APP_CONFIG["library_scope"] = FULL_LIBRARY
    app._apply_library_option("trips")
    window = SimpleNamespace(_library_changed=lambda: None)
    app.MainWindow.set_library_scope(window, "Family")
    assert saved_config()["library_scope"] == "Family"
    # Choosing the scope of the option again is saved too.
    app.MainWindow.set_library_scope(window, "trips")
    assert saved_config()["library_scope"] == "trips"
