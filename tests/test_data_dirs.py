"""Configuration and data folders chosen on the command line (bagheeraview.paths)."""
import os
import sys

import pytest

from bagheeraview import cli, paths


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    """A home without XDG variables nor folder overrides."""
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME",
                 paths.CONFIG_DIR_ENV, paths.DATA_DIR_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def _default_data(home):
    return str(home / ".local" / "share" / "iserantes" / "bagheeraview")


@pytest.mark.parametrize("args", [
    ["--data-dir", "/srv/data", "photo.jpg"],
    ["--data-dir=/srv/data", "photo.jpg"],
    ["photo.jpg", "--data-dir", "/srv/data"],
])
def test_extract_dir_options_accepts_both_forms(args):
    remaining, overrides = paths.extract_dir_options(args)
    assert remaining == ["photo.jpg"]
    assert overrides == {paths.DATA_DIR_ENV: "/srv/data"}


def test_extract_dir_options_keeps_other_arguments_and_last_value_wins():
    remaining, overrides = paths.extract_dir_options(
        ["--x11", "--config-dir", "/a", "--resolution", "800x600",
         "--config-dir=/b", "--data-directory", "x"])
    assert remaining == ["--x11", "--resolution", "800x600",
                         "--data-directory", "x"]
    assert overrides == {paths.CONFIG_DIR_ENV: "/b"}


def test_extract_dir_options_makes_folders_absolute(clean_env, monkeypatch):
    monkeypatch.chdir(clean_env)
    _remaining, overrides = paths.extract_dir_options(
        ["--config-dir", "~/cfg", "--data-dir", "rel/data"])
    assert overrides == {
        paths.CONFIG_DIR_ENV: str(clean_env / "cfg"),
        paths.DATA_DIR_ENV: str(clean_env / "rel" / "data"),
    }


@pytest.mark.parametrize("args", [
    ["--data-dir"], ["--data-dir="], ["--config-dir", "  "]])
def test_extract_dir_options_rejects_missing_values(args):
    with pytest.raises(ValueError, match="requires a folder"):
        paths.extract_dir_options(args)


def test_overrides_replace_config_and_data_but_not_models(clean_env,
                                                          monkeypatch):
    monkeypatch.setenv(paths.CONFIG_DIR_ENV, str(clean_env / "c"))
    monkeypatch.setenv(paths.DATA_DIR_ENV, str(clean_env / "d"))
    assert paths.config_dir() == str(clean_env / "c")
    assert paths.data_dir() == str(clean_env / "d")
    assert paths.models_dir() == _default_data(clean_env)


def test_empty_override_is_ignored(clean_env, monkeypatch):
    monkeypatch.setenv(paths.DATA_DIR_ENV, "")
    assert paths.data_dir() == _default_data(clean_env)


def test_data_dir_follows_xdg_data_home(clean_env, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(clean_env / "xdg"))
    assert paths.data_dir() == str(
        clean_env / "xdg" / "iserantes" / "bagheeraview")


def test_data_dir_keeps_legacy_folder_until_xdg_one_exists(clean_env,
                                                           monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(clean_env / "xdg"))
    os.makedirs(_default_data(clean_env))
    assert paths.data_dir() == _default_data(clean_env)
    xdg = clean_env / "xdg" / "iserantes" / "bagheeraview"
    os.makedirs(xdg)
    assert paths.data_dir() == str(xdg)


def test_relative_xdg_values_are_ignored(clean_env, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", "relative")
    assert paths.config_dir() == str(
        clean_env / ".config" / "iserantes" / "bagheeraview")


def test_cli_sets_variables_and_removes_options(clean_env, monkeypatch):
    started = []
    fake_app = type(sys)("bagheeraview.core.app")
    fake_app.main = lambda: started.append(list(sys.argv))
    monkeypatch.setitem(sys.modules, "bagheeraview.core.app", fake_app)
    monkeypatch.setattr(sys, "argv", [
        "bagheeraview", "--data-dir", str(clean_env / "d"), "photo.jpg"])
    cli.main()
    assert started == [["bagheeraview", "photo.jpg"]]
    assert os.environ[paths.DATA_DIR_ENV] == str(clean_env / "d")


def test_cli_reports_missing_value(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["bagheeraview", "--config-dir"])
    with pytest.raises(SystemExit) as exit_info:
        cli.main()
    assert exit_info.value.code == 2
    assert "--config-dir requires a folder" in capsys.readouterr().err


def test_app_main_restarts_through_cli_when_options_are_left(monkeypatch):
    from bagheeraview.core import app

    calls = []

    def fake_execv(executable, argv):
        calls.append(argv)
        raise SystemExit(0)

    monkeypatch.setattr(app.os, "execv", fake_execv)
    monkeypatch.setattr(sys, "argv",
                        ["bagheeraview", "--data-dir=/srv/d", "x.jpg"])
    with pytest.raises(SystemExit):
        app.main()
    assert calls == [[sys.executable, "-m", "bagheeraview",
                      "--data-dir=/srv/d", "x.jpg"]]


def test_app_main_continues_without_options(monkeypatch):
    from bagheeraview.core import app

    monkeypatch.setattr(app.os, "execv", pytest.fail)
    monkeypatch.setattr(sys, "argv", ["bagheeraview", "x.jpg"])
    app._restart_for_dir_options()
