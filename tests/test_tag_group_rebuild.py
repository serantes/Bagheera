import os
from collections import Counter
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QItemSelectionModel

from bagheeraview.core import constants
from bagheeraview.core.constants import (
    DIR_ROLE, ITEM_TYPE_ROLE, PATH_ROLE, XATTR_NAME)
from bagheeraview.core.i18n import i18nc
from test_sidebar_tabs import sidebar_window_factory  # noqa: F401

INITIAL_TAGS = (
    ("a.jpg", ["Person/Juan"]),
    ("b.jpg", ["Person/Pedro"]),
    ("c.jpg", ["Person/Pedro"]),
    ("d.jpg", []),
)


@pytest.fixture
def window(sidebar_window_factory, monkeypatch):  # noqa: F811
    """A real main window whose thumbnail cache can be painted."""
    monkeypatch.setitem(constants.APP_CONFIG, "person_tags", "Person")
    window = sidebar_window_factory([], {"person_tags": "Person"})
    window.cache.get_available_tier = lambda *args: None
    window.cache.get_thumbnail = lambda *args, **kwargs: SimpleNamespace(
        image=None, tier=None)
    window.cache.set_metadata = lambda *args, **kwargs: None
    yield window
    # The factory only calls deleteLater(), which is not processed outside
    # an event loop: hide the window so it is not painted during later
    # tests, and stop pending rebuilds.
    window.rebuild_timer.stop()
    window._model_update_timer.stop()
    window.hide()


def _rows(window):
    rows = []
    model = window.proxy_model
    for row in range(model.rowCount()):
        index = model.index(row, 0)
        kind = index.data(ITEM_TYPE_ROLE)
        if kind == "header":
            rows.append(("H", index.data(DIR_ROLE).split(" - ")[0]))
        elif kind == "thumbnail":
            rows.append(("T", index.data(PATH_ROLE).rsplit("/", 1)[-1]))
    return rows


def test_tag_edit_moves_image_to_its_new_group(window, tmp_path):
    """Editing the tags of the only image of a group moves it.

    The old group disappears and the image is shown once, in its new group,
    whether that group sorts before or after the old one, already exists or
    is the unclassified group. Regression: QStandardItemModel.moveRow() is a
    no-op, so the incremental rebuild duplicated the image and dropped
    other rows.
    """
    paths = {}
    for name, _tags in INITIAL_TAGS:
        (tmp_path / name).write_bytes(b"")
        paths[name] = str(tmp_path / name)
    window.view_mode_combo.setCurrentIndex(
        window.view_mode_combo.findData("tags_person"))

    unclassified = i18nc("@label", "Unclassified")
    cases = [
        (["Person/Ana"], [
            ("H", "Person/Ana"), ("T", "a.jpg"),
            ("H", "Person/Pedro"), ("T", "b.jpg"), ("T", "c.jpg"),
            ("H", unclassified), ("T", "d.jpg")]),
        (["Person/Zoe"], [
            ("H", "Person/Pedro"), ("T", "b.jpg"), ("T", "c.jpg"),
            ("H", "Person/Zoe"), ("T", "a.jpg"),
            ("H", unclassified), ("T", "d.jpg")]),
        (["Person/Pedro"], [
            ("H", "Person/Pedro"),
            ("T", "a.jpg"), ("T", "b.jpg"), ("T", "c.jpg"),
            ("H", unclassified), ("T", "d.jpg")]),
        ([], [
            ("H", "Person/Pedro"), ("T", "b.jpg"), ("T", "c.jpg"),
            ("H", unclassified), ("T", "a.jpg"), ("T", "d.jpg")]),
    ]
    for new_tags, expected in cases:
        window.found_items_data = [
            (paths[name], None, 1.0, list(tags), 0, None, None)
            for name, tags in INITIAL_TAGS]
        window.rebuild_view(full_reset=True)

        target = paths["a.jpg"]
        index = window.proxy_model.mapFromSource(
            window.thumbnail_model.index(
                window._path_to_model_index[target].row(), 0))
        window.thumbnail_view.selectionModel().select(
            index, QItemSelectionModel.ClearAndSelect)
        os.setxattr(target, XATTR_NAME, ",".join(new_tags).encode())
        window.on_tags_edited({target: new_tags})
        window.rebuild_timer.stop()
        window.rebuild_view()

        rows = _rows(window)
        counts = Counter(name for kind, name in rows if kind == "T")
        assert all(count == 1 for count in counts.values()), (new_tags, rows)
        assert rows == expected, new_tags


def test_new_scan_batch_is_visible_despite_cached_visible_list(
        window, tmp_path):
    """Paths of a new scan batch are visible right away.

    Regression: the visible list stayed cached while new batches arrived,
    so a viewer opened on one of the new images saw it as filtered out and
    jumped to another image.
    """
    first, second = str(tmp_path / "a.jpg"), str(tmp_path / "b.jpg")
    window.found_items_data = [(first, None, 1.0, [], 0, None, None)]
    window._known_paths = {first}
    assert window.get_visible_image_paths() == [first]

    window.collect_found_images([(second, None, 1.0, [], 0, None, None)])

    assert window.get_visible_image_paths() == [first, second]


def test_incremental_rebuild_moves_headers_like_a_full_one(window, tmp_path):
    """Headers found later in the model are moved into place.

    Their rows are looked up in an index built once per rebuild (a scan of
    the rows below each misplaced header was quadratic with many groups).
    """
    names = [f"{index:02d}.jpg" for index in range(12)]
    paths = {}
    for name in names:
        (tmp_path / name).write_bytes(b"")
        paths[name] = str(tmp_path / name)
    window.view_mode_combo.setCurrentIndex(
        window.view_mode_combo.findData("tags_person"))

    def load(tags_of):
        window.found_items_data = [
            (paths[name], None, 1.0, [tags_of(i)], 0, None, None)
            for i, name in enumerate(names)]

    load(lambda i: f"Person/G{i % 4}")
    window.rebuild_view(full_reset=True)

    # Every image changes group, and the groups sort in another order.
    load(lambda i: f"Person/G{3 - (i % 4)}" if i % 3 else f"Person/H{i % 2}")
    window.rebuild_view()
    incremental = _rows(window)
    window.rebuild_view(full_reset=True)

    assert incremental == _rows(window)
    assert sum(kind == "T" for kind, _name in incremental) == len(names)
