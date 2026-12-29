"""The templates of plugins of the documentation: what they do in each case.

They ask a site of the test instead of the real one, and both have to do the
same.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import tomllib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from bagheerainfo.core.plugins import FAILED, FOUND, NOTHING, read_answer

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "doc" / "plugins"
SEARCH = "/search/authors.json"
HANAKO = {"key": "OL1A", "name": "Yamada Hanako", "birth_date": "1950",
          "top_work": "Trenes de Kyoto"}
RINGO = {"key": "OL2A", "name": "Tanaka Ringo", "birth_date": None}


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        self.server.queries.append((url.path, parse_qs(url.query)))
        status, content = self.server.answers.get(url.path, (404, ""))
        if status is None:  # It does not answer until the test ends.
            self.server.ended.wait(30)
            return
        self.send_response(status)
        self.end_headers()
        self.wfile.write(content.encode())

    def log_message(self, *_args):
        pass


class _Site(ThreadingHTTPServer):
    """What the site answers to each path, and what it was asked."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.address = f"http://127.0.0.1:{self.server_port}"
        self.ended = threading.Event()
        self.answers = {}
        self.queries = []

    def add(self, path, data, status=200):
        self.answers[path] = (
            status, data if isinstance(data, str) else json.dumps(data))


@pytest.fixture
def site():
    server = _Site()
    thread = threading.Thread(target=server.serve_forever, args=(.01,))
    thread.start()
    server.add(SEARCH, {"docs": [HANAKO, RINGO]})
    server.add("/authors/OL1A.json", HANAKO)
    server.add("/authors/OL2A.json", RINGO)
    yield server
    server.ended.set()
    server.shutdown()
    thread.join()
    server.server_close()


class _Plugin:
    """A copy of a template, which only finds the programs it is given."""

    def __init__(self, extension, folder, address):
        self.path = folder / f"Open Library.{extension}"
        self.programs = folder / "bin"
        self.programs.mkdir()
        needed = {"py": {"python3": os.path.realpath(sys.executable)},
                  "sh": {name: shutil.which(name) for name in ("curl", "jq")}}
        for name, program in needed[extension].items():
            if program is None:
                pytest.skip(f"{name} is not installed")
            (self.programs / name).symlink_to(program)
        text = (TEMPLATES / f"plugin_template.{extension}").read_text("utf-8")
        timeout = {"py": "TIMEOUT = ", "sh": "\ntimeout="}[extension]
        for old, new in ((site_line(extension, "https://openlibrary.org"),
                          site_line(extension, address)),
                         (f"{timeout}20 ", f"{timeout}0.5 ")):
            assert text.count(old) == 1, old
            text = text.replace(old, new)
        self.path.write_text(text, "utf-8")
        self.path.chmod(0o755)

    def add_kdialog(self, commands):
        """Give it a kdialog that keeps its arguments and runs some commands."""
        path = self.programs / "kdialog"
        path.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {shlex.quote(str(path))}.arguments\n'
                        f"echo A notice of kdialog >&2\n{commands}\n")
        path.chmod(0o755)

    def kdialog_arguments(self):
        return (self.programs / "kdialog.arguments").read_text("utf-8").splitlines()

    def run(self, *arguments):
        """Run it as Bagheera does; return its exit code and its answer."""
        # The encoding of the system may not be that of the plugins.
        environment = {"PATH": str(self.programs), "PYTHONIOENCODING": "latin-1"}
        done = subprocess.run([self.path, *arguments], env=environment, timeout=30,
                              stdin=subprocess.DEVNULL, capture_output=True)
        return done.returncode, read_answer(done.returncode, done.stdout, done.stderr)


def site_line(extension, address):
    """Return the line of a template with the address of the site."""
    return {"py": f'SITE = "{address}"\n', "sh": f"site={address}\n"}[extension]


@pytest.fixture(params=["py", "sh"])
def plugin(request, tmp_path, site):
    return _Plugin(request.param, tmp_path, site.address)


def test_a_single_result_is_used_without_asking(plugin, site):
    site.add(SEARCH, {"docs": [HANAKO]})
    site.add("/authors/OL1A.json", {
        **HANAKO, "death_date": "2020", "photos": [-1, 7, 8],
        "bio": {"type": "/type/text", "value": "Escribió en Ōsaka.\n\nY en *Nara*."}})
    name = 'Yamada "Hanako" & Ñ=?'
    code, answer = plugin.run(name)
    assert (code, answer.status, answer.messages) == (0, FOUND, "")
    assert answer.text == f"""# Yamada Hanako

![Photo](https://covers.openlibrary.org/a/id/7-M.jpg)

**Born**: 1950

**Died**: 2020

Escribió en Ōsaka.

Y en *Nara*.

[Open Library]({site.address}/authors/OL1A)
"""
    assert site.queries[0] == (SEARCH, {"q": [name], "limit": ["20"]})


def test_most_data_may_be_missing(plugin, site):
    site.add(SEARCH, {"docs": [RINGO]})
    site.add("/authors/OL2A.json", {**RINGO, "photos": [-1], "bio": "Pintora."})
    _code, answer = plugin.run("Ringo")
    assert answer.text == ("# Tanaka Ringo\n\nPintora.\n\n"
                           f"[Open Library]({site.address}/authors/OL2A)\n")


def test_one_of_several_results_is_chosen(plugin):
    plugin.add_kdialog("echo OL2A")
    code, answer = plugin.run("Kyoto")
    assert (code, answer.status, answer.messages) == (0, FOUND, "")
    assert answer.text.startswith("# Tanaka Ringo\n")
    assert plugin.kdialog_arguments() == [
        "--title", "Open Library", "--geometry", "600x400+200+200",
        "--menu", "2 results:", "--",
        "OL1A", "Yamada Hanako · 1950 · Trenes de Kyoto", "OL2A", "Tanaka Ringo"]


@pytest.mark.parametrize("plugin", ["sh"], indirect=True)
def test_a_text_with_several_lines_does_not_mix_the_results(plugin, site):
    site.add(SEARCH, {"docs": [{**HANAKO, "top_work": "Trenes\nde Kyoto"}, RINGO]})
    plugin.add_kdialog("echo OL2A")
    _code, answer = plugin.run("Kyoto")
    assert answer.text.startswith("# Tanaka Ringo\n")
    assert plugin.kdialog_arguments()[-4:] == [
        "OL1A", "Yamada Hanako · 1950 · Trenes de Kyoto", "OL2A", "Tanaka Ringo"]


def test_choosing_none_is_not_a_failure(plugin):
    plugin.add_kdialog("exit 1")
    code, answer = plugin.run("Kyoto")
    assert (code, answer.status, answer.messages) == (
        0, NOTHING, "No result was chosen.")


def test_the_first_result_is_used_if_the_user_cannot_be_asked(plugin):
    code, answer = plugin.run("Kyoto")
    assert (code, answer.status) == (0, FOUND)
    assert answer.text.startswith("# Yamada Hanako\n")
    assert answer.messages == (
        "This is the first of 2 results. Install kdialog to choose.")


def test_no_results(plugin, site):
    site.add(SEARCH, {"docs": []})
    assert plugin.run("Ana") == (0, read_answer(0, b"", b""))


@pytest.mark.parametrize("path, status, content, message", [
    (SEARCH, 503, "Busy", "503"),
    (SEARCH, None, "", "timed out"),
    (SEARCH, 200, "<html>Not here</html>", "http://127.0.0.1:"),
    (SEARCH, 200, '{"error": "Not here"}', ""),
    ("/authors/OL1A.json", 404, "", "404"),
    ("/authors/OL1A.json", 200, '{"type": "redirect"}', "name"),
])
def test_an_answer_that_is_not_the_expected_one_is_a_failure(
        plugin, site, path, status, content, message):
    site.add(path, content, status)
    code, answer = plugin.run("Ana")
    assert (code, answer.status) == (1, FAILED)
    assert answer.messages and message in answer.messages


def test_without_connection_it_fails(plugin, site):
    site.socket.close()
    code, answer = plugin.run("Ana")
    assert (code, answer.status) == (1, FAILED)
    assert site.address in answer.messages


def test_a_window_that_cannot_be_shown_is_a_failure(plugin):
    plugin.add_kdialog("exit 255")
    code, answer = plugin.run("Ana")
    assert (code, answer.status, answer.messages) == (
        1, FAILED, "kdialog failed (exit code 255).")


@pytest.mark.parametrize("arguments", [(), ("",), (" ",), ("Ana", "Berta")])
def test_without_a_name_it_tells_how_it_is_used(plugin, site, arguments):
    code, answer = plugin.run(*arguments)
    assert code == 2
    assert answer.messages == f'Usage: {plugin.path} "NAME"'
    assert not site.queries


@pytest.mark.parametrize("plugin", ["sh"], indirect=True)
def test_a_program_that_is_not_installed_is_told(plugin):
    (plugin.programs / "jq").unlink()
    code, answer = plugin.run("Ana")
    assert (code, answer.messages) == (1, "This plugin needs jq.")


def test_the_manuals_link_the_templates_and_they_are_installed():
    names = sorted(path.name for path in TEMPLATES.iterdir())
    assert names == ["plugin_template.py", "plugin_template.sh"]
    manuals = list((ROOT / "doc").glob("*Image Viewer*.md"))
    assert len(manuals) == 3
    for manual in manuals:
        links = re.findall(r"\]\(plugins/([^)]+)\)", manual.read_text("utf-8"))
        assert sorted(set(links)) == names, manual.name
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))
    files = project["tool"]["bagheera"]["components"]["view"]["data-files"]
    assert sorted(files["share/bagheera/doc/plugins"]) == [
        f"doc/plugins/{name}" for name in names]
