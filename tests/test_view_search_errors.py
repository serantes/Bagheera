"""The view shows why a search could not be run."""

import importlib
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from bagheeraview.core import imagescanner
from bagheeraview.core.app import MainWindow
from bagheeraview.core.imagescanner import ImageScanner

search_module = importlib.import_module("bagheerasearch.core.search_lib.search")


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def scanner(monkeypatch):
    """A scanner stand-in searching a fake Baloo index with one image."""
    monkeypatch.setitem(imagescanner.APP_CONFIG, "search_engine", "Bagheera")
    monkeypatch.setattr(imagescanner, "HAVE_BAGHEERASEARCH_LIB", True)
    monkeypatch.setattr(imagescanner, "stored_alias_index", lambda: None)
    monkeypatch.setattr(search_module.BagheeraSearcher, "_load_baloo_wrapper",
                        lambda self, path: None)
    monkeypatch.setattr(search_module.BagheeraSearcher, "_execute_query",
                        lambda self, options: [{"id": "1", "path": "/photos/a.jpg"}])
    monkeypatch.setattr(search_module.BagheeraSearcher, "_get_item_info",
                        lambda self, item, file_id, needs: {"tags": ["ai"]})
    errors = []
    return SimpleNamespace(
        _parse_query=lambda query: ImageScanner._parse_query(None, query),
        _is_running=True, _seen_files=set(), all_files=[],
        _update_viewers=lambda: None,
        search_failed=SimpleNamespace(emit=errors.append), errors=errors)


@pytest.mark.parametrize("query, message", [
    ("type:Image NOT tags:Work", "Baloo has no NOT"),
    ("SUBQUERY type:Image AND NOT tags:Work", "Baloo has no NOT"),
    ("type:Image HAVING tags=AI OR", "Syntax error in HAVING"),
    ("type:Image HAVING (tags=AI", "Syntax error in HAVING"),
])
def test_the_scanner_reports_searches_that_cannot_run(scanner, query, message):
    ImageScanner._search(scanner, query)
    assert len(scanner.errors) == 1
    assert message in scanner.errors[0]
    assert scanner.all_files == []


@pytest.mark.parametrize("query", [
    "type:Image HAVING NOT tags=Work", "type:Image HAVING tags!=Work",
    "type:Image not", 'tags="NOT"',
])
def test_the_scanner_runs_valid_searches(scanner, query):
    ImageScanner._search(scanner, query)
    assert scanner.errors == []


def test_the_scanner_reports_argument_errors(scanner):
    ImageScanner._search(scanner, "main --day 3")
    assert scanner.errors and "--month" in scanner.errors[0]


def test_a_stopped_scanner_stops_its_search(scanner, monkeypatch):
    """A search with SUBQUERY searches every folder before its first
    result: the scanner stopped only after all of them."""
    queries = []

    def execute_query(self, options):
        queries.append(options["query"])
        if options.get("type") == "folder":
            return [{"id": str(number), "path": f"/photos{number}"} for number in (1, 2, 3)]
        scanner._is_running = False
        return [{"id": "a" + options["directory"][-1], "path": options["directory"] + "/a.jpg"}]

    monkeypatch.setattr(search_module.BagheeraSearcher, "_execute_query", execute_query)
    ImageScanner._search(scanner, "main SUBQUERY a")
    assert queries == ["main", "a"]
    assert scanner.all_files == [] and scanner.errors == []


def test_the_error_is_shown_on_screen(qapp):
    window = QWidget()
    try:
        MainWindow._on_search_failed(window, "Baloo has no NOT operator")
        boxes = window.findChildren(QMessageBox)
        assert len(boxes) == 1
        assert boxes[0].isVisible()
        assert "Baloo has no NOT operator" in boxes[0].text()
        assert window._search_error == "Baloo has no NOT operator"
    finally:
        for box in window.findChildren(QMessageBox):
            box.close()
        window.deleteLater()


@pytest.mark.parametrize("error", [None, "Baloo has no NOT operator"])
def test_the_status_bar_keeps_the_error(error):
    window = MagicMock()
    window._search_error = error
    window.rebuild_timer.isActive.return_value = False
    window.main_dock.isVisible.return_value = False
    MainWindow._on_scan_finished(window, 0)
    text = window.status_lbl.setText.call_args[0][0]
    color = window.progress_bar.setCustomColor.call_args[0][0].name()
    if error:
        assert error in text
        assert color == "#e74c3c"
    else:
        assert error is None and "0" in text
        assert color == "#2ecc71"
