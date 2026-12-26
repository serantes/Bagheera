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
def make_editor(tmp_path, monkeypatch):
    """Create tag editors without the user's tag databases or Baloo."""
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(widgets.TagEditWidget, "load_available_tags",
                        lambda self: setattr(self, "available_tags", [PARTY]))
    monkeypatch.setattr(widgets.TagEditWidget,
                        "_migrate_legacy_tag_information", lambda self: None)
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH",
                        str(tmp_path / "tag-info-db"))
    monkeypatch.setattr(metadatamanager, "warn_without_baloo", lambda: None)
    created = []

    def make(standalone=True):
        widget = widgets.TagEditWidget(standalone=standalone)
        widget.saved = {}
        widget.tags_updated.connect(widget.saved.update)
        created.append(widget)
        return widget

    yield make
    for widget in created:
        widget.deleteLater()
    QApplication.processEvents()


@pytest.fixture
def editor(make_editor):
    """A tag editor as Bagheera Tags uses it."""
    return make_editor(standalone=True)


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


def _record_writes(monkeypatch):
    written = []
    write = XattrManager.set_attribute

    def set_attribute(path, name, value):
        written.append(path)
        write(path, name, value)

    monkeypatch.setattr(XattrManager, "set_attribute",
                        staticmethod(set_attribute))
    return written


def _force_check(editor, tag):
    """Check a tag some of the files have, as Ctrl+click does."""
    node = next(node for node in editor.item_mapping[tag] if node)
    assert node.checkState() == Qt.Checked  # Shown as applied, in italics.
    editor.forced_sync_tags.add(tag)
    node.setCheckState(Qt.Unchecked)
    node.setCheckState(Qt.Checked)


def test_files_that_already_have_a_forced_tag_are_not_written(
        editor, tmp_path, monkeypatch):
    tagged = _file(tmp_path, "a.jpg", f"Family,{PARTY}")
    untagged = _file(tmp_path, "b.jpg", "Family")
    _edit(editor, tagged, untagged)
    ctime = os.stat(tagged).st_ctime_ns
    written = _record_writes(monkeypatch)

    _force_check(editor, PARTY)
    editor.save_changes()

    assert written == [untagged]
    assert os.stat(tagged).st_ctime_ns == ctime
    assert _tags(untagged) == {"Family", PARTY}
    # Both files were saved, as far as Bagheera Tags and the viewer know.
    assert editor.saved == {tagged: [PARTY, "Family"],
                            untagged: [PARTY, "Family"]}


def test_files_without_a_removed_tag_are_not_written(
        editor, tmp_path, monkeypatch):
    with_tag = _file(tmp_path, "a.jpg", "Family,Old")
    without_tag = _file(tmp_path, "b.jpg", "Family")
    _edit(editor, with_tag, without_tag)
    written = _record_writes(monkeypatch)

    node = next(node for node in editor.item_mapping["Old"] if node)
    node.setCheckState(Qt.Unchecked)
    editor.save_changes()

    assert written == [with_tag]
    assert _tags(with_tag) == {"Family"}
    assert editor.saved == {with_tag: ["Family"], without_tag: ["Family"]}


def test_saving_without_changes_writes_nothing(editor, tmp_path, monkeypatch):
    paths = [_file(tmp_path, "a.jpg", "Family"), _file(tmp_path, "b.jpg")]
    _edit(editor, *paths)
    written = _record_writes(monkeypatch)

    editor.save_changes()

    assert written == []
    assert editor.saved == {paths[0]: ["Family"], paths[1]: []}


def test_removing_the_last_tag_removes_the_attribute(editor, tmp_path):
    path = _file(tmp_path, "a.jpg", PARTY)
    _edit(editor, path)

    nodes = editor.item_mapping[PARTY]
    (nodes[0] or nodes[1]).setCheckState(Qt.Unchecked)
    editor.save_changes()

    assert XattrManager.read_attribute(path, XATTR_NAME) is None
    assert editor.saved == {path: []}


def _fail_to_write(monkeypatch, failing):
    write = XattrManager.set_attribute

    def set_attribute(path, name, value):
        if path == failing:
            raise IOError(f"Could not save xattr '{name}' for {path}: "
                          "Read-only file system")
        write(path, name, value)

    monkeypatch.setattr(XattrManager, "set_attribute",
                        staticmethod(set_attribute))


def _record_warnings(monkeypatch):
    shown = []
    monkeypatch.setattr(widgets.QMessageBox, "warning",
                        lambda parent, title, text: shown.append(text))
    return shown


def test_the_viewer_reports_the_files_it_could_not_save(
        make_editor, tmp_path, monkeypatch, caplog):
    editor = make_editor(standalone=False)
    read_only = _file(tmp_path, "a.jpg")
    other = _file(tmp_path, "b.jpg")
    _edit(editor, read_only, other)
    _fail_to_write(monkeypatch, read_only)
    shown = _record_warnings(monkeypatch)

    _check(editor, PARTY)
    editor.save_changes()

    assert _tags(other) == {PARTY}
    assert editor.saved == {other: [PARTY]}
    assert len(shown) == 1 and read_only in shown[0] and other not in shown[0]
    assert any(read_only in record.getMessage() and
               record.levelname == "WARNING" for record in caplog.records)


def test_the_message_of_unsaved_files_is_translated(
        make_editor, tmp_path, monkeypatch, ui_language):
    ui_language("es")
    editor = make_editor(standalone=False)
    read_only = _file(tmp_path, "a.jpg")
    _edit(editor, read_only)
    _fail_to_write(monkeypatch, read_only)
    shown = _record_warnings(monkeypatch)

    _check(editor, PARTY)
    editor.save_changes()

    assert shown == [
        f"No se pudieron guardar las etiquetas de 1 archivo:\n{read_only}"]


def test_bagheera_tags_shows_its_own_message(
        editor, tmp_path, monkeypatch, caplog):
    read_only = _file(tmp_path, "a.jpg")
    _edit(editor, read_only)
    _fail_to_write(monkeypatch, read_only)
    shown = _record_warnings(monkeypatch)

    _check(editor, PARTY)
    editor.save_changes()

    assert shown == []
    assert editor.saved == {}
    assert any(read_only in record.getMessage() for record in caplog.records)


def test_read_attribute_tells_a_missing_attribute_from_a_failed_read(tmp_path):
    path = _file(tmp_path, "a.jpg")
    assert XattrManager.read_attribute(path, XATTR_NAME) is None
    os.setxattr(path, XATTR_NAME, b"Family")
    assert XattrManager.read_attribute(path, XATTR_NAME) == "Family"
    with pytest.raises(OSError):
        XattrManager.read_attribute(str(tmp_path / "missing.jpg"), XATTR_NAME)


def test_only_changed_tags_have_a_color_of_their_own(editor, tmp_path):
    """White text could not be read with a light theme: the view paints the
    tags without a color with the text color of the theme."""
    def colors(tag):
        return [node.foreground().color().name()
                if node.data(Qt.ForegroundRole) is not None else None
                for node in editor.item_mapping[tag] if node]

    path = _file(tmp_path, "a.jpg", "Family")
    _edit(editor, path)
    assert colors("Family") == [None, None]
    assert colors(PARTY) == [None]

    _check(editor, PARTY)
    assert colors(PARTY) == ["#569cd6", "#569cd6"]
    editor.item_mapping[PARTY][0].setCheckState(Qt.Unchecked)
    assert set(colors(PARTY)) == {None}

    # The color of a change that was not applied goes with its files.
    _check(editor, PARTY)
    _edit(editor, _file(tmp_path, "b.jpg"))
    assert colors(PARTY) == [None]


def test_a_new_tag_that_is_the_parent_of_another_is_saved(
        editor, tmp_path, monkeypatch):
    path = _file(tmp_path, "a.jpg", PARTY)
    _edit(editor, path)
    dialog = widgets.QInputDialog

    class NewTag(dialog):
        def exec(self):
            self.setTextValue("Events")
            return widgets.QDialog.DialogCode.Accepted

    monkeypatch.setattr(widgets, "QInputDialog", NewTag)
    editor.create_new_tag()
    editor.save_changes()

    assert _tags(path) == {"Events", PARTY}


def test_the_changes_are_kept_when_a_file_cannot_be_saved(
        editor, tmp_path, monkeypatch):
    saved = _file(tmp_path, "a.jpg", "Old")
    failing = _file(tmp_path, "b.jpg", "Old")
    _edit(editor, saved, failing)
    with monkeypatch.context() as patch:
        _fail_to_write(patch, failing)
        _check(editor, PARTY)
        editor.item_mapping["Old"][0].setCheckState(Qt.Unchecked)
        editor.save_changes()
        assert editor.pending_changes() == {PARTY: True, "Old": False}
    assert (_tags(saved), _tags(failing)) == ({PARTY}, {"Old"})

    written = _record_writes(monkeypatch)
    editor.save_changes()
    assert written == [failing]
    assert editor.pending_changes() == {}
