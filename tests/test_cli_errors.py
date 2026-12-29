"""Wrong options, warnings and exit status of the command line."""
import os
import subprocess
import sys

import pytest

from bagheerasearch.core import app
from bagheerasearch.core.search_lib.search import BagheeraSearcher
from bagheerasearch.tools import baloo_tools

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))


@pytest.fixture
def run(monkeypatch, capsys):
    """Run the command line with a fake Baloo; return status, output, errors
    and the options of the queries."""
    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)

    def run(*argv, files=("/a", "/b")):
        queries = []

        def execute(self, options):
            queries.append(options)
            return [{"id": str(number), "path": path}
                    for number, path in enumerate(files, 1)]

        monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute)
        monkeypatch.setattr(sys, "argv", ["bagheerasearch", "--no-aliases", *argv])
        status = 0
        try:
            app.main()
        except SystemExit as error:
            status = error.code
        captured = capsys.readouterr()
        return status, captured.out, captured.err, queries

    return run


@pytest.mark.parametrize(("argv", "message"), [
    (["--year", "2023", "--month", "13"], "The date does not exist: 2023-13"),
    (["--year", "2023", "--month", "0"], "The date does not exist: 2023-00"),
    (["--year", "2023", "--month", "2", "--day", "31"], "The date does not exist: 2023-02-31"),
    (["--year", "2023", "--month", "2", "--day", "0"], "The date does not exist: 2023-02-00"),
    (["--year", "0"], "The date does not exist: 00"),
    (["x", "--sort", "nombre"], "Unknown sorting criteria 'nombre'"),
    (["x", "--limit=-1"], "--limit cannot be negative"),
    (["x", "--offset=-1"], "--offset cannot be negative"),
    (['"x HAVING rating>3'], 'Missing closing quote: "x HAVING rating>3'),
])
def test_wrong_options_stop_the_search(run, argv, message):
    status, out, err, queries = run(*argv)
    assert (status, out, queries) == (2, "", [])
    assert message in err


def test_right_options_are_searched(run):
    status, out, err, queries = run(
        "x", "--year", "2024", "--month", "2", "--day", "29", "--sort", "AUTO")
    assert (status, out, err) == (0, "/a\n/b\n", "")
    assert queries[0]["sort"] == "auto" and queries[0]["day"] == 29


def test_unknown_properties_of_having_give_a_warning(run, monkeypatch):
    monkeypatch.setattr(BagheeraSearcher, "_get_item_info",
                        lambda self, item, file_id, needs: {"path": item["path"]})
    status, out, err, _queries = run("x HAVING tracknumbr!=1 OR tracknumbr!=2")
    assert (status, out) == (0, "/a\n/b\n")
    assert err == "Warning: HAVING compares 'tracknumbr', which is not a property\n"
    err = run("x SUBQUERY y HAVING artits:z")[2]
    assert "'artits'" in err
    assert run("x HAVING content:y")[2] == (
        "Warning: HAVING cannot compare 'content': write it in the query, before HAVING\n")


def test_unknown_properties_of_the_query_give_a_warning(run):
    warning = ("Warning: The query compares '{}', which is not a property. "
               "Quote the text to look for its words\n")
    status, out, err, queries = run("Alien: Romulus OR Alien:3")
    assert (status, out, err) == (0, "/a\n/b\n", warning.format("Alien"))
    assert queries[0]["query"] == "Alien: Romulus OR Alien:3"
    assert run("x SUBQUERY artits:y HAVING artits:z")[2] == (
        warning.format("artits")
        + "Warning: HAVING compares 'artits', which is not a property\n")
    assert run("'Alien:Romulus'", "title:x")[2] == ""


@pytest.mark.parametrize(("condition", "expected"), [
    ("rating:high", "it must be a whole number, like 8"),
    ("width>01920px", "it must be a whole number, like 1920"),
    ("photofnumber>2,8", "it must be a number, like 2.8"),
    ("modified>yesterday", "it must be a date, like 2026-01-31"),
    ("type:Imagen", "it must be one of: Archive, Folder, Audio, Video, Image, "
                    "Document, Spreadsheet, Presentation, Text"),
    ("imagedatetime:2011-12-31",
     "it must be a year, like imagedatetime:2011, or a range for a day, like "
     "imagedatetime>=2011-12-31 imagedatetime<2012-01-01"),
    ("imagedatetime=2011-02",
     "it must be a year, like imagedatetime:2011, or a range for a day, like "
     "imagedatetime>=2011-01-31 imagedatetime<2011-02-01"),
])
def test_values_that_find_nothing_give_a_warning(run, condition, expected):
    warning = f"Warning: The query finds nothing for '{condition}': {expected}\n"
    assert run(f"x OR {condition}")[:3] == (0, "/a\n/b\n", warning)
    assert run(f"x SUBQUERY y {condition}")[2] == warning


def test_wrong_values_of_having_give_a_warning(run, monkeypatch):
    monkeypatch.setattr(BagheeraSearcher, "_get_item_info",
                        lambda self, item, file_id, needs: {"width": 3000})
    warning = "Warning: HAVING has a wrong value in '{}': {}\n"
    assert run("x HAVING width>1920px")[1:3] == (
        "/a\n/b\n", warning.format("width>1920px", "it must be a number, like 1920"))
    assert run("x HAVING imagedatetime!=2011-10-14 OR creationdate=2011")[2] == (
        warning.format("imagedatetime!=2011-10-14",
                       "the date has a time too, so use 'imagedatetime!:2011-10-14'")
        + warning.format("creationdate=2011",
                         "the date has a time too, so use 'creationdate:2011'"))


@pytest.mark.parametrize("argv", [
    ["x tags!=y"], ["x SUBQUERY width>height"], ["foo:x changed>2024-01-01"],
])
def test_what_only_having_has_stops_the_query(run, argv):
    status, out, err, queries = run(*argv)
    assert (status, out, queries) == (1, "", [])
    assert err.startswith("Error executing search: Baloo ") and "HAVING" in err
    assert "Warning" not in err


def test_options_that_find_nothing_give_a_warning(run, monkeypatch):
    asked = []
    monkeypatch.setattr(baloo_tools, "is_indexed_path",
                        lambda path: asked.append(path) or path == "/indexed")
    # Only when nothing is found: looking for the folder takes a moment.
    assert run("x", "--type", "Imagen", "-d", "/missing")[2] == "" and not asked
    err = run("x", "--type", "Imagen", "-d", "/missing", files=())[2]
    assert "Unknown type 'Imagen'; use one of: archive, folder, audio" in err
    assert "The folder /missing is not in the Baloo index" in err
    assert run("x", "--type", "IMAGE", "-d", "/indexed", files=())[2] == ""
    assert run("x", "-d", "/", files=())[2] == ""
    assert asked == ["/missing", "/indexed"]


def test_a_cancelled_search_is_not_a_success(run, monkeypatch):
    def search(self, *_args):
        yield {"id": "1", "path": "/a"}
        raise KeyboardInterrupt

    monkeypatch.setattr(BagheeraSearcher, "search", search)
    status, out, err, _queries = run("x", "-i")
    assert (status, out) == (130, "/a [ID: 1]\n")
    assert "Search canceled" in err


def test_a_search_cancelled_while_baloo_looks_is_not_a_success(run, monkeypatch):
    def execute(self, options):
        raise KeyboardInterrupt

    monkeypatch.setattr(BagheeraSearcher, "_execute_folder_query", execute)
    status, out, err, _queries = run("x")
    assert (status, out) == (130, "")
    assert "Search canceled" in err


def run_process(argv, stdout, files=1, entry="run"):
    """Run the command in a process of its own, with a Baloo that finds
    some files."""
    code = ("import sys\n"
            "from bagheerasearch.core import app\n"
            "from bagheerasearch.core.search_lib.search import BagheeraSearcher\n"
            "BagheeraSearcher._load_baloo_wrapper = lambda self, path: None\n"
            "BagheeraSearcher._execute_query = lambda self, options: [\n"
            "    {'id': format(number, 'x'), 'path': f'/{number}'}\n"
            f"    for number in range({files})]\n"
            f"sys.argv = ['bagheerasearch', '--no-aliases', *{argv!r}]\n"
            f"app.{entry}()\n"
            "print('still running')\n")
    return subprocess.run(
        [sys.executable, "-c", code], stdout=stdout, stderr=subprocess.PIPE,
        env=dict(os.environ, PYTHONPATH=SRC, BAGHEERA_LANG="en"), timeout=60)


@pytest.mark.parametrize(("argv", "entry"), [
    (["x"], "main"), (["x"], "run"), (["x", "-i"], "run"), (["x", "-0"], "run"),
    (["--help-query"], "run"), (["--version"], "main"), (["--version"], "run"),
    (["--help"], "run")])
def test_a_closed_pipe_gives_no_trace(argv, entry):
    reader, writer = os.pipe()
    os.close(reader)
    try:
        result = run_process(argv, writer, entry=entry)
    finally:
        os.close(writer)
    assert (result.returncode, result.stderr) == (1, b"")


@pytest.mark.parametrize("option", ["-v", "-0", "-i"])
def test_the_command_writes_everything_before_ending_at_once(option):
    # More than a pipe holds.
    result = run_process(["x", option], subprocess.PIPE, files=30000)
    assert (result.returncode, result.stderr) == (0, b"")
    out = result.stdout.decode()
    if option == "-0":
        assert out == "".join(f"/{number}\0" for number in range(30000))
        return
    lines = out.splitlines()
    if option == "-v":
        # The paths do not go before the lines written as text.
        assert lines[0] == "Query: 'x'"
        assert lines.pop().startswith("Total: 30000 files found in ")
    ends = [f" [ID: {number:x}]" if option == "-i" else ""
            for number in range(30000)]
    assert lines[-30000:] == [f"/{number}{end}" for number, end in enumerate(ends)]


@pytest.mark.parametrize(("argv", "status", "error"), [
    (["x", "--month", "13", "--year", "2023"], 2, b"The date does not exist"),
    (["x", "--no-such-option"], 2, b"--no-such-option"),
    (["x HAVING (rating=5"], 1, b"Error executing search"),
])
def test_the_command_keeps_the_exit_status(argv, status, error):
    result = run_process(argv, subprocess.PIPE)
    assert (result.returncode, result.stdout) == (status, b"")
    assert error in result.stderr


def test_a_number_too_large_for_the_wrapper(monkeypatch):
    sent = []

    class Library:
        def execute_baloo_query(self, options):
            sent.append(options)
            return b"[]"

    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: Library())
    options = {"query": "x", "limit": 3000000000, "offset": 5}
    assert BagheeraSearcher()._execute_query(options) == []
    assert sent == [b'{"query": "x", "limit": 2147483647, "offset": 5}']
    assert options["limit"] == 3000000000
