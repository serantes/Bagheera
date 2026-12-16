"""The files of the user are not lost when they cannot be written."""
import json
import os

import pytest

from bagheerainfo.core.files import replace_file
from bagheeraview.core import constants


def test_an_error_keeps_the_file(tmp_path):
    path = tmp_path / "config"
    path.write_text("old")
    with pytest.raises(TypeError):
        with replace_file(path) as file:
            file.write("new")
            json.dump({"bad": object()}, file)
    assert path.read_text() == "old"
    assert os.listdir(tmp_path) == ["config"]


def test_links_and_permissions_are_kept(tmp_path):
    path = tmp_path / "config"
    path.write_text("old")
    path.chmod(0o640)
    link = tmp_path / "link"
    link.symlink_to(path)
    with replace_file(link) as file:
        file.write("ñew")
    assert link.is_symlink()
    assert path.read_text(encoding="utf-8") == "ñew"
    assert path.stat().st_mode & 0o777 == 0o640


def test_a_new_file_has_the_usual_permissions(tmp_path):
    (tmp_path / "usual").write_text("")
    with replace_file(tmp_path / "new") as file:
        file.write("x")
    assert (tmp_path / "new").stat().st_mode == \
        (tmp_path / "usual").stat().st_mode


def test_the_settings_survive_a_value_that_cannot_be_saved(
        tmp_path, monkeypatch):
    path = tmp_path / "viewer.json"
    path.write_text('{"a": 1}')
    monkeypatch.setattr(constants, "CONFIG_PATH", str(path))
    monkeypatch.setattr(constants, "CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(constants, "APP_CONFIG", {"a": 2, "b": object()})
    constants.save_app_config()
    assert json.loads(path.read_text()) == {"a": 1}
