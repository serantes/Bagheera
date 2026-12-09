"""Saving from the tag editor: which files are written and with what."""
import errno
import os

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from bagheeraview.core import metadatamanager, widgets
from bagheeraview.core.constants import XATTR_NAME
from bagheeraview.core.metadatamanager import XattrManager

PARTY = "Events/Party"


@pytest.fixture
def editor(tmp_path, monkeypatch):
    """A tag editor without the user's tag databases or Baloo."""
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(widgets.TagEditWidget, "load_available_tags",
                        lambda self: setattr(self, "available_tags", [PARTY]))
    monkeypatch.setattr(widgets.TagEditWidget,
                        "_migrate_legacy_tag_information", lambda self: None)
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH",
                        str(tmp_path / "tag-info-db"))
    monkeypatch.setattr(metadatamanager, "notify_baloo", lambda path: None)
    widget = widgets.TagEditWidget(standalone=True)
    widget.saved = {}
    widget.tags_updated.connect(widget.saved.update)
    yield widget
    widget.deleteLater()
    QApplication.processEvents()


def _file(tmp_path, name, tags=""):
    path = str(tmp_path / name)
    open(path, "w").close()
    if tags:
        os.setxattr(path, XATTR_NAME, tags.encode())
    return path


def _tags(path):
    try:
        raw = os.getxattr(path, XATTR_NAME).decode()
    except OSError:
        return set()
    return set(filter(None, raw.split(",")))


def _edit(editor, *paths):
    editor.set_files_data({path: sorted(_tags(path)) for path in paths})


def _check(editor, tag):
    nodes = editor.item_mapping[tag]
    (nodes[0] or nodes[1]).setCheckState(Qt.Checked)


def test_tags_another_program_saved_meanwhile_are_kept(editor, tmp_path):
    path = _file(tmp_path, "a.jpg", "Family")
    _edit(editor, path)
    os.setxattr(path, XATTR_NAME, b"Family,Places/Beach")  # Bagheera Tags.

    _check(editor, PARTY)
    editor.save_changes()

    expected = {"Family", "Places/Beach", PARTY}
    assert _tags(path) == expected
    assert editor.original_tags_per_file[path] == expected
    assert editor.saved == {path: sorted(expected)}


def test_tags_another_program_removed_meanwhile_stay_removed(editor, tmp_path):
    path = _file(tmp_path, "a.jpg", "Family,Old")
    _edit(editor, path)
    os.setxattr(path, XATTR_NAME, b"Family")

    _check(editor, PARTY)
    editor.save_changes()

    assert _tags(path) == {"Family", PARTY}


def test_a_file_whose_tags_cannot_be_read_is_not_overwritten(
        editor, tmp_path, monkeypatch):
    unreadable = _file(tmp_path, "a.jpg", "Family")
    other = _file(tmp_path, "b.jpg")
    _edit(editor, unreadable, other)
    read = XattrManager.read_attribute

    def read_attribute(path, name):
        if path == unreadable:
            raise OSError(errno.EIO, "I/O error")
        return read(path, name)

    monkeypatch.setattr(XattrManager, "read_attribute",
                        staticmethod(read_attribute))
    _check(editor, PARTY)
    editor.save_changes()

    assert _tags(unreadable) == {"Family"}
    assert _tags(other) == {PARTY}
    assert editor.saved == {other: [PARTY]}


def test_read_attribute_tells_a_missing_attribute_from_a_failed_read(tmp_path):
    path = _file(tmp_path, "a.jpg")
    assert XattrManager.read_attribute(path, XATTR_NAME) is None
    os.setxattr(path, XATTR_NAME, b"Family")
    assert XattrManager.read_attribute(path, XATTR_NAME) == "Family"
    with pytest.raises(OSError):
        XattrManager.read_attribute(str(tmp_path / "missing.jpg"), XATTR_NAME)
