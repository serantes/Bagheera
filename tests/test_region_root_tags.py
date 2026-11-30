import json

import pytest

from bagheeraview.core import constants


@pytest.mark.parametrize(
    "value, expected",
    [
        ("Person", "Person"),
        ("Person, Pet", "Person, Pet"),
        ("People/Family, Person", "People, Person"),
        ("People/Family, People/Friends", "People"),
        (" /Person/ , , Pet ", "Person, Pet"),
        ("", ""),
        (None, ""),
    ],
)
def test_normalize_root_tags(value, expected):
    assert constants.normalize_root_tags(value) == expected


def test_load_app_config_reduces_region_tags_to_roots(tmp_path, monkeypatch):
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({
        "person_tags": "People/Family, Person",
        "landmark_tags": "Places/Monuments",
        "mru_tags": ["People/Family/Alice"],
    }), encoding="utf-8")
    monkeypatch.setattr(constants, "CONFIG_PATH", str(config_path))

    config = constants.load_app_config()

    assert config["person_tags"] == "People, Person"
    assert config["landmark_tags"] == "Places"
    assert config["mru_tags"] == ["People/Family/Alice"]
    assert "pet_tags" not in config


def test_settings_root_tags_validator_rejects_slash(qapp):
    from PySide6.QtGui import QValidator
    from PySide6.QtWidgets import QWidget

    from bagheeraview.core.settings import SettingsDialog

    parent = QWidget()
    validator = SettingsDialog._root_tags_validator(parent)

    assert validator.validate("Person, Pet", 0)[0] == QValidator.Acceptable
    assert validator.validate("Person/Family", 0)[0] == QValidator.Invalid
