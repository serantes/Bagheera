"""The errors of the window of Bagheera Search found in the audit 7."""
import json
import subprocess
import sys
import time

import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from bagheeragui.gui import app as gui
from bagheeragui.gui import main as gui_main


@pytest.fixture
def make_window(monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(gui, "save_app_config", lambda config: None)
    windows = []

    def make(config=None):
        monkeypatch.setattr(gui, "load_app_config", lambda: config or {})
        windows.append(gui.BagheeraSearchWindow())
        return windows[-1]

    yield make
    for window in windows:
        window.close()
    QApplication.processEvents()


@pytest.fixture
def searches(monkeypatch):
    """The searches made, which find 100 files and take 50 ms."""
    calls = []

    class Searcher:
        def __init__(self, **_indexes):
            pass

        def search(self, query, main_options, other_options):
            calls.append((query, main_options, other_options))
            time.sleep(0.05)
            if query != "nothing":
                yield from ({"path": f"/x/{query}{number}.jpg", "type": "Image"}
                            for number in range(100))

    monkeypatch.setattr(gui, "BagheeraSearcher", Searcher)
    monkeypatch.setattr(gui, "load_alias_index", lambda: None)
    monkeypatch.setattr(gui, "entity_loaders", lambda aliases: (None, None))
    return calls


@pytest.fixture
def warned(monkeypatch):
    messages = []
    monkeypatch.setattr(gui.QMessageBox, "warning",
                        lambda parent, title, message: messages.append(message))
    return messages


def _attend(milliseconds):
    loop = QEventLoop()
    QTimer.singleShot(milliseconds, loop.quit)
    loop.exec()


def _wait(window):
    end = time.monotonic() + 10
    while (window.worker or window._cancelled_workers) and time.monotonic() < end:
        _attend(5)
    _attend(5)


OLD_FILTERS = {"last_state": {
    "query": "old", "directory": "/old", "type": "audio", "year": "2020",
    "month_index": 2, "having": "rating>5", "subquery": "cat",
    "subquery_active": True, "limit": 30, "sort": "filename", "hide_icons": True,
    "extra_subqueries": [{"operator": "OR", "query": "dog", "having": ""}]}}


def test_a_search_of_another_application_has_no_old_filters(make_window, searches):
    window = make_window(OLD_FILTERS)
    window.open_search('artist:"Verne"')
    _wait(window)
    query, main, other = searches[0]
    assert query == 'artist:"Verne"'
    # What does not leave files out is kept.
    assert main == {"limit": 30, "offset": 0, "sort": "filename"}
    assert other["having"] is None and "subqueries" not in other
    assert window.hide_icons_check.isChecked()


def test_a_search_of_another_application_may_have_a_folder(make_window, searches):
    window = make_window(OLD_FILTERS)
    window.open_search("beach", "/photos")
    _wait(window)
    assert searches[0][1]["directory"] == "/photos"


@pytest.mark.parametrize("arguments, expected", [
    (["--query", "beach"], [("beach", None)]),
    (["--query", "beach", "--directory", "/x"], [("beach", "/x")]),
    ([], []),
])
def test_the_command_line_opens_the_search(monkeypatch, arguments, expected):
    opened = []

    class Window:
        def show(self):
            pass

        def open_search(self, query, directory):
            opened.append((query, directory))

    class Application:
        setWindowIcon = setApplicationName = setDesktopFileName = lambda *args: None

        def __init__(self, _arguments):
            pass

        def exec(self):
            _attend(5)

    monkeypatch.setattr(gui_main, "BagheeraSearchWindow", Window)
    monkeypatch.setattr(gui_main, "QApplication", Application)
    monkeypatch.setattr(gui_main, "leave_application", lambda status: None)
    monkeypatch.setattr(sys, "argv", ["bagheeragui", *arguments])
    gui_main.main()
    assert opened == expected


@pytest.mark.parametrize("change", [
    lambda window: window.dir_input.setEditText("/photos"),
    lambda window: window.type_combo.setCurrentIndex(1),
    lambda window: window.year_combo.setCurrentIndex(2),
    lambda window: window.month_combo.setCurrentIndex(2),
    lambda window: window.day_combo.setCurrentIndex(2),
])
def test_changing_a_filter_goes_back_to_the_first_page(make_window, change):
    window = make_window()
    window.year_combo.setCurrentIndex(1)
    window.month_combo.setCurrentIndex(1)
    window.offset_spin.setValue(300)
    change(window)
    assert window.offset_spin.value() == 0


def test_the_next_page_keeps_the_filters_and_the_offset(make_window, searches):
    window = make_window()
    window.open_search("beach", "/photos")
    window.type_combo.setCurrentIndex(1)
    _wait(window)
    window._go_to_next_page()
    _wait(window)
    assert searches[1][1] == {
        "directory": "/photos", "type": "image", "limit": 100, "offset": 100}


@pytest.mark.parametrize("text", [
    "photoGpsLongitude < -8", "Simon - Garfunkel", "AC/DC -live", "temperature -0",
    'title="--type"', "a--type",
])
def test_a_hyphen_is_not_an_option(text):
    assert gui.find_query_option(text) is None


@pytest.mark.parametrize("text, option", [
    ("beach --type image", "--type"), ("beach --sort=size", "--sort=size"),
    ("-d /photos beach", "-d"), ("beach --subquery cat", "--subquery"),
])
def test_an_option_of_the_command_line_is_found(text, option):
    assert gui.find_query_option(text) == option


def test_every_option_of_the_command_line_is_known():
    help_text = subprocess.run(
        [sys.executable, "-m", "bagheerasearch", "--help"], capture_output=True,
        text=True, check=True, env={"PYTHONPATH": ":".join(filter(None, sys.path)),
                                    "BAGHEERA_LANG": "en"}).stdout
    options = {word.strip(",") for line in help_text.partition("options:")[2].splitlines()
               for word in line.split()[:3] if word.startswith("-")}
    assert {"-d", "--directory", "--no-aliases", "--year"} <= options
    assert options - {"-0"} <= gui._COMMAND_OPTIONS


def test_clear_stops_the_search(make_window, searches):
    window = make_window()
    window.open_search("old")
    window._clear_filters()
    window.query_input.setEditText("new")
    window.perform_search()  # Not ignored: no search is going on.
    _wait(window)
    # The old one may end later: they are in different threads.
    assert {query for query, *_options in searches} == {"old", "new"}
    assert window.results_table.item(0, 1).text() == "/x/new0.jpg"

    window._clear_filters()
    assert window.results_table.rowCount() == 0


@pytest.mark.parametrize("stop, status", [
    ("_clear_filters", "Ready"), ("cancel_search", "Search Canceled")])
def test_results_on_their_way_are_not_shown(make_window, searches, stop, status):
    window = make_window()
    window.open_search("old")
    worker = window.worker
    assert worker.wait(5000)  # Its signals have not been attended yet.
    getattr(window, stop)()
    _wait(window)
    assert window.results_table.rowCount() == 0
    if stop == "_clear_filters":
        assert window.status_label.text() == status


@pytest.mark.parametrize("year", ["20x4", "99999", "0"])
def test_a_year_that_does_not_exist_is_told(make_window, searches, warned, year):
    window = make_window()
    window.year_combo.setEditText(year)
    window.perform_search()
    assert not searches
    assert warned and year in warned[0]


def test_the_date_is_searched(make_window, searches, warned):
    window = make_window()
    window.year_combo.setEditText(" 2024 ")
    window.month_combo.setCurrentIndex(2)
    window.day_combo.setCurrentIndex(29)
    window.perform_search()
    _wait(window)
    assert not warned
    assert searches[0][1] == {
        "limit": 100, "offset": 0, "year": 2024, "month": 2, "day": 29}


@pytest.mark.parametrize("year, shown", [("Cualquiera", "Any"), ("2020", "2020")])
def test_the_year_of_a_session_in_another_language(make_window, year, shown):
    window = make_window({"last_state": {"year": year}})
    assert window.year_combo.currentText() == shown
    assert window.month_combo.isEnabled() == (shown != "Any")


def test_the_status_explains_the_results(make_window, searches, monkeypatch):
    monkeypatch.setattr("bagheerasearch.tools.baloo_tools.is_indexed_path",
                        lambda path: path != "/missing")
    window = make_window()
    window.having_input.setEditText("tracknumbr!=1 AND width>1")
    window.query_input.setEditText("beach")
    window.perform_search()
    _wait(window)
    assert window.status_label.text() == (
        "Showing 1-100 results\nWarning: HAVING compares 'tracknumbr', which is not a property")

    window.open_search("nothing", "/missing")
    _wait(window)
    assert window.status_label.text() == (
        "No results found.\nWarning: The folder /missing is not in the Baloo index")

    window.open_search("nothing", "/photos")
    _wait(window)
    assert window.status_label.text() == "No results found."


def test_a_long_warning_does_not_make_the_window_wider(make_window):
    window = make_window()
    width = window.minimumSizeHint().width()
    window._on_search_warnings(["folder " * 300])
    assert window.minimumSizeHint().width() == width


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    path = tmp_path / "bagheeraguirc"
    monkeypatch.setattr(gui, "CONFIG_PATH", str(path))
    return path


@pytest.mark.parametrize("content", [
    b'{"last_state": {"que', b"[]", b"null", b'{"query_history": ["a\xf1o"]}',
    b'{"query_history": null}', b'{"query_history": [1, null]}',
    b'{"last_state": null}', b'{"last_state": {"limit": "100"}}',
    b'{"last_state": {"limit": 99999999999, "month_index": -1, "year": 2020}}',
    b'{"last_state": {"extra_subqueries": [1, {"query": 2}]}}',
])
def test_damaged_settings_do_not_keep_the_window_from_opening(
        config_file, make_window, content):
    config_file.write_bytes(content)
    config = gui.load_app_config()
    window = make_window(config)
    assert window.limit_spin.value() == 100
    # The next save replaces the file.
    assert config_file.with_name("bagheeraguirc.damaged").read_bytes() == content


def test_the_valid_part_of_damaged_settings_is_kept(config_file):
    config_file.write_text(json.dumps({
        "query_history": ["beach", None], "having_history": "x", "future": 1,
        "last_state": {"query": "cat", "limit": "100", "new": [1]}}))
    assert gui.load_app_config() == {
        "query_history": ["beach"], "having_history": [], "future": 1,
        "last_state": {"query": "cat", "new": [1]}}


def test_valid_settings_are_not_copied(config_file, make_window, monkeypatch):
    save = gui.save_app_config
    assert gui.load_app_config() == {}  # There is no file.
    window = make_window(OLD_FILTERS)
    monkeypatch.undo()
    monkeypatch.setattr(gui, "CONFIG_PATH", str(config_file))
    monkeypatch.setattr(gui, "CONFIG_DIR", str(config_file.parent))
    window._save_current_state()
    monkeypatch.setattr(gui, "save_app_config", save)
    assert gui.load_app_config() == window.config
    assert [file.name for file in config_file.parent.iterdir()] == ["bagheeraguirc"]


@pytest.mark.parametrize("names", [
    ["a.jpg", "b.jpg", "c.JPG", "a.png", "jpg", "a.mp3", "a.mkv"],
    ["a.txt", "CMakeLists.txt", "README.txt", "b.txt"],
    ["b.gz", "a.tar.gz", "c.gz", "Makefile", "folder", ".jpg", "a."],
])
def test_the_icons_are_those_of_the_type_of_each_file(names):
    mime_db = gui.QMimeDatabase()
    known = {}
    for name in names * 2:
        assert gui.type_icon_name(mime_db, f"/x.y/{name}", known) == mime_db.mimeTypeForFile(
            f"/x.y/{name}", gui.QMimeDatabase.MatchMode.MatchExtension).iconName(), name


def test_the_type_of_the_images_is_looked_for_once(make_window, monkeypatch):
    looked = []

    class MimeDatabase(gui.QMimeDatabase):
        def mimeTypeForFile(self, path, *mode):
            looked.append(path)
            return super().mimeTypeForFile(path, *mode)

    monkeypatch.setattr(gui, "QMimeDatabase", MimeDatabase)
    window = make_window()
    window._display_results([{"path": f"/x/{number}.jpg", "type": "Image"}
                             for number in range(500)])
    assert looked == ["/x/0.jpg"]
    assert window.results_table.item(499, 2).text() == "Image"
