"""Configuration and data folders chosen on the command line (bagheeraview.paths)."""
import os
import sys

import pytest

from bagheerainfo.core.paths import migrate_legacy_dirs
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
    return str(home / ".local" / "share" / "iserantes" / "bagheera")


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
        clean_env / "xdg" / "iserantes" / "bagheera")


def test_data_dir_keeps_legacy_folder_until_xdg_one_exists(clean_env,
                                                           monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(clean_env / "xdg"))
    os.makedirs(_default_data(clean_env))
    assert paths.data_dir() == _default_data(clean_env)
    xdg = clean_env / "xdg" / "iserantes" / "bagheera"
    os.makedirs(xdg)
    assert paths.data_dir() == str(xdg)


def test_relative_xdg_values_are_ignored(clean_env, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", "relative")
    assert paths.config_dir() == str(
        clean_env / ".config" / "iserantes" / "bagheera")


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


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_migration_joins_the_folders_of_every_application(clean_env):
    config = clean_env / ".config" / "iserantes"
    names = ("bagheeraview", "bagheeragui", "bagheeratags", "bagheeramanager")
    for name in names:
        _write(config / name / f"{name}rc", name)
    _write(clean_env / ".config" / "bagheerasearch" / "config.json", "{}")
    _write(config / "karousel" / "karouselrc", "other")
    data = clean_env / ".local" / "share" / "iserantes"
    _write(data / "bagheeraview" / "tag_information" / "data.mdb", "tags")

    migrate_legacy_dirs()
    migrate_legacy_dirs()  # Nothing left to do.

    for name in names:
        assert (config / "bagheera" / f"{name}rc").read_text() == name
    assert (config / "bagheera" / "config.json").read_text() == "{}"
    assert sorted(p.name for p in config.iterdir()) == ["bagheera", "karousel"]
    assert not (clean_env / ".config" / "bagheerasearch").exists()
    assert (data / "bagheera" / "tag_information" / "data.mdb").read_text() == "tags"
    assert not (data / "bagheeraview").exists()


def test_migration_replaces_nothing(clean_env):
    config = clean_env / ".config" / "iserantes"
    _write(config / "bagheera" / "bagheeraviewrc", "new")
    _write(config / "bagheeraview" / "bagheeraviewrc", "old")
    migrate_legacy_dirs()
    assert (config / "bagheera" / "bagheeraviewrc").read_text() == "new"
    assert (config / "bagheeraview" / "bagheeraviewrc").read_text() == "old"


def test_migration_creates_nothing_without_old_folders(clean_env):
    migrate_legacy_dirs()
    assert list(clean_env.iterdir()) == []


def test_migration_keeps_the_data_out_of_xdg_data_home_in_use(clean_env,
                                                              monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(clean_env / "xdg"))
    _write(clean_env / ".local" / "share" / "iserantes" / "bagheeraview"
           / "history.json", "[]")
    # Some modules compute their paths on import, before the migration.
    assert paths.data_dir() == _default_data(clean_env)
    migrate_legacy_dirs()
    assert paths.data_dir() == _default_data(clean_env)
    assert os.listdir(paths.data_dir()) == ["history.json"]
