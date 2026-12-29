import importlib
import threading
import time
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QDeadlineTimer, QThread
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication, QHeaderView, QToolButton

from bagheeragui.gui import app as gui


search_module = importlib.import_module("bagheerasearch.core.search_lib.search")


@pytest.fixture
def window(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(gui, "load_app_config", lambda: {})
    monkeypatch.setattr(gui, "save_app_config", lambda config: None)
    window = gui.BagheeraSearchWindow()
    yield window
    window.close()
    window.deleteLater()
    app.processEvents()


class FakeSignal:
    def connect(self, callback):
        pass


@pytest.fixture
def searches(monkeypatch):
    calls = []

    class FakeWorker:
        def __init__(self, query, main_options, other_options, *args):
            calls.append((query, main_options, other_options))
            self.results_found = FakeSignal()
            self.search_failed = FakeSignal()
            self.finished = FakeSignal()
            self.search_done = FakeSignal()
            self.warnings_found = FakeSignal()

        def deleteLater(self):
            pass

        def cancel(self):
            pass

        def start(self):
            pass

        def isRunning(self):
            return False

    monkeypatch.setattr(gui, "SearchWorker", FakeWorker)
    return calls


def test_query_bar_and_advanced_fields_combine_using_new_syntax(window, searches):
    window.query_input.setEditText(
        'album HAVING tags="HAVING SUBQUERY" SUBQUERY cat '
        'HAVING rating=5 OR NOT SUBQUERY dog')
    window.having_input.setEditText("width > height")
    window.subquery_active_check.setChecked(True)
    window.subquery_input.setEditText("bird")
    window.subquery_having_input.setEditText("rating=7")
    window.subquery_operator_combo.setCurrentIndex(
        window.subquery_operator_combo.findData("OR EXCLUSIVE"))
    window.type_combo.setCurrentIndex(window.type_combo.findData("image"))
    window.offset_spin.setValue(2)
    window.limit_spin.setValue(5)

    window.perform_search()

    query, main, other = searches[0]
    assert query == "album"
    assert main["type"] == "image"
    assert "limit" not in main and "offset" not in main
    assert other["having"] == '(tags="HAVING SUBQUERY") AND (width > height)'
    assert other["subqueries"] == [
        ("AND", "cat", "rating=5"), ("OR NOT", "dog", None),
        ("OR EXCLUSIVE", "bird", "rating=7"),
    ]
    assert (other["limit"], other["offset"]) == (5, 2)
    assert window.config["query_history"][0].startswith("album HAVING")


@pytest.mark.parametrize("bar, field, expected", [
    ("album HAVING tags=a OR tags=b", "rating=5", "(tags=a OR tags=b) AND (rating=5)"),
    ("album HAVING tags=a", "", "tags=a"),
    ("album", "tags=a OR tags=b", "tags=a OR tags=b"),
])
def test_bar_and_field_having_are_joined_as_wholes(window, searches, bar, field, expected):
    """"a OR b" in the bar and "c" in the field used to be "a OR b AND c"."""
    window.query_input.setEditText(bar)
    window.having_input.setEditText(field)
    window.perform_search()
    assert searches[0][2]["having"] == expected
    predicate = search_module._get_evaluator().compile(expected)
    assert predicate({"tags": ["a"], "rating": 5})
    if "rating" in expected:
        assert not predicate({"tags": ["a"], "rating": 1})


@pytest.mark.parametrize("text,active,expected", [
    ("album HAVING", False, []),
    ("album SUBQUERY HAVING", False, [("AND", "", None)]),
    ("album", True, [("AND", "", None)]),
])
def test_empty_clauses_and_empty_subqueries(window, searches, text, active, expected):
    window.query_input.setEditText(text)
    window.subquery_active_check.setChecked(active)
    window.perform_search()
    _, main, other = searches[0]
    assert other["having"] is None
    assert other.get("subqueries", []) == expected
    if not expected:
        assert main["limit"] == 100


def test_cli_options_are_rejected_but_quoted_literals_are_allowed(window, searches, monkeypatch):
    warnings = []
    monkeypatch.setattr(gui.QMessageBox, "warning",
                        lambda parent, title, message: warnings.append(message))
    window.query_input.setEditText("album SUBQUERY --type image")
    window.perform_search()
    assert not searches
    assert warnings and "--type" in warnings[0]

    window.query_input.setEditText('filename="--type image" SUBQUERY')
    window.perform_search()
    assert searches[0][0] == 'filename="--type image"'


def test_an_open_quote_before_a_clause_is_told_to_the_user(window, searches, monkeypatch):
    warnings = []
    monkeypatch.setattr(gui.QMessageBox, "warning",
                        lambda parent, title, message: warnings.append(message))
    window.query_input.setEditText('title:"album HAVING rating>3')
    window.perform_search()
    assert not searches
    assert len(warnings) == 1 and '"album HAVING rating>3' in warnings[0]


def test_operator_state_is_restored_and_offset_resets_on_advanced_changes(window, searches):
    window.config["last_state"] = {
        "query": "album", "subquery_active": True, "subquery": "cat",
        "subquery_having": "rating=5", "subquery_operator": "AND NOT",
    }
    window._restore_state()
    assert window.subquery_operator_combo.currentData() == "AND NOT"
    assert window.subquery_operator_combo.isEnabled()
    assert window.subquery_input.currentText() == "cat"
    window.offset_spin.setValue(8)
    window.subquery_having_input.setEditText("rating=7")
    assert window.offset_spin.value() == 0
    window._save_current_state()
    assert window.config["last_state"]["subquery_operator"] == "AND NOT"
    window._clear_filters()
    assert window.subquery_operator_combo.currentData() == "AND"
    assert not window.subquery_operator_combo.isEnabled()


def test_dynamic_subqueries_keep_order_history_and_offset(window, searches):
    window.query_input.setEditText("album SUBQUERY from_bar")
    window.subquery_active_check.setChecked(True)
    window.subquery_input.setEditText("first")
    second = window._add_subquery_row()
    second.operator_combo.setCurrentIndex(second.operator_combo.findData("OR"))
    second.query_input.setEditText("second")
    third = window._add_subquery_row()
    third.operator_combo.setCurrentIndex(third.operator_combo.findData("AND NOT"))
    third.having_input.setEditText("rating=5")
    window.offset_spin.setValue(8)
    second.remove_button.click()
    assert window.offset_spin.value() == 0

    window.perform_search()

    assert searches[0][2]["subqueries"] == [
        ("AND", "from_bar", None), ("AND", "first", None),
        ("AND NOT", "", "rating=5"),
    ]
    assert window.config["subquery_history"] == ["first"]
    assert window.config["subquery_having_history"] == ["rating=5"]
    assert third.query_input.findText("first") >= 0
    assert window.subquery_having_input.findText("rating=5") >= 0


def test_dynamic_subqueries_restore_and_clear_without_losing_inactive_edits(window, searches):
    window.subquery_active_check.setChecked(True)
    window.subquery_input.setEditText("first")
    row = window._add_subquery_row()
    row.operator_combo.setCurrentIndex(row.operator_combo.findData("OR EXCLUSIVE"))
    row.query_input.setEditText("second")
    row.having_input.setEditText("rating=5")
    window.subquery_active_check.setChecked(False)
    window._save_current_state()

    window._restore_state()
    assert len(window.subquery_rows) == 2
    assert not window.subquery_active_check.isChecked()
    assert window.subquery_rows[1].query_input.currentText() == "second"
    assert window.subquery_rows[1].having_input.currentText() == "rating=5"
    assert window.subquery_rows[1].operator_combo.currentData() == "OR EXCLUSIVE"
    window.subquery_active_check.setChecked(True)
    window.perform_search()
    assert searches[0][2]["subqueries"] == [
        ("AND", "first", None), ("OR EXCLUSIVE", "second", "rating=5")]
    window._clear_filters()
    assert len(window.subquery_rows) == 1
    assert not window.subquery_active_check.isChecked()
    assert window.subquery_input.currentText() == ""


def test_dynamic_subqueries_restore_in_a_new_window(window, monkeypatch):
    window.subquery_active_check.setChecked(True)
    window.subquery_input.setEditText("first")
    row = window._add_subquery_row()
    row.query_input.setEditText("second")
    row.operator_combo.setCurrentIndex(row.operator_combo.findData("OR NOT"))
    row.having_input.setEditText("rating=5")
    window._save_current_state()
    saved_config = window.config.copy()
    monkeypatch.setattr(gui, "load_app_config", lambda: saved_config)

    restored = gui.BagheeraSearchWindow()
    try:
        assert restored.subquery_active_check.isChecked()
        assert restored.subquery_input.currentText() == "first"
        assert len(restored.subquery_rows) == 2
        assert restored.subquery_rows[1].operator_combo.currentData() == "OR NOT"
        assert restored.subquery_rows[1].query_input.currentText() == "second"
        assert restored.subquery_rows[1].having_input.currentText() == "rating=5"
    finally:
        restored.close()
        restored.deleteLater()


def test_clearing_shared_history_preserves_other_row_edits(window, searches, monkeypatch):
    window.subquery_active_check.setChecked(True)
    window.subquery_input.setEditText("first")
    row = window._add_subquery_row()
    row.query_input.setEditText("second")
    window.perform_search()
    monkeypatch.setattr(gui.QMessageBox, "question",
                        lambda *args: gui.QMessageBox.Yes)

    window._clear_combo_history(window.subquery_input, "subquery_history")

    assert window.config["subquery_history"] == []
    assert window.subquery_input.currentText() == ""
    assert row.query_input.currentText() == "second"
    assert row.query_input.count() == 0


def test_invalid_option_in_extra_subquery_is_rejected(window, searches, monkeypatch):
    warnings = []
    monkeypatch.setattr(gui.QMessageBox, "warning",
                        lambda parent, title, message: warnings.append(message))
    window.subquery_active_check.setChecked(True)
    row = window._add_subquery_row()
    row.having_input.setEditText("--type image")
    window.perform_search()
    assert not searches
    assert warnings and "--type" in warnings[0]


def test_dynamic_subqueries_scroll_and_directory_has_space(window):
    window.resize(1000, 700)
    window.show()
    window.subquery_active_check.setChecked(True)
    for _ in range(4):
        window._add_subquery_row()
    QApplication.processEvents()
    QApplication.processEvents()
    assert window.width() == 1000
    assert window.dir_input.width() >= 500
    assert window.subquery_scroll.horizontalScrollBar().maximum() == 0
    assert window.subquery_scroll.verticalScrollBar().maximum() > 0
    assert window.subquery_scroll.verticalScrollBar().value() > 0


@pytest.mark.parametrize("language", ["en", "es", "gl"])
def test_directory_and_subquery_fields_fit_at_default_width(window, ui_language, language):
    ui_language(language)
    localized = gui.BagheeraSearchWindow()
    try:
        localized.resize(1000, 700)
        localized.show()
        localized.subquery_active_check.setChecked(True)
        localized._add_subquery_row()
        QApplication.processEvents()
        QApplication.processEvents()
        assert localized.width() == 1000
        assert localized.dir_input.width() >= 500
        assert localized.subquery_rows[0].query_input.width() >= 160
        assert localized.subquery_scroll.horizontalScrollBar().maximum() == 0
    finally:
        localized.close()
        localized.deleteLater()
        QApplication.processEvents()


def test_filter_order_navigation_icons_and_tooltips(window):
    window.show()
    QApplication.processEvents()
    groups = {group.title(): group for group in window.findChildren(gui.QGroupBox)}
    assert groups["Advanced"].x() < groups["Limits and Dates"].x()
    for button, label in ((window.btn_prev_page, "Previous"),
                          (window.btn_next_page, "Next")):
        assert button.text() == ""
        assert not button.icon().isNull()
        assert button.toolTip() == label
    assert window.hide_icons_check.toolTip().startswith("Hiding icons skips thumbnail generation")
    assert "Having:" in [label.text() for label in window.subquery_rows[0].findChildren(gui.QLabel)]


def test_having_help_buttons_follow_the_label(window, monkeypatch):
    shown = []
    monkeypatch.setattr(gui.QMessageBox, "information",
                        lambda parent, title, text: shown.append(text))
    window.subquery_active_check.setChecked(True)
    extra = window._add_subquery_row()
    window.show()
    QApplication.processEvents()
    for combo, label_text in (
        (window.having_input, "Having:"),
        (window.subquery_having_input, "Having:"),
        (extra.having_input, "Having:"),
    ):
        parent = combo.parentWidget()
        labels = parent.findChildren(gui.QLabel, options=gui.Qt.FindDirectChildrenOnly)
        label = next(item for item in labels if item.text() == label_text)
        buttons = parent.findChildren(gui.QPushButton, options=gui.Qt.FindDirectChildrenOnly)
        help_button = next(button for button in buttons if button.toolTip() == "Syntax Help")
        assert label.geometry().right() < help_button.geometry().left()
        assert help_button.geometry().right() < combo.geometry().left()
        assert help_button.focusPolicy() == gui.Qt.NoFocus
        help_button.click()
    assert len(shown) == 3
    assert all(text.startswith("Syntax examples for 'Having':") for text in shown)
    assert window.btn_help_query.geometry().right() < window.query_input.geometry().left()
    assert window.btn_help_query.focusPolicy() == gui.Qt.NoFocus
    window.btn_help_query.click()
    assert shown[-1].startswith("Search and natural language examples:")


def test_text_clear_buttons_preserve_history(window):
    window.subquery_active_check.setChecked(True)
    row = window._add_subquery_row()
    window.show()
    combos = [window.query_input, window.dir_input, window.having_input,
              window.subquery_input, window.subquery_having_input,
              row.query_input, row.having_input]
    for combo in combos:
        combo.addItem("history")
        combo.setEditText("current")
        QApplication.processEvents()
        buttons = combo.lineEdit().findChildren(QToolButton)
        assert len(buttons) == 1
        assert buttons[0].isVisible()
        assert not buttons[0].icon().isNull()
        buttons[0].click()
        assert combo.currentText() == ""
        assert combo.findText("history") >= 0


def test_having_clear_buttons_are_visible_inside_empty_fields(window):
    window.subquery_active_check.setChecked(True)
    row = window._add_subquery_row()
    window.show()
    QApplication.processEvents()
    for combo in (window.having_input, window.subquery_having_input, row.having_input):
        combo.setEditText("")
        QApplication.processEvents()
        line_edit = combo.lineEdit()
        buttons = line_edit.findChildren(QToolButton)
        assert len(buttons) == 1
        assert buttons[0].isVisible()
        assert not buttons[0].icon().isNull()
        assert line_edit.rect().contains(buttons[0].geometry())


def test_history_buttons_use_history_icon_with_fallback(window, monkeypatch):
    calls = []
    original = gui.QIcon.fromTheme

    def from_theme(name, *args):
        calls.append(name)
        return original(name, *args)

    monkeypatch.setattr(gui.QIcon, "fromTheme", staticmethod(from_theme))
    other = gui.BagheeraSearchWindow()
    try:
        other._add_subquery_row()
        history_buttons = [
            button for button in other.findChildren(gui.QPushButton)
            if button.toolTip() == "Clear History"
        ]
        assert len(history_buttons) == 7
        assert calls.count("edit-clear-history") == len(history_buttons)
        assert all(not button.icon().isNull() for button in history_buttons)
    finally:
        other.close()
        other.deleteLater()
        QApplication.processEvents()


@pytest.mark.parametrize("width", [1000, 1200])
def test_year_month_and_day_have_equal_width(window, width):
    window.resize(width, 700)
    window.show()
    QApplication.processEvents()
    assert window.year_combo.width() == window.month_combo.width() == window.day_combo.width()


def test_list_clear_buttons_reset_values_and_date_dependencies(window):
    window.type_combo.setCurrentIndex(1)
    window.sort_combo.setCurrentIndex(2)
    window.subquery_active_check.setChecked(True)
    row = window._add_subquery_row()
    row.operator_combo.setCurrentIndex(2)
    for combo in (window.type_combo, window.sort_combo, row.operator_combo):
        assert not combo.clear_value_button.icon().isNull()
        combo.clear_value_button.click()
        assert combo.currentIndex() == 0

    window.year_combo.setEditText("2024")
    window.month_combo.setCurrentIndex(2)
    window.day_combo.setCurrentIndex(4)
    window.month_combo.clear_value_button.click()
    assert window.month_combo.currentIndex() == 0
    assert window.day_combo.currentIndex() == 0
    assert not window.day_combo.clear_value_button.isEnabled()
    window.year_combo.clear_value_button.click()
    assert window.year_combo.currentText() == "Any"
    assert not window.month_combo.isEnabled()
    assert not window.month_combo.clear_value_button.isEnabled()


def test_path_elision_tracks_column_width_and_preserves_full_path(window, monkeypatch, tmp_path):
    path = "/home/photos/very-long-collection/year/month/vacation-final-image.png"
    window.show()
    window._display_results([{"path": path, "type": "Image"}])
    table = window.results_table
    table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Interactive)
    delegate = table.itemDelegateForColumn(1)
    displayed = []
    original = delegate.displayed_path

    def capture(text, metrics, width):
        result = original(text, metrics, width)
        displayed.append((text, QFontMetrics(metrics), width, result))
        return result

    monkeypatch.setattr(delegate, "displayed_path", capture)
    table.setColumnWidth(1, 200)
    QApplication.processEvents()
    displayed.clear()
    table.viewport().grab()
    _, metrics, width, _ = displayed[-1]
    padding = table.columnWidth(1) - width
    suffix = "/vacation-final-image.png"
    table.setColumnWidth(1, metrics.horizontalAdvance("/…" + suffix) + padding)
    QApplication.processEvents()
    displayed.clear()
    table.viewport().grab()
    text, metrics, width, short_path = displayed[-1]
    assert text == path
    assert short_path.startswith("/") and short_path.endswith(suffix)
    assert "…" in short_path
    assert metrics.horizontalAdvance(short_path) <= width

    table.setColumnWidth(1, metrics.horizontalAdvance(path) + padding)
    QApplication.processEvents()
    displayed.clear()
    table.viewport().grab()
    assert displayed[-1][3] == path
    assert table.item(0, 1).text() == path
    assert table.item(0, 1).toolTip() == path

    width = metrics.horizontalAdvance("…" + suffix)
    assert original(path, metrics, width) == "…" + suffix
    narrow = original(path, metrics, 20)
    assert metrics.horizontalAdvance(narrow) <= 20

    opened = []
    monkeypatch.setattr(gui.QDesktopServices, "openUrl",
                        lambda url: opened.append(url.toLocalFile()))
    table.setCurrentCell(0, 1)
    window._open_result()
    assert opened == [path]
    csv_path = tmp_path / "results.csv"
    monkeypatch.setattr(gui.QFileDialog, "getSaveFileName",
                        lambda *args: (str(csv_path), ""))
    window._export_to_csv()
    assert path in csv_path.read_text(encoding="utf-8")


def test_gui_runs_combined_query_with_having_and_typed_empty_subquery(window, tmp_path, monkeypatch):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    folder = tmp_path / "folder"
    folder.mkdir()
    image = folder / "image.jpg"
    image.touch()
    nested = folder / "nested"
    nested.mkdir()
    calls = []

    def execute_query(self, options):
        calls.append(dict(options))
        if options["type"] == "folder":
            return [{"id": "1", "path": str(folder)}]
        return [{"id": "2", "path": str(image)}, {"id": "3", "path": str(nested)}]

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute_query)
    monkeypatch.setattr(BagheeraSearcher, "_get_item_info",
                        lambda self, item, file_id, needs: {"rating": "5"})
    monkeypatch.setattr(gui, "HAVE_BALOO_TOOLS", False)
    monkeypatch.setattr(gui.SearchWorker, "start", lambda self: self.run())
    window.hide_icons_check.setChecked(True)
    window.query_input.setEditText("album HAVING rating=5 SUBQUERY HAVING rating=5")
    window.type_combo.setCurrentIndex(window.type_combo.findData("image"))
    window.year_combo.setEditText("2025")
    window.month_combo.setCurrentIndex(7)
    window.day_combo.setCurrentIndex(14)

    window.perform_search()

    # Baloo looks for the rating of each HAVING too.
    assert [call["query"] for call in calls] == ["(album) rating=5", "rating=5"]
    assert calls[1]["directory"] == str(folder) and calls[1]["type"] == "image"
    assert not any(key in calls[0] for key in ("year", "month", "day"))
    assert (calls[1]["year"], calls[1]["month"], calls[1]["day"]) == (2025, 7, 14)
    assert window.results_table.rowCount() == 1
    assert window.results_table.item(0, 1).text() == str(image)


def test_gui_combines_multiple_subqueries_with_operator_precedence(window, tmp_path, monkeypatch):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    folder = tmp_path / "folder"
    folder.mkdir()
    files = [folder / f"{number}.jpg" for number in (1, 2, 3)]
    for path in files:
        path.touch()
    calls = []

    def execute_query(self, options):
        calls.append(dict(options))
        if options["type"] == "folder":
            return [{"id": "10", "path": str(folder)}]
        ids = {"first": [1, 2], "second": [2, 3], "third": [3]}[options["query"]]
        return [{"id": str(number), "path": str(files[number - 1])}
                for number in ids]

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute_query)
    monkeypatch.setattr(gui, "HAVE_BALOO_TOOLS", False)
    monkeypatch.setattr(gui.SearchWorker, "start", lambda self: self.run())
    window.hide_icons_check.setChecked(True)
    window.query_input.setEditText("album SUBQUERY first")
    window.subquery_active_check.setChecked(True)
    window.subquery_input.setEditText("second")
    window.subquery_operator_combo.setCurrentIndex(
        window.subquery_operator_combo.findData("OR EXCLUSIVE"))
    third = window._add_subquery_row()
    third.query_input.setEditText("third")
    third.operator_combo.setCurrentIndex(third.operator_combo.findData("AND NOT"))
    window.type_combo.setCurrentIndex(window.type_combo.findData("image"))

    window.perform_search()

    assert [call["query"] for call in calls] == ["album", "first", "second", "third"]
    assert window.results_table.rowCount() == 1
    assert window.results_table.item(0, 1).text() == str(files[0])


def test_search_worker_displays_errors(window, monkeypatch):
    class BrokenSearcher:
        def __init__(self, alias_index=None, **_kwargs):
            self.alias_index = alias_index

        def search(self, *args):
            raise ValueError("invalid HAVING")

    monkeypatch.setattr(gui, "BagheeraSearcher", BrokenSearcher)
    monkeypatch.setattr(gui.SearchWorker, "start", lambda self: self.run())
    window.query_input.setEditText("album HAVING bad")
    window.perform_search()
    assert "invalid HAVING" in window.status_label.text()


def test_search_and_pagination_work_after_a_finished_search(window, monkeypatch):
    """The finished worker is deleted; later searches must not touch it."""
    from PySide6.QtCore import QCoreApplication, QEvent

    queries = []

    class FakeSearcher:
        def __init__(self, **kwargs):
            pass

        def search(self, query, main_opts, other_opts):
            queries.append(main_opts.get("offset"))
            return [{"path": f"/nonexistent/{i}.jpg"} for i in range(2)]

    monkeypatch.setattr(gui, "HAVE_SEARCH_LIB", True)
    monkeypatch.setattr(gui, "HAVE_BALOO_TOOLS", False)
    monkeypatch.setattr(gui, "BagheeraSearcher", FakeSearcher, raising=False)
    monkeypatch.setattr(gui, "load_alias_index", lambda: {}, raising=False)
    window.hide_icons_check.setChecked(True)
    window.limit_spin.setValue(2)

    def run_until_deleted():
        worker = window.worker
        assert worker is not None
        assert worker.wait(5000)
        for _ in range(3):
            QCoreApplication.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    window.query_input.setEditText("cat")
    window.perform_search()
    run_until_deleted()
    assert window.btn_next_page.isEnabled()

    window._go_to_next_page()
    run_until_deleted()
    window.perform_search()
    run_until_deleted()

    assert queries == [0, 2, 2]


# --- Thumbnails ---

RED = "#ff0000"


def _images(folder, count):
    from PySide6.QtGui import QColor, QImage

    image = QImage(8, 8, QImage.Format_RGB32)
    image.fill(QColor(RED))
    paths = []
    for number in range(count):
        path = folder / f"{number:04d}.png"
        assert image.save(str(path))
        paths.append(str(path))
    return paths


def _wait_for_thumbnails(window):
    assert window._thumb_pool.waitForDone(5000)
    QApplication.processEvents()


def _shows_thumbnail(table, row):
    image = table.item(row, 0).icon().pixmap(table.iconSize()).toImage()
    return not image.isNull() and image.pixelColor(4, 4).name() == RED


def test_a_cancelled_search_worker_stops_the_search(window, monkeypatch):
    """A search with SUBQUERY searches every folder before its first
    result: the worker stopped only after all of them."""
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    queries = []

    def execute_query(self, options):
        queries.append(options["query"])
        if options.get("type") == "folder":
            return [{"id": str(number), "path": f"/folder{number}"} for number in (1, 2, 3)]
        worker.cancel()
        return [{"id": "a" + options["directory"][-1], "path": options["directory"] + "/a.jpg"}]

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute_query)
    monkeypatch.setattr(gui, "HAVE_SEARCH_LIB", True)
    monkeypatch.setattr(gui, "HAVE_BALOO_TOOLS", False)
    monkeypatch.setattr(gui, "load_alias_index", lambda: None, raising=False)
    monkeypatch.setattr(gui, "entity_loaders", lambda aliases: (None, None), raising=False)
    options = {"having": None, "subqueries": [("AND", "a", None)]}
    worker = gui.SearchWorker("main", {}, options)
    found = []
    worker.results_found.connect(found.append)
    worker.run()
    assert queries == ["main", "a"]
    assert found == []
    # The window keeps its options for the next pages.
    assert options == {"having": None, "subqueries": [("AND", "a", None)]}


def test_search_worker_shows_the_results_without_decoding_thumbnails(
        window, monkeypatch, tmp_path):
    paths = _images(tmp_path, 3)

    class FakeSearcher:
        def __init__(self, **kwargs):
            pass

        def search(self, *args):
            return [{"path": path} for path in paths]

    def no_decoding(*args):
        raise AssertionError("thumbnail decoded before showing the results")

    monkeypatch.setattr(gui, "HAVE_SEARCH_LIB", True)
    monkeypatch.setattr(gui, "HAVE_BALOO_TOOLS", False)
    monkeypatch.setattr(gui, "BagheeraSearcher", FakeSearcher, raising=False)
    monkeypatch.setattr(gui, "load_alias_index", lambda: {}, raising=False)
    monkeypatch.setattr(gui, "load_thumbnail", no_decoding)
    worker = gui.SearchWorker("", {}, {})
    found = []
    worker.results_found.connect(found.append)
    worker.run()
    assert found == [[{"path": path} for path in paths]]


def test_only_the_thumbnails_of_the_rows_on_screen_are_loaded(window, tmp_path):
    paths = _images(tmp_path, 300)
    window.resize(800, 600)
    window.show()
    window._display_results([{"path": path, "type": "Image"} for path in paths])
    table = window.results_table
    window._load_visible_thumbnails()
    _wait_for_thumbnails(window)

    on_screen = table.rowAt(table.viewport().height() - 1) + 1
    assert 0 < on_screen < 100
    assert all(_shows_thumbnail(table, row) for row in range(on_screen))
    # One screen more is ready for scrolling; the rest is not loaded.
    assert len(window._thumb_loaded) <= 2 * on_screen + 1
    assert not _shows_thumbnail(table, table.rowCount() - 1)

    table.scrollToBottom()
    window._load_visible_thumbnails()
    _wait_for_thumbnails(window)
    assert _shows_thumbnail(table, table.rowCount() - 1)


def test_thumbnails_of_older_results_are_discarded(window, tmp_path):
    from PySide6.QtGui import QColor, QImage

    path = _images(tmp_path, 1)[0]
    window._display_results([{"path": path, "type": "Image"}])
    older = window._thumb_generation
    window._display_results([{"path": path, "type": "Image"}])
    image = QImage(24, 24, QImage.Format_RGB32)
    image.fill(QColor(RED))

    window._on_thumbnail_loaded(older, path, image)
    assert not _shows_thumbnail(window.results_table, 0)
    window._on_thumbnail_loaded(window._thumb_generation, path, image)
    assert _shows_thumbnail(window.results_table, 0)


def test_hidden_icons_load_no_thumbnails_until_shown(window, tmp_path):
    paths = _images(tmp_path, 5)
    window.show()
    window.hide_icons_check.setChecked(True)
    window._display_results([{"path": path, "type": "Image"} for path in paths])
    window._load_visible_thumbnails()
    _wait_for_thumbnails(window)
    assert not window._thumb_loaded

    window.hide_icons_check.setChecked(False)
    window._load_visible_thumbnails()
    _wait_for_thumbnails(window)
    assert window._thumb_loaded == set(paths)


def test_choosing_an_order_shows_it_over_the_sorted_column(window, searches):
    paths = ["/b.jpg", "/a.jpg", "/c.jpg"]

    def shown():
        return [window.results_table.item(row, 1).text() for row in range(3)]

    window.results_table.sortByColumn(1, gui.Qt.AscendingOrder)
    window._display_results([{"path": path} for path in paths])
    assert shown() == sorted(paths)

    window.offset_spin.setValue(100)
    window.sort_combo.setCurrentIndex(window.sort_combo.findData("size"))
    assert window.offset_spin.value() == 0
    window._display_results([{"path": path} for path in paths])
    assert shown() == paths

    window.query_input.setEditText("word")
    window.perform_search()
    assert searches[0][1]["sort"] == "size"


class _StuckWorker(QThread):
    """A search that only ends when it is canceled, after a while."""

    def __init__(self, seconds=0.2):
        super().__init__()
        self.seconds = seconds
        self.canceled = threading.Event()

    def run(self):
        self.canceled.wait(10)
        time.sleep(self.seconds)

    def cancel(self):
        self.canceled.set()


def test_closing_waits_for_the_searches_canceled_before(window):
    """Destroying their running threads aborted the process."""
    worker = _StuckWorker()
    worker.start()
    window._cancelled_workers.add(worker)
    window.close()
    assert worker.isFinished()
    assert not gui._unfinished_workers


def test_leaving_with_a_search_stuck_does_not_wait_for_it(window, monkeypatch):
    worker = _StuckWorker(seconds=1)
    worker.start()
    window._cancelled_workers.add(worker)
    monkeypatch.setattr(gui, "QDeadlineTimer", lambda _ms: QDeadlineTimer(10))
    monkeypatch.setattr(gui, "_unfinished_workers", set())
    monkeypatch.setattr(gui.os, "_exit", Mock(side_effect=SystemExit("forced")))
    window.close()
    with pytest.raises(SystemExit, match="forced"):
        gui.leave_application(0)
    window._cancelled_workers.clear()
    assert worker.wait(5000)
    with pytest.raises(SystemExit) as left:
        gui.leave_application(3)
    assert left.value.code == 3


def test_a_failed_export_is_told_to_the_user(window, tmp_path, monkeypatch):
    warning = Mock()
    monkeypatch.setattr(gui.QMessageBox, "warning", warning)
    monkeypatch.setattr(
        gui.QFileDialog, "getSaveFileName",
        lambda *_args: (str(tmp_path / "missing" / "a.csv"), ""))
    window.results_table.setRowCount(1)
    window._export_to_csv()
    warning.assert_called_once()
    window.results_table.setRowCount(0)


def test_the_folder_is_opened_without_dolphin(window, tmp_path, monkeypatch):
    path = tmp_path / "a.txt"
    path.touch()
    opened = []
    monkeypatch.setattr(gui.QDesktopServices, "openUrl", opened.append)
    for started in (True, False):
        process = Mock()
        process.startDetached.return_value = (started, 1)
        monkeypatch.setattr(gui, "QProcess", process)
        window._open_location(str(path))
        process.startDetached.assert_called_once_with(
            "dolphin", ["--select", str(path)])
        assert [url.toLocalFile() for url in opened] == (
            [] if started else [str(tmp_path)])


def test_menu_button_has_export_help_and_about(window, monkeypatch):
    shown, about = [], []
    monkeypatch.setattr(gui, "show_manual", lambda *args: shown.append(args[1]))
    monkeypatch.setattr(gui.QMessageBox, "about",
                        lambda parent, title, text: about.append(text))
    actions = [action for action in window.btn_menu.menu().actions()
               if not action.isSeparator()]
    assert actions[0] is window.export_action
    assert not window.export_action.isEnabled()
    assert window.handbook_action in window.actions()
    assert window.handbook_action.shortcut().toString() == "F1"
    for action in actions[1:]:
        action.trigger()
    assert shown == [gui.SEARCH]
    assert "Bagheera Search" in about[0]
    assert "A search tool for files indexed by Baloo" in about[0]


def test_only_the_results_grow_with_the_window(window):
    from PySide6.QtWidgets import QGroupBox
    window.show()
    heights = []
    for height in (500, 900):
        window.resize(1000, height)
        QApplication.processEvents()
        heights.append(([group.height() for group in window.findChildren(QGroupBox)],
                        window.results_table.height()))
    (groups_small, table_small), (groups_big, table_big) = heights
    assert groups_small == groups_big
    assert table_big - table_small >= 350
