from copy import deepcopy
from concurrent.futures import Future
from threading import Event
from types import MethodType, SimpleNamespace
import sys

import pytest
from PySide6.QtWidgets import QApplication, QComboBox, QPushButton

from bagheeraview.core import app as app_module


def test_initial_file_path_accepts_file_manager_urls(tmp_path):
    image = tmp_path / "imagen 日本 #1.jpg"
    image.touch()

    assert app_module._initial_file_path([str(image)]) == str(image)
    assert app_module._initial_file_path([image.as_uri()]) == str(image)
    assert app_module._initial_file_path([f"file:/{image}"]) == str(image)
    assert app_module._initial_file_path(["search:/example"]) is None


def test_direct_viewer_receives_preloaded_image_from_file_url(tmp_path, monkeypatch):
    image = tmp_path / "imagen 日本 #1.jpg"
    image.touch()
    future = Future()
    calls = {}

    class Viewer:
        def __init__(self, _cache, paths, index, **kwargs):
            calls["paths"] = paths
            calls["index"] = index
            calls["future"] = kwargs["initial_image_future"]
            self.destroyed = SimpleNamespace(connect=lambda _slot: None)

        def show(self):
            calls["shown"] = True

    monkeypatch.setattr(app_module, "ImageViewer", Viewer)
    window = SimpleNamespace(
        _initial_image=(str(image), future), cache=object(), viewers=[],
        add_to_history=lambda _term: None,
        _record_search_navigation=lambda _term: None,
        update_search_input=lambda: None,
        _show_search_term=lambda term: calls.update(shown_term=term),
        _setup_viewer_sync=lambda _viewer: None,
        hide=lambda: None,
        start_scan=lambda paths, **_kwargs: calls.update(scan=paths),
    )
    app_module.MainWindow.handle_initial_args(window, [image.as_uri()])

    assert calls["paths"] == [str(image)]
    assert calls["index"] == 0
    assert calls["future"] is future
    assert calls["shown"]
    assert calls["scan"] == [str(image), str(tmp_path)]
    assert calls["shown_term"] == f"file:/{tmp_path}"


def test_startup_begins_decoding_before_main_window(tmp_path, monkeypatch):
    image = tmp_path / "image.jpg"
    image.touch()
    started, release = Event(), Event()
    decoded = object()

    def read_image(path):
        assert path == str(image)
        started.set()
        if not release.wait(5):
            raise TimeoutError("main window did not start")
        return decoded

    class Application:
        def __init__(self, _args):
            pass

        def setApplicationName(self, _name):
            pass

        def setDesktopFileName(self, _name):
            pass

        def setOrganizationName(self, _name):
            pass

        def setOrganizationDomain(self, _name):
            pass

        def setWindowIcon(self, _icon):
            pass

        def exec(self):
            return 0

    def main_window(_cache, _args, _pool, _duplicates, **kwargs):
        try:
            assert started.wait(5)
        finally:
            release.set()
        path, future = kwargs["initial_image"]
        assert path == str(image)
        assert future.result(timeout=5) is decoded
        return SimpleNamespace(maps_tab=object())

    monkeypatch.setattr(sys, "argv", ["bagheeraview", image.as_uri()])
    monkeypatch.setattr(app_module, "QApplication", Application)
    monkeypatch.setattr(app_module, "read_image", read_image)
    monkeypatch.setattr(app_module, "HAVE_IMAGEHASH", False)
    monkeypatch.setattr(app_module, "ThreadPoolManager", lambda: object())
    monkeypatch.setattr(app_module, "ThumbnailCache", lambda: object())
    monkeypatch.setattr(app_module, "MainWindow", main_window)

    with pytest.raises(SystemExit) as exc:
        app_module.main()
    assert exc.value.code == 0


@pytest.fixture
def navigation():
    app = QApplication.instance() or QApplication([])
    window = SimpleNamespace(
        history=[], full_history=[], _navigation_history=[], _navigation_index=-1,
        _navigation_states=[], _leaving_navigation_state=None,
        _pending_include_tags=set(), _pending_exclude_tags=set(),
        _pending_excluded_extensions=set(),
        view_mode_combo=QComboBox(), sort_combo=QComboBox(),
        proxy_model=SimpleNamespace(
            include_tags=set(), exclude_tags=set(), name_filter="",
            excluded_extensions=set(), match_mode="AND"),
        btn_search_previous=QPushButton(), btn_search_next=QPushButton(),
        btn_search_refresh=QPushButton(), search_input=QComboBox(),
        status_lbl=SimpleNamespace(setText=lambda *args: None),
        progress_bar=SimpleNamespace(setRange=lambda *args: None, show=lambda: None),
        btn_load_all=SimpleNamespace(hide=lambda: None),
        btn_load_more=SimpleNamespace(hide=lambda: None),
        btn_cancel_duplicates=SimpleNamespace(hide=lambda: None),
        is_xcb=True, is_wayland=False,
        save_config=lambda: None, save_full_history=lambda: None,
        get_selected_paths=lambda: ["selected"],
    )
    window.search_input.setEditable(True)
    for text, data in (("Flat", "flat"), ("Folder", "folder")):
        window.view_mode_combo.addItem(text, data)
    for text, data in (("Name", "name_asc"), ("Date", "date_desc")):
        window.sort_combo.addItem(text, data)
    window.scans = []
    window.mode_changes = []
    window.on_view_mode_changed = lambda index, rescan=True: \
        window.mode_changes.append((index, rescan))
    window.start_scan = lambda paths, **kwargs: window.scans.append((paths, kwargs))
    for name in (
            "add_to_history", "update_search_input", "_show_search_term",
            "_update_search_navigation_buttons", "_record_search_navigation",
            "_navigate_search", "process_term", "refresh_content",
            "hard_refresh_content", "_store_navigation_state",
            "_capture_navigation_state", "_remember_navigation_state",
            "_restore_navigation_state", "_clear_pending_filters",
            "_set_view_mode", "_set_sort_mode", "_set_flat_for_new_path"):
        setattr(window, name, MethodType(getattr(app_module.MainWindow, name), window))
    window.btn_search_previous.clicked.connect(lambda: window._navigate_search(-1))
    window.btn_search_next.clicked.connect(lambda: window._navigate_search(1))
    window.btn_search_refresh.clicked.connect(window.refresh_content)
    window._update_search_navigation_buttons()
    yield window
    app.processEvents()


def _combo_items(window):
    return [window.search_input.itemData(i) for i in range(window.search_input.count())]


def test_navigation_preserves_recent_history_and_nonconsecutive_duplicates(navigation):
    window = navigation
    assert not window.btn_search_previous.isEnabled()
    assert not window.btn_search_next.isEnabled()
    assert not window.btn_search_refresh.isEnabled()

    for term in ("search:/a", "search:/a", "search:/b", "search:/a"):
        window.process_term(term)
    assert window._navigation_history == ["search:/a", "search:/b", "search:/a"]
    history = list(window.history)
    full_history = deepcopy(window.full_history)
    items = _combo_items(window)

    window.btn_search_previous.click()
    assert window.scans[-1][0] == ["b"]
    assert window.search_input.currentText() == "b"
    window.btn_search_previous.click()
    assert window.scans[-1][0] == ["a"]
    assert not window.btn_search_previous.isEnabled()
    window.btn_search_next.click()
    assert window.scans[-1][0] == ["b"]
    assert window.history == history
    assert window.full_history == full_history
    assert _combo_items(window) == items

    window.search_input.setEditText("unexecuted edit")
    window.btn_search_refresh.click()
    assert window.scans[-1] == (
        ["b"], {"select_paths": ["selected"], "allow_directory_navigation": False})
    assert window.search_input.currentText() == "b"
    assert window._navigation_history == ["search:/a", "search:/b", "search:/a"]
    assert window.history == history
    assert window.full_history == full_history
    assert _combo_items(window) == items


def test_new_search_after_back_discards_forward_entries(navigation):
    window = navigation
    for term in ("search:/a", "search:/b", "search:/c"):
        window.process_term(term)
    window.btn_search_previous.click()
    window.process_term("search:/d")
    assert window._navigation_history == ["search:/a", "search:/b", "search:/d"]
    assert not window.btn_search_next.isEnabled()
    window.btn_search_previous.click()
    assert window.scans[-1][0] == ["b"]


def test_navigation_reaches_entries_evicted_from_combo(navigation):
    window = navigation
    for index in range(26):
        window.process_term(f"search:/{index}")
    assert "search:/0" not in window.history
    for _ in range(25):
        window.btn_search_previous.click()
    assert window.search_input.currentText() == "0"
    assert window.search_input.currentIndex() == -1
    assert window.scans[-1][0] == ["0"]
    assert len(window.history) == 25


def test_missing_layout_does_not_move_navigation_cursor(navigation, monkeypatch, tmp_path):
    window = navigation
    monkeypatch.setattr(app_module, "LAYOUTS_DIR", str(tmp_path))
    monkeypatch.setattr(app_module.QMessageBox, "critical", lambda *args: None)
    window._navigation_history = ["layout:/Missing", "search:/current"]
    window._navigation_index = 1
    window._update_search_navigation_buttons()
    window.btn_search_previous.click()
    assert window._navigation_index == 1
    assert window.btn_search_previous.isEnabled()
    assert not window.btn_search_next.isEnabled()


def test_file_navigation_entry_is_its_directory(navigation, tmp_path):
    window = navigation
    path = tmp_path / "image.jpg"
    path.touch()
    term = f"file:/{path}"
    window.history = [term]
    window._record_search_navigation(term)
    window.update_search_input()
    window.search_input.setEditText("unexecuted edit")
    window.btn_search_refresh.click()
    assert window.scans == [([str(tmp_path)], {
        "select_paths": ["selected"], "allow_directory_navigation": True})]
    assert window.search_input.currentText() == str(tmp_path)
    assert window.history == [term]
    assert window._navigation_history == [f"file:/{tmp_path}"]


def test_hard_refresh_uses_navigated_directory(navigation, tmp_path):
    window = navigation
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    invalidated = []
    window.cache = SimpleNamespace(invalidate_directory_cache=invalidated.append)
    window.process_term(f"file:/{first}")
    window.process_term(f"file:/{second}")
    window.btn_search_previous.click()
    window.hard_refresh_content()
    assert invalidated == [str(first)]
    assert window.scans[-1][0] == [str(first)]
    assert window.history == [f"file:/{second}", f"file:/{first}"]


def _set_filters(window, include=(), exclude=(), name="", extensions=(),
                 mode="AND"):
    proxy = window.proxy_model
    proxy.include_tags = set(include)
    proxy.exclude_tags = set(exclude)
    proxy.name_filter = name
    proxy.excluded_extensions = set(extensions)
    proxy.match_mode = mode


def test_navigation_restores_grouping_sort_and_filters(navigation):
    window = navigation
    window.process_term("search:/first")
    window.view_mode_combo.setCurrentIndex(1)
    window.sort_combo.setCurrentIndex(1)
    _set_filters(window, include={"a"}, exclude={"b"}, name="cat",
                 extensions={".png"}, mode="OR")
    window.process_term("search:/second")
    window.view_mode_combo.setCurrentIndex(0)
    window.sort_combo.setCurrentIndex(0)
    _set_filters(window)

    window.btn_search_previous.click()
    assert window.scans[-1][0] == ["first"]
    assert window.view_mode_combo.currentData() == "folder"
    assert window.sort_combo.currentData() == "date_desc"
    assert window.mode_changes[-1] == (1, False)
    proxy = window.proxy_model
    assert proxy.include_tags == {"a"}
    assert proxy.exclude_tags == {"b"}
    assert proxy.name_filter == "cat"
    assert proxy.excluded_extensions == {".png"}
    assert proxy.match_mode == "OR"
    assert window._pending_include_tags == {"a"}
    assert window._pending_excluded_extensions == {".png"}

    # Changes made while on an entry are kept when leaving it.
    window.sort_combo.setCurrentIndex(0)
    window.btn_search_next.click()
    assert window.scans[-1][0] == ["second"]
    assert window.view_mode_combo.currentData() == "flat"
    assert window.sort_combo.currentData() == "name_asc"
    assert proxy.include_tags == set()
    assert proxy.excluded_extensions == set()
    window.btn_search_previous.click()
    assert window.view_mode_combo.currentData() == "folder"
    assert window.sort_combo.currentData() == "name_asc"


def test_new_search_keeps_state_of_entry_left(navigation):
    window = navigation
    window.process_term("search:/first")
    window.view_mode_combo.setCurrentIndex(1)
    window._pending_include_tags = {"stale"}
    # A new search may change the grouping before it is recorded.
    window._remember_navigation_state()
    window.view_mode_combo.setCurrentIndex(0)
    window.process_term("search:/second")
    assert window._pending_include_tags == set()
    assert window._navigation_states[0]["group"] == "folder"
    window.btn_search_previous.click()
    assert window.view_mode_combo.currentData() == "folder"


@pytest.fixture
def direct_path_window(navigation):
    window = navigation
    window.view_mode_combo = QComboBox()
    window.view_mode_combo.addItem("Flat", "flat")
    window.view_mode_combo.addItem("Folder", "folder")
    window.view_mode_combo.setCurrentIndex(1)
    window.mode_changes = []
    window.on_view_mode_changed = lambda index, rescan=True: \
        window.mode_changes.append((index, rescan))
    window.view_mode_combo.currentIndexChanged.connect(
        lambda index: window.on_view_mode_changed(index))
    window._set_flat_for_new_path = MethodType(
        app_module.MainWindow._set_flat_for_new_path, window)
    return window


@pytest.mark.parametrize("kind", ["directory", "image"])
def test_search_bar_direct_path_starts_flat(direct_path_window, tmp_path, monkeypatch, kind):
    window = direct_path_window
    path = tmp_path
    if kind == "image":
        path = tmp_path / "image.jpg"
        path.touch()
        class Viewer:
            def __init__(self, *_args, **_kwargs):
                self.destroyed = SimpleNamespace(connect=lambda _slot: None)

            def show(self):
                pass

        monkeypatch.setattr(app_module, "ImageViewer", Viewer)
        window.cache = object()
        window.viewers = []
        window._set_thumbnail_model = lambda: None
        window._setup_viewer_sync = lambda _viewer: None
    window.search_input.setEditText(str(path))

    app_module.MainWindow.on_search_triggered(window)

    assert window.view_mode_combo.currentData() == "flat"
    assert window.mode_changes == [(0, False)]
    assert len(window.scans) == 1
    assert window.scans[0][0] == [str(tmp_path)]


def test_search_bar_query_keeps_grouping(direct_path_window):
    window = direct_path_window
    window.search_input.setEditText("tags=landscape")
    app_module.MainWindow.on_search_triggered(window)
    assert window.view_mode_combo.currentData() == "folder"
    assert window.mode_changes == []


def test_new_path_updates_view_without_rescanning_previous_directory(
        direct_path_window):
    window = direct_path_window
    window.view_mode_combo.currentIndexChanged.disconnect()
    window.on_view_mode_changed = MethodType(
        app_module.MainWindow.on_view_mode_changed, window)
    window.view_mode_combo.currentIndexChanged.connect(
        lambda index: window.on_view_mode_changed(index))
    window.proxy_model = SimpleNamespace(collapsed_groups=set())
    window._apply_group_mode = MethodType(
        app_module.MainWindow._apply_group_mode, window)
    window._group_info_cache = {}
    window._tag_group_cache = {}
    window.thumbnail_view = SimpleNamespace(
        setUniformItemSizes=lambda _value: None, setGridSize=lambda _size: None)
    window.delegate = SimpleNamespace(sizeHint=lambda *_args: None)
    window._directory_navigation_source_root = "/previous"
    window._directory_navigation_root = None
    window.rebuild_view = lambda **_kwargs: None
    window._update_section_scrubber_visibility = lambda: None
    window.setFocus = lambda: None

    window._set_flat_for_new_path()

    assert not window.proxy_model.group_by_folder
    assert not window.proxy_model.group_by_day
    assert window.scans == []


@pytest.fixture
def viewers(direct_path_window, monkeypatch):
    window = direct_path_window
    opened = []

    class Viewer:
        def __init__(self, _cache, paths, index, **_kwargs):
            opened.append((paths, index))
            self.destroyed = SimpleNamespace(connect=lambda _slot: None)

        def show(self):
            pass

    monkeypatch.setattr(app_module, "ImageViewer", Viewer)
    window.cache = object()
    window.viewers = []
    window._set_thumbnail_model = lambda: None
    window._setup_viewer_sync = lambda _viewer: None
    return opened


def test_select_image_loads_its_folder_and_opens_the_image(
        direct_path_window, viewers, tmp_path, monkeypatch):
    window = direct_path_window
    image = tmp_path / "image.jpg"
    image.touch()
    selected = str(image)

    class Dialog:
        def __init__(self, _parent):
            pass

        def setWindowTitle(self, _title):
            pass

        def setDirectory(self, _directory):
            pass

        def setFileMode(self, _mode):
            pass

        def setNameFilters(self, _filters):
            pass

        def exec(self):
            return True

        def selectedFiles(self):
            return [selected]

    monkeypatch.setattr(app_module, "QFileDialog", Dialog)
    Dialog.ExistingFile = 0
    window.scanner = None
    app_module.MainWindow.select_directory(window)

    assert window.view_mode_combo.currentData() == "flat"
    assert window.mode_changes == [(0, False)]
    assert window.history == [f"file:/{selected}"]
    assert window._navigation_history == [f"file:/{tmp_path}"]
    assert window.search_input.currentText() == str(tmp_path)
    assert viewers == [([selected], 0)]
    assert [scan[0] for scan in window.scans] == [[str(tmp_path)]]


def test_history_file_behaves_like_selecting_it(
        direct_path_window, viewers, tmp_path):
    window = direct_path_window
    other = tmp_path / "other"
    other.mkdir()
    image = tmp_path / "image.jpg"
    image.touch()
    window.process_term("search:/cats")
    window.process_term(f"file:/{other}")
    window.process_term(f"file:/{image}")

    assert window.history[0] == f"file:/{image}"
    assert window._navigation_history == [
        "search:/cats", f"file:/{other}", f"file:/{tmp_path}"]
    assert window.search_input.currentText() == str(tmp_path)
    assert viewers == [([str(image)], 0)]

    # Navigation returns to the folder only, without reopening the image.
    window.btn_search_previous.click()
    window.btn_search_next.click()
    assert window.scans[-1][0] == [str(tmp_path)]
    assert len(viewers) == 1


@pytest.mark.parametrize("kind", ["directory", "image", "search", "layout"])
def test_new_searches_switch_folders_to_flat(direct_path_window, viewers,
                                             tmp_path, monkeypatch, kind):
    window = direct_path_window
    image = tmp_path / "image.jpg"
    image.touch()
    (tmp_path / "example.layout").touch()
    monkeypatch.setattr(app_module, "LAYOUTS_DIR", str(tmp_path))
    window.restore_layout = lambda _path: None
    term = {"directory": f"file:/{tmp_path}", "image": f"file:/{image}",
            "search": "search:/cats", "layout": "layout:/example"}[kind]

    window.process_term(term)

    is_folder = kind in ("directory", "image")
    assert window.view_mode_combo.currentData() == (
        "flat" if is_folder else "folder")
    assert window.mode_changes == ([(0, False)] if is_folder else [])


def test_reopening_last_search_or_grouped_bookmark_keeps_grouping(
        direct_path_window, tmp_path):
    window = direct_path_window
    window.process_term(f"file:/{tmp_path}", flat_for_folder=False)
    assert window.view_mode_combo.currentData() == "folder"
    assert window.mode_changes == []


@pytest.mark.parametrize("kind", ["directory", "search", "layout"])
def test_initial_argument_terms(direct_path_window, tmp_path, kind):
    window = direct_path_window
    terms = []
    window.process_term = terms.append
    path = {"directory": str(tmp_path), "search": "search:/cats",
            "layout": "layout:/example"}[kind]

    app_module.MainWindow.handle_initial_args(window, [path])

    assert terms == [f"file:/{path}" if kind == "directory" else path]
