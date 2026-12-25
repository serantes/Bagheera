"""A search in a folder, asked to Baloo without the folder when it has few
results in the whole index."""
import importlib

import pytest

search_module = importlib.import_module("bagheerasearch.core.search_lib.search")
FILES = [f"/photos/{name}" for name in "dcba"] + ["/photos2/x", "/other/y", "/photos"]


@pytest.fixture
def baloo(monkeypatch):
    """Return (searcher, asked): a Baloo with FILES, newest first, and the
    options of each query it got."""
    monkeypatch.setattr(search_module.BagheeraSearcher, "_load_baloo_wrapper",
                        lambda self, path: None)
    searcher = search_module.BagheeraSearcher()
    asked = []

    def execute_query(self, options):
        asked.append(options)
        found = [{"path": path, "id": format(number, "x")}
                 for number, path in enumerate(FILES, 1)]
        if options.get("sort") == "none":
            found.reverse()
        folder = options.get("directory")
        if folder:
            found = [item for item in found
                     if (item["path"] + "/").startswith(folder + "/")]
        found = found[options.get("offset") or 0:]
        return found[:options.get("limit")]

    monkeypatch.setattr(type(searcher), "_execute_query", execute_query)
    monkeypatch.setattr(search_module, "has_folder_id", lambda path: True)
    return searcher, asked


def _found(baloo, monkeypatch, options, most):
    searcher, asked = baloo
    asked.clear()
    monkeypatch.setattr(search_module, "_MOST_RESULTS_OUTSIDE", most)
    found = list(searcher._execute_folder_query(options))
    return found, ["directory" in query for query in asked]


@pytest.mark.parametrize("sort", ["auto", "none", None])
@pytest.mark.parametrize("page", [
    {}, {"limit": 2}, {"limit": 2, "offset": 1}, {"offset": 3}, {"offset": 9}])
def test_the_folder_is_left_to_the_paths(baloo, monkeypatch, sort, page):
    options = {"query": "x", "directory": "/photos", **page}
    if sort:
        options["sort"] = sort
    expected = baloo[0]._execute_query(options)
    found, folders = _found(baloo, monkeypatch, options, 100)
    assert found == expected
    assert folders == ([False] if sort == "none" else [False, False])


def test_many_results_are_asked_in_the_folder(baloo, monkeypatch):
    options = {"query": "x", "directory": "/photos", "limit": 2}
    expected = baloo[0]._execute_query(options)
    found, folders = _found(baloo, monkeypatch, options, len(FILES))
    assert found == expected
    assert folders == [False, True]


@pytest.mark.parametrize("options", [
    {"query": "x"},
    {"query": " ", "directory": "/photos"},
    {"directory": "/photos", "sort": "none"},
    {"query": "x", "directory": "/photos", "limit": 0},
])
def test_queries_asked_as_they_are(baloo, monkeypatch, options):
    _found(baloo, monkeypatch, options, 100)
    assert baloo[1] == [options]


def test_a_type_is_enough_to_ask_without_the_folder(baloo, monkeypatch):
    options = {"query": "", "type": "image", "directory": "/photos"}
    assert _found(baloo, monkeypatch, options, 100)[1] == [False, False]


def test_a_folder_that_baloo_does_not_know_by_its_id(baloo, monkeypatch):
    monkeypatch.setattr(search_module, "has_folder_id", lambda path: False)
    options = {"query": "x", "directory": "/photos"}
    assert _found(baloo, monkeypatch, options, 100)[1] == [True]


@pytest.mark.parametrize("main_options, search_opts", [
    ({}, {}),
    ({}, {"limit": 2, "offset": 1}),
    ({"sort": "filename"}, {"limit": 3}),
    ({}, {"subqueries": [("AND", "y", None)]}),
])
def test_searches_in_a_folder_find_the_same(
        baloo, monkeypatch, main_options, search_opts):
    searcher, asked = baloo
    results = []
    for known in (True, False):
        monkeypatch.setattr(search_module, "has_folder_id", lambda path: known)
        searcher.reset_state()
        asked.clear()
        results.append(list(searcher.search(
            "x", {"directory": "/photos", **main_options}, dict(search_opts))))
        # Without the shortcut every query has the folder.
        assert all("directory" in query for query in asked) is not known
    assert results[0] == results[1] and results[0]
