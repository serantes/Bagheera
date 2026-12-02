"""Group lookups are skipped when no group is collapsed."""
from types import SimpleNamespace

from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QApplication

from bagheeraview.core.app import MainWindow, ThumbnailSortFilterProxyModel
from bagheeraview.core.constants import (
    ITEM_TYPE_ROLE, MTIME_ROLE, PATH_ROLE, RATING_ROLE)


def _proxy_with_rows(paths, group_of):
    QApplication.instance() or QApplication([])
    calls = []

    def get_group_info(path, mtime, rating, *_args):
        calls.append(path)
        return group_of(path), group_of(path)

    proxy = ThumbnailSortFilterProxyModel()
    proxy.main_win = SimpleNamespace(_get_group_info=get_group_info)
    proxy.group_by_folder = True
    model = QStandardItemModel()
    for path in paths:
        item = QStandardItem(path)
        item.setData("thumbnail", ITEM_TYPE_ROLE)
        item.setData(path, PATH_ROLE)
        item.setData(0.0, MTIME_ROLE)
        item.setData(0, RATING_ROLE)
        model.appendRow(item)
    proxy.setSourceModel(model)
    return proxy, model, calls


def test_filter_skips_group_lookup_without_collapsed_groups():
    paths = ["/a/1.jpg", "/a/2.jpg", "/b/1.jpg"]
    proxy, model, calls = _proxy_with_rows(paths, lambda p: p.rsplit("/", 1)[0])

    proxy.invalidate()
    assert proxy.rowCount() == 3
    assert calls == []

    proxy.collapsed_groups = {"/a"}
    proxy.invalidate()
    assert [proxy.index(row, 0).data(PATH_ROLE)
            for row in range(proxy.rowCount())] == ["/b/1.jpg"]
    assert calls


def test_visible_paths_skip_group_lookup_without_collapsed_groups():
    calls = []
    items = [(f"/a/{i}.jpg", None, 0, ["t"] if i % 2 else [], 0, i, 1)
             for i in range(4)]
    proxy_model = SimpleNamespace(
        name_filter="", include_tags=set(), exclude_tags=set(),
        match_mode="AND", collapsed_groups=set(), excluded_extensions=set(),
        group_by_folder=True, group_by_day=False, group_by_week=False,
        group_by_month=False, group_by_year=False, group_by_rating=False)
    window = SimpleNamespace(
        _visible_paths_cache=None, found_items_data=items,
        proxy_model=proxy_model,
        _is_grouped_view=lambda: True,
        _get_group_info=lambda *args: calls.append(args) or ("/a", "/a"))

    assert MainWindow.get_visible_image_paths(window) == [i[0] for i in items]
    assert calls == []

    window._visible_paths_cache = None
    proxy_model.include_tags = {"t"}
    assert MainWindow.get_visible_image_paths(window) == ["/a/1.jpg", "/a/3.jpg"]


def test_group_header_neighbours_use_sorted_rows():
    window = SimpleNamespace(_group_header_rows_cache=[0, 4, 9])
    assert MainWindow._group_header_neighbor_row(window, 4, -1) == 0
    assert MainWindow._group_header_neighbor_row(window, 4, 1) == 9
    assert MainWindow._group_header_neighbor_row(window, 0, -1) is None
    assert MainWindow._group_header_neighbor_row(window, 9, 1) is None
    assert MainWindow._group_header_neighbor_row(window, 5, 1) is None


def test_date_groups_are_remembered_per_timestamp(monkeypatch):
    """Each filter pass asks for the group of every row: no date conversion
    is repeated for a timestamp already seen."""
    from datetime import datetime as real_datetime

    from bagheeraview.core import app

    conversions = []

    class CountingDatetime(real_datetime):
        @classmethod
        def fromtimestamp(cls, stamp, *args, **kwargs):
            conversions.append(stamp)
            return real_datetime.fromtimestamp(stamp, *args, **kwargs)

    monkeypatch.setattr(app, "datetime", CountingDatetime)
    proxy_model = SimpleNamespace(
        group_by_tags=None, group_by_folder=False, group_by_rating=False,
        group_by_day=False, group_by_week=False, group_by_month=True,
        group_by_year=False)
    window = SimpleNamespace(proxy_model=proxy_model, _group_info_cache={})
    stamps = [1_700_000_000, 1_700_000_100, 1_700_000_000]

    first = [MainWindow._get_group_info(window, "/a.jpg", stamp, 0)
             for stamp in stamps]
    second = [MainWindow._get_group_info(window, "/a.jpg", stamp, 0)
              for stamp in stamps]

    assert first == second
    assert len(set(first)) == 1  # The same month.
    assert conversions == [1_700_000_000, 1_700_000_100]
