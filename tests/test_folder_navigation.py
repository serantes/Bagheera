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
