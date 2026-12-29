"""The names of the applications in the menu of the desktop."""
from pathlib import Path

import pytest

DATA = Path(__file__).parent.parent / "data"
APPLICATIONS = sorted(path.name for path in DATA.glob("*.desktop"))


def _entries(name):
    """Return the entries of a desktop file as a dictionary."""
    lines = (DATA / name).read_text(encoding="utf-8").splitlines()
    assert lines[0] == "[Desktop Entry]"
    entries = [line.split("=", 1) for line in lines[1:] if line]
    assert len(entries) == len(dict(entries))
    return dict(entries)


def test_every_application_has_its_file():
    assert APPLICATIONS == [
        "bagheeragui.desktop", "bagheeramanager.desktop",
        "bagheeratags.desktop", "bagheeraview.desktop"]


@pytest.mark.parametrize("name", APPLICATIONS)
def test_the_names_are_translated(name):
    """A language without a country is found from any of them."""
    entries = _entries(name)
    for key in ("Name", "GenericName", "Comment"):
        assert entries[key]
        for language in ("es", "gl"):
            assert entries[f"{key}[{language}]"]
    languages = {key.partition("[")[2].rstrip("]")
                 for key in entries if "[" in key}
    assert languages <= {"en_US", "es", "gl"}
