import errno
import json
import os
from collections import deque
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from bagheeraview.core import constants, widgets
from bagheeraview.core.tag_information import get_tag_information_store
from bagheeraview.core.xmpmanager import XmpManager


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def test_rename_tag_information_preserves_shared_data(tmp_path):
    store = get_tag_information_store(str(tmp_path / "db"))
    store.save_info("animals/cat", "Cat")
    store.associate("favorite-animal", "animals/cat")

    renamed = widgets._rename_tag_info_entries(
        "animals/cat", "animals/feline", store
    )

    assert renamed == 1
    assert store.get_info("animals/cat") is None
    assert store.get_info("animals/feline") == "Cat"
    assert store.get_info("favorite-animal") == "Cat"


def test_rename_tag_information_does_not_overwrite_existing_tag(tmp_path):
    store = get_tag_information_store(str(tmp_path / "db"))
    store.save_info("old", "Old")
    store.save_info("new", "New")

    with pytest.raises(ValueError):
        widgets._rename_tag_info_entries("old", "new", store)

    assert store.get_info("old") == "Old"
    assert store.get_info("new") == "New"


def test_update_config_for_tag_rename_updates_quick_tags_and_regions(
        monkeypatch):
    config = {
        "person_tags": "People, Pet",
        "last_region_name": "People/Alice",
    }
    monkeypatch.setattr(widgets, "APP_CONFIG", config)
    main_win = SimpleNamespace(
        mru_tags=deque(
            ["People/Alice", "People/Alice/Child", "Other"],
            maxlen=10),
        face_names_history=["People/Alice", "People/Alice/Child"])

    widgets._update_config_for_tag_rename(
        "People/Alice", "People/Anne", main_win)

    assert config["person_tags"] == "People, Pet"
    assert config["last_region_name"] == "People/Anne"
    assert list(main_win.mru_tags) == [
        "People/Anne", "People/Anne/Child", "Other"]
    assert main_win.face_names_history == [
        "People/Anne", "People/Anne/Child"]


@pytest.mark.parametrize(
    "old_tag, new_tag, expected",
    [
        ("People", "Gente", "Gente, Pet"),
        ("People", "Family/People", "Family, Pet"),
        ("Pet", "People", "People"),
    ],
)
def test_update_config_for_tag_rename_keeps_region_tags_as_roots(
        monkeypatch, old_tag, new_tag, expected):
    config = {"person_tags": "People, Pet"}
    monkeypatch.setattr(widgets, "APP_CONFIG", config)
    main_win = SimpleNamespace(mru_tags=deque(maxlen=10))

    widgets._update_config_for_tag_rename(old_tag, new_tag, main_win)

    assert config["person_tags"] == expected


def test_partial_tag_rename_confirms_and_updates_associated_data(
        qapp, tmp_path, monkeypatch):
    source = tmp_path / "selected.jpg"
    source.touch()
    (tmp_path / "People_Alice.md").write_text(
        "Information", encoding="utf-8")
    db_path = tmp_path / "tag-info-db"
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH", str(db_path))
    store = get_tag_information_store(str(db_path))
    store.save_info("People/Alice", "Information")
    config = {"person_tags": "People", "mru_tags": []}
    monkeypatch.setattr(widgets, "APP_CONFIG", config)
    monkeypatch.setattr(widgets, "DIRECTORY_TAG_INFO", str(tmp_path))

    class FakeRecognitionDB:
        def __init__(self):
            self.renamed = None

        def get_all_faces(self):
            return [{"tag": "People/Alice"}]

        def rename_tag(self, old_tag, new_tag):
            self.renamed = (old_tag, new_tag)
            return 1

    recognition_db = FakeRecognitionDB()
    monkeypatch.setattr(
        "bagheeraview.core.personrecognition.PersonRecognitionDB._instance",
        recognition_db)
    confirmation_text = []
    monkeypatch.setattr(
        widgets.QMessageBox, "question",
        lambda _parent, _title, text, *_args: (
            confirmation_text.append(text) or widgets.QMessageBox.Yes))

    saved = []
    main_win = SimpleNamespace(
        proxy_model=object(),
        mru_tags=deque(["People/Alice"], maxlen=10),
        face_names_history=["People/Alice"],
        save_config=lambda: saved.append(True))
    dialog = widgets.TagRenameDialog(
        "People/Alice", main_win, all_files=False)
    dialog.found_files = [str(source)]
    dialog.edit_path.setText("People/Anne")

    updated_xattrs = []
    monkeypatch.setattr(
        widgets.XattrManager, "read_attribute",
        lambda *args: "People/Alice")
    monkeypatch.setattr(
        widgets.XattrManager, "set_attribute",
        lambda *args: updated_xattrs.append(args))
    regions = [{"type": "Face", "name": "Alice"}]
    saved_regions = []
    monkeypatch.setattr(
        XmpManager, "load_regions", lambda _path: regions)
    monkeypatch.setattr(
        XmpManager, "save_regions",
        lambda path, updated: saved_regions.append((path, updated)))

    dialog.accept_rename()

    assert len(confirmation_text) == 1
    assert "People/Alice" in confirmation_text[0]
    assert "People/Anne" in confirmation_text[0]
    assert recognition_db.renamed == ("People/Alice", "People/Anne")
    assert updated_xattrs == [(str(source), widgets.XATTR_NAME,
                               "People/Anne")]
    assert saved_regions == [(str(source), [
        {"type": "Face", "name": "Anne"}])]
    assert store.get_info("People/Anne") == "Information"
    assert store.get_info("People/Alice") is None
    assert (tmp_path / "People_Alice.md").exists()
    assert list(main_win.mru_tags) == ["People/Anne"]
    assert main_win.face_names_history == ["People/Anne"]
    assert saved == [True]


@pytest.mark.parametrize(
    ("region_type", "history_attribute", "config_key"),
    [
        ("Face", "face_names_history", "face_names_history"),
        ("Pet", "pet_names_history", "pet_names_history"),
        ("Body", "body_names_history", "body_names_history"),
        ("Object", "object_names_history", "object_names_history"),
        ("Landmark", "landmark_names_history", "landmark_names_history"),
    ],
)
def test_face_name_mru_discards_tags_that_no_longer_exist(
        qapp, monkeypatch, region_type, history_attribute, config_key):
    config = {
        "person_tags": "Root",
        "pet_tags": "Root",
        "body_tags": "Root",
        "object_tags": "Root",
        "landmark_tags": "Root",
    }
    monkeypatch.setattr(widgets, "APP_CONFIG", config)
    saves = []
    main_win = SimpleNamespace(
        tag_edit_widget=SimpleNamespace(available_tags=["Root/Keep"]),
        save_config=lambda: saves.append(True),
    )
    setattr(main_win, history_attribute, ["Root/Keep", "Root/Deleted"])

    input_widget = widgets.FaceNameInputWidget(
        main_win, region_type=region_type)
    input_widget.load_data(["Root/Keep", "Root/Deleted"])

    assert input_widget.get_history() == ["Root/Keep"]
    assert [input_widget.name_combo.itemText(i)
            for i in range(input_widget.name_combo.count())] == ["Keep"]
    assert getattr(main_win, history_attribute) == ["Root/Keep"]
    assert config[config_key] == ["Root/Keep"]
    assert saves == [True]


def test_face_name_mru_keeps_tags_created_in_this_session(qapp, monkeypatch):
    """Baloo has not indexed a new tag yet: the MRU must not drop it."""
    config = {"person_tags": "Root"}
    monkeypatch.setattr(widgets, "APP_CONFIG", config)
    main_win = SimpleNamespace(
        tag_edit_widget=SimpleNamespace(available_tags=["Root/Keep"]),
        session_tags=set(),
        face_names_history=[],
        save_config=lambda: None,
    )

    creator = widgets.FaceNameInputWidget(main_win)
    creator.load_data([])
    creator.update_history("Root/New")
    assert main_win.session_tags == {"Root/New"}

    input_widget = widgets.FaceNameInputWidget(main_win)
    input_widget.load_data(["Root/New", "Root/Keep", "Root/Deleted"])

    assert input_widget.get_history() == ["Root/New", "Root/Keep"]


def test_tag_rename_updates_session_tags(qapp, monkeypatch):
    monkeypatch.setattr(widgets, "APP_CONFIG", {})
    main_win = SimpleNamespace(session_tags={"Root/Old", "Root/Old/Child", "Other"})

    widgets._update_config_for_tag_rename("Root/Old", "Root/New", main_win)

    assert main_win.session_tags == {"Root/New", "Root/New/Child", "Other"}


def test_rename_without_the_viewer_keeps_what_the_viewer_saved(
        qapp, tmp_path, monkeypatch):
    path = tmp_path / "bagheeraviewrc"
    # Read when Bagheera Tags started...
    monkeypatch.setattr(widgets, "APP_CONFIG", {
        "thumb_size": 128, "mru_tags": ["Person/Yamada Hanako"]})
    # ...and what the viewer has saved since then.
    path.write_text(json.dumps({
        "thumb_size": 256, "person_tags": "Person",
        "history": ['search:/tags="Person/Yamada Hanako"', "file:/photos"],
        "face_names_history": ["Person/Yamada Hanako"],
        "mru_tags": ["Person/Tanaka Ringo", "Person/Yamada Hanako"]}))
    history = tmp_path / "history"
    history.write_text(json.dumps([{"path": "tags=Person/Yamada_Hanako"}]))
    monkeypatch.setattr(constants, "CONFIG_PATH", str(path))
    monkeypatch.setattr(widgets, "HISTORY_PATH", str(history))
    layout = tmp_path / "beach.layout"
    layout.write_text('{"main_window": {"search_text": "tags=Person/Yamada_Hanako"}}')
    monkeypatch.setattr(widgets, "LAYOUTS_DIR", str(tmp_path))
    search_settings = tmp_path / "bagheeraguirc"
    search_settings.write_text('{"having_history": ["tags=Person/Yamada_Hanako"]}')
    monkeypatch.setattr(widgets, "SEARCH_CONFIG_PATH", str(search_settings))
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH", str(tmp_path / "db"))
    monkeypatch.setattr(widgets, "PERSON_RECOGNITION_PATH", str(tmp_path / "no"))
    monkeypatch.setattr("bagheerasearch.core.search_lib.BagheeraSearcher", None)
    dialog = widgets.TagRenameDialog("Person/Yamada Hanako")
    dialog.edit_path.setText("Person/Hanako")

    dialog.accept_rename()

    saved = json.loads(path.read_text())
    # Noted for a viewer that is open, with the same number as in memory.
    renames = saved.pop("tag_renames")
    assert [names for _number, *names in renames] == [
        ["Person/Yamada Hanako", "Person/Hanako"]]
    assert widgets.APP_CONFIG["tag_renames"] == renames
    assert saved == {
        "thumb_size": 256, "person_tags": "Person",
        "history": ['search:/tags="Person/Hanako"', "file:/photos"],
        "face_names_history": ["Person/Hanako"],
        "mru_tags": ["Person/Tanaka Ringo", "Person/Hanako"]}
    assert widgets.APP_CONFIG["mru_tags"] == ["Person/Hanako"]
    assert json.loads(history.read_text()) == [{"path": "tags=Person/Hanako"}]
    assert json.loads(layout.read_text()) == {
        "main_window": {"search_text": "tags=Person/Hanako"}}
    assert json.loads(search_settings.read_text()) == {
        "having_history": ["tags=Person/Hanako"], "tag_renames": renames}
    dialog.deleteLater()


def test_a_saved_configuration_that_cannot_be_read_is_left_alone(
        tmp_path, monkeypatch):
    path = tmp_path / "bagheeraviewrc"
    monkeypatch.setattr(constants, "CONFIG_PATH", str(path))
    assert constants.change_saved_config(lambda config: config.update(a=1))
    assert not path.exists()  # There is nothing to change.

    path.write_text("{broken")
    assert not constants.change_saved_config(lambda config: config.update(a=1))
    assert path.read_text() == "{broken"

    path.write_text('{"a": 1}')
    inode = path.stat().st_ino
    assert constants.change_saved_config(lambda config: config.update(a=1))
    assert path.stat().st_ino == inode  # Not written: it had it already.


def test_a_rename_leaves_out_the_files_with_the_words_in_other_tags(
        qapp, tmp_path, monkeypatch):
    tags = {  # By document id, as the index has them.
        1: ("Person/Ana",), 2: ("Person/Ana García", "Trips"),
        3: ("Person/Ana/Child",), 4: ()}
    paths = {number: str(tmp_path / f"{number}.jpg") for number in (*tags, 5)}
    for path in paths.values():
        open(path, "w").close()
    found = [{"path": paths[number], "id": f"{number:x}"} for number in tags]
    found.append({"path": paths[5]})
    monkeypatch.setattr("bagheerasearch.core.search_lib.BagheeraSearcher",
                        lambda: SimpleNamespace(search=lambda *_args: found))
    monkeypatch.setattr(widgets, "get_original_tags", tags.__getitem__)
    dialog = widgets.TagRenameDialog("Person/Ana")
    # The files whose tags are not known are read, as always.
    assert dialog.found_files == [paths[number] for number in (1, 3, 4, 5)]
    dialog.deleteLater()


@pytest.fixture
def rename_dialog(qapp, tmp_path, monkeypatch):
    """Create dialogs that rename a tag in some files, without a viewer."""
    config = {"person_tags": "Person"}
    monkeypatch.setattr(widgets, "APP_CONFIG", config)
    monkeypatch.setattr(constants, "CONFIG_PATH", str(tmp_path / "bagheeraviewrc"))
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH", str(tmp_path / "db"))
    monkeypatch.setattr(widgets, "PERSON_RECOGNITION_PATH", str(tmp_path / "no"))
    created = []

    def create(tag, new_tag, *paths):
        dialog = widgets.TagRenameDialog(tag, all_files=False)
        dialog.found_files = list(paths)
        dialog.edit_path.setText(new_tag)
        dialog.shown = []
        created.append(dialog)
        return dialog

    monkeypatch.setattr(widgets.QMessageBox, "warning",
                        lambda parent, _title, text: parent.shown.append(text))
    yield create
    for dialog in created:
        dialog.deleteLater()


def _photo(tmp_path, name, tags):
    path = str(tmp_path / name)
    open(path, "w").close()
    os.setxattr(path, constants.XATTR_NAME, tags.encode())
    return path


def _tags(path):
    return os.getxattr(path, constants.XATTR_NAME).decode()


def test_the_files_that_could_not_be_renamed_are_told(
        rename_dialog, tmp_path, monkeypatch):
    good = _photo(tmp_path, "a.jpg", "Person/Ana,Trips")
    unread = _photo(tmp_path, "b.jpg", "Person/Ana")
    unwritten = _photo(tmp_path, "c.jpg", "Person/Ana/Child")
    read, write = (widgets.XattrManager.read_attribute,
                   widgets.XattrManager.set_attribute)

    def read_attribute(path, name):
        if path == unread:
            raise OSError(errno.EIO, "Input/output error", path)
        return read(path, name)

    def set_attribute(path, name, value):
        if path == unwritten:
            raise IOError("Read-only file system")
        write(path, name, value)

    monkeypatch.setattr(widgets.XattrManager, "read_attribute",
                        staticmethod(read_attribute))
    monkeypatch.setattr(widgets.XattrManager, "set_attribute",
                        staticmethod(set_attribute))
    dialog = rename_dialog("Person/Ana", "Person/Ana García",
                           unread, good, unwritten)
    dialog.accept_rename()

    assert _tags(good) == "Person/Ana García,Trips"
    assert dialog.shown == [
        f"The tag could not be renamed in 2 files:\n{unread}\n{unwritten}"]
    assert dialog.result() == dialog.DialogCode.Accepted


def test_the_files_that_cannot_have_tags_are_not_a_failure(
        rename_dialog, tmp_path, monkeypatch):
    path = _photo(tmp_path, "a.jpg", "Trips")

    def read_attribute(path, _name):
        raise OSError(errno.ENOTSUP, "Operation not supported", path)

    monkeypatch.setattr(widgets.XattrManager, "read_attribute",
                        staticmethod(read_attribute))
    dialog = rename_dialog("Person/Ana", "Person/Ana García", path)
    dialog.accept_rename()
    assert dialog.shown == []


def test_only_the_regions_of_the_files_with_the_tag_are_renamed(
        rename_dialog, tmp_path, monkeypatch):
    """A region only has the name, that two people can share."""
    tagged = _photo(tmp_path, "a.jpg", "Person/Friends/Ana")
    other = _photo(tmp_path, "b.jpg", "Person/Family/Ana")
    child = _photo(tmp_path, "c.jpg", "Person/Friends/Ana/Child")
    monkeypatch.setattr(XmpManager, "load_regions",
                        lambda _path: [{"type": "Face", "name": "Ana"}])
    saved = {}
    monkeypatch.setattr(XmpManager, "save_regions", saved.__setitem__)
    dialog = rename_dialog("Person/Friends/Ana", "Person/Friends/Ana García",
                           tagged, other, child)
    dialog.accept_rename()

    assert saved == {tagged: [{"type": "Face", "name": "Ana García"}]}
    assert _tags(other) == "Person/Family/Ana"
    assert _tags(child) == "Person/Friends/Ana García/Child"
    assert dialog.shown == []


def test_a_new_name_has_no_empty_levels(rename_dialog, tmp_path):
    path = _photo(tmp_path, "a.jpg", "Person/Ana,Person/Ana/Child")
    dialog = rename_dialog("Person/Ana", " Person// Ana García/ ", path)
    dialog.accept_rename()
    assert _tags(path) == "Person/Ana García,Person/Ana García/Child"
    # The editor reads there the name that was written.
    assert dialog.edit_path.text() == "Person/Ana García"


def test_a_new_name_cannot_have_a_comma(rename_dialog, tmp_path):
    path = _photo(tmp_path, "a.jpg", "Person/Ana")
    dialog = rename_dialog("Person/Ana", "Person/García, Ana", path)
    dialog.show()
    dialog.accept_rename()
    assert dialog.shown == ["A tag cannot contain a comma."]
    assert dialog.isVisible() and dialog.btn_accept.isEnabled()
    assert _tags(path) == "Person/Ana"


def test_a_name_with_empty_levels_can_be_corrected(rename_dialog, tmp_path):
    path = _photo(tmp_path, "a.jpg", "Person//Ana")
    dialog = rename_dialog("Person//Ana", "Person/Ana", path)
    dialog.accept_rename()
    assert _tags(path) == "Person/Ana"
