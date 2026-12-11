import ctypes
import pytest
import re
import sys
from types import ModuleType
from bagheerasearch.core.app import main, parse_query_clauses


def without_rating_terms(query):
    """The query of a fake Baloo without the rating terms that HAVING adds
    for Baloo to narrow the files ("(first) rating=5" is "first")."""
    match = re.fullmatch(r"(?:\((.*)\) )?rating=\d+", query)
    return (match.group(1) or "") if match else query


@pytest.fixture
def indexed_files_are_regular(monkeypatch):
    import importlib
    import os

    search_module = importlib.import_module("bagheerasearch.core.search_lib.search")
    file_stat = os.stat(__file__)
    monkeypatch.setattr(search_module, "stat_path", lambda path: file_stat)


def test_version_output(capsys, monkeypatch):
    # Simulate running 'bagheerasearch --version'
    monkeypatch.setattr(sys, "argv", ["bagheerasearch", "--version"])
    main()

    captured = capsys.readouterr()
    assert "Bagheera Search Tool v" in captured.out


def test_missing_year_with_month(capsys, monkeypatch):
    # Should raise a SystemExit if month is provided but not year
    monkeypatch.setattr(sys, "argv", ["bagheerasearch", "--month", "5"])
    # with pytest.raises(ValueError, match="Missing --year"):
    with pytest.raises(SystemExit):
        main()
        captured = capsys.readouterr()
        assert "bagheerasearch: error: Missing --year (required when --month is used)" in captured.err


def test_help_query(capsys, monkeypatch):
    # Simulate running 'bagheerasearch --help-query' and check for expected output
    monkeypatch.setattr(sys, "argv", ["bagheerasearch", "--help-query"])
    main()
    captured = capsys.readouterr()
    assert "Baloo offers a rich syntax" in captured.out


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("main", ("main", None, [])),
        ("main HAVING a SUBQUERY b HAVING c", ("main", "a", [("AND", "b", "c")])),
        ("main HAVING SUBQUERY HAVING", ("main", None, [("AND", "", None)])),
        ("main SUBQUERY HAVING c", ("main", None, [("AND", "", "c")])),
        ("main HAVING a HAVING b SUBQUERY c SUBQUERY d HAVING e HAVING f",
         ("main", "(a) AND (b)", [("AND", "c", None), ("AND", "d", "(e) AND (f)")])),
        ('filename="HAVING SUBQUERY" HAVING tags="SUBQUERY"',
         ('filename="HAVING SUBQUERY"', 'tags="SUBQUERY"', [])),
        ("artist=O'Brien HAVING tags='HAVING SUBQUERY'",
         ("artist=O'Brien", "tags='HAVING SUBQUERY'", [])),
        ("main having subquery", ("main having subquery", None, [])),
        ("main HAVING a HAVING SUBQUERY SUBQUERY b",
         ("main", "a", [("AND", "", None), ("AND", "b", None)])),
        ("a AND SUBQUERY b AND NOT SUBQUERY c OR SUBQUERY d OR NOT SUBQUERY e OR EXCLUSIVE SUBQUERY f",
         ("a", None, [("AND", "b", None), ("AND NOT", "c", None), ("OR", "d", None),
                      ("OR NOT", "e", None), ("OR EXCLUSIVE", "f", None)])),
        ('a HAVING tags="OR EXCLUSIVE" OR SUBQUERY b HAVING rating=5 AND NOT SUBQUERY c',
         ("a", 'tags="OR EXCLUSIVE"', [("OR", "b", "rating=5"), ("AND NOT", "c", None)])),
        ("main NOT SUBQUERY a OR SUBQUERY b",
         ("main", None, [("NOT", "a", None), ("OR", "b", None)])),
    ],
)
def test_query_clauses(text, expected):
    assert parse_query_clauses(text) == expected


@pytest.mark.parametrize(
    ("argv", "expected_query", "expected_main", "expected_other"),
    [
        (["main", "HAVING", "a", "--type", "image", "b", "SUBQUERY",
          "c", "--limit", "3", "d", "HAVING", "e", "--offset", "2", "f"],
         "main", {"type": "image"},
         {"having": "a b", "subqueries": [("AND", "c d", "e f")],
          "limit": 3, "offset": 2}),
        (["main HAVING a SUBQUERY b HAVING c"],
         "main", {},
         {"having": "a", "subqueries": [("AND", "b", "c")]}),
        (["main", "OR", "--type", "image", "SUBQUERY", "b"],
         "main", {"type": "image"},
         {"having": None, "subqueries": [("OR", "b", None)]}),
        (["SUBQUERY", "HAVING", 'tags="SUBQUERY"'],
         "", {},
         {"having": None, "subqueries": [("AND", "", 'tags="SUBQUERY"')]}),
        (["--type", "image", "main", "HAVING"],
         "main", {"type": "image"},
         {"having": None, "subquery": None, "subquery_having": None}),
    ],
)
def test_cli_passes_clauses_to_searcher(
        argv, expected_query, expected_main, expected_other, monkeypatch):
    calls = []

    class FakeSearcher:
        def __init__(self, alias_index=None, **_kwargs):
            self.alias_index = alias_index

        def search(self, query, main_options, other_options):
            calls.append((query, main_options, other_options))
            return iter(())

    fake_module = ModuleType("bagheerasearch.core.search_lib")
    fake_module.BagheeraSearcher = FakeSearcher
    monkeypatch.setitem(sys.modules, "bagheerasearch.core.search_lib", fake_module)
    monkeypatch.setattr(sys, "argv", ["bagheerasearch", *argv])
    main()

    assert len(calls) == 1
    query, main_options, other_options = calls[0]
    assert query == expected_query
    assert main_options == expected_main
    for key, value in expected_other.items():
        assert other_options[key] == value


@pytest.mark.parametrize("option", [
    "--having", "--subquery", "--subquery-having",
    "--subquery=foo", "-e", "-q", "-x",
])
def test_removed_options_are_rejected(option, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["bagheerasearch", "main", option, "value"])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code != 0
    assert "error:" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("main SUBQUERY", ["a", "b", "c", "d", "e"]),
        ("main SUBQUERY first", ["a", "b", "c"]),
        ("main AND SUBQUERY first", ["a", "b", "c"]),
        ("main OR SUBQUERY first", ["a", "b", "c"]),
        ("main OR EXCLUSIVE SUBQUERY first", ["a", "b", "c"]),
        ("main NOT SUBQUERY first", ["d", "e"]),
        ("main AND NOT SUBQUERY first", ["d", "e"]),
        ("main OR NOT SUBQUERY first", ["d", "e"]),
        ("main NOT SUBQUERY first OR SUBQUERY second", ["b", "c", "d", "e"]),
        ("main SUBQUERY first AND SUBQUERY second", ["b", "c"]),
        ("main SUBQUERY first AND NOT SUBQUERY second", ["a"]),
        ("main SUBQUERY first OR SUBQUERY second", ["a", "b", "c", "d"]),
        ("main SUBQUERY first OR NOT SUBQUERY second", ["a", "b", "c", "e"]),
        ("main SUBQUERY first OR EXCLUSIVE SUBQUERY second", ["a", "d"]),
        ("main SUBQUERY first OR SUBQUERY second AND SUBQUERY third", ["a", "b", "c", "d"]),
        ("main SUBQUERY first OR SUBQUERY second OR EXCLUSIVE SUBQUERY third", ["a", "b", "c", "e"]),
        ("missing OR SUBQUERY second", []),
    ],
)
def test_cli_combines_subqueries_in_selected_folders(
        expression, expected, monkeypatch, capsys, indexed_files_are_regular):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    queries = []
    records = {
        "/one": {"first": ["a", "b"], "second": ["b"], "third": [],
                 "": ["a", "b"]},
        "/two": {"first": ["c"], "second": ["c", "d"], "third": ["c", "d", "e"],
                 "": ["c", "d", "e"]},
    }

    def execute_query(self, options):
        queries.append(dict(options))
        if options["type"] == "folder":
            return [] if options["query"] == "missing" else [
                {"id": "10", "path": "/one"}, {"id": "11", "path": "/two"}]
        return [{"id": item, "path": "/" + item}
                for item in records[options["directory"]][options["query"]]]

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute_query)
    monkeypatch.setattr(sys, "argv", ["bagheerasearch", expression, "--type", "image"])
    main()

    assert capsys.readouterr().out.splitlines() == ["/" + item for item in expected]
    assert queries[0]["type"] == "folder"
    assert all(query["type"] == "image" for query in queries[1:])
    assert all(query["directory"] in ("/one", "/two") for query in queries[1:])
    assert all("limit" not in query and "offset" not in query for query in queries)
    if expression.startswith("missing"):
        assert len(queries) == 1


def test_combined_having_and_final_pagination(monkeypatch, capsys, indexed_files_are_regular):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    queries = []

    def execute_query(self, options):
        queries.append(dict(options))
        if options["type"] == "folder":
            return [{"id": "10", "path": "/photos/matching"},
                    {"id": "11", "path": "/photos/other"}]
        ids = {"first": ["1", "2"], "second": ["2", "3"]}[without_rating_terms(options["query"])]
        return [{"id": item, "path": "/" + item} for item in ids]

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute_query)
    monkeypatch.setattr(
        BagheeraSearcher, "_get_item_info",
        lambda self, item, file_id, needs: {"rating": {1: "5", 2: "7", 3: "7", 16: "5", 17: "4"}[file_id]},
    )
    monkeypatch.setattr(
        sys, "argv",
        ["bagheerasearch", "main HAVING rating=5 SUBQUERY first HAVING rating=5 OR SUBQUERY second HAVING rating=7",
         "--directory", "/photos", "--type", "image", "--offset", "1", "--limit", "1"],
    )
    main()

    assert capsys.readouterr().out == "/2\n"
    # Baloo looks for the rating of each HAVING too.
    assert [query["query"] for query in queries] == [
        "(main) rating=5", "(first) rating=5", "(second) rating=7"]
    assert queries[0]["directory"] == "/photos" and queries[0]["type"] == "folder"
    assert all(query["directory"] == "/photos/matching" and query["type"] == "image"
               for query in queries[1:])
    assert all("limit" not in query and "offset" not in query for query in queries)


def test_empty_subquery_having_deduplicates_overlapping_folders(monkeypatch, capsys, indexed_files_are_regular):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    calls = []

    def execute_query(self, options):
        calls.append(dict(options))
        if options["type"] == "folder":
            return [{"id": "10", "path": "/parent"}, {"id": "11", "path": "/parent/child"}]
        # Baloo searches the subfolders of a folder too.
        if options["directory"] == "/parent":
            return [{"id": "1", "path": "/parent/a"}, {"id": "2", "path": "/parent/child/b"},
                    {"id": "3", "path": "/parent/child/c"}]
        return [{"id": "2", "path": "/parent/child/b"}, {"id": "3", "path": "/parent/child/c"}]

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute_query)
    monkeypatch.setattr(
        BagheeraSearcher, "_get_item_info",
        lambda self, item, file_id, needs: {"rating": "5" if file_id != 1 else "2"},
    )
    monkeypatch.setattr(sys, "argv", ["bagheerasearch", "main SUBQUERY HAVING rating=5", "--type", "image"])
    main()

    assert capsys.readouterr().out.splitlines() == ["/parent/child/b", "/parent/child/c"]
    # /parent/child is inside /parent: searching it again finds nothing new.
    assert [call["query"] for call in calls] == ["main", "rating=5"]


def test_empty_subquery_without_type_searches_all_folder_contents(monkeypatch, capsys):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    calls = []

    def execute_query(self, options):
        calls.append(dict(options))
        if options.get("type") == "folder":
            return [{"id": "1", "path": "/folder"}]
        return [{"id": "2", "path": "/folder/file"}]

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute_query)
    monkeypatch.setattr(sys, "argv", ["bagheerasearch", "main", "SUBQUERY"])
    main()

    assert capsys.readouterr().out == "/folder/file\n"
    assert calls[1]["directory"] == "/folder"
    assert calls[1]["query"] == ""
    assert "type" not in calls[1]


@pytest.mark.parametrize("expression", ["main SUBQUERY", "main NOT SUBQUERY absent"])
def test_typed_subquery_excludes_misindexed_directories(expression, tmp_path, monkeypatch, capsys):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    folder = tmp_path / "folder"
    folder.mkdir()
    image = folder / "image.png"
    image.write_bytes(b"image")
    nested = folder / "nested"
    nested.mkdir()
    link = folder / "link"
    link.symlink_to(nested, target_is_directory=True)

    def execute_query(self, options):
        if options["query"] == "main":
            return [{"id": "1", "path": str(folder)}]
        assert options["type"] == "image"
        assert options["directory"] == str(folder)
        if options["query"] == "absent":
            return []
        return [
            {"id": "2", "path": str(image)},
            {"id": "3", "path": str(nested)},
            {"id": "4", "path": str(link)},
        ]

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute_query)
    monkeypatch.setattr(sys, "argv", ["bagheerasearch", expression, "--type", "image"])
    main()

    assert capsys.readouterr().out.splitlines() == [str(image)]


def test_folder_type_keeps_directory_results(tmp_path, monkeypatch, capsys):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    folder = tmp_path / "folder"
    folder.mkdir()
    nested = folder / "nested"
    nested.mkdir()
    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(
        BagheeraSearcher, "_execute_query",
        lambda self, options: ([{"id": "1", "path": str(folder)}] if options["query"] == "main"
                               else [{"id": "2", "path": str(nested)}]),
    )
    monkeypatch.setattr(sys, "argv", ["bagheerasearch", "main SUBQUERY", "--type", "Folder"])
    main()

    assert capsys.readouterr().out.splitlines() == [str(nested)]


def test_combined_zero_limit_returns_no_results(monkeypatch, capsys, indexed_files_are_regular):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(
        BagheeraSearcher, "_execute_query",
        lambda self, options: [{"id": "1", "path": "/result"}],
    )
    monkeypatch.setattr(sys, "argv", ["bagheerasearch", "main OR SUBQUERY other", "--limit", "0"])
    main()

    assert capsys.readouterr().out == ""


def test_or_not_uses_unfiltered_universe_with_global_options(monkeypatch, capsys, indexed_files_are_regular):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    queries = []
    records = {"first": ["1", "2"], "second": ["2", "3"], "": ["1", "2", "3", "4"]}

    def execute_query(self, options):
        queries.append(dict(options))
        if options["type"] == "folder":
            return [{"id": "10", "path": "/photos/matching"}]
        return [{"id": item, "path": "/" + item}
                for item in records[without_rating_terms(options["query"])]]

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute_query)
    monkeypatch.setattr(
        BagheeraSearcher, "_get_item_info",
        lambda self, item, file_id, needs: {"rating": {1: "5", 2: "7", 3: "6", 4: "4"}[file_id]},
    )
    monkeypatch.setattr(
        sys, "argv",
        ["bagheerasearch", "main SUBQUERY first HAVING rating=5 OR NOT SUBQUERY second HAVING rating=7",
         "--directory", "/photos", "--type", "image", "--year", "2025",
         "--month", "7", "--day", "14"],
    )
    main()

    assert capsys.readouterr().out.splitlines() == ["/1", "/3", "/4"]
    assert [query["query"] for query in queries] == [
        "main", "(first) rating=5", "(second) rating=7", ""]
    assert queries[0]["directory"] == "/photos" and queries[0]["type"] == "folder"
    assert all(query["directory"] == "/photos/matching" and query["type"] == "image"
               for query in queries[1:])
    assert not any(key in queries[0] for key in ("year", "month", "day"))
    assert all((query["year"], query["month"], query["day"]) == (2025, 7, 14)
               for query in queries[1:])


@pytest.mark.parametrize(
    ("date_args", "expected_dates", "expected_paths"),
    [
        (["--year", "2025"], {"year": 2025}, ["/one", "/two", "/three"]),
        (["--year", "2025", "--month", "7"], {"year": 2025, "month": 7},
         ["/one", "/three"]),
        (["--year", "2025", "--month", "7", "--day", "14"],
         {"year": 2025, "month": 7, "day": 14}, ["/one"]),
    ],
)
@pytest.mark.parametrize("with_subquery", [False, True])
def test_date_filters_target_results_not_selected_folders(
        date_args, expected_dates, expected_paths, with_subquery, monkeypatch, capsys):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    queries = []
    records = [
        ({"id": "1", "path": "/one"}, {"year": 2025, "month": 7, "day": 14}),
        ({"id": "2", "path": "/two"}, {"year": 2025, "month": 8, "day": 1}),
        ({"id": "4", "path": "/three"}, {"year": 2025, "month": 7, "day": 15}),
        ({"id": "3", "path": "/old"}, {"year": 2024, "month": 7, "day": 14}),
    ]

    def execute_query(self, options):
        queries.append(dict(options))
        if with_subquery and options["query"] == "main":
            # The folder predates the requested file dates.
            return [] if any(key in options for key in ("year", "month", "day")) else [
                {"id": "10", "path": "/folder"}]
        return [
            item for item, date in records
            if all(date[key] == options[key] for key in expected_dates if key in options)
        ]

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute_query)
    expression = "main SUBQUERY" if with_subquery else "main"
    monkeypatch.setattr(sys, "argv", ["bagheerasearch", expression, *date_args])
    main()

    assert capsys.readouterr().out.splitlines() == expected_paths
    result_query = queries[-1]
    assert {key: result_query[key] for key in expected_dates} == expected_dates
    assert all(key not in result_query for key in {"year", "month", "day"} - expected_dates.keys())
    if with_subquery:
        assert not any(key in queries[0] for key in ("year", "month", "day"))
        assert result_query["directory"] == "/folder"


@pytest.mark.parametrize("subquery", ["child", ""])
def test_legacy_library_subquery_still_searches_inside_folders(monkeypatch, subquery):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    queries = []

    def execute_query(self, options):
        queries.append(dict(options))
        if options["type"] == "folder":
            return [{"id": "1", "path": "/folder"}]
        return [{"id": "2", "path": "/folder/file"}]

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute_query)
    searcher = BagheeraSearcher()
    options = {
        "having": None, "subquery": subquery, "subquery_having": None,
        "limit": 10, "offset": 0, "type": "image",
    }

    main_options = {"type": "folder", "year": 2025, "month": 7, "day": 14}
    assert list(searcher.search("main", main_options, options)) == [
        {"id": "2", "path": "/folder/file"}
    ]
    assert not any(key in queries[0] for key in ("year", "month", "day"))
    assert {key: queries[1][key] for key in ("year", "month", "day")} == {
        "year": 2025, "month": 7, "day": 14,
    }
    assert main_options["year"] == 2025
    assert queries[1]["directory"] == "/folder"
    assert queries[1]["query"] == subquery


@pytest.mark.parametrize("response", [None, b"", b"not-json", b"{}", b"\xff"])
def test_invalid_baloo_response_is_not_an_empty_search(response):
    from types import SimpleNamespace
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    searcher = BagheeraSearcher.__new__(BagheeraSearcher)
    searcher.baloo_lib = SimpleNamespace(execute_baloo_query=lambda _: response)
    with pytest.raises(RuntimeError, match="Baloo wrapper"):
        searcher._execute_query({})


def test_baloo_wrapper_calls_are_serialized():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from types import SimpleNamespace
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    entered, release, second_entered = Event(), Event(), Event()

    def query(_):
        entered.set()
        if not release.wait(5):
            raise TimeoutError("query was not released")
        return b"[]"

    def properties(_):
        second_entered.set()
        return b"Key:Value"

    searcher = BagheeraSearcher.__new__(BagheeraSearcher)
    searcher.baloo_lib = SimpleNamespace(
        execute_baloo_query=query, get_file_properties=properties)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(searcher._execute_query, {})
        try:
            assert entered.wait(5)
            second = pool.submit(searcher.get_baloo_info, "/photo")
            assert not second_entered.wait(0.1)
        finally:
            release.set()
        assert first.result(timeout=5) == []
        assert second.result(timeout=5) == {"Key": "Value"}


def test_combined_search_skips_each_missing_file_and_directory(tmp_path, monkeypatch):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    valid = tmp_path / "image.jpg"
    valid.touch()
    directory = tmp_path / "folder"
    directory.mkdir()
    missing = tmp_path / "missing.jpg"
    records = [
        {"id": "2", "path": str(missing)},
        {"id": "3", "path": str(directory)},
        {"id": "4", "path": str(valid)},
    ]
    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda *_: None)
    monkeypatch.setattr(
        BagheeraSearcher, "_execute_query",
        lambda _self, options: ([{"id": "1", "path": str(tmp_path)}]
                                if options["type"] == "folder" else records))
    options = {"having": None, "subqueries": [("AND", "child", None)],
               "limit": 10, "offset": 0}
    assert list(BagheeraSearcher().search_combined(
        "main", {"type": "image"}, options)) == [records[2]]


def _fake_searcher(monkeypatch, execute_query):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute_query)
    return BagheeraSearcher()


def test_legacy_subquery_offset_counts_the_whole_search(monkeypatch):
    """The offset used to skip the first files of each folder."""
    def execute_query(self, options):
        if options["type"] == "folder":
            return [{"id": "a", "path": "/one"}, {"id": "b", "path": "/two"}]
        name = options["directory"]
        prefix = {"/one": "1", "/two": "2"}[name]
        return [{"id": f"{prefix}{index}", "path": f"{name}/{index}"}
                for index in (1, 2)]

    searcher = _fake_searcher(monkeypatch, execute_query)
    options = {"having": None, "subquery": "x", "subquery_having": None,
               "limit": 2, "offset": 1, "type": "image"}
    found = [item["path"] for item in searcher.search("main", {"type": "folder"}, options)]
    assert found == ["/one/2", "/two/1"]
    # The caller's options are left as they were.
    assert options["limit"] == 2 and options["offset"] == 1


def test_search_without_limit_returns_every_file(monkeypatch):
    """A search without "limit" in its options used to return nothing."""
    searcher = _fake_searcher(monkeypatch, lambda self, options: [
        {"id": "1", "path": "/a"}, {"id": "2", "path": "/b"}])
    assert [item["path"] for item in searcher.search("x", {}, {"having": None})] == ["/a", "/b"]


def test_having_syntax_errors_fail_the_search(monkeypatch):
    """They used to print to standard output and return nothing."""
    searcher = _fake_searcher(monkeypatch, lambda self, options: [{"id": "1", "path": "/a"}])
    with pytest.raises(ValueError, match="HAVING"):
        list(searcher.search("x", {}, {"having": "rating>=3 (", "limit": 5}))


def test_cli_reports_having_syntax_errors(monkeypatch, capsys):
    _fake_searcher(monkeypatch, lambda self, options: [{"id": "1", "path": "/a"}])
    monkeypatch.setattr(sys, "argv", ["bagheerasearch", "x HAVING rating>=3 ("])
    with pytest.raises(SystemExit) as exit_info:
        main()
    assert exit_info.value.code == 1
    captured = capsys.readouterr()
    assert "HAVING" in captured.err and captured.out == ""


def test_combined_having_is_compiled_once(monkeypatch, indexed_files_are_regular):
    """Each folder used to parse the HAVING expressions again."""
    import importlib

    search_module = importlib.import_module("bagheerasearch.core.search_lib.search")

    def execute_query(self, options):
        if options["type"] == "folder":
            return [{"id": str(index), "path": f"/f{index}"} for index in range(1, 6)]
        return [{"id": "a" + options["directory"][2:], "path": options["directory"] + "/x"}]

    searcher = _fake_searcher(monkeypatch, execute_query)
    monkeypatch.setattr(type(searcher), "_get_item_info",
                        lambda self, item, file_id, needs: {"rating": "5"})
    parsed = []
    evaluator = search_module._get_evaluator()
    original = evaluator.grammar.parse_string
    monkeypatch.setattr(evaluator, "_compiled", {})
    monkeypatch.setattr(evaluator.grammar, "parse_string",
                        lambda *args, **kwargs: parsed.append(args) or original(*args, **kwargs))
    options = {"having": None, "subqueries": [("AND", "y", "rating=5")],
               "limit": 10, "offset": 0}
    assert len(list(searcher.search_combined("x", {"type": "image"}, options))) == 5
    assert len(parsed) == 1


@pytest.mark.parametrize("raw, expected", [
    (b"", []),
    (b"1a\0/a\0ff\0/b c\0", [{"path": "/a", "id": "1a"}, {"path": "/b c", "id": "ff"}]),
])
def test_raw_wrapper_results(raw, expected):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    buffer = ctypes.create_string_buffer(raw, len(raw) or 1)

    def raw_query(_query, size):
        size._obj.value = len(raw)
        return ctypes.addressof(buffer)
    results = BagheeraSearcher._execute_raw_query(raw_query, b"{}")
    assert len(results) == len(expected)
    assert list(results) == expected
    assert results[:] == expected
    assert [results[i] for i in range(len(results))] == expected


def test_raw_wrapper_results_are_new_dicts_each_time():
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    raw = b"1a\0/a\0"
    buffer = ctypes.create_string_buffer(raw, len(raw))

    def raw_query(_query, size):
        size._obj.value = len(raw)
        return ctypes.addressof(buffer)
    results = BagheeraSearcher._execute_raw_query(raw_query, b"{}")
    # A caller that changes a result does not change the next reading.
    first = next(iter(results))
    first["path"] = "/changed"
    assert list(results) == [{"path": "/a", "id": "1a"}]
    assert results[-1] == {"path": "/a", "id": "1a"}


@pytest.mark.parametrize("raw", [b"1a\0/a", b"1a\0", b"\xff\0/a\0"])
def test_invalid_raw_wrapper_results(raw):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    buffer = ctypes.create_string_buffer(raw, len(raw))

    def raw_query(_query, size):
        size._obj.value = len(raw)
        return ctypes.addressof(buffer)
    with pytest.raises(RuntimeError, match="Baloo wrapper"):
        BagheeraSearcher._execute_raw_query(raw_query, b"{}")


def fake_searcher_module(results=(), error=None):
    """A search_lib whose searcher yields these paths or raises this error."""
    class FakeSearcher:
        def __init__(self, **_kwargs):
            pass

        def search(self, query, main_options, other_options):
            if error:
                raise error
            return iter({"path": path, "id": 1} for path in results)

    module = ModuleType("bagheerasearch.core.search_lib")
    module.BagheeraSearcher = FakeSearcher
    return module


@pytest.mark.parametrize(("option", "end"), [(None, "\n"), ("--null", "\0"), ("-0", "\0")])
def test_null_option_ends_each_result_with_a_null(option, end, monkeypatch, capsys):
    paths = ["/a/one.jpg", "/a/two words.jpg"]
    monkeypatch.setitem(sys.modules, "bagheerasearch.core.search_lib",
                        fake_searcher_module(paths))
    monkeypatch.setattr(sys, "argv", ["bagheerasearch", *([option] if option else []), "query"])
    main()

    captured = capsys.readouterr()
    assert captured.out == "".join(path + end for path in paths)
    assert captured.err == ""


def test_search_errors_go_to_stderr(monkeypatch, capsys):
    # Programs that read the results (the Dolphin search) take every line
    # of the output for a path: the error must not be one of them.
    monkeypatch.setitem(sys.modules, "bagheerasearch.core.search_lib",
                        fake_searcher_module(error=RuntimeError("broken index")))
    monkeypatch.setattr(sys, "argv", ["bagheerasearch", "--null", "query"])
    with pytest.raises(SystemExit) as exit_info:
        main()

    captured = capsys.readouterr()
    assert exit_info.value.code == 1
    assert captured.out == ""
    assert "broken index" in captured.err


@pytest.mark.parametrize(("folder", "expected"), [
    # The root folder is no filter: Baloo found nothing in it (the
    # Dolphin search "Everywhere").
    ("/", None),
    ("//", None),
    ("/home/../", None),
    ("/a/b/../c/", "/a/c"),
    ("~/Music", "{home}/Music"),
    (".", "{cwd}"),
    ("Music/", "{cwd}/Music"),
])
def test_search_folder_is_absolute_and_root_is_no_filter(
        folder, expected, tmp_path, monkeypatch):
    import os
    monkeypatch.chdir(tmp_path)
    sent = []

    def execute_query(self, options):
        sent.append(options)
        return [{"id": "1", "path": "/a"}]

    searcher = _fake_searcher(monkeypatch, execute_query)
    found = list(searcher.search("x", {"directory": folder}, {"having": None}))

    assert [item["path"] for item in found] == ["/a"]
    if expected is None:
        assert "directory" not in sent[0]
    else:
        assert sent[0]["directory"] == expected.format(
            home=os.path.expanduser("~"), cwd=str(tmp_path))
