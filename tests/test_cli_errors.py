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
    status, out, err, _queries = run("x")
    assert (status, out) == (130, "/a\n")
    assert "Search canceled" in err


@pytest.mark.parametrize("argv", [["x"], ["--help-query"], ["--version"], ["--help"]])
def test_a_closed_pipe_gives_no_trace(argv):
    code = ("import sys\n"
            "from bagheerasearch.core import app\n"
            "from bagheerasearch.core.search_lib.search import BagheeraSearcher\n"
            "BagheeraSearcher._load_baloo_wrapper = lambda self, path: None\n"
            "BagheeraSearcher._execute_query = lambda self, options: [\n"
            "    {'id': '1', 'path': '/a'}]\n"
            f"sys.argv = ['bagheerasearch', '--no-aliases', *{argv!r}]\n"
            "app.main()\n")
    reader, writer = os.pipe()
    os.close(reader)
    try:
        result = subprocess.run(
            [sys.executable, "-c", code], stdout=writer, stderr=subprocess.PIPE,
            env=dict(os.environ, PYTHONPATH=SRC, BAGHEERA_LANG="en"), timeout=60)
    finally:
        os.close(writer)
    assert (result.returncode, result.stderr) == (1, b"")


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
