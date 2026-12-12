from datetime import date
import os
import shutil
import subprocess
import sys
from unittest.mock import Mock
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from bagheerarunner import runner


@pytest.fixture
def service(monkeypatch):
    searcher = Mock()
    searcher.search.return_value = []
    monkeypatch.setattr(runner, "load_alias_index", lambda: "aliases")
    monkeypatch.setattr(runner, "load_entity_index", lambda **kwargs: "entities")
    factory = Mock(return_value=searcher)
    monkeypatch.setattr(runner, "BagheeraSearcher", factory)
    monkeypatch.setattr(runner, "_legacy_aliases", lambda query: query)
    instance = runner.Runner.__new__(runner.Runner)
    instance.full_search = "dolphin"
    return instance, searcher, factory


def test_search_splits_clauses_and_paginates_after_filters(service, tmp_path):
    instance, searcher, factory = service
    path = tmp_path / "café file.txt"
    path.touch()
    searcher.search.return_value = [{"path": str(path)}]
    query = "KDE HAVING tags:Work SUBQUERY image HAVING width>height"

    matches = instance.Match(query)

    searcher.search.assert_called_once_with(
        "KDE", {}, {
            "having": "tags:Work", "limit": 14,
            "subqueries": [("AND", "image", "width>height")],
        })
    assert factory.call_args.kwargs["alias_index"] == "aliases"
    assert factory.call_args.kwargs["entity_index"] == "entities"
    assert matches[1][0] == path.as_uri()
    assert list(matches[1][5]["urls"]) == [path.as_uri()]
    assert matches[0][0].startswith(runner.DOLPHIN)
    assert parse_qs(urlsplit(matches[0][0]).query) == {
        "search": [query], "checkContent": ["yes"], "url": ["file:///"],
        "title": [f"Files containing “{query}”"],
    }


def test_search_recreates_indices_and_bounds_results(service, tmp_path):
    instance, searcher, factory = service
    searcher.search.return_value = [{"path": str(tmp_path / str(i))}
                                    for i in range(20)]
    for _ in range(2):
        assert len(instance.Match("test")) == runner.MAX_RESULTS
    assert factory.call_count == 2
    assert searcher.search.call_args.args[1] == {"limit": 14}


@pytest.mark.parametrize("query", ["test", "modified today", "recently used"])
def test_results_share_a_category_and_keep_their_order(service, tmp_path, query):
    # KRunner would cut the files of a second category to 5, and sort those
    # with the same relevance by name.
    instance, searcher, _ = service
    names = ["b", "c", "a"]
    searcher.search.return_value = [{"path": str(tmp_path / name)} for name in names]
    matches = instance.Match(query)
    assert {match[5]["category"] for match in matches} == {"Bagheera"}
    assert [match[1] for match in matches[-3:]] == names
    relevances = [match[4] for match in matches]
    assert relevances == sorted(set(relevances), reverse=True)
    assert 0 < relevances[-1] and relevances[0] == 1


def test_query_errors_are_shown_as_a_result(service, monkeypatch):
    instance, searcher, _ = service
    searcher.search.side_effect = ValueError("invalid query")
    (match,) = instance.Match("test HAVING (")
    assert match[:2] == ("", "invalid query")
    popen = Mock()
    monkeypatch.setattr(runner.subprocess, "Popen", popen)
    instance.Run(match[0], "")
    popen.assert_not_called()


def test_other_errors_are_propagated(service):
    instance, searcher, _ = service
    searcher.search.side_effect = RuntimeError("no index")
    with pytest.raises(RuntimeError, match="no index"):
        instance.Match("test")


def test_having_limit_is_applied_after_real_library_filter(monkeypatch, tmp_path):
    from bagheerasearch.core.search_lib.search import BagheeraSearcher

    monkeypatch.setattr(runner, "_legacy_aliases", lambda query: query)
    monkeypatch.setattr(runner, "load_alias_index", lambda: None)
    monkeypatch.setattr(runner, "load_entity_index", lambda **kwargs: None)
    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda *args: None)
    items = [{"id": format(index + 1, "x"), "path": str(tmp_path / str(index))}
             for index in range(15)]
    execute = Mock(return_value=items)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute)
    monkeypatch.setattr(BagheeraSearcher, "_get_item_info",
                        lambda self, item, file_id, needs:
                        {"rating": 5 if file_id == 15 else 1})
    instance = runner.Runner.__new__(runner.Runner)
    instance.full_search = "dolphin"

    matches = instance.Match("report HAVING rating>=4")

    assert len(matches) == 2
    assert matches[1][0] == (tmp_path / "14").as_uri()
    assert "limit" not in execute.call_args.args[0]


def test_help_uses_current_search_documentation(service):
    instance, searcher, _ = service
    text = " ".join(row[1] for row in instance.Match("search help bagheera"))
    assert "HAVING" in text
    assert "SUBQUERY" in text
    assert "MODIFIED LAST" in text
    assert instance.Match("search help examples")
    assert len(instance.Match("search help type")) == len(runner._TYPE_PROPERTIES)
    assert "AlbumArtist" in instance.Match("search help type audio")[0][1]
    assert instance.Match("search help full")[0][0] == runner.HELP_WINDOW
    assert any(row[0] == runner.HELP_WINDOW for row in instance.Match("search help"))
    searcher.search.assert_not_called()


def test_full_help_opens_read_only_window(service, monkeypatch):
    from bagheerarunner.help import HelpDialog
    from bagheerasearch.core.help_texts import query_syntax_help

    instance, _, _ = service
    popen = Mock()
    monkeypatch.setattr(runner.subprocess, "Popen", popen)
    instance.Run(instance.Match("search help full")[0][0], "")
    popen.assert_called_once_with(
        [sys.executable, "-m", "bagheerarunner.help"], start_new_session=True)
    dialog = HelpDialog()
    assert dialog.text.isReadOnly()
    assert dialog.text.toPlainText() == query_syntax_help(
        "Bagheera Search", "bagheerasearch")
    dialog.close()


def test_recent_and_timeline_shortcuts(service, monkeypatch):
    instance, searcher, _ = service
    assert len(instance.Match("recently used")) == 3
    assert searcher.search.call_args.args[0] == "MODIFIED TODAY"
    links, query = runner._timeline("modified last week", date(2026, 12, 12))
    assert links == []
    assert query == "MODIFIED LAST WEEK"
    links, query = runner._timeline("modified yesterday", date(2026, 12, 12))
    assert links[0][0] == "timeline:/2026-12/2026-12-11/"
    assert query == "modified=2026-12-11"
    assert runner._timeline("modified >2026-12-10", date.today()) == (
        [], "modified >2026-12-10")


@pytest.mark.parametrize(("query", "search"), [
    ("modified current week", "MODIFIED THIS WEEK"),
    ("modified this week", "MODIFIED THIS WEEK"),
    ("modified last  2 weeks", "MODIFIED LAST 2 WEEKS"),
    ("Modified 3 days ago", "MODIFIED 3 DAYS AGO"),
])
def test_lowercase_dates_are_searched(query, search):
    assert runner._timeline(query, date(2026, 12, 12)) == ([], search)


@pytest.mark.parametrize("query", [
    "modified photos", "modified last", "modified today Photos",
    "MODIFIED TODAY", "MODIFIED LAST 2 WEEKS"])
def test_other_modified_queries_are_ordinary_searches(service, tmp_path, query):
    instance, searcher, _ = service
    searcher.search.return_value = [{"path": str(tmp_path / "test")}]
    matches = instance.Match(query)
    assert searcher.search.call_args.args[0] == query
    assert matches[0][0].startswith(runner.DOLPHIN)


def test_date_out_of_range_is_an_error_result(service):
    (match,) = service[0].Match("modified last 99999 years")
    assert match[0] == ""


def test_shortcuts_ignore_case(service):
    instance, _, _ = service
    assert instance.Match("Search Help Types") == instance.Match("search help types")
    assert instance.Match("Recently used")[0][0] == "recentlyused:/"
    assert instance.Match("Modified")[0][0] == "timeline:/"


def test_desktop_file_lists_use_commas():
    # KRunner splits them at commas; semicolons made a single syntax.
    text = runner.files("bagheerarunner").joinpath(
        "plasma-runner-bagheera.desktop").read_text(encoding="utf-8")
    values = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
    syntaxes = values["X-Plasma-Runner-Syntaxes"].split(",")
    descriptions = values["X-Plasma-Runner-Syntax-Descriptions"].split(",")
    assert len(syntaxes) == len(descriptions) == 4
    assert not any(";" in text for text in syntaxes + descriptions)


def test_open_result_and_full_search(service, monkeypatch, tmp_path):
    instance, _, _ = service
    popen = Mock()
    monkeypatch.setattr(runner.subprocess, "Popen", popen)
    path = tmp_path / "a b.txt"
    instance.Run(path.as_uri(), "openFolder")
    assert popen.call_args.args[0] == ["kde-open", tmp_path.as_uri()]
    instance.Run(runner.GUI + "tags%3AWork%20HAVING%20rating%3E3", "")
    assert popen.call_args.args[0][-2:] == ["--query", "tags:Work HAVING rating>3"]
    uri = runner.DOLPHIN + "search=foo&checkContent=yes&url=file%3A%2F%2F%2F"
    instance.Run(uri, "")
    assert popen.call_args.args[0] == ["dolphin", uri]


@pytest.mark.parametrize("destination", ["dolphin", "bagheeragui"])
def test_only_configured_full_search_is_offered(service, tmp_path, destination):
    instance, searcher, _ = service
    instance.full_search = destination
    searcher.search.return_value = [{"path": str(tmp_path / "test")}]
    query = 'tags:"café & tea" HAVING rating>=4'
    matches = instance.Match(query)
    assert len(matches) == 2
    data, label = matches[0][:2]
    if destination == "dolphin":
        assert label == "Open full search in Dolphin"
        assert data.startswith(runner.DOLPHIN)
        params = parse_qs(urlsplit(data).query)
        assert params["search"] == [query]
        assert params["title"] == [f"Files containing “{query}”"]
    else:
        assert label == "Open full search in Bagheera"
        assert data.startswith(runner.GUI)
        assert unquote(data[len(runner.GUI):]) == query


def test_install_registers_current_python(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(runner.sys, "executable", '/tmp/a b/python')
    stop = Mock()
    monkeypatch.setattr(runner, "_stop_running_service", stop)
    runner.install()
    service = tmp_path / "dbus-1/services/org.kde.runners.bagheera.service"
    desktop = tmp_path / "krunner/dbusplugins/plasma-runner-bagheera.desktop"
    assert 'Exec="/tmp/a b/python" -m bagheerarunner.runner' in service.read_text()
    assert "--full-search dolphin" in service.read_text()
    assert "org.kde.runners.bagheera" in desktop.read_text()
    runner.install("bagheeragui")
    assert "--full-search bagheeragui" in service.read_text()
    assert stop.call_count == 2


def test_install_reports_failure_to_stop_service(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    stop = Mock(side_effect=RuntimeError("Could not stop service"))
    monkeypatch.setattr(runner, "_stop_running_service", stop)
    with pytest.raises(RuntimeError, match="Could not stop service"):
        runner.install()
    assert "Installed" not in capsys.readouterr().out


def test_uninstall_removes_only_user_registration(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(runner, "_stop_running_service", lambda: None)
    runner.install("bagheeragui")
    desktop, service = runner._registration_paths()
    other = desktop.parent / "other.desktop"
    other.write_text("keep")
    runner.uninstall()
    assert not desktop.exists()
    assert not service.exists()
    assert other.read_text() == "keep"
    runner.uninstall()


def test_uninstall_refuses_foreign_service_without_partial_removal(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(runner, "_stop_running_service", lambda: None)
    runner.install()
    desktop, service = runner._registration_paths()
    service.write_text("[D-BUS Service]\nName=org.kde.runners.bagheera\nExec=/other\n")
    with pytest.raises(ValueError, match="Not a Bagheera runner user service"):
        runner.uninstall()
    assert desktop.exists()
    assert service.exists()


def test_legacy_properties_preserve_quoted_text():
    query = 'folder:"My photos" resolution>=1920x1080 tags:"resolution=1x2" tags:resolution=4x5'
    assert runner._legacy_properties(query) == (
        '(type:folder AND filename:"My photos") '
        '(width>=1920 AND height>=1080) tags:"resolution=1x2" tags:resolution=4x5')


def test_legacy_aliases_expand_values_not_properties(monkeypatch, tmp_path):
    monkeypatch.setattr(runner.Path, "home", lambda: tmp_path)
    path = tmp_path / ".config/bagheera/aliases"
    path.parent.mkdir(parents=True)
    path.write_text('foo,Some Name\nfilename,not a property\nHAVING,no\n', encoding="utf-8")
    assert runner._legacy_aliases('filename:foo AND tags:"foo"') == (
        'filename:"Some Name" AND tags:"Some Name"')
    assert runner._legacy_aliases('foo HAVING tags:foo') == (
        '"Some Name" HAVING tags:"Some Name"')
    path.write_text("invalid\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid alias"):
        runner._legacy_aliases("foo")


@pytest.mark.skipif(not shutil.which("dbus-run-session"), reason="D-Bus unavailable")
def test_installed_service_activates_and_speaks_krunner(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    script = """
import dbus
from bagheerarunner.runner import install, SERVICE
bus = dbus.SessionBus()
assert not bus.name_has_owner(SERVICE)
install()
assert not bus.name_has_owner(SERVICE)
obj = bus.get_object('org.kde.runners.bagheera', '/runner')
iface = dbus.Interface(obj, 'org.kde.krunner1')
matches = iface.Match('search help examples')
assert matches and 'SUBQUERY' in ' '.join(str(m[1]) for m in matches)
assert any(a[0] == 'openFolder' for a in iface.Actions())
assert bus.name_has_owner(SERVICE)
install('bagheeragui')
assert not bus.name_has_owner(SERVICE)
obj = bus.get_object(SERVICE, '/runner')
assert dbus.Interface(obj, 'org.kde.krunner1').Match('search help full')[0][0] == 'bagheera-help:/'
app = bus.get_object(SERVICE, '/App')
app.Quit(dbus_interface=SERVICE)
"""
    env = os.environ.copy()
    subprocess.run(["dbus-run-session", "--", sys.executable, "-c", script],
                   env=env, check=True, timeout=30, capture_output=True, text=True)


@pytest.mark.skipif(not shutil.which("dbus-run-session"), reason="D-Bus unavailable")
def test_install_terminates_a_service_that_does_not_answer(tmp_path):
    script = """
import subprocess, sys, time
import dbus
from bagheerarunner import runner
busy = subprocess.Popen([sys.executable, '-c', '''
import time
import dbus
import dbus.service
name = dbus.service.BusName("org.kde.runners.bagheera", dbus.SessionBus())
time.sleep(60)
'''])
bus = dbus.SessionBus()
while not bus.name_has_owner(runner.SERVICE):
    assert busy.poll() is None
    time.sleep(0.05)
runner.install()
assert busy.wait(5) == -15
assert not bus.name_has_owner(runner.SERVICE)
"""
    env = dict(os.environ, XDG_DATA_HOME=str(tmp_path))
    subprocess.run(["dbus-run-session", "--", sys.executable, "-c", script],
                   env=env, check=True, timeout=40, capture_output=True, text=True)


@pytest.mark.skipif(not shutil.which("dbus-run-session"), reason="D-Bus unavailable")
def test_idle_service_stops_and_starts_again(tmp_path):
    script = """
import subprocess, sys, time
import dbus
from bagheerarunner.runner import SERVICE
bus = dbus.SessionBus()

def start():
    process = subprocess.Popen([sys.executable, '-c',
        'import sys; from bagheerarunner import runner;'
        'runner.IDLE_SECONDS = 2; sys.argv = ["runner"]; runner.main()'])
    while not bus.name_has_owner(SERVICE):
        assert process.poll() is None
        time.sleep(0.05)
    return process

for _ in range(2):
    process = start()
    iface = dbus.Interface(bus.get_object(SERVICE, '/runner'), 'org.kde.krunner1')
    # Each call starts the idle time again: 3 s of use in all.
    for _ in range(6):
        assert iface.Match('search help')
        time.sleep(0.5)
    assert process.poll() is None
    assert process.wait(10) == 0
    assert not bus.name_has_owner(SERVICE)
"""
    env = dict(os.environ, XDG_DATA_HOME=str(tmp_path))
    subprocess.run(["dbus-run-session", "--", sys.executable, "-c", script],
                   env=env, check=True, timeout=60, capture_output=True, text=True)
