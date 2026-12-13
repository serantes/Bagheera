import logging
from types import SimpleNamespace

import pytest

from bagheeraview.core import imagescanner
from bagheeraview.core.imagescanner import ImageScanner

# The view sorts the images itself: Baloo does not sort them by date.
NO_SORT = {"sort": "none"}


@pytest.mark.parametrize(
    ("text", "query", "main", "having", "subqueries"),
    [
        ("main HAVING rating=5", "main", NO_SORT, "rating=5", []),
        ("main HAVING SUBQUERY HAVING", "main", NO_SORT, None, [("AND", "", None)]),
        ("main SUBQUERY --type image", "main", {"type": "image", **NO_SORT}, None,
         [("AND", "", None)]),
        ('main HAVING tags="HAVING SUBQUERY" OR SUBQUERY first '
         "HAVING rating=5 AND NOT SUBQUERY second OR EXCLUSIVE SUBQUERY third "
         "OR NOT SUBQUERY fourth AND SUBQUERY fifth",
         "main", NO_SORT, 'tags="HAVING SUBQUERY"',
         [("OR", "first", "rating=5"), ("AND NOT", "second", None),
          ("OR EXCLUSIVE", "third", None), ("OR NOT", "fourth", None),
          ("AND", "fifth", None)]),
        ("main --type image SUBQUERY first --limit 0 HAVING rating=5 --offset 2",
         "main", {"type": "image"}, None, [("AND", "first", "rating=5")]),
        ("--directory '/photos with spaces' main", "main",
         {"directory": "/photos with spaces", **NO_SORT}, None, []),
        ("""main HAVING 'tags="foo bar"'""", "main", NO_SORT, 'tags="foo bar"', []),
    ],
)
def test_view_parses_search_clauses(text, query, main, having, subqueries):
    actual_query, actual_main, other = ImageScanner._parse_query(None, text)
    assert (actual_query, actual_main, other["having"]) == (query, main, having)
    assert other.get("subqueries", []) == subqueries
    if "--limit 0" in text:
        assert other["limit"] == 0
        assert other["offset"] == 2


@pytest.mark.parametrize(("text", "sort"), [
    ("main", "none"),
    ("main --sort auto", "auto"),
    # With a limit or an offset the order chooses which images are shown.
    ("main --limit 10", None),
    ("main --offset 5", None),
    ("main HAVING rating=5 --limit 10", None),
])
def test_view_lets_baloo_sort_only_when_it_matters(text, sort):
    _query, main, _other = ImageScanner._parse_query(None, text)
    assert main.get("sort") == sort


def test_view_search_does_not_check_each_result_on_disk(monkeypatch, tmp_path):
    # A stat per result took long on slow mounts: the scanner skips the
    # files that are gone when it opens them.
    missing = str(tmp_path / "gone.jpg")

    class Searcher:
        def __init__(self, **kwargs):
            pass

        def search(self, query_text, main_options, other_options):
            yield {"path": missing}
            yield {"path": missing}

    monkeypatch.setitem(imagescanner.APP_CONFIG, "search_engine", "Bagheera")
    monkeypatch.setattr(imagescanner, "HAVE_BAGHEERASEARCH_LIB", True)
    monkeypatch.setattr(imagescanner, "BagheeraSearcher", Searcher)
    monkeypatch.setattr(imagescanner, "stored_alias_index", lambda: None)
    checked = []
    exists = imagescanner.os.path.exists
    monkeypatch.setattr(imagescanner.os.path, "exists",
                        lambda path: checked.append(path) or exists(path))
    scanner = SimpleNamespace(
        _parse_query=lambda query: ImageScanner._parse_query(None, query),
        _is_running=True, _seen_files=set(), all_files=[],
        _update_viewers=lambda: None,
    )
    ImageScanner._search(scanner, "main")
    assert missing not in checked
    assert scanner.all_files == [missing]


def test_view_search_keeps_the_spaces_around_a_file_name(monkeypatch, tmp_path):
    paths = [str(tmp_path / " leading.jpg"), str(tmp_path / "trailing.jpg ")]

    class Searcher:
        def __init__(self, **kwargs):
            pass

        def search(self, query_text, main_options, other_options):
            for path in paths:
                yield {"path": path}

    monkeypatch.setitem(imagescanner.APP_CONFIG, "search_engine", "Bagheera")
    monkeypatch.setattr(imagescanner, "HAVE_BAGHEERASEARCH_LIB", True)
    monkeypatch.setattr(imagescanner, "BagheeraSearcher", Searcher)
    monkeypatch.setattr(imagescanner, "stored_alias_index", lambda: None)
    scanner = SimpleNamespace(
        _parse_query=lambda query: ImageScanner._parse_query(None, query),
        _is_running=True, _seen_files=set(), all_files=[],
        _update_viewers=lambda: None,
    )
    ImageScanner._search(scanner, "main")
    assert scanner.all_files == paths


@pytest.mark.parametrize("text", [
    "main --having rating=5", "main --subquery test", "main -r test",
    "main --limit nope", "main --month 5", "main HAVING 'unclosed",
    "main --unknown value",
])
def test_invalid_view_query_is_logged_without_starting_search(text, monkeypatch, caplog):
    scanner = SimpleNamespace(_parse_query=lambda query: ImageScanner._parse_query(None, query))
    monkeypatch.setitem(imagescanner.APP_CONFIG, "search_engine", "Bagheera")
    monkeypatch.setattr(imagescanner, "HAVE_BAGHEERASEARCH_LIB", True)
    monkeypatch.setattr(imagescanner, "BagheeraSearcher",
                        lambda: pytest.fail("search must not start"))

    with caplog.at_level(logging.ERROR):
        ImageScanner._search(scanner, text)
    assert "Arguments error:" in caplog.text


def test_view_executes_combined_search_with_having_and_pagination(tmp_path, monkeypatch):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    folder = tmp_path / "folder"
    folder.mkdir()
    paths = [folder / f"{n}.jpg" for n in (1, 2, 3)]
    for path in paths:
        path.touch()
    calls = []

    def execute_query(self, options):
        calls.append(dict(options))
        if options["type"] == "folder":
            return [{"id": "10", "path": str(folder)}]
        ids = {"first": [1, 2], "second": [2, 3]}[options["query"]]
        return [{"id": str(i), "path": str(paths[i - 1])} for i in ids]

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute_query)
    monkeypatch.setattr(BagheeraSearcher, "_get_item_info",
                        lambda self, item, file_id, needs: {
                            "rating": "5", "tags": ["orange cat"]})
    monkeypatch.setitem(imagescanner.APP_CONFIG, "search_engine", "Bagheera")
    scanner = SimpleNamespace(
        _parse_query=lambda query: ImageScanner._parse_query(None, query),
        _is_running=True, _seen_files=set(), all_files=[],
        _update_viewers=lambda: None,
    )
    ImageScanner._search(
        scanner, 'main HAVING rating=5 SUBQUERY first HAVING tags="orange cat" '
        "OR EXCLUSIVE SUBQUERY second --type image --offset 1 --limit 1 "
        "--year 2025 --month 7 --day 14",
    )

    assert scanner.all_files == [str(paths[2])]
    # Baloo looks for the rating of the main HAVING; "orange cat" has two
    # words, which Baloo cannot look for as one tag.
    assert [call["query"] for call in calls] == ["(main) rating=5", "first", "second"]
    assert calls[0]["type"] == "folder"
    assert all(call["directory"] == str(folder) and call["type"] == "image"
               for call in calls[1:])
    assert not any(key in calls[0] for key in ("year", "month", "day"))
    assert all((call["year"], call["month"], call["day"]) == (2025, 7, 14)
               for call in calls[1:])


def test_view_empty_typed_subquery_excludes_folders(tmp_path, monkeypatch):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    folder = tmp_path / "folder"
    folder.mkdir()
    nested = folder / "nested"
    nested.mkdir()
    image = folder / "image.jpg"
    image.touch()

    def execute_query(self, options):
        if options["type"] == "folder":
            return [{"id": "1", "path": str(folder)}]
        assert options["query"] == ""
        assert options["type"] == "image"
        return [{"id": "2", "path": str(image)}, {"id": "3", "path": str(nested)}]

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute_query)
    monkeypatch.setitem(imagescanner.APP_CONFIG, "search_engine", "Bagheera")
    scanner = SimpleNamespace(
        _parse_query=lambda query: ImageScanner._parse_query(None, query),
        _is_running=True, _seen_files=set(), all_files=[],
        _update_viewers=lambda: None,
    )
    ImageScanner._search(scanner, "main SUBQUERY --type image")
    assert scanner.all_files == [str(image)]


def test_view_finds_the_tags_linked_to_a_person(monkeypatch):
    # Baloo knows no "person" property: without the entities the view found
    # nothing where Bagheera Search did.
    from bagheerainfo.core.entities import Entity, EntityIndex
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    clarke = Entity(id="c1", name="Arthur C. Clarke", kind="person",
                    aliases=["Arthur Clarke"], tags=["People/Clarke"])
    queries = []

    def execute_query(self, options):
        queries.append(options["query"])
        return [{"id": "1", "path": "/photos/clarke.jpg"}]

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute_query)
    monkeypatch.setitem(imagescanner.APP_CONFIG, "search_engine", "Bagheera")
    monkeypatch.setattr(imagescanner, "stored_alias_index", lambda: None)
    monkeypatch.setattr(imagescanner, "load_entity_index",
                        lambda alias_index=None: EntityIndex([clarke], {}, alias_index))
    monkeypatch.setattr(imagescanner, "load_harvest_catalog", lambda index: None)
    scanner = SimpleNamespace(
        _parse_query=lambda query: ImageScanner._parse_query(None, query),
        _is_running=True, _seen_files=set(), all_files=[],
        _update_viewers=lambda: None,
    )
    ImageScanner._search(scanner, 'person="Arthur Clarke"')
    assert scanner.all_files == ["/photos/clarke.jpg"]
    assert len(queries) == 1
    assert 'tags="People/Clarke"' in queries[0]


def test_external_baloo_gets_quoted_texts_as_phrases(tmp_path, monkeypatch):
    # baloosearch joins its arguments with spaces: the phrase is passed with
    # its words joined by "_", which Baloo finds as the quoted text.
    image = tmp_path / "image.jpg"
    image.touch()
    calls = []
    monkeypatch.setitem(imagescanner.APP_CONFIG, "search_engine", "Baloo")
    monkeypatch.setattr(imagescanner, "SEARCH_CMD", ["baloosearch", "--type", "image"])
    monkeypatch.setattr(imagescanner.subprocess, "check_output",
                        lambda command, text: calls.append(command) or str(image))
    scanner = SimpleNamespace(_is_running=True, _seen_files=set(), all_files=[],
                              _update_viewers=lambda: None)

    ImageScanner._search(scanner, 'tags="foo bar"')

    assert calls == [["baloosearch", "--type", "image", 'tags="foo_bar"']]
    assert scanner.all_files == [str(image)]
