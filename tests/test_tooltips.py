import json
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QComboBox, QTableWidget

from bagheeraview.core.app import MainWindow
from bagheeraview.core import widgets


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def test_tag_filter_items_show_their_full_label_in_tooltip(qapp):
    table = QTableWidget(0, 2)

    class FilterState:
        tags_list = table
        _suppress_updates = False
        _pending_include_tags = set()
        _pending_exclude_tags = set()
        found_items_data = [("path", None, None, ["a/long/tag"], None, None, None)]
        tag_search_input = SimpleNamespace(text=lambda: "")

        @staticmethod
        def filter_tags_list(_text):
            pass

    MainWindow.update_tag_list(FilterState())

    assert table.item(0, 0).toolTip() == "a/long/tag (1)"


def test_history_name_cell_has_tooltip(qapp):
    main_window = SimpleNamespace(full_history=[{
        "path": "search:/a/long/search/path",
        "date": "2026-10-31",
    }])

    history_widget = widgets.HistoryWidget(main_window)

    assert history_widget.table.item(0, 0).toolTip() == "a/long/search/path"


def test_bookmark_comment_and_query_cells_have_tooltips(qapp, tmp_path,
                                                        monkeypatch):
    bookmarks_path = tmp_path / "favorites.json"
    bookmarks_path.write_text(json.dumps([{
        "comment": "A long bookmark comment",
        "query": "tag:landscape AND name:mountain",
        "shortcut": "",
    }]), encoding="utf-8")
    monkeypatch.setattr(widgets, "BOOKMARKS_PATH", str(bookmarks_path))

    main_window = SimpleNamespace(
        view_mode_combo=QComboBox(),
        sort_combo=QComboBox(),
    )
    bookmarks_widget = widgets.BookmarksWidget(main_window)

    assert bookmarks_widget.tree.topLevelItem(0).toolTip(0) == "A long bookmark comment"
    assert bookmarks_widget.tree.topLevelItem(0).toolTip(1) == (
        "tag:landscape AND name:mountain")


def test_pending_tag_filters_apply_only_to_new_rows(qapp):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QTableWidgetItem

    table = QTableWidget(1, 2)
    existing = QTableWidgetItem("kept (1)")
    existing.setData(Qt.UserRole, "kept")
    existing.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
    existing.setCheckState(Qt.Unchecked)
    existing_not = QTableWidgetItem()
    existing_not.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
    existing_not.setCheckState(Qt.Unchecked)
    table.setItem(0, 0, existing)
    table.setItem(0, 1, existing_not)

    class FilterState:
        tags_list = table
        _suppress_updates = False
        _pending_include_tags = {"kept", "new"}
        _pending_exclude_tags = {"other"}
        found_items_data = [
            ("path", None, None, ["kept", "new", "other"], None, None, None)]
        tag_search_input = SimpleNamespace(text=lambda: "")

        @staticmethod
        def filter_tags_list(_text):
            pass

    MainWindow.update_tag_list(FilterState())

    states = {
        table.item(row, 0).data(Qt.UserRole): (
            table.item(row, 0).checkState(), table.item(row, 1).checkState())
        for row in range(table.rowCount())}
    assert states == {
        "kept": (Qt.Unchecked, Qt.Unchecked),
        "new": (Qt.Checked, Qt.Unchecked),
        "other": (Qt.Unchecked, Qt.Checked),
    }
