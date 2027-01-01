"""Editing the extended attributes and the metadata in the Properties dialog."""
import os
import random

import pytest
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox

from bagheeraview.core import metadatamanager, xattrmanager
from bagheeraview.core.metadatamanager import (
    MetadataManager, XattrManager, join_items, split_items)
from bagheeraview.core.propertiesdialog import PropertiesDialog

exiv2 = metadatamanager.exiv2
needs_exiv2 = pytest.mark.skipif(
    not metadatamanager.HAVE_EXIV2, reason="exiv2 is not available")

KEYWORDS = "Iptc.Application2.Keywords"
CITY = "Iptc.Application2.City"
BYLINE = "Iptc.Application2.Byline"
CHARSET = "Iptc.Envelope.CharacterSet"
UTF8 = "\x1b%G"
BINARY = b"\x00\x00\x03\x00\xff\xfe"


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    """Do not ask for Baloo, and note the files marked as modified."""
    modified = []
    for module in (metadatamanager, xattrmanager):
        monkeypatch.setattr(module, "warn_without_baloo", lambda: None)
    monkeypatch.setattr(xattrmanager, "_app_modified_callback", modified.append)
    return modified


@pytest.fixture
def photo(tmp_path):
    path = tmp_path / "photo.jpg"
    Image.new("RGB", (16, 16)).save(path)
    return str(path)


@pytest.fixture
def open_dialog(photo, monkeypatch):
    """Return a function that opens the dialog with the data of the file."""
    QApplication.instance() or QApplication([])

    def reload(dialog):
        dialog.on_data_loaded(XattrManager.get_all_attributes(photo),
                              MetadataManager.read_all_metadata(photo))

    errors = []
    monkeypatch.setattr(PropertiesDialog, "reload_metadata", reload)
    monkeypatch.setattr(
        QMessageBox, "critical", lambda *args: errors.append(args[-1]))
    dialogs = []

    def open_(**kwargs):
        dialog = PropertiesDialog(photo, **kwargs)
        dialog.errors = errors
        dialogs.append(dialog)
        return dialog

    yield open_
    for dialog in dialogs:
        dialog.close()
        dialog.deleteLater()


def rows(table):
    return {table.item(row, 0).text(): row for row in range(table.rowCount())}


def edit(table, key, text):
    table.item(rows(table)[key], 1).setText(text)


def add_row(table, key, text):
    row = table.rowCount()
    table.insertRow(row)
    for column, value in enumerate((key, text)):
        table.setItem(row, column, type(table.item(0, 0))(value))


def attributes(path):
    return {name: os.getxattr(path, name) for name in os.listxattr(path)
            if name.startswith("user.")}


def write_iptc(path, data):
    """Write IPTC data given as (key, bytes)."""
    image = exiv2.ImageFactory.open(path)
    image.readMetadata()
    iptc = image.iptcData()
    for key, value in data:
        datum = exiv2.Iptcdatum(exiv2.IptcKey(key))
        datum.setValue(exiv2.DataValue(
            value, exiv2.ByteOrder.invalidByteOrder, exiv2.TypeId.string))
        iptc.add(datum)
    image.writeMetadata()


def iptc(path):
    """Return the IPTC data as sorted (key, bytes)."""
    image = exiv2.ImageFactory.open(path)
    image.readMetadata()
    return sorted((datum.key(), datum.toString().encode("utf-8", "surrogateescape"))
                  for datum in image.iptcData())


def write_xmp(path, key, type_id, items):
    image = exiv2.ImageFactory.open(path)
    image.readMetadata()
    value = exiv2.XmpArrayValue(type_id)
    for item in items:
        value.read(item)
    image.xmpData()[key] = value
    image.writeMetadata()


def xmp(path, key):
    """Return the type and the items of an XMP key."""
    image = exiv2.ImageFactory.open(path)
    image.readMetadata()
    for datum in image.xmpData():
        if datum.key() == key:
            type_name = datum.typeName()
            return type_name, (
                [datum.toString()] if type_name in ("XmpText", "LangAlt")
                else [datum.toString(n) for n in range(datum.count())])
    return None


# --- Text of the lists ---

@pytest.mark.parametrize("items, text", [
    (["one", "two"], "one, two"),
    (["Springfield, Exampleland", "two"], '"Springfield, Exampleland", two'),
    (['"Eva" Example'], '"""Eva"" Example"'),
    (['5" lens'], '5" lens'),
    ([" one"], '" one"'),
    (["one", ""], 'one, ""'),
    ([], ""),
])
def test_text_of_a_list(items, text):
    assert join_items(items) == text
    assert split_items(text) == items


@pytest.mark.parametrize("text, items", [
    ("one,two , three", ["one", "two", "three"]),
    ("one, , two,", ["one", "two"]),
    ('"Eva" Example, two', ['"Eva" Example', "two"]),
    ('"one, two', ['"one', "two"]),
    (' "one, two" , three', ["one, two", "three"]),
    ("  ", []),
])
def test_items_typed_by_hand(text, items):
    assert split_items(text) == items


def test_any_list_survives_its_text():
    chance = random.Random(7)
    for _ in range(3000):
        items = ["".join(chance.choices('ab", \n\t', k=chance.randrange(6)))
                 for _ in range(chance.randrange(5))]
        assert split_items(join_items(items)) == items


# --- IPTC ---

@needs_exiv2
def test_every_keyword_is_shown_and_kept(photo, open_dialog):
    before = [(KEYWORDS, b"beach"), (KEYWORDS, b"holidays"), (KEYWORDS, b"sea, sun")]
    write_iptc(photo, before)
    dialog = open_dialog()
    table = dialog.exif_table
    assert table.item(rows(table)[KEYWORDS], 1).text() == 'beach, holidays, "sea, sun"'
    ctime = os.stat(photo).st_ctime_ns
    dialog.on_save_exif()
    assert iptc(photo) == before
    assert os.stat(photo).st_ctime_ns == ctime

    edit(table, KEYWORDS, 'beach, summer, "sea, sun"')
    dialog.on_save_exif()
    assert iptc(photo) == [
        (KEYWORDS, b"beach"), (KEYWORDS, b"sea, sun"), (KEYWORDS, b"summer")]
    assert dialog.errors == []


@needs_exiv2
def test_a_keyword_added_as_a_new_property_joins_the_others(photo, open_dialog):
    write_iptc(photo, [(KEYWORDS, b"beach"), (KEYWORDS, b"holidays"), (CITY, b"Old")])
    dialog = open_dialog()
    add_row(dialog.exif_table, KEYWORDS, "summer")
    add_row(dialog.exif_table, CITY, "Springfield")
    dialog.on_save_exif()
    assert iptc(photo) == [(CITY, b"Springfield"), (KEYWORDS, b"beach"),
                           (KEYWORDS, b"holidays"), (KEYWORDS, b"summer")]


@needs_exiv2
def test_removing_the_keywords_removes_all(photo, open_dialog):
    write_iptc(photo, [(KEYWORDS, b"beach"), (KEYWORDS, b"holidays"), (CITY, b"Old")])
    dialog = open_dialog()
    dialog.exif_table.removeRow(rows(dialog.exif_table)[KEYWORDS])
    dialog.on_save_exif()
    assert iptc(photo) == [(CITY, b"Old")]
    assert KEYWORDS not in rows(dialog.exif_table)


@needs_exiv2
def test_a_comma_in_a_field_with_one_value_is_only_a_comma(photo):
    MetadataManager.write_metadata(photo, {CITY: "Springfield, Exampleland"})
    assert iptc(photo) == [(CITY, b"Springfield, Exampleland")]
    assert MetadataManager.read_all_metadata(photo) == {
        CITY: "Springfield, Exampleland"}


@needs_exiv2
def test_accents_in_iptc_are_declared_as_utf8(photo):
    MetadataManager.write_metadata(photo, {CITY: "Springfield"})
    assert iptc(photo) == [(CITY, b"Springfield")]

    loaded = MetadataManager.read_all_metadata(photo)
    MetadataManager.write_metadata(photo, loaded | {BYLINE: "Ana García"}, loaded)
    assert iptc(photo) == [
        (BYLINE, "Ana García".encode()), (CITY, b"Springfield"),
        (CHARSET, UTF8.encode())]


@needs_exiv2
def test_old_iptc_texts_are_converted_with_the_declaration(photo):
    old = [(BYLINE, "Ana García".encode("cp1252")), (CITY, "Cádiz €".encode("cp1252"))]
    write_iptc(photo, old)
    loaded = MetadataManager.read_all_metadata(photo)
    assert loaded == {BYLINE: "Ana García", CITY: "Cádiz €"}

    # A change that does not need the declaration leaves them as they are.
    MetadataManager.write_metadata(photo, loaded | {KEYWORDS: "beach"}, loaded)
    assert iptc(photo) == sorted(old + [(KEYWORDS, b"beach")])

    loaded = MetadataManager.read_all_metadata(photo)
    MetadataManager.write_metadata(photo, loaded | {KEYWORDS: "niños"}, loaded)
    assert iptc(photo) == [
        (BYLINE, "Ana García".encode()), (CITY, "Cádiz €".encode()),
        (KEYWORDS, "niños".encode()), (CHARSET, UTF8.encode())]


@needs_exiv2
def test_an_encoding_chosen_by_the_user_is_kept(photo):
    MetadataManager.write_metadata(photo, {CITY: "Cádiz", CHARSET: "\x1b.A"})
    assert (CHARSET, b"\x1b.A") in iptc(photo)


@needs_exiv2
def test_a_wrong_iptc_value_is_reported_and_changes_nothing(photo, open_dialog):
    key = "Iptc.Application2.DateCreated"
    MetadataManager.write_metadata(photo, {key: "2024-05-06"})
    before = iptc(photo)
    dialog = open_dialog()
    edit(dialog.exif_table, key, "yesterday")
    dialog.on_save_exif()
    assert len(dialog.errors) == 1
    assert iptc(photo) == before


# --- XMP and EXIF ---

@needs_exiv2
def test_an_xmp_item_with_a_comma_is_not_split(photo, open_dialog):
    key = "Xmp.dc.subject"
    write_xmp(photo, key, exiv2.TypeId.xmpBag, ["sea, sun", "beach"])
    dialog = open_dialog()
    table = dialog.exif_table
    assert table.item(rows(table)[key], 1).text() == '"sea, sun", beach'
    edit(table, key, '"sea, sun", beach, summer')
    dialog.on_save_exif()
    assert xmp(photo, key) == ("XmpBag", ["sea, sun", "beach", "summer"])


@needs_exiv2
def test_an_array_that_exiv2_does_not_know_keeps_its_type(photo):
    key = "Xmp.crs.ToneCurve"
    write_xmp(photo, key, exiv2.TypeId.xmpSeq, ["0, 0", "255, 255"])
    loaded = MetadataManager.read_all_metadata(photo)
    assert loaded[key] == '"0, 0", "255, 255"'
    MetadataManager.write_metadata(
        photo, loaded | {key: '"0, 10", "255, 255"'}, loaded)
    assert xmp(photo, key) == ("XmpSeq", ["0, 10", "255, 255"])


@needs_exiv2
@pytest.mark.parametrize("key, text, expected", [
    ("Xmp.dc.subject", "beach, summer", ("XmpBag", ["beach", "summer"])),
    ("Xmp.dc.creator", '"García, Ana", Eva', ("XmpSeq", ["García, Ana", "Eva"])),
    ("Xmp.photoshop.City", "Springfield, Exampleland",
     ("XmpText", ["Springfield, Exampleland"])),
    ("Xmp.dc.title", "Beach, summer", ("LangAlt", ['lang="x-default" Beach, summer'])),
])
def test_a_new_xmp_property_has_the_type_of_the_standard(photo, key, text, expected):
    MetadataManager.write_metadata(photo, {key: text})
    assert xmp(photo, key) == expected


@needs_exiv2
def test_the_languages_of_a_title_are_kept(photo):
    key = "Xmp.dc.title"
    text = 'lang="x-default" Beach, sun, lang="es-ES" Playa, sol'
    MetadataManager.write_metadata(photo, {key: text})
    loaded = MetadataManager.read_all_metadata(photo)
    assert loaded[key] == text
    MetadataManager.write_metadata(
        photo, {key: text.replace("sol", "mar")}, loaded)
    assert MetadataManager.read_all_metadata(photo)[key] == text.replace("sol", "mar")


@needs_exiv2
def test_saving_keeps_an_exif_text_that_is_not_utf8(photo, open_dialog):
    key = "Exif.Image.Artist"
    image = exiv2.ImageFactory.open(photo)
    image.readMetadata()
    image.exifData()[key] = exiv2.DataValue(
        "Ana García".encode("cp1252"), exiv2.ByteOrder.invalidByteOrder,
        exiv2.TypeId.asciiString)
    image.writeMetadata()

    def raw():
        image = exiv2.ImageFactory.open(photo)
        image.readMetadata()
        return image.exifData()[key].toString()

    before = raw()
    assert not before.isascii()
    dialog = open_dialog()
    table = dialog.exif_table
    assert table.item(rows(table)[key], 1).text() == "Ana García"
    add_row(table, "Exif.Image.Software", "Example")
    dialog.on_save_exif()
    assert raw() == before
    edit(table, key, "Eva García")
    dialog.on_save_exif()
    assert raw() == "Eva García"


@needs_exiv2
def test_cancel_after_removing_everything_does_not_bring_it_back(photo, open_dialog):
    MetadataManager.write_metadata(photo, {CITY: "Springfield"})
    dialog = open_dialog()
    dialog.on_delete_all_exif()
    dialog.on_save_exif()
    assert iptc(photo) == []
    dialog.on_cancel_exif()
    assert CITY not in rows(dialog.exif_table)


@needs_exiv2
def test_only_the_lists_explain_how_to_write_them(photo, open_dialog):
    MetadataManager.write_metadata(
        photo, {KEYWORDS: "one", CITY: "Springfield", "Xmp.dc.subject": "one",
                "Xmp.iptcExt.LocationCreated": 'type="Bag"'})
    table = open_dialog().exif_table
    assert "Xmp.iptcExt.LocationCreated" in rows(table)
    assert {key for key, row in rows(table).items()
            if table.item(row, 1).toolTip()} == {KEYWORDS, "Xmp.dc.subject"}


# --- Extended attributes ---

def test_saving_only_writes_the_changed_attributes(photo, open_dialog, quiet):
    before = {"user.DOSATTRIB": BINARY, "user.empty": b"", "user.text": "niño".encode(),
              "user.zero": b"text\0", "user.xdg.tags": b"b,a"}
    for name, value in before.items():
        os.setxattr(photo, name, value)
    dialog = open_dialog(initial_tags=["a", "b"], initial_rating=4)
    ctime = os.stat(photo).st_ctime_ns
    dialog.on_save_meta()
    assert attributes(photo) == before
    assert os.stat(photo).st_ctime_ns == ctime
    assert quiet == []

    edit(dialog.table, "user.text", "niña")
    dialog.on_save_meta()
    assert attributes(photo) == before | {"user.text": "niña".encode()}
    assert quiet == [photo]

    edit(dialog.table, "user.text", "")
    dialog.on_save_meta()
    del before["user.text"]
    assert attributes(photo) == before
    assert dialog.errors == []


def test_a_binary_attribute_can_only_be_deleted(photo, open_dialog):
    for name, value in {"user.DOSATTRIB": BINARY, "user.zero": b"text\0",
                        "user.text": b"text"}.items():
        os.setxattr(photo, name, value)
    dialog = open_dialog()
    table = dialog.table
    shown = {key: table.item(row, 1) for key, row in rows(table).items()
             if key.startswith("user.")}
    assert {key: item.text() for key, item in shown.items()} == {
        "user.DOSATTRIB": "0x00000300fffe", "user.zero": "text", "user.text": "text"}
    for key, item in shown.items():
        is_text = key == "user.text"
        assert bool(item.flags() & Qt.ItemIsEditable) == is_text
        assert bool(item.toolTip()) != is_text
    table.removeRow(rows(table)["user.DOSATTRIB"])
    dialog.on_save_meta()
    assert attributes(photo) == {"user.zero": b"text\0", "user.text": b"text"}


def test_a_wrong_name_does_not_lose_the_attribute(photo, open_dialog):
    os.setxattr(photo, "user.text", b"text")
    dialog = open_dialog()
    table = dialog.table
    row = rows(table)["user.text"]
    table.item(row, 0).setText("text")
    dialog.on_save_meta()
    assert len(dialog.errors) == 1
    assert attributes(photo) == {"user.text": b"text"}

    table.item(row, 0).setText("user.other")
    dialog.on_save_meta()
    assert attributes(photo) == {"user.other": b"text"}


def test_the_text_still_in_the_editor_is_saved(photo, open_dialog):
    os.setxattr(photo, "user.text", b"text")
    dialog = open_dialog()
    dialog.show()
    table = dialog.table
    table.parentWidget().parentWidget().setCurrentWidget(table.parentWidget())
    item = table.item(rows(table)["user.text"], 1)
    table.setCurrentItem(item)
    table.editItem(item)
    table.viewport().findChild(QLineEdit).setText("other")
    dialog.on_save_meta()
    assert attributes(photo) == {"user.text": b"other"}


def test_removed_tags_are_not_shown_again(photo, open_dialog):
    os.setxattr(photo, "user.xdg.tags", b"a,b")
    dialog = open_dialog(initial_tags=["a", "b"], initial_rating=4)
    for key in list(rows(dialog.table)):
        if key.startswith("user."):
            dialog.table.removeRow(rows(dialog.table)[key])
    dialog.on_save_meta()
    assert attributes(photo) == {}
    assert not any(key.startswith("user.") for key in rows(dialog.table))
    dialog.on_save_meta()
    assert attributes(photo) == {}


def test_nothing_can_be_saved_while_the_file_is_read(photo, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        "bagheeraview.core.propertiesdialog.PropertiesLoader.start", lambda _self: None)
    dialog = PropertiesDialog(photo, initial_tags=["a", "b"])
    assert list(rows(dialog.table)) == ["user.xdg.tags"]
    assert not dialog.meta_toolbar.isEnabled()
    dialog.on_data_loaded({"user.xdg.tags": "a,b"}, {})
    assert dialog.meta_toolbar.isEnabled()
    assert dialog.table.item(0, 1).text() == "a,b"
    dialog.close()
