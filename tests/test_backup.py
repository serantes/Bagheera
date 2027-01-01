"""Backups: what they have, what is restored and what the log tells."""
import io
import json
import os
import tarfile

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox

from bagheerainfo.core import plugins
from bagheerainfo.core import store as store_module
from bagheerainfo.core.backup import (
    ADDED, FAILED, REMOVED, REPLACED, UNCHANGED, Backup, BackupError,
    read_backup, restore_backup, write_backup)
from bagheerainfo.core.catalog import AlbumOccurrence, Harvest
from bagheerainfo.core.entities import Entity, implicit_person
from bagheeramanager.gui import app as manager_app
from bagheeramanager.gui import backup_dialogs
from bagheeraview.core import constants, personrecognition, userdata, widgets
from bagheeraview.core.pairrecords import detached_key, join_pair, split_pair


@pytest.fixture
def make_store(tmp_path):
    stores = []

    def make(name="info"):
        store = store_module.get_store(str(tmp_path / name))
        stores.append(store)
        return store

    yield make
    for store in stores:
        if store_module._STORES.pop(store.path, None) is not None:
            store.env.close()


@pytest.fixture
def user_files(tmp_path, monkeypatch):
    """Point every file of the viewer to a folder of the test."""
    folder = tmp_path / "user"
    folder.mkdir()
    for name, value in (("BOOKMARKS_PATH", "favorites.json"),
                        ("HISTORY_PATH", "history.json"),
                        ("LAYOUTS_DIR", "layouts"),
                        ("CONFIG_DIR", "config"),
                        ("CONFIG_PATH", "config/bagheeraviewrc"),
                        ("DUPLICATE_CACHE_PATH", "duplicates")):
        monkeypatch.setattr(constants, name, str(folder / value))
    monkeypatch.setattr(personrecognition, "PERSON_RECOGNITION_PATH",
                        str(folder / "faces"))
    monkeypatch.setattr(backup_dialogs, "data_dir", lambda: str(folder))
    monkeypatch.setattr(plugins, "PLUGINS_DIR", str(folder / "plugins"))
    yield folder
    database = personrecognition.PersonRecognitionDB._instance
    if database is not None:
        database.close()


def _fill(store):
    """Store a bit of everything; return the entity with a card."""
    clarke = implicit_person("Arthur C. Clarke")
    clarke.kind = "person"
    clarke.real = "Arthur Charles Clarke"
    clarke.aliases = ["Arthur Charles Clarke"]
    clarke.imported = {"wikidata": ["A. C. Clarke"]}
    clarke.ids = {"wikidata": "Q47087", "wikipedia:es": "Arthur C. Clarke"}
    clarke.description = "British writer"
    clarke.tags = ["People/Clarke"]
    clarke = store.save_entity_info(clarke, "# Clarke\n\nEscritor británico.\n")
    store.save_entity(Entity(id="a:x", name="Magic", kind="album", artist="Queen"))
    store.set_credit("Clarke & Lee", ["Arthur C. Clarke", "Gentry Lee"])
    store.set_credit("AA. VV. 2", [])
    store.set_aliases("Places/Kioto", ["Kyoto", "京都"], real_name="Kyoto")
    store.save_info("Places/Madrid", "# Madrid\n")
    store.save_template("Person: long/short", "# {name}\n")
    return clarke


def _state(store):
    data = store.read_all()
    data["entities"] = sorted(map(repr, data["entities"]))
    return data


def _harvest():
    return Harvest(
        values={"Author": {"Arthur C. Clarke": [1], "Clarke & Lee": [2]}},
        albums=[AlbumOccurrence(title="Magic", artist="Queen", files=[3])],
        tags={"People/Clarke": [1], "Places/Kioto": [4]})


def _rewrite(path, changes):
    """Change some files of a backup, as the user would do by hand."""
    with tarfile.open(path) as archive:
        files = {member.name: archive.extractfile(member).read()
                 for member in archive if member.isfile()}
    for name, change in changes.items():
        name = f"bagheera-backup/{name}"
        content = change(files.get(name, b"").decode())
        if content is None:
            del files[name]
        else:
            files[name] = content.encode()
    with tarfile.open(path, "w:gz") as archive:
        for name, content in files.items():
            # Packed from another folder.
            member = tarfile.TarInfo("./copy/" + name)
            member.size = len(content)
            archive.addfile(member, io.BytesIO(content))


def _results(report, section):
    return {result.name: result for result in report.results
            if result.section == section}


def test_round_trip_into_an_empty_store(make_store, tmp_path):
    source, target = make_store("a"), make_store("b")
    clarke = _fill(source)
    path = str(tmp_path / "b.tar.gz")
    write_backup(path, source.read_all(), ["problem"], readme="read me")
    backup = read_backup(path)
    assert backup.dismissed == ["problem"]
    report = restore_backup(target, backup)
    assert _state(target) == _state(source)
    assert not report.incomplete() and not report.index_checked
    assert report.counts() == {ADDED: len(report.results)}
    # The card is still shared by the person and the tag.
    assert target.get_info_key("People/Clarke") == clarke.info
    # Again: nothing changes.
    report = restore_backup(target, backup, remove_others=True)
    assert report.counts() == {UNCHANGED: len(report.results)}


def test_files_are_readable_and_have_nothing_of_the_index(make_store, tmp_path):
    store = make_store()
    _fill(store)
    path = str(tmp_path / "b.tar.gz")
    write_backup(path, store.read_all())
    with tarfile.open(path, "r:gz") as archive:
        texts = {name: archive.extractfile(name).read().decode()
                 for name in archive.getnames()}
    entity = next(record for record in json.loads(
        texts["bagheera-backup/entities.json"]) if record["kind"] == "person")
    assert "info" not in entity
    assert texts["bagheera-backup/" + entity["card"]].startswith("# Clarke")
    assert "京都" in texts["bagheera-backup/tags.json"]
    tags = json.loads(texts["bagheera-backup/tags.json"])
    # With the names of the person it is linked to, also those of Wikidata.
    assert {"tag": "People/Clarke", "card": entity["card"],
            "aliases": ["Arthur C. Clarke", "Arthur Charles Clarke",
                        "A. C. Clarke"],
            "real": "Arthur Charles Clarke"} in tags


def test_changes_made_by_hand_are_restored(make_store, tmp_path):
    store = make_store()
    _fill(store)
    path = str(tmp_path / "b.tar.gz")
    write_backup(path, store.read_all())

    def add(text):
        records = json.loads(text)
        next(record for record in records
             if record["name"] == "Arthur C. Clarke")["aliases"].append("ACC")
        return json.dumps([*records, {
            "name": "Ursula K. Le Guin", "card": "cards/ursula.md"}])

    _rewrite(path, {"entities.json": add,
                    "cards/ursula.md": lambda _text: "﻿# Ursula\n"})
    report = restore_backup(store, read_backup(path))
    names = _results(report, "entity")
    assert names["Arthur C. Clarke"].status == REPLACED
    assert names["Magic"].status == UNCHANGED
    assert names["Ursula K. Le Guin"].status == ADDED
    entities = {entity.name: entity for entity in store.read_all()["entities"]}
    assert entities["Arthur C. Clarke"].aliases == ["Arthur Charles Clarke", "ACC"]
    assert store.get_entity_info(entities["Ursula K. Le Guin"]) == "# Ursula\n"
    # Restoring it again does not add her twice: she has no identifier.
    restore_backup(store, read_backup(path))
    assert len(store.read_all()["entities"]) == 3


def test_what_cannot_be_restored_is_told_and_does_not_stop_the_rest(make_store):
    store = make_store()
    backup = Backup(
        entities=[{"name": "Good", "id": "1"}, {"id": "2"}, "text",
                  {"name": "Again", "id": "1"},
                  {"name": "Part", "id": "3", "aliases": ["a", 5], "alias": "b",
                   "kind": "robot", "real": "Nobody", "card": "cards/no.md"}],
        credits=[{"value": "A & B"}, {"value": "C & D", "names": ["C", "D"]}],
        tags=[{"tag": "x" * 600, "aliases": ["long"]},
              {"tag": "T", "aliases": ["a/b", "ok"]}, {"aliases": ["z"]}],
        templates=[{"name": "t", "file": "templates/no.md"}],
        files={"cards/bad.md": b"\xff\xfe"})
    report = restore_backup(store, backup)
    by_entity = [(result.name, result.status, [code for code, _ in result.notes])
                 for result in report.results if result.section == "entity"]
    assert by_entity == [
        ("Good", ADDED, []), ("2", FAILED, ["missing_name"]),
        ("", FAILED, ["not_record"]), ("Again", FAILED, ["repeated"]),
        ("Part", ADDED, ["invalid_field", "unknown_field", "invalid_field",
                         "missing_card", "real_not_name"])]
    credits = _results(report, "credit")
    assert credits["A & B"].status == FAILED and credits["C & D"].status == ADDED
    tags = _results(report, "tag")
    assert tags["x" * 600].notes[0][0] == "store_error"
    assert tags["T"].notes == [("alias_separator", "a/b")]
    assert tags[""].status == FAILED
    assert store.get_aliases("T") == ["ok"]
    assert _results(report, "card")["bad.md"].status == FAILED
    assert _results(report, "template")["t"].status == FAILED
    assert {result.name for result in report.partial()} == {"Part", "T"}
    # Every problem has a text.
    text = backup_dialogs.report_text(report, backup)
    assert "“T”: added (the alias has a character that is not allowed: a/b)" in text


def test_what_the_index_does_not_have_is_restored_and_told(make_store, tmp_path):
    source, target = make_store("a"), make_store("b")
    _fill(source)
    source.save_entity(implicit_person("Stanisław Lem"))
    source.set_aliases("Places/Lost", ["Nowhere"])
    path = str(tmp_path / "b.tar.gz")
    write_backup(path, source.read_all())
    harvest = _harvest()
    report = restore_backup(target, read_backup(path), harvest, set(harvest.tags))
    assert _state(target) == _state(source)
    assert {(result.name, tuple(result.notes)) for result in report.unmatched()} == {
        ("Stanisław Lem", (("no_files", ""),)),
        ("AA. VV. 2", (("missing_value", ""),)),
        ("Places/Madrid", (("missing_tag", "Places/Madrid"),)),
        ("Places/Lost", (("missing_tag", "Places/Lost"),))}


def test_what_the_backup_does_not_have_is_kept_unless_asked(make_store, tmp_path):
    store = make_store()
    _fill(store)
    path = str(tmp_path / "b.tar.gz")
    write_backup(path, store.read_all())
    before = _state(store)
    store.save_entity_info(implicit_person("Later"), "# Later\n")
    store.set_credit("X & Y", ["X"])
    store.save_info("Places/Later", "# Place\n")
    store.save_template("later", "x")
    after = _state(store)
    backup = read_backup(path)
    assert restore_backup(store, backup).counts()[REMOVED] == 0
    assert _state(store) == after
    report = restore_backup(store, backup, remove_others=True)
    assert _state(store) == before
    # The two cards left without use are told too.
    assert {result.name for result in report.results
            if result.status == REMOVED} == {
                "Later", "X & Y", "Places/Later", "later", "Place"}


def test_a_name_made_again_by_hand_is_not_repeated(make_store):
    store = make_store()
    made = store.save_entity(implicit_person("Dean Koontz"))
    report = restore_backup(store, Backup(entities=[
        {"id": "old", "name": "Dean Koontz", "aliases": ["Deanna Dwyer"]}]))
    entities = store.read_all()["entities"]
    assert [entity.id for entity in entities] == ["old"] != [made.id]
    assert report.results[0].status == REPLACED


def test_an_unexpected_error_leaves_the_store_as_it_was(make_store, monkeypatch):
    store = make_store()
    _fill(store)
    before = _state(store)

    def fail(*_args):
        raise RuntimeError("full")

    monkeypatch.setattr(store, "set_credit", fail)
    with pytest.raises(RuntimeError):
        restore_backup(store, Backup(entities=[{"name": "New"}],
                                     credits=[{"value": "A", "names": []}]))
    assert _state(store) == before


@pytest.mark.parametrize("changes, code, file", [
    ({"manifest.json": lambda text: None}, "not_backup", ""),
    ({"manifest.json": lambda text: text.replace('"version": 1', '"version": 99')},
     "newer", ""),
    ({"tags.json": lambda text: "[{]"}, "bad_file", "tags.json"),
    ({"tags.json": lambda text: "{}"}, "bad_file", "tags.json"),
    ({"credits.json": lambda text: None}, "missing_file", "credits.json"),
])
def test_unreadable_backups_say_why(make_store, tmp_path, changes, code, file):
    path = str(tmp_path / "b.tar.gz")
    write_backup(path, make_store().read_all())
    _rewrite(path, changes)
    with pytest.raises(BackupError) as error:
        read_backup(path)
    assert (error.value.code, error.value.file) == (code, file)
    assert backup_dialogs.error_text(error.value)


def test_damaged_archives_say_why(make_store, tmp_path):
    path = tmp_path / "b.tar.gz"
    write_backup(str(path), make_store().read_all())
    for content in (b"text", path.read_bytes()[:200]):
        path.write_bytes(content)
        with pytest.raises(BackupError):
            read_backup(str(path))


# --- What is added in the viewer ---

def _fill_viewer(folder):
    """Write a bit of everything; return the images of the ignored pair."""
    (folder / "layouts").mkdir()
    (folder / "layouts" / "One.layout").write_text('{"viewers": []}')
    (folder / "config").mkdir()
    (folder / "config" / "bagheeraviewrc").write_text('{"thumb_size": 5}')
    (folder / "favorites.json").write_text(json.dumps(
        [{"comment": "c", "query": "q", "shortcut": ""}]))
    (folder / "history.json").write_text(json.dumps(
        [{"path": "new", "date": "2026-12-02 00:00:00"},
         {"path": "old", "date": "2026-12-01 00:00:00"}]))
    personrecognition.PersonRecognitionDB.get_instance().add_face(
        "face_1", [0.1, 0.25, 0.5], "People/Clarke",
        {"path": "/a.jpg", "x": 0.5, "y": 0.5, "w": 0.1, "h": 0.1})
    images = [folder / "a.jpg", folder / "b.jpg"]
    for number, image in enumerate(images):
        image.write_bytes(b"image" * (number + 1))
    return [str(image) for image in images]


def _duplicates(monkeypatch):
    from bagheeraview.core import duplicatecache
    monkeypatch.setattr(duplicatecache, "DUPLICATE_CACHE_PATH",
                        constants.DUPLICATE_CACHE_PATH)
    return duplicatecache.DuplicateCache()


def _viewer_backup(make_store, path):
    backup_dialogs.create_backup(make_store(), path, [])
    return read_backup(path)


def test_viewer_round_trip(make_store, user_files, tmp_path, monkeypatch):
    images = _fill_viewer(user_files)
    cache = _duplicates(monkeypatch)
    assert cache.mark_as_exception(*images, similarity=90)
    cache.lmdb_close()
    path = str(tmp_path / "b.tar.gz")
    backup = _viewer_backup(make_store, path)
    assert userdata.parts_of(backup) == {
        "bookmarks": 1, "layouts": 1, "history": 2, "settings": 1, "faces": 1,
        "pairs": 1}
    # The pairs have no hash nor digest.
    assert set(backup.lists["ignored_pairs.json"][0]) == {
        "files", "sizes", "similarity", "time"}
    texts = {name: (user_files / name).read_text() for name in (
        "layouts/One.layout", "config/bagheeraviewrc")}
    for name in (*texts, "favorites.json", "history.json"):
        (user_files / name).unlink()
    database = personrecognition.PersonRecognitionDB.get_instance()
    face = database.get_all_faces()[0]
    database.remove_face("face_1")
    cache = _duplicates(monkeypatch)
    cache.clear_exceptions()
    cache.lmdb_close()

    results = userdata.restore(backup, userdata.PARTS)
    assert [result.status for result in results] == [ADDED] * 7
    assert {name: (user_files / name).read_text() for name in texts} == texts
    assert json.loads((user_files / "favorites.json").read_text())[0]["query"] == "q"
    assert [entry["path"] for entry in json.loads(
        (user_files / "history.json").read_text())] == ["new", "old"]
    restored = database.get_all_faces()[0]
    assert {**restored, "created_at": 0} == {**face, "created_at": 0}
    # The viewer takes the pair as its own, and adds the digests.
    cache = _duplicates(monkeypatch)
    assert cache.is_exception(*images)
    cache.lmdb_close()
    results = userdata.restore(backup, userdata.PARTS, remove_others=True)
    assert [result.status for result in results] == [UNCHANGED] * 7


def _fill_plugins(folder):
    """Write a plugin and the files it uses; return their contents."""
    contents = {"Movies.py": b"#!/usr/bin/env python3\n# \xe9 is not UTF-8\r\n",
                "lib/common.py": b"import json\n", "logo.png": b"\x89PNG\x00\xff"}
    for name, content in contents.items():
        path = folder / "plugins" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    (folder / "plugins" / "Movies.py").chmod(0o750)
    # None of these is wanted.
    for name in (".cache", "Movies.py~", "__pycache__/common.pyc"):
        path = folder / "plugins" / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"x")
    return contents


def _statuses(results):
    return {result.name: result.status for result in results}


def test_plugins_round_trip(make_store, user_files, tmp_path):
    contents = _fill_plugins(user_files)
    path = str(tmp_path / "b.tar.gz")
    backup = _viewer_backup(make_store, path)
    assert userdata.parts_of(backup)["plugins"] == 3
    assert {name: backup.files[f"plugins/{name}"] for name in contents} == contents
    assert backup.executables == {"plugins/Movies.py"}
    folder = user_files / "plugins"
    for name in contents:
        (folder / name).unlink()

    results = userdata.restore(backup, {"plugins"})
    assert _statuses(results) == dict.fromkeys(contents, ADDED)
    assert {name: (folder / name).read_bytes() for name in contents} == contents
    assert [plugin.name for plugin in plugins.list_plugins()] == ["Movies"]
    assert not os.access(folder / "logo.png", os.X_OK)

    # What the plugin is, and whether it can be run, are both compared.
    (folder / "Movies.py").chmod(0o640)
    (folder / "logo.png").write_bytes(b"other")
    (folder / "New.sh").write_text("#!/bin/sh\n")
    results = userdata.restore(backup, {"plugins"}, remove_others=True)
    assert _statuses(results) == {
        "Movies.py": REPLACED, "lib/common.py": UNCHANGED, "logo.png": REPLACED,
        "New.sh": REMOVED}
    assert os.access(folder / "Movies.py", os.X_OK)
    assert (folder / "logo.png").read_bytes() == contents["logo.png"]
    # What a backup leaves out would not come back.
    assert (folder / "Movies.py~").exists() and (folder / ".cache").exists()


def test_restoring_a_plugin_changes_nothing_out_of_its_folder(
        make_store, user_files, tmp_path):
    (user_files / "plugins").mkdir()
    outside = tmp_path / "work.sh"
    outside.write_text("#!/bin/sh\necho old\n")
    link = user_files / "plugins" / "Work.sh"
    link.symlink_to(outside)
    backup = _viewer_backup(make_store, str(tmp_path / "b.tar.gz"))
    # The same as it was: the link is kept.
    (result,) = userdata.restore(backup, {"plugins"})
    assert result.status == UNCHANGED and link.is_symlink()
    outside.write_text("#!/bin/sh\necho new\n")
    (result,) = userdata.restore(backup, {"plugins"})
    assert result.status == REPLACED and not link.is_symlink()
    assert "old" in link.read_text() and "new" in outside.read_text()


def test_the_plugins_that_are_not_saved_are_told_and_kept(
        make_store, user_files, tmp_path, monkeypatch):
    contents = _fill_plugins(user_files)
    backup = _viewer_backup(make_store, str(tmp_path / "b.tar.gz"))
    monkeypatch.setattr(plugins, "MAX_BACKUP_SIZE", 100)
    folder = user_files / "plugins"
    (folder / "Movies.py").write_bytes(b"#" * 101)
    (folder / "linked").symlink_to(tmp_path)
    summary = backup_dialogs.create_backup(
        make_store(), str(tmp_path / "c.tar.gz"), [])
    assert summary.counts["plugins"] == 2
    assert sorted(problem.partition(" ")[0] for problem in summary.problems) == [
        str(folder / "Movies.py"), str(folder / "linked")]
    # The big one is not in the backup made before restoring: it stays.
    results = userdata.restore(backup, {"plugins"}, remove_others=True)
    assert _statuses(results) == {**dict.fromkeys(contents, UNCHANGED), "Movies.py": FAILED}
    assert backup_dialogs.report_text(backup_dialogs.Report(results), backup)
    assert (folder / "Movies.py").stat().st_size == 101

    for number in range(20):
        (folder / f"big {number:02}").write_bytes(b"#" * 101)
    summary = backup_dialogs.create_backup(
        make_store(), str(tmp_path / "d.tar.gz"), [])
    assert len(summary.problems) == 11
    assert summary.problems[-1].startswith("12 more files of the plugins")


def test_pairs_with_the_separator_of_their_records(
        make_store, user_files, tmp_path, monkeypatch):
    folder = user_files / "x|"
    folder.mkdir()
    images = [str(folder / "a|b.jpg"), str(user_files / "c|95|17.jpg")]
    for number, image in enumerate(images):
        with open(image, "wb") as file:
            file.write(b"image" * (number + 1))
    cache = _duplicates(monkeypatch)
    assert cache.mark_as_exception(*images, similarity=90)
    cache.lmdb_close()
    backup = _viewer_backup(make_store, str(tmp_path / "b.tar.gz"))
    assert backup.lists["ignored_pairs.json"][0]["files"] == images
    cache = _duplicates(monkeypatch)
    cache.clear_exceptions()
    cache.lmdb_close()
    for status in (ADDED, UNCHANGED):
        (result,) = userdata.restore(backup, {"pairs"}, remove_others=True)
        assert (result.status, result.notes) == (status, [])
    cache = _duplicates(monkeypatch)
    (pair,) = cache.get_all_exceptions()
    assert [pair.path1, pair.path2, pair.similarity] == [*images, 90]
    cache.lmdb_close()


def test_restoring_a_pair_with_the_numbers_of_another(
        make_store, user_files, tmp_path, monkeypatch):
    images = _fill_viewer(user_files)
    cache = _duplicates(monkeypatch)
    assert cache.mark_as_exception(*images, similarity=90)
    cache.lmdb_close()
    backup = _viewer_backup(make_store, str(tmp_path / "b.tar.gz"))
    # Its key is now the one of two images of a disk that is not connected.
    cache = _duplicates(monkeypatch)
    ((key, value),) = _raw_pairs(cache).items()
    fields = split_pair(value.decode())
    fields[:2] = ["/disco/uno.jpg", "/disco/dos.jpg"]
    fields[4:6] = [stamp.rsplit(",", 1)[0] + ",7" for stamp in fields[4:6]]
    other = join_pair(fields).encode()
    with cache._lmdb_env.begin(write=True) as txn:
        txn.put(key, other, db=cache._exceptions_db)
    cache.lmdb_close()
    for status in (ADDED, UNCHANGED):
        (result,) = userdata.restore(backup, {"pairs"})
        assert (result.status, result.notes) == (status, [])
    cache = _duplicates(monkeypatch)
    assert cache.is_exception(*images)
    stored = _raw_pairs(cache)
    assert len(stored) == 2 and stored[detached_key(fields[:2])] == other
    cache.lmdb_close()


def _raw_pairs(cache):
    with cache._lmdb_env.begin() as txn:
        return {bytes(key): bytes(value)
                for key, value in txn.cursor(db=cache._exceptions_db)}


def test_a_pair_whose_files_are_not_known_is_not_removed(
        make_store, user_files, tmp_path, monkeypatch):
    images = _fill_viewer(user_files)
    cache = _duplicates(monkeypatch)
    assert cache.mark_as_exception(*images, similarity=90)
    with cache._lmdb_env.begin(write=True) as txn:
        txn.put(b"1-0100000000000000-1-0200000000000000", b"1",
                db=cache._exceptions_db)
    cache.lmdb_close()
    backup = _viewer_backup(make_store, str(tmp_path / "b.tar.gz"))
    assert len(backup.lists["ignored_pairs.json"]) == 1
    results = userdata.restore(backup, {"pairs"}, remove_others=True)
    assert [result.status for result in results] == [UNCHANGED]
    cache = _duplicates(monkeypatch)
    assert len(cache.get_all_exceptions_set()) == 2
    cache.lmdb_close()


def test_pairs_of_missing_and_changed_files_are_told(
        make_store, user_files, tmp_path, monkeypatch):
    images = _fill_viewer(user_files)
    third = user_files / "c.jpg"
    third.write_bytes(b"third")
    cache = _duplicates(monkeypatch)
    cache.mark_as_exception(*images)
    cache.mark_as_exception(images[0], str(third))
    cache.lmdb_close()
    backup = _viewer_backup(make_store, str(tmp_path / "b.tar.gz"))
    third.unlink()
    with open(images[1], "ab") as file:
        file.write(b"more")
    # They are in the backup, so they are not removed.
    results = userdata.restore(backup, {"pairs"}, remove_others=True)
    assert [(result.status, result.notes) for result in results] == [
        (FAILED, [("file_changed", images[1])]),
        (FAILED, [("file_not_found", str(third))])]
    results = userdata.restore(backup, {"pairs"}, should_stop=lambda: True)
    assert [result.notes for result in results] == [[("cancelled", "")]] * 2


def test_viewer_records_added_later(make_store, user_files, tmp_path):
    _fill_viewer(user_files)
    backup = _viewer_backup(make_store, str(tmp_path / "b.tar.gz"))
    (user_files / "layouts" / "Two.layout").write_text("{}")
    (user_files / "favorites.json").write_text(
        '[{"comment": "", "query": "later", "shortcut": ""}]')
    (user_files / "history.json").write_text(
        '[{"path": "old", "date": "2026-12-09 00:00:00"}]')
    userdata.restore(backup, userdata.PARTS)
    queries = [bookmark["query"] for bookmark in
               json.loads((user_files / "favorites.json").read_text())]
    assert queries == ["q", "later"]
    # Each entry keeps its latest date.
    assert json.loads((user_files / "history.json").read_text())[0]["path"] == "old"
    assert (user_files / "layouts" / "Two.layout").exists()
    results = userdata.restore(backup, userdata.PARTS, remove_others=True)
    assert {(result.section, result.name) for result in results
            if result.status == REMOVED} == {
                ("bookmark", "later"), ("layout", "Two")}


def test_bookmark_folders(make_store, user_files, tmp_path):
    _fill_viewer(user_files)
    path = user_files / "favorites.json"
    saved = [{"folder": ["A"]},
             {"comment": "", "query": "q", "shortcut": "", "folder": ["A"]},
             {"comment": "", "query": "q", "shortcut": ""}]
    path.write_text(json.dumps(saved))
    backup = _viewer_backup(make_store, str(tmp_path / "b.tar.gz"))
    results = userdata.restore(backup, {"bookmarks"})
    assert [result.status for result in results] == [UNCHANGED] * 3
    assert results[0].name == "A"
    # One moved to another folder is not repeated.
    path.write_text(json.dumps([
        {"folder": ["B"]}, {**saved[1], "folder": ["B"]}, saved[2]]))
    results = userdata.restore(backup, {"bookmarks"})
    assert [result.status for result in results] == [ADDED, REPLACED, UNCHANGED]
    assert json.loads(path.read_text()) == [*saved, {"folder": ["B"]}]
    backup.lists["bookmarks.json"] = [{"folder": []}, {**saved[1], "folder": "A"}]
    assert [result.notes for result in userdata.restore(
        backup, {"bookmarks"})] == [[("invalid_field", "folder")]] * 2


def test_damaged_files_of_the_user(make_store, user_files, tmp_path):
    _fill_viewer(user_files)
    path = str(tmp_path / "b.tar.gz")
    good = _viewer_backup(make_store, path)
    (user_files / "favorites.json").write_text("[{")
    summary = backup_dialogs.create_backup(make_store(), path, [])
    assert summary.problems == [f"{user_files}/favorites.json is damaged."]
    assert userdata.restore(good, {"bookmarks"})[0].status == ADDED
    # Settings changed by hand that are no longer valid are not used.
    good.files["settings/bagheeraviewrc"] = b"{"
    result, = userdata.restore(good, {"settings"})
    assert result.status == FAILED and result.notes[0][0] == "bad_json"
    assert json.loads((user_files / "config" / "bagheeraviewrc").read_text())


# --- The window ---

@pytest.fixture
def manager(tmp_path, monkeypatch, make_store, user_files):
    store = make_store()
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH", store.path)
    monkeypatch.setattr(widgets.TagEditWidget, "load_available_tags",
                        lambda self: setattr(self, "available_tags", []))
    monkeypatch.setattr(manager_app, "person_tag_roots", lambda: ("People",))
    harvest_file = str(tmp_path / "harvest.json")
    _harvest().save(harvest_file)
    window = manager_app.ManagerWindow(
        store=store, settings=QSettings(str(tmp_path / "rc"), QSettings.IniFormat),
        harvest_file=harvest_file, harvest_on_start=False)
    window.show()
    QApplication.processEvents()
    yield window
    window.close()
    window.deleteLater()
    QApplication.processEvents()


def _wait(window):
    from PySide6.QtTest import QTest
    for _ in range(500):
        if not window._busy:
            return
        QTest.qWait(10)
    raise AssertionError("The job did not end")


def test_backup_and_restore_from_the_window(manager, user_files, tmp_path, monkeypatch):
    monkeypatch.setattr(constants, "APP_CONFIG", {"other": 1})
    _fill_viewer(user_files)
    _fill(manager.store)
    manager.reload()
    manager._set_dismissed({"one"})
    before = _state(manager.store)
    path = str(tmp_path / "copy.tar.gz")
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda *args: warnings.append(args[-1])))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(
        lambda *args, **kwargs: (path.removesuffix(".tar.gz"), "")))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(
        lambda *args, **kwargs: (path, "")))
    manager.make_backup()
    # The window cannot be closed meanwhile.
    manager.close()
    assert manager.isVisible()
    _wait(manager)
    assert os.path.exists(path) and not warnings

    manager.store.put_entity_changes(store_module.entity_changes(
        manager.store.snapshot_entities(),
        {"entities": {}, "credits": {}, "aliases": {}}))
    manager._set_dismissed({"two"})
    reports = []
    monkeypatch.setattr(manager_app.RestoreDialog, "exec",
                        lambda self: QDialog.Accepted)
    monkeypatch.setattr(manager_app.ReportDialog, "exec", lambda self: reports.append(
        (self.text_edit.toPlainText(), self._previous)))
    manager.restore_backup()
    _wait(manager)
    assert not warnings
    assert _state(manager.store) == before
    assert manager._dismissed == {"one", "two"}
    assert len(manager.index.entities()) == 2
    assert constants.APP_CONFIG["thumb_size"] == 5
    (text, previous), = reports
    assert "Not restored: 0" in text
    # What there was is in the other backup, and the log next to it.
    assert read_backup(previous).entities == []
    assert any(name.endswith(".log") for name in os.listdir(user_files / "backups"))


def test_nothing_is_restored_without_the_previous_backup(
        manager, make_store, monkeypatch):
    def fail(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(backup_dialogs, "write_backup", fail)
    with pytest.raises(OSError):
        backup_dialogs.run_restore(
            manager.store, Backup(entities=[{"name": "New"}]), {"names"}, False,
            None, (), (), lambda: False)
    assert manager.store.read_all()["entities"] == []


def test_restore_dialog_offers_what_the_backup_has():
    backup = Backup(lists={"history.json": [{}]})
    dialog = backup_dialogs.RestoreDialog(backup)
    assert dialog.parts() == {"names", "history"}
    for check in dialog.part_checks.values():
        check.setChecked(False)
    assert not dialog.restore_button.isEnabled()
    dialog.deleteLater()


def test_plugins_are_only_restored_if_the_user_asks_for_it():
    backup = Backup(files={"plugins/Movies.py": b"#!/usr/bin/env python3\n"},
                    lists={"history.json": [{}]})
    dialog = backup_dialogs.RestoreDialog(backup)
    assert dialog.parts() == {"names", "history"}
    dialog.part_checks["plugins"].setChecked(True)
    assert dialog.parts() == {"names", "history", "plugins"}


def test_the_busy_dialog_is_not_closed_by_the_user():
    stopped = []
    dialog = backup_dialogs.BusyDialog("t", "x", lambda: stopped.append(1))
    dialog.show()
    dialog.reject()
    dialog.close()
    assert dialog.isVisible()
    dialog.skip_button.click()
    assert stopped == [1] and not dialog.skip_button.isEnabled()
    dialog.hide()
    dialog.deleteLater()
