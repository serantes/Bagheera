"""What balooshow -x shows about a file, read from the index by Bagheera."""

import json
import os

import lmdb
import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QTableWidgetItem

from bagheeragui.gui import app as gui
from bagheeragui.gui.fileinfo import (
    FULL_TEXT_ROLE, VALUE_COLUMN, BalooInfoDialog, file_info_message, file_info_rows)
from bagheerasearch.tools.baloo_tools import file_show
from bagheerasearch.tools.baloo_tools.baloo_tools import BalooTools
from bagheerasearch.tools.baloo_tools.file_show import (
    FileShow, devid_and_inode_to_id, file_path_to_id, folder_document_id, id_to_device,
    id_to_inode, indexed_tags, show_file, value_text)


@pytest.fixture
def index(tmp_path, monkeypatch):
    """An empty Baloo-like index, instead of the user's."""
    env = lmdb.open(str(tmp_path / "index"), max_dbs=20)
    monkeypatch.setattr(BalooTools, "_shared_env", env)
    monkeypatch.setattr(BalooTools, "_shared_dbs", {})
    yield env
    BalooTools._drop_read_txn()
    env.close()


def _key(number):
    return number.to_bytes(8, "little")


def _put(env, db_name, number, value):
    db = env.open_db(db_name, create=True)
    with env.begin(write=True) as txn:
        txn.put(_key(number), value, db=db)


def _terms(*terms):
    """A term list as Baloo's DocTermsCodec writes it, without shared prefixes."""
    return b"".join(term.encode() + b"\0" for term in terms)


def _add_path(env, path, file_id, ids=None):
    """Put a path in idfilename and idtree; its folders get ids from 100."""
    ids = ids if ids is not None else {}
    parent = 0
    parts = [part for part in path.split("/") if part]
    for depth, name in enumerate(parts):
        last = depth == len(parts) - 1
        key = "/".join(parts[:depth + 1])
        number = file_id if last else ids.setdefault(key, 100 + len(ids))
        _put(env, b"idfilename", number, _key(parent) + name.encode())
        tree = env.open_db(b"idtree", create=True)
        with env.begin(write=True) as txn:
            children = bytes(txn.get(_key(parent), db=tree) or b"")
            if _key(number) not in [children[i:i + 8] for i in range(0, len(children), 8)]:
                txn.put(_key(parent), children + _key(number), db=tree)
        parent = number
    return ids


def test_ids_are_the_device_and_the_inode_as_baloo_makes_them(tmp_path):
    path = tmp_path / "file.txt"
    path.write_text("x")
    file_id = file_path_to_id(str(path))
    status = os.lstat(path)
    fsid = os.statvfs(path).f_fsid
    device = (fsid ^ (fsid >> 32)) & 0xFFFFFFFF if fsid else status.st_dev & 0xFFFFFFFF
    assert file_id == devid_and_inode_to_id(device, status.st_ino)
    assert (id_to_device(file_id), id_to_inode(file_id)) == (device, status.st_ino & 0xFFFFFFFF)
    assert devid_and_inode_to_id(0x801, 0x12CDAF6F) == 0x12CDAF6F00000801
    assert file_path_to_id(str(tmp_path / "missing")) == 0


def test_values_are_written_as_balooshow_does():
    assert value_text(["Ana", "Luis"]) == "Ana, Luis"
    assert value_text(25.0) == "25"
    assert value_text(1.5) == "1.5"
    assert value_text(True) == "true"
    assert value_text(1983) == "1983"


def test_a_folder_of_the_index_is_found_by_its_path(index):
    """Only a folder that Baloo indexed as a folder is one: not the folders
    that only hold indexed ones, nor a file. No file is read."""
    ids = _add_path(index, "/data/photos", 8)
    ids["data/photos"] = 8
    _add_path(index, "/data/photos/a.jpg", 7, ids)
    _add_path(index, "/data/root", 9, ids)
    _put(index, b"docterms", 7, _terms("Mimage", "Mjpeg", "T4"))
    _put(index, b"docterms", 8, _terms("Mdirectory", "Minode", "T9"))
    # An indexed root folder may have a time and no type.
    _put(index, b"documenttimedb", 9, (1000).to_bytes(4, "little") * 2)

    assert folder_document_id("/data/photos") == 8
    assert folder_document_id("/data/photos/a.jpg") == 0
    assert folder_document_id("/data") == 0
    assert folder_document_id("/data/root") == 0
    assert folder_document_id("/data/missing") == 0
    assert folder_document_id("/") == 0


def test_a_folder_is_found_by_the_id_baloo_gives_it(index, tmp_path, monkeypatch):
    """Looking for each name read every folder of each level: 12 ms in a
    folder of 4,700 folders."""
    folder = tmp_path / "photos"
    folder.mkdir()
    file_id = file_path_to_id(str(folder))
    _add_path(index, str(folder), file_id)
    _put(index, b"docterms", file_id, _terms("Mdirectory", "Minode", "T9"))
    walks = []
    original = file_show._Reader.document_id
    monkeypatch.setattr(file_show._Reader, "document_id",
                        lambda self, path: walks.append(path) or original(self, path))
    assert folder_document_id(str(folder)) == file_id
    assert walks == []

    # The index has that id for another path: the path itself decides.
    moved = tmp_path / "moved"
    moved.mkdir()
    _add_path(index, "/elsewhere/moved", file_path_to_id(str(moved)))
    _put(index, b"docterms", file_path_to_id(str(moved)), _terms("T9"))
    assert folder_document_id(str(moved)) == 0
    assert walks == [str(moved)]


def test_an_indexed_file_is_read_as_balooshow_shows_it(index, tmp_path):
    path = tmp_path / "song.mp3"
    path.write_text("x")
    file_id = file_path_to_id(str(path))
    _add_path(index, str(path), file_id)
    _put(index, b"documenttimedb", file_id,
         (1361821427).to_bytes(4, "little") + (1726520518).to_bytes(4, "little"))
    data = {"M": "audio/mpeg", "10": "The Works", "9": ["Queen", "Freddie"], "1": 128000, "999": 1}
    _put(index, b"documentdatadb", file_id, json.dumps(data).encode())
    _put(index, b"docterms", file_id, _terms(
        "Maudio", "T2", "X1-128000", "X10-the", "X10-works", "X123", "X9-", "Xab-c",
        "X9-freddie", "X9-queen", "queen", "works"))
    _put(index, b"docfilenameterms", file_id, _terms("Fmp3", "Fsong"))
    _put(index, b"docxatrrterms", file_id, _terms("TAG-Music"))

    show = show_file(str(path))

    assert show.indexed and show.file_id == show.db_id == file_id
    assert not show.ids_differ and show.internal_path == ""
    assert (show.mtime, show.ctime) == (1361821427, 1726520518)
    assert show.mimetype == "audio/mpeg"
    # Sorted by number, as a QMultiMap of properties: 9 before 10.
    assert show.properties == [(1, 128000), (9, ["Queen", "Freddie"]), (10, "The Works"), (999, 1)]
    assert show.plain_terms == ["queen", "works"]
    assert show.property_terms[:2] == ["Maudio", "T2"]
    assert show.filename_terms == ["Fmp3", "Fsong"]
    assert show.xattr_terms == ["TAG-Music"]
    assert show.property_words == {1: ["128000"], 9: ["freddie", "queen"], 10: ["the", "works"]}
    assert [(error.kind, error.term) for error in show.errors] == [
        ("no data", "X123"), ("short", "X9-"), ("bad index", "Xab-c")]


def test_a_file_known_by_another_name_or_id(index, tmp_path):
    path = tmp_path / "now.txt"
    path.write_text("x")
    file_id = file_path_to_id(str(path))
    # The index missed a rename: the same file under its old name.
    _add_path(index, str(tmp_path / "before.txt"), file_id)
    show = show_file(str(path))
    assert show.indexed and show.db_id == 0
    assert show.internal_path == str(tmp_path / "before.txt")

    # The file was replaced: the index has its path with another id.
    other = tmp_path / "replaced.txt"
    other.write_text("x")
    _add_path(index, str(other), 0x1234)
    show = show_file(str(other))
    assert not show.indexed and show.ids_differ and show.db_id == 0x1234
    assert "different" in file_info_message(show)
    labels = [row[0] for row in file_info_rows(show)]
    assert "Document ID in the index" in labels


def test_a_file_missing_from_the_index(index, tmp_path):
    path = tmp_path / "new.txt"
    path.write_text("x")
    show = show_file(str(path))
    assert not show.indexed and not show.ids_differ
    assert file_info_message(show) == "The Baloo index has no information about this file."
    assert file_info_message(FileShow(path="/gone")) == "The file cannot be read."


def _show():
    return FileShow(
        path="/music/song.mp3", file_id=0x12CDAF6F00000801, db_id=0x12CDAF6F00000801,
        indexed=True, mtime=10, ctime=20, mimetype="audio/mpeg",
        properties=[(9, ["Queen", "Freddie"]), (78, "first line\nsecond line")],
        filename_terms=["Fsong"], plain_terms=["queen"], property_terms=["X9-queen"],
        property_words={9: ["queen"]})


def test_the_grid_has_a_row_for_each_line_of_balooshow():
    rows = file_info_rows(_show())
    sections = [row[0] for row in rows if row[1] is None]
    assert sections == ["File", "Cached properties", "Internal information", "Property words"]
    by_label = {row[0]: row for row in rows if row[1] is not None}
    assert by_label["Document ID"][2] == "12cdaf6f00000801"
    assert by_label["Device ID"][2] == "2049"
    assert by_label["Inode"][2] == "315469679"
    assert by_label["MIME type"][2] == "audio/mpeg"
    assert by_label["Plain text terms"][2] == "queen"
    assert ("Artist", "artist (9)", "Queen, Freddie") in rows
    assert ("Artist", "artist (9)", "queen") in rows
    assert ("Description", "description (78)", "first line\nsecond line") in rows


def test_dialog_shows_one_line_per_value_and_the_whole_value_below(qapp):
    dialog = BalooInfoDialog("/music/song.mp3", reader=lambda path: _show())
    table = dialog.table
    # The first row of each label: the property words repeat them.
    texts = {}
    for row in range(table.rowCount()):
        texts.setdefault(table.item(row, 0).text(), row)
    row = texts["Description"]
    assert table.item(row, VALUE_COLUMN).text() == "first line second line"
    assert table.item(row, VALUE_COLUMN).data(FULL_TEXT_ROLE) == "first line\nsecond line"
    table.setCurrentCell(row, 0)
    assert dialog.value_text.toPlainText() == "first line\nsecond line"
    assert dialog.message_label.isHidden()
    assert dialog.windowTitle() == "Baloo Information: song.mp3"

    table.selectRow(texts["Artist"])
    dialog.copy_selection()
    assert QApplication.clipboard().text() == "Artist\tartist (9)\tQueen, Freddie"
    dialog.copy_all()
    assert QApplication.clipboard().text().startswith("File\nPath\t\t/music/song.mp3\n")
    dialog.close()


def test_dialog_says_when_the_index_cannot_be_read(qapp):
    def fail(path):
        raise lmdb.Error("no index")

    dialog = BalooInfoDialog("/music/song.mp3", reader=fail)
    assert not dialog.message_label.isHidden()
    assert "no index" in dialog.message_label.text()
    assert dialog.table.rowCount() == 0
    dialog.close()


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def test_context_menu_opens_the_baloo_information(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(gui, "load_app_config", lambda: {})
    monkeypatch.setattr(gui, "save_app_config", lambda config: None)
    window = gui.BagheeraSearchWindow()
    path = tmp_path / "song.mp3"
    path.write_text("x")
    window.results_table.setRowCount(1)
    window.results_table.setItem(0, 0, QTableWidgetItem())
    window.results_table.setItem(0, 1, QTableWidgetItem(str(path)))
    window.results_table.setItem(0, 2, QTableWidgetItem("Audio"))
    shown = []
    monkeypatch.setattr(window, "_show_baloo_info", shown.append)

    class Menu(gui.QMenu):
        def exec(self, *args):
            action = next(action for action in self.actions()
                          if action.text() == "Baloo Information…")
            action.trigger()

    monkeypatch.setattr(gui, "QMenu", Menu)
    rect = window.results_table.visualItemRect(window.results_table.item(0, 1))
    window._show_context_menu(rect.center() if rect.isValid() else QPoint(5, 5))
    assert shown == [str(path)]
    window.close()


def test_the_tags_of_files_are_those_of_their_documents(index, tmp_path):
    paths = {name: str(tmp_path / name) for name in (
        "tagged.jpg", "plain.jpg", "new.jpg", "other.jpg", "link.jpg", "gone.jpg")}
    for name in ("tagged.jpg", "plain.jpg", "new.jpg", "other.jpg"):
        open(paths[name], "w").close()
    os.symlink(paths["tagged.jpg"], paths["link.jpg"])
    ids = {}
    for name in ("tagged.jpg", "plain.jpg"):
        _add_path(index, paths[name], file_path_to_id(paths[name]), ids)
    # The id is that of a file of another disk that was mounted there.
    other = file_path_to_id(paths["other.jpg"])
    _add_path(index, "/mnt/old/other.jpg", other, ids)
    tags = _terms("R8", "TA-lugo", "TAG-Cities/Lugo", "TAG-Family")
    _put(index, b"docxatrrterms", file_path_to_id(paths["tagged.jpg"]), tags)
    _put(index, b"docxatrrterms", other, tags)

    assert indexed_tags(paths.values()) == {
        paths["tagged.jpg"]: {"Cities/Lugo", "Family"}, paths["plain.jpg"]: set()}
    assert indexed_tags([]) == {}
