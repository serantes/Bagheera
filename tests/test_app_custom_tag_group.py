"""Grouping the thumbnails by the tags below a tag chosen in the tag tree."""
from types import MethodType, SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QComboBox

from bagheeraview.core import widgets
from bagheeraview.core.app import MainWindow, VIEW_MODE_TAG_KEYS
from bagheeraview.core.i18n import i18nc
from bagheeraview.core.widgets import (
    select_view_mode, tag_group_mode, tag_group_mode_root, view_mode_index)

MODES = ["flat", "folder", "day", "week", "month", "year", "rating",
         *VIEW_MODE_TAG_KEYS]


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def combo(qapp):
    combo = QComboBox()
    for mode in MODES:
        combo.addItem(mode, mode)
    return combo


def _main_window(combo):
    """Return a stand-in main window that records the regroupings."""
    window = SimpleNamespace(view_mode_combo=combo, proxy_model=SimpleNamespace(),
                             regroups=[])

    def on_view_mode_changed(index, rescan=True):
        window.regroups.append(combo.itemData(index))
        MainWindow._apply_group_mode(window, index)

    window.on_view_mode_changed = on_view_mode_changed
    combo.currentIndexChanged.connect(on_view_mode_changed)
    window._set_view_mode = MethodType(MainWindow._set_view_mode, window)
    return window


def _group_window(root):
    window = SimpleNamespace(
        proxy_model=SimpleNamespace(
            group_by_folder=False, group_by_day=False, group_by_week=False,
            group_by_month=False, group_by_year=False, group_by_rating=False,
            group_by_tags=tag_group_mode(root), group_tag_roots=(root,)),
        _group_info_cache={},
        _tag_group_cache={},
    )
    for name in ("_get_group_info", "_tag_group_criteria"):
        setattr(window, name, MethodType(getattr(MainWindow, name), window))
    window._tag_group_info = MainWindow._tag_group_info
    return window


@pytest.mark.parametrize(
    ("mode", "root"),
    [("tag:Person/Family", "Person/Family"), ("tag:", None),
     ("tags_person", None), ("flat", None), (None, None)],
)
def test_tag_group_mode_root(mode, root):
    assert tag_group_mode_root(mode) == root


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        (["Person/Family/Juan"], "Person/Family/Juan"),
        (["Person/Family/Ana", "Person/Family/Juan", "Person/Work/Eva"],
         "Person/Family/Ana + Person/Family/Juan"),
        (["Person/Family"], "Person/Family"),
        (["Person/Family", "Person/Family/Kids/Leo"], "Person/Family/Kids/Leo"),
        (["Person/Work/Eva"], i18nc("@label", "Unclassified")),
        (["Person/Familyx"], i18nc("@label", "Unclassified")),
        ([], i18nc("@label", "Unclassified")),
    ],
)
def test_custom_tag_group_uses_chosen_tag_as_root(tags, expected):
    window = _group_window("Person/Family")

    assert window._get_group_info("/a.jpg", 1, 0, tags)[1] == expected


def test_apply_group_mode_uses_chosen_tag_as_only_root(combo):
    window = _main_window(combo)
    index = view_mode_index(combo, "tag:Holidays/2024")

    MainWindow._apply_group_mode(window, index)

    assert window.proxy_model.group_by_tags == "tag:Holidays/2024"
    assert window.proxy_model.group_tag_roots == ("Holidays/2024",)
    assert not window.proxy_model.group_by_folder


def test_view_mode_index_keeps_a_single_tag_entry(combo):
    first = view_mode_index(combo, "tag:Person")
    second = view_mode_index(combo, "tag:Pet/Rex")

    assert first == second == len(MODES)
    assert combo.count() == len(MODES) + 1
    assert combo.itemData(second) == "tag:Pet/Rex"
    assert combo.itemText(second) == i18nc(
        "@item:inlistbox", "Separate by Tag '%1'", "Pet/Rex")
    assert view_mode_index(combo, "folder") == 1
    assert view_mode_index(combo, "unknown") == -1


def test_select_view_mode_regroups_when_reusing_current_entry(combo):
    window = _main_window(combo)

    assert select_view_mode(window, "tag:Person")
    assert select_view_mode(window, "tag:Person/Family")
    assert select_view_mode(window, "tag:Person/Family")

    # The last selection changes nothing, so it does not regroup again.
    assert window.regroups == ["tag:Person", "tag:Person/Family"]
    assert window.proxy_model.group_tag_roots == ("Person/Family",)


def test_set_view_mode_restores_another_tag(combo):
    window = _main_window(combo)
    select_view_mode(window, "tag:Person")
    window.regroups.clear()

    window._set_view_mode("tag:Pet")

    assert window.regroups == ["tag:Pet"]
    assert combo.currentData() == "tag:Pet"


def test_tag_tree_requests_grouping_by_tag_path(qapp, combo, monkeypatch):
    selected = []
    monkeypatch.setattr(widgets, "select_view_mode",
                        lambda main_win, mode: selected.append(mode))
    tag_widget = SimpleNamespace(main_win=object())
    tag_widget._get_tag_path_from_proxy_index = lambda _index: "Person/Family"

    widgets.TagEditWidget.on_group_by_tag_requested(tag_widget, None)

    assert selected == ["tag:Person/Family"]


def test_bookmark_with_tag_group_selects_it(qapp, combo):
    window = _main_window(combo)
    window.process_term = lambda term, **_kwargs: None
    window._remember_navigation_state = lambda: None
    window.sort_combo = QComboBox()

    widgets.run_bookmark(window, {"query": "q", "group": "tag:Person"})

    assert combo.currentData() == "tag:Person"
    assert window.proxy_model.group_tag_roots == ("Person",)
