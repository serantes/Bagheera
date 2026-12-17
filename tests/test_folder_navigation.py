import os
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QApplication

from bagheeraview.core import app as app_module
from bagheeraview.core.app import MainWindow, ThumbnailSortFilterProxyModel
from bagheeraview.core.constants import (
    APP_CONFIG, DATE_SORT_ROLE, ITEM_TYPE_ROLE, MTIME_ROLE, NAME_SORT_ROLE,
    PATH_ROLE,
)
from bagheeraview.core.imagescanner import ImageScanner


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def _append_item(model, item_type, path, name, mtime=0):
    item = QStandardItem(name)
    item.setData(item_type, ITEM_TYPE_ROLE)
    item.setData(path, PATH_ROLE)
    item.setData(mtime, MTIME_ROLE)
    model.appendRow(item)


def test_navigation_scanner_lists_immediate_directories_and_respects_hidden(
        tmp_path, monkeypatch):
    visible = tmp_path / "visible"
    hidden = tmp_path / ".hidden"
    visible.mkdir()
    hidden.mkdir()
    (tmp_path / "image.jpg").touch()
    (tmp_path / "document.txt").touch()
    (visible / "nested.jpg").touch()
    monkeypatch.setitem(APP_CONFIG, "scan_hidden_dirs", False)
    monkeypatch.delitem(APP_CONFIG, "show_hidden_dirs", raising=False)

    scanner = ImageScanner(None, [str(tmp_path)], directory_navigation=True)
    results = []
    scanner.directories_found.connect(
        lambda root, paths: results.append((root, paths)))

    scanner._scan_navigation_directory()

    assert results == [(str(tmp_path), [str(visible)])]
    assert scanner.all_files == [str(tmp_path / "image.jpg")]


def test_navigation_scanner_honors_show_hidden_dirs_alias(
        tmp_path, monkeypatch):
    hidden = tmp_path / ".hidden"
    hidden.mkdir()
    monkeypatch.setitem(APP_CONFIG, "scan_hidden_dirs", False)
    monkeypatch.setitem(APP_CONFIG, "show_hidden_dirs", True)

    scanner = ImageScanner(None, [str(tmp_path)], directory_navigation=True)
    results = []
    scanner.directories_found.connect(
        lambda root, paths: results.append(paths))

    scanner._scan_navigation_directory()

    assert results == [[str(hidden)]]


@pytest.mark.parametrize("scan_hidden_files", [False, True])
def test_recursive_scan_filters_hidden_files_and_directories(
        tmp_path, monkeypatch, scan_hidden_files):
    root = tmp_path / "photos"
    visible_dir = root / "visible"
    hidden_dir = root / ".hidden"
    visible_dir.mkdir(parents=True)
    hidden_dir.mkdir()
    visible_image = root / "image.jpg"
    hidden_image = root / ".hidden.jpg"
    nested_image = visible_dir / "nested.jpg"
    hidden_nested_image = hidden_dir / "nested.jpg"
    for path in (visible_image, hidden_image, nested_image,
                 hidden_nested_image):
        path.touch()

    monkeypatch.setitem(APP_CONFIG, "scan_hidden_dirs", False)
    monkeypatch.setitem(APP_CONFIG, "scan_hidden_files", scan_hidden_files)
    cache = SimpleNamespace(
        get_directory_cache=lambda _path: (0, []),
        set_directory_cache=Mock(),
    )
    scanner = ImageScanner(cache, [str(root)], scan_max_level=1)

    scanner._scan_directory(root, 0)

    expected_files = {str(visible_image), str(nested_image)}
    if scan_hidden_files:
        expected_files.add(str(hidden_image))
    assert set(scanner.all_files) == expected_files
    root_cache_call = next(
        call for call in cache.set_directory_cache.call_args_list
        if call.args[0] == str(root))
    cached_files = root_cache_call.args[2]
    assert set(cached_files) == {str(visible_image), str(hidden_image)}


@pytest.mark.parametrize("scan_hidden_files", [False, True])
def test_recursive_scan_filters_hidden_files_loaded_from_cache(
        tmp_path, monkeypatch, scan_hidden_files):
    root = tmp_path / "photos"
    root.mkdir()
    visible_image = root / "image.jpg"
    hidden_image = root / ".hidden.jpg"
    visible_image.touch()
    hidden_image.touch()
    cached_files = [str(visible_image), str(hidden_image)]
    cache = SimpleNamespace(
        get_directory_cache=lambda _path: (root.stat().st_mtime, cached_files),
        set_directory_cache=Mock(),
    )
    monkeypatch.setitem(APP_CONFIG, "scan_hidden_files", scan_hidden_files)
    scanner = ImageScanner(cache, [str(root)], scan_max_level=0)

    scanner._scan_directory(root, 0)

    expected_files = [str(visible_image)]
    if scan_hidden_files:
        expected_files.append(str(hidden_image))
    assert set(scanner.all_files) == set(expected_files)


def test_directories_ignore_filters_in_flat_and_are_hidden_when_grouped(app):
    source = QStandardItemModel()
    _append_item(source, "parent_directory", "/photos", "..")
    _append_item(source, "directory", "/photos/child", "child")
    _append_item(source, "thumbnail", "/photos/image.jpg", "image.jpg")

    proxy = ThumbnailSortFilterProxyModel()
    proxy.main_win = SimpleNamespace()
    proxy.setSourceModel(source)
    proxy.name_filter = "no-match"
    proxy._name_filter_active = True
    proxy.excluded_extensions = {".jpg"}
    proxy.include_tags = {"missing"}
    proxy._tag_filter_active = True

    proxy.invalidate()
    assert [proxy.index(row, 0).data(ITEM_TYPE_ROLE)
            for row in range(proxy.rowCount())] == [
                "parent_directory", "directory"]

    proxy.group_by_folder = True
    proxy.invalidate()
    assert proxy.rowCount() == 0


def _append_sorted_item(model, item_type, path, name, mtime, descending):
    """Append a row with the sort keys the main window gives it."""
    item = QStandardItem(name)
    item.setData(item_type, ITEM_TYPE_ROLE)
    item.setData(path, PATH_ROLE)
    item.setData(mtime, MTIME_ROLE)
    if item_type == "thumbnail":
        app_module._set_sort_keys(item, name, mtime)
    else:
        app_module._set_navigation_sort_keys(
            item, item_type, name, mtime, descending)
    model.appendRow(item)


@pytest.mark.parametrize("sort_order", [Qt.AscendingOrder, Qt.DescendingOrder])
@pytest.mark.parametrize(
    ("sort_role", "directories", "images"),
    [
        # By name the folder "a" comes before "z" and "a.jpg" before
        # "B.jpg" (case is ignored); by date it is the other way round.
        (NAME_SORT_ROLE, ["/photos/a", "/photos/z"],
         ["/photos/a.jpg", "/photos/B.jpg"]),
        (DATE_SORT_ROLE, ["/photos/z", "/photos/a"],
         ["/photos/B.jpg", "/photos/a.jpg"]),
    ],
)
def test_navigation_rows_stay_before_images_in_both_orders(
        app, sort_order, sort_role, directories, images):
    descending = sort_order == Qt.DescendingOrder
    source = QStandardItemModel()
    _append_sorted_item(source, "thumbnail", "/photos/a.jpg", "a.jpg", 30,
                        descending)
    _append_sorted_item(source, "directory", "/photos/z", "z", 10, descending)
    _append_sorted_item(source, "parent_directory", "/", "..", 0, descending)
    _append_sorted_item(source, "thumbnail", "/photos/B.jpg", "B.jpg", 5,
                        descending)
    _append_sorted_item(source, "directory", "/photos/a", "a", 20, descending)

    proxy = ThumbnailSortFilterProxyModel()
    proxy.setSourceModel(source)
    proxy.setSortRole(sort_role)
    proxy.sort(0, sort_order)

    rows = [proxy.index(row, 0) for row in range(proxy.rowCount())]
    assert [index.data(ITEM_TYPE_ROLE) for index in rows] == [
        "parent_directory", "directory", "directory", "thumbnail",
        "thumbnail"]
    if descending:
        directories, images = directories[::-1], images[::-1]
    assert [index.data(PATH_ROLE) for index in rows[1:3]] == directories
    assert [index.data(PATH_ROLE) for index in rows[3:]] == images


def test_proxy_sorts_without_a_python_less_than():
    # Qt calls lessThan for every comparison: in Python it took 2.7 s to
    # sort 10,000 rows, and filtering sorts again.
    assert "lessThan" not in ThumbnailSortFilterProxyModel.__dict__


@pytest.mark.parametrize("mode", ["name_asc", "name_desc", "date_asc",
                                  "date_desc"])
def test_navigation_items_take_the_keys_of_the_current_order(
        tmp_path, app, mode):
    child = tmp_path / "child"
    child.mkdir()
    window = SimpleNamespace(
        thumbnail_model=QStandardItemModel(),
        sort_combo=SimpleNamespace(currentData=lambda: mode),
        _directory_navigation_root=str(tmp_path),
        _directory_navigation_paths=[str(child)],
    )
    MainWindow._insert_navigation_items(window)
    # An image that a plain sort would put first: older than the folders
    # in ascending order, newer in descending order ("0.jpg" also sorts
    # between ".." and "child" by name).
    image_mtime = 1e10 if mode.endswith("_desc") else 0
    _append_sorted_item(window.thumbnail_model, "thumbnail",
                        str(tmp_path / "0.jpg"), "0.jpg", image_mtime,
                        mode.endswith("_desc"))

    proxy = ThumbnailSortFilterProxyModel()
    proxy.setSourceModel(window.thumbnail_model)
    proxy.setSortRole(NAME_SORT_ROLE if mode.startswith("name")
                      else DATE_SORT_ROLE)
    proxy.sort(0, Qt.DescendingOrder if mode.endswith("_desc")
               else Qt.AscendingOrder)

    assert [proxy.index(row, 0).data(ITEM_TYPE_ROLE)
            for row in range(proxy.rowCount())] == [
                "parent_directory", "directory", "thumbnail"]


def test_navigation_items_add_parent_even_without_children(tmp_path, app):
    window = SimpleNamespace(
        thumbnail_model=QStandardItemModel(),
        _directory_navigation_root=str(tmp_path),
        _directory_navigation_paths=[],
    )

    MainWindow._insert_navigation_items(window)

    assert window.thumbnail_model.rowCount() == 1
    parent = window.thumbnail_model.item(0)
    assert parent.data(ITEM_TYPE_ROLE) == "parent_directory"
    assert parent.data(PATH_ROLE) == str(tmp_path.parent)


def test_navigation_items_omit_parent_at_filesystem_root(app):
    window = SimpleNamespace(
        thumbnail_model=QStandardItemModel(),
        _directory_navigation_root="/",
        _directory_navigation_paths=[],
    )

    MainWindow._insert_navigation_items(window)

    assert window.thumbnail_model.rowCount() == 0


def test_selected_paths_ignore_directory_rows(app):
    source = QStandardItemModel()
    _append_item(source, "directory", "/photos/child", "child")
    _append_item(source, "thumbnail", "/photos/image.jpg", "image.jpg")
    indexes = [source.index(row, 0) for row in range(source.rowCount())]
    window = SimpleNamespace(
        thumbnail_view=SimpleNamespace(selectedIndexes=lambda: indexes),
        proxy_model=source,
    )

    assert MainWindow.get_selected_paths(window) == ["/photos/image.jpg"]


@pytest.mark.parametrize(
    ("item_type", "expected_navigation"),
    [
        ("directory", "/photos/child"),
        ("parent_directory", "/photos"),
    ],
)
def test_activating_directory_uses_navigation_not_image_viewer(
        app, item_type, expected_navigation):
    source = QStandardItemModel()
    _append_item(source, item_type, expected_navigation, "directory")
    index = source.index(0, 0)
    navigated = []
    opened = []
    window = SimpleNamespace(
        proxy_model=source,
        open_and_search_location=navigated.append,
        open_viewer=opened.append,
    )

    MainWindow.on_view_double_clicked(window, index)

    assert navigated == [expected_navigation]
    assert opened == []


def test_activating_image_opens_viewer_not_directory_navigation(app):
    source = QStandardItemModel()
    _append_item(source, "thumbnail", "/photos/image.jpg", "image.jpg")
    index = source.index(0, 0)
    navigated = []
    opened = []
    window = SimpleNamespace(
        proxy_model=source,
        open_and_search_location=navigated.append,
        open_viewer=opened.append,
    )

    MainWindow.on_view_double_clicked(window, index)

    assert navigated == []
    assert opened == [index]


@pytest.fixture
def siblings(tmp_path):
    for number, name in enumerate(("b", "A", "c", ".hidden")):
        (tmp_path / name).mkdir()
        os.utime(tmp_path / name, (1000 - number, 1000 - number))
    (tmp_path / "bb.txt").touch()
    return tmp_path


@pytest.mark.parametrize(("current", "step", "options", "expected"), [
    ("A", 1, {}, "b"),
    ("b", 1, {}, "c"),
    ("b", -1, {}, "A"),
    ("c", 1, {}, "c"),
    ("A", -1, {}, "A"),
    ("b", 1, {"descending": True}, "A"),
    ("c", 1, {"by_date": True}, "A"),
    ("A", 1, {"by_date": True, "descending": True}, "c"),
    (".hidden", 1, {}, "A"),
])
def test_sibling_folder_follows_the_order_of_the_view(
        siblings, monkeypatch, current, step, options, expected):
    monkeypatch.setitem(APP_CONFIG, "show_hidden_dirs", False)
    assert app_module._sibling_folder(
        str(siblings / current), step, **options) == str(siblings / expected)


def test_sibling_folder_stays_when_the_parent_cannot_be_listed(tmp_path):
    folder = str(tmp_path / "missing" / "child")
    assert app_module._sibling_folder(folder, 1) == folder


def test_open_sibling_folder_uses_the_search_flow(siblings):
    opened = []
    window = SimpleNamespace(
        _directory_navigation_root=str(siblings / "b"),
        sort_combo=SimpleNamespace(currentData=lambda: "name_desc"),
        open_and_search_location=opened.append)
    MainWindow.open_sibling_folder(window, 1)
    assert opened == [str(siblings / "A")]


@pytest.mark.parametrize(("item_type", "visible", "viewer", "expected"), [
    ("parent_directory", True, None,
     [("/photos", ["/photos/child"]), -1, 1]),
    ("parent_directory", False, None, []),
    ("parent_directory", True, object(), []),
    ("thumbnail", True, None, []),
    (None, True, None, []),
])
def test_folder_shortcuts_need_the_parent_thumbnail(
        app, item_type, visible, viewer, expected):
    model = QStandardItemModel()
    if item_type:
        _append_item(model, item_type, "/photos", "..")
    opened = []
    window = SimpleNamespace(
        proxy_model=model,
        thumbnail_view=SimpleNamespace(isVisible=lambda: visible),
        _directory_navigation_root="/photos/child",
        open_and_search_location=lambda path, select_paths: opened.append(
            (path, select_paths)),
        open_sibling_folder=opened.append)
    window.is_parent_folder_shown = \
        lambda: MainWindow.is_parent_folder_shown(window)
    window.open_parent_folder = lambda: MainWindow.open_parent_folder(window)
    controller = Mock(main_win=window, _active_viewer=lambda: viewer)
    controller._if_parent_folder_shown = lambda action: \
        app_module.AppShortcutController._if_parent_folder_shown(
            controller, action)
    window.__dict__.update(dict.fromkeys((
        "load_more_images", "load_all_images", "save_layout",
        "load_layout_dialog", "open_current_folder", "hard_refresh_content",
        "refresh_content")))
    actions = app_module.AppShortcutController._get_actions(controller)
    for name in ("go_up_folder", "previous_folder", "next_folder"):
        actions[name]()
    assert opened == expected


@pytest.mark.parametrize(("item_type", "present"), [
    ("parent_directory", True), ("directory", False)])
def test_only_the_parent_menu_has_the_folder_navigation(
        app, monkeypatch, item_type, present):
    model = QStandardItemModel()
    _append_item(model, item_type, "/photos", "..")
    texts, opened = [], []

    class Menu(app_module.QMenu):
        def exec(self, _pos):
            for action in self.actions():
                texts.append(action.text())
                if "folder\t" in action.text():
                    action.trigger()

    monkeypatch.setattr(app_module, "QMenu", lambda _parent: Menu())
    modifiers = Qt.ControlModifier | Qt.ShiftModifier
    window = SimpleNamespace(
        proxy_model=model,
        populate_open_with_submenu=lambda *args, **kwargs: None,
        open_parent_folder=lambda: opened.append("parent"),
        open_sibling_folder=opened.append,
        shortcut_controller=SimpleNamespace(action_to_shortcut={
            "go_up_folder": (int(Qt.Key_Up), modifiers),
            "next_folder": (int(Qt.Key_Right), modifiers),
            "previous_folder": (int(Qt.Key_Left), modifiers)}),
        thumbnail_view=SimpleNamespace(mapToGlobal=lambda pos: pos))
    window._add_shortcut_menu_action = \
        lambda *args: MainWindow._add_shortcut_menu_action(window, *args)
    MainWindow.show_directory_context_menu(window, model.index(0, 0), None)

    navigation = ["", "Go up folder\tCtrl+Shift+Up",
                  "Next folder\tCtrl+Shift+Right",
                  "Previous folder\tCtrl+Shift+Left"]
    assert (texts[-4:] == navigation) is present
    assert ("Open and search location" in texts) is not present
    assert opened == (["parent", 1, -1] if present else [])
