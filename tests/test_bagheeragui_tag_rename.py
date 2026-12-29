"""A tag renamed in another application: the searches of Bagheera Search."""
import json

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from bagheeragui.gui import app as gui
from bagheerasearch.core.savedsearches import rename_tag_in_settings
from bagheeraview.core import widgets

HANAKO = "Person/Yamada Hanako"


def settings(tag):
    """Return the settings with the searches for a tag in every field."""
    return {
        "query_history": [f'tags="{tag}"', "beach"],
        "directory_history": [f"/photos/{HANAKO}"],
        "having_history": [f'tags!="{tag}/Child" AND rating > 2'],
        "subquery_history": [f"tags='{tag}' sea"],
        "subquery_having_history": [f'NOT tags=="{tag}"', "width > height"],
        "last_state": {
            "query": f'tags="{tag}"', "directory": f"/photos/{HANAKO}",
            "having": f'tags=="{tag}"', "subquery": f'tags:"{tag}" sea',
            "subquery_having": f'tags!="{tag}"', "subquery_active": True,
            "extra_subqueries": [
                {"operator": "OR", "query": f'tags="{tag}"', "having": "rating > 5"},
                {"operator": "AND", "query": "sea", "having": f'tags="{tag}"'}]}}


FIELDS = ("query", "directory", "having", "subquery", "subquery_having",
          "extra_subqueries")


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    path = tmp_path / "bagheeraguirc"
    path.write_text(json.dumps(settings(HANAKO)))
    monkeypatch.setattr(gui, "CONFIG_PATH", str(path))
    monkeypatch.setattr(gui, "CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(widgets, "SEARCH_CONFIG_PATH", str(path))
    return path


@pytest.fixture
def window(config_file):
    QApplication.instance() or QApplication([])
    window = gui.BagheeraSearchWindow()
    yield window
    window.close()
    window.deleteLater()
    QApplication.processEvents()


def state(config):
    return {key: config["last_state"][key] for key in FIELDS}


def shown(window):
    """Return the previous values that the fields offer."""
    def items(combo):
        return [combo.itemText(index) for index in range(combo.count())]
    subqueries = [(items(row.query_input), items(row.having_input))
                  for row in window.subquery_rows]
    assert len(subqueries) == 3
    assert subqueries == [subqueries[0]] * 3
    return [items(window.query_input), items(window.dir_input),
            items(window.having_input), *subqueries[0]]


def histories(config):
    return [config[key] for key in gui._HISTORIES]


def test_the_settings():
    config = settings(HANAKO)
    rename_tag_in_settings(config, HANAKO, "Person/Hanako")
    assert config == settings("Person/Hanako")
    rename_tag_in_settings(config, HANAKO, "Person/Hanako")
    assert config == settings("Person/Hanako")


@pytest.mark.parametrize("config", (
    {}, {"query_history": None, "last_state": []},
    {"last_state": {"query": 5, "extra_subqueries": 5}},
    {"last_state": {"extra_subqueries": [None, "query", {"having": None}]}}))
def test_damaged_settings(config):
    before = json.dumps(config)
    rename_tag_in_settings(config, HANAKO, "Person/Hanako")
    assert json.dumps(config) == before


def test_a_rename_with_the_window_closed(config_file):
    widgets.rename_tag_in_search_config(HANAKO, "Person/Hanako", 7)
    assert json.loads(config_file.read_text()) == {
        **settings("Person/Hanako"), "tag_renames": [[7, HANAKO, "Person/Hanako"]]}


def test_without_settings_none_are_written(config_file):
    config_file.unlink()
    widgets.rename_tag_in_search_config(HANAKO, "Person/Hanako", 7)
    assert not config_file.exists()


def test_a_rename_with_the_window_open(window, config_file):
    assert shown(window) == histories(settings(HANAKO))
    widgets.rename_tag_in_search_config(HANAKO, "Person/Hana", 7)
    widgets.rename_tag_in_search_config("Person/Hana", "Person/Hanako", 8)
    QApplication.instance().applicationStateChanged.emit(Qt.ApplicationInactive)
    assert window.query_input.currentText() == f'tags="{HANAKO}"'

    QApplication.instance().applicationStateChanged.emit(Qt.ApplicationActive)

    new = settings("Person/Hanako")
    assert shown(window) == histories(new)
    assert window.query_input.currentText() == new["last_state"]["query"]
    window._save_current_state()
    saved = json.loads(config_file.read_text())
    assert state(saved) == state(new)
    assert histories(saved) == histories(new)
    assert [rename[0] for rename in saved["tag_renames"]] == [7, 8]


def test_closing_the_window_does_not_bring_back_the_old_name(window, config_file):
    widgets.rename_tag_in_search_config(HANAKO, "Person/Hanako", 7)
    window.close()
    saved = json.loads(config_file.read_text())
    assert state(saved) == state(settings("Person/Hanako"))
    assert histories(saved) == histories(settings("Person/Hanako"))


def test_clearing_a_history_does_not_bring_back_the_old_name(
        window, config_file, monkeypatch):
    monkeypatch.setattr(gui.QMessageBox, "question",
                        lambda *_args: gui.QMessageBox.Yes)
    widgets.rename_tag_in_search_config(HANAKO, "Person/Hanako", 7)
    window._clear_combo_history(window.having_input, "having_history")
    saved = json.loads(config_file.read_text())
    assert histories(saved) == histories(
        {**settings("Person/Hanako"), "having_history": []})
    assert shown(window) == histories(saved)
    assert window.having_input.currentText() == ""


def test_a_rename_of_another_tag_does_not_touch_the_fields(window, monkeypatch):
    widgets.rename_tag_in_search_config("Person/Tanaka Ringo", "Person/Ringo", 7)
    monkeypatch.setattr(window, "_set_history_items", None)
    window._follow_tag_renames()
    assert window.config["tag_renames"] == [[7, "Person/Tanaka Ringo", "Person/Ringo"]]


def test_the_page_shown_is_not_of_the_renamed_search(window):
    window._fields_searched = True
    window.offset_spin.setValue(100)
    widgets.rename_tag_in_search_config(HANAKO, "Person/Hanako", 7)
    window._follow_tag_renames()
    assert not window._fields_searched
    assert window.offset_spin.value() == 0
