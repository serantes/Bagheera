from types import SimpleNamespace

from bagheeraview.core.app import _find_item_data_index, _get_item_data


def _item(path, rating=0):
    return (path, None, 1.0, [], rating, 1, 1)


def test_index_follows_reassignment_sort_and_in_place_rename():
    window = SimpleNamespace(found_items_data=[_item("/a"), _item("/b")])
    assert _find_item_data_index(window, "/b") == 1

    # Reassigned and reordered elsewhere without any bookkeeping
    window.found_items_data = [_item("/c"), _item("/b"), _item("/a")]
    assert _find_item_data_index(window, "/a") == 2
    assert _find_item_data_index(window, "/b") == 1

    # Renamed in place: the old path disappears, the new one is found
    window.found_items_data[2] = _item("/z")
    assert _find_item_data_index(window, "/a") is None
    assert _get_item_data(window, "/z") == _item("/z")


def test_index_returns_first_occurrence():
    window = SimpleNamespace(
        found_items_data=[_item("/a", 1), _item("/a", 2)])
    assert _get_item_data(window, "/a")[4] == 1
