"""Tests of the export of tags, people, comment and rating into the images."""
import json
import os
import shutil
import subprocess

import pytest
from PIL import Image

from bagheerainfo.core.entities import Entity
from bagheeraview.core import exportmetadata, filerewrites, metadatamanager
from bagheeraview.core.constants import APP_CONFIG
from bagheeraview.core.exportmetadata import (
    COMMENT, PEOPLE, RATING, TAGS, UNCHANGED, UNSUPPORTED, WRITTEN,
    ExportOptions, Person, export_metadata, people_by_tag, people_of)
from bagheeraview.core.xmpmanager import XmpManager

exiv2 = pytest.importorskip("exiv2")

ALL = ExportOptions(tags=True, people=True, comment=True, rating=True)
ONLY_TAGS = ExportOptions(tags=True)
ONLY_PEOPLE = ExportOptions(people=True)
TEXTS = ExportOptions(comment=True, rating=True)
ANA_URL = "http://www.wikidata.org/entity/Q1001"


@pytest.fixture(autouse=True)
def region_roots(monkeypatch):
    monkeypatch.setitem(APP_CONFIG, "person_tags", ["Person"])
    monkeypatch.setitem(APP_CONFIG, "pet_tags", ["Pet"])
    monkeypatch.setitem(APP_CONFIG, "body_tags", ["Body"])
    monkeypatch.setitem(APP_CONFIG, "unrecognized_person_tag", "Unrecognized")


@pytest.fixture
def attributes(monkeypatch):
    """Keep the extended attributes in a dictionary, which is returned.

    The temporary folder may be in a file system without them.
    """
    values = {"user.xdg.tags": None, "user.xdg.comment": None,
              "user.baloo.rating": None}
    monkeypatch.setattr(exportmetadata.XattrManager, "read_attribute",
                        staticmethod(lambda path, name: values[name]))
    return values


@pytest.fixture
def photo(tmp_path):
    path = str(tmp_path / "photo.jpg")
    Image.new("RGB", (40, 30), "navy").save(path)
    os.utime(path, (1_500_000_000, 1_500_000_000))
    return path


def linked_ana(**fields):
    return people_by_tag([Entity("1", "Ana García", "person",
                                 tags=["Person/Ana"], **fields)])


def read(path):
    """Return the lists and the texts of the XMP data, and those of the others."""
    image = metadatamanager.open_metadata(path, exiv2)
    values = {}
    for datum in image.xmpData():
        if datum.typeName() in ("XmpBag", "XmpSeq"):
            values[datum.key()] = [datum.toString(i) for i in range(datum.count())]
        elif datum.typeName() == "LangAlt":
            values[datum.key()] = dict(datum.value())
        else:
            values[datum.key()] = datum.toString()
    for datum in image.exifData():
        values[datum.key()] = datum.toString()
    for datum in image.iptcData():
        values.setdefault(datum.key(), []).append(datum.toString())
    return values


def write(path, xmp=(), exif=(), iptc=()):
    """Write metadata as another program would."""
    image = metadatamanager.open_metadata(path, exiv2)
    for key, value in dict(xmp).items():
        if isinstance(value, list):
            array = exiv2.XmpArrayValue(exiv2.TypeId.xmpBag)
            for item in value:
                array.read(item)
            value = array
        elif isinstance(value, dict):
            value = exiv2.LangAltValue(value)
        image.xmpData()[key] = value
    for key, value in dict(exif).items():
        image.exifData()[key] = value
    for key, value in iptc:
        datum = exiv2.Iptcdatum(exiv2.IptcKey(key))
        datum.setValue(value)
        image.iptcData().add(datum)
    metadatamanager.save_metadata(image)


def test_the_tags_are_written_in_the_lists_of_the_other_programs(photo, attributes):
    attributes["user.xdg.tags"] = "Place/Springfield,Person/Ana García,Beach"
    assert export_metadata(photo, ONLY_TAGS, {}).status == WRITTEN
    values = read(photo)
    assert values["Xmp.digiKam.TagsList"] == [
        "Beach", "Person/Ana García", "Place/Springfield"]
    assert values["Xmp.lr.hierarchicalSubject"] == [
        "Beach", "Person|Ana García", "Place|Springfield"]
    assert values["Xmp.dc.subject"] == ["Beach", "Ana García", "Springfield"]
    assert "Iptc.Application2.Keywords" not in values
    assert "Xmp.iptcExt.PersonInImage" not in values


def test_the_date_is_kept_and_nothing_is_written_twice(photo, attributes):
    attributes.update({"user.xdg.tags": "Person/Ana,Beach",
                       "user.xdg.comment": "On the beach",
                       "user.baloo.rating": "8"})
    linked = linked_ana(ids={"wikidata": "Q1001"})
    assert export_metadata(photo, ALL, linked).status == WRITTEN
    before = os.stat(photo)
    assert before.st_mtime == 1_500_000_000
    assert export_metadata(photo, ALL, linked).status == UNCHANGED
    assert os.stat(photo).st_ctime_ns == before.st_ctime_ns


def test_an_image_without_anything_to_write_is_not_touched(photo, attributes):
    before = open(photo, "rb").read()
    assert export_metadata(photo, ALL, {}) == (UNCHANGED, ())
    assert open(photo, "rb").read() == before


def test_a_removed_tag_is_removed_but_not_those_of_other_programs(photo, attributes):
    write(photo, {"Xmp.digiKam.TagsList": ["Old/Trip", "Place/Lake"],
                  "Xmp.lr.hierarchicalSubject": ["Old|Trip"],
                  "Xmp.dc.subject": ["Trip", "Beach"]})
    attributes["user.xdg.tags"] = "Place/Lake,Place/Beach,Place/Forest"
    export_metadata(photo, ONLY_TAGS, {})
    values = read(photo)
    assert values["Xmp.digiKam.TagsList"] == [
        "Old/Trip", "Place/Lake", "Place/Beach", "Place/Forest"]
    assert values["Xmp.dc.subject"] == ["Trip", "Beach", "Forest", "Lake"]

    attributes["user.xdg.tags"] = None
    assert export_metadata(photo, ONLY_TAGS, {}).status == WRITTEN
    values = read(photo)
    assert values["Xmp.digiKam.TagsList"] == ["Old/Trip", "Place/Lake"]
    assert values["Xmp.dc.subject"] == ["Trip", "Beach"]
    assert not [key for key in values if key.startswith("Xmp.bagheera.")]


def test_two_tags_with_the_same_last_level_share_the_keyword(photo, attributes):
    attributes["user.xdg.tags"] = "Place/Lake,Theme/Lake"
    export_metadata(photo, ONLY_TAGS, {})
    assert read(photo)["Xmp.dc.subject"] == ["Lake"]
    attributes["user.xdg.tags"] = "Theme/Lake"
    export_metadata(photo, ONLY_TAGS, {})
    values = read(photo)
    assert values["Xmp.dc.subject"] == ["Lake"]
    assert values["Xmp.digiKam.TagsList"] == ["Theme/Lake"]


def test_the_iptc_keywords_are_updated_when_the_photo_has_them(photo, attributes):
    write(photo, iptc=[("Iptc.Application2.Keywords", "Trip")])
    attributes["user.xdg.tags"] = "Theme/Montaña," + "Theme/" + "x" * 65
    export_metadata(photo, ONLY_TAGS, {})
    values = read(photo)
    assert values["Iptc.Application2.Keywords"] == ["Trip", "Montaña"]
    assert values["Iptc.Envelope.CharacterSet"] == ["\x1b%G"]
    assert export_metadata(photo, ONLY_TAGS, {}).status == UNCHANGED
    attributes["user.xdg.tags"] = None
    export_metadata(photo, ONLY_TAGS, {})
    assert read(photo)["Iptc.Application2.Keywords"] == ["Trip"]


def test_a_tag_with_the_separator_of_a_list_is_left_out_of_it(photo, attributes):
    attributes["user.xdg.tags"] = "Theme/Black|White"
    export_metadata(photo, ONLY_TAGS, {})
    values = read(photo)
    assert values["Xmp.digiKam.TagsList"] == ["Theme/Black|White"]
    assert "Xmp.lr.hierarchicalSubject" not in values


def test_the_characters_that_xml_does_not_allow_are_removed(photo, attributes):
    attributes["user.xdg.comment"] = "One\x07 two\nthree"
    export_metadata(photo, ALL, {})
    assert read(photo)["Xmp.dc.description"] == {"x-default": "One two\nthree"}


def test_people_are_written_with_their_address(photo, attributes):
    attributes["user.xdg.tags"] = "Person/Ana,Person/Hanako,Beach"
    linked = linked_ana(ids={"wikidata": "Q1001"})
    assert export_metadata(photo, ONLY_PEOPLE, linked).status == WRITTEN
    values = read(photo)
    assert values["Xmp.iptcExt.PersonInImage"] == ["Ana García", "Hanako"]
    details = "Xmp.iptcExt.PersonInImageWDetails"
    assert values[details + "[1]/iptcExt:PersonName"] == {"x-default": "Ana García"}
    assert values[details + "[1]/iptcExt:PersonId"] == [ANA_URL]
    assert details + "[2]" not in values
    assert "Xmp.digiKam.TagsList" not in values

    attributes["user.xdg.tags"] = "Person/Hanako"
    export_metadata(photo, ONLY_PEOPLE, linked)
    values = read(photo)
    assert values["Xmp.iptcExt.PersonInImage"] == ["Hanako"]
    assert not [key for key in values if key.startswith(details)]


def test_the_address_of_a_person_is_updated(photo, attributes):
    attributes["user.xdg.tags"] = "Person/Ana"
    export_metadata(photo, ONLY_PEOPLE, linked_ana(ids={"wikidata": "Q7"}))
    export_metadata(photo, ONLY_PEOPLE, linked_ana(ids={"wikidata": "Q1001"}))
    values = read(photo)
    details = "Xmp.iptcExt.PersonInImageWDetails"
    assert values[details + "[1]/iptcExt:PersonId"] == [ANA_URL]
    assert details + "[2]" not in values


def test_the_people_of_other_programs_are_kept(photo, attributes):
    details = "Xmp.iptcExt.PersonInImageWDetails"
    write(photo, {
        "Xmp.iptcExt.PersonInImage": ["Eva"],
        details: exiv2.XmpTextValue('type="Bag"'),
        details + "[1]/iptcExt:PersonName": {"x-default": "Eva", "es": "Eva, la de casa"},
        details + "[1]/iptcExt:PersonDescription": {"x-default": "A friend"}})
    attributes["user.xdg.tags"] = "Person/Ana,Person/Eva"
    linked = linked_ana(ids={"wikidata": "Q1001"})
    export_metadata(photo, ONLY_PEOPLE, linked)
    values = read(photo)
    assert values["Xmp.iptcExt.PersonInImage"] == ["Eva", "Ana García"]
    assert values[details + "[1]/iptcExt:PersonDescription"] == {"x-default": "A friend"}
    assert values[details + "[2]/iptcExt:PersonId"] == [ANA_URL]
    assert export_metadata(photo, ONLY_PEOPLE, linked).status == UNCHANGED

    attributes["user.xdg.tags"] = None
    export_metadata(photo, ONLY_PEOPLE, linked)
    values = read(photo)
    assert values["Xmp.iptcExt.PersonInImage"] == ["Eva"]
    assert values[details + "[1]/iptcExt:PersonName"] == {
        "x-default": "Eva", "es": "Eva, la de casa"}
    assert details + "[2]" not in values


def test_people_come_from_tags_and_regions():
    linked = people_by_tag([
        Entity("1", "Ana García", "person", tags=["Person/Ana"]),
        Entity("2", "The Group", "group", tags=["Person/Friends"]),
        Entity("3", "Bola", "", tags=["Pet/Bola"]),
        Entity("4", "Eva", "person", tags=["Work/Eva"], ids={"wikidata": "wrong"})])
    tags = ["Person/Ana/2010", "Person/Friends", "Person/Friends/Hanako", "Person",
            "Pet/Bola", "Work/Eva", "Unrecognized", "Beach"]
    regions = [{"name": "Kenji", "type": "Face"}, {"name": "Unrecognized", "type": "Face"},
               {"name": "", "type": "Face"}, {"name": "Lamp", "type": "Object"},
               {"name": "Hanako", "type": "Body"}, {"name": "Bola", "type": "Pet"}]
    assert people_of(tags, regions, linked) == [
        Person("Ana García"), Person("Hanako"), Person("Eva"), Person("Kenji")]


def test_two_people_with_the_same_name_keep_both_addresses():
    linked = people_by_tag([
        Entity("1", "Ana García", "person", tags=["Person/Ana 1"], ids={"wikidata": "Q1"}),
        Entity("2", "Ana García", "person", tags=["Person/Ana 2"], ids={"wikidata": "Q2"})])
    assert [person.url[-2:] for person in people_of(
        ["Person/Ana 1", "Person/Ana 2"], [], linked)] == ["Q1", "Q2"]


def test_the_faces_without_a_tag_are_people(photo, attributes):
    assert XmpManager.save_regions(photo, [
        {"name": "Hanako", "type": "Face", "x": 0.5, "y": 0.5, "w": 0.2, "h": 0.2}])
    export_metadata(photo, ONLY_PEOPLE, {})
    values = read(photo)
    assert values["Xmp.iptcExt.PersonInImage"] == ["Hanako"]
    assert [region["name"] for region in XmpManager.load_regions(photo)] == ["Hanako"]


def test_the_comment_follows_bagheera_and_keeps_the_other_languages(photo, attributes):
    write(photo, {"Xmp.dc.description": {"es": "Playa"}})
    attributes["user.xdg.comment"] = "Beach"
    assert export_metadata(photo, TEXTS, {}) == (UNCHANGED, (COMMENT,))
    assert export_metadata(photo, TEXTS._replace(replace=True), {}).status == WRITTEN
    assert read(photo)["Xmp.dc.description"] == {"x-default": "Beach", "es": "Playa"}
    attributes["user.xdg.comment"] = "The beach"
    assert export_metadata(photo, TEXTS, {}) == (WRITTEN, ())
    assert read(photo)["Xmp.dc.description"]["x-default"] == "The beach"
    attributes["user.xdg.comment"] = None
    assert export_metadata(photo, TEXTS, {}) == (WRITTEN, ())
    values = read(photo)
    assert "Beach" not in str(values)
    assert "Xmp.bagheera.ExportedDescription" not in values


def test_the_copies_of_the_description_follow_it(photo, attributes):
    write(photo, {"Xmp.dc.description": {"x-default": "Old"}},
          {"Exif.Image.ImageDescription": "Old"},
          [("Iptc.Application2.Caption", "Another")])
    attributes["user.xdg.comment"] = "Montaña"
    export_metadata(photo, TEXTS._replace(replace=True), {})
    values = read(photo)
    assert values["Exif.Image.ImageDescription"] == "Montaña"
    assert values["Iptc.Application2.Caption"] == ["Another"]


def test_an_empty_comment_does_not_remove_the_one_of_others(photo, attributes):
    write(photo, {"Xmp.dc.description": {"x-default": "Old"}, "Xmp.xmp.Rating": "2"})
    assert export_metadata(photo, TEXTS._replace(replace=True), {}) == (UNCHANGED, ())


@pytest.mark.parametrize("half_stars, stars", [
    ("1", "1"), ("2", "1"), ("7", "4"), ("10", "5"), ("99", "5")])
def test_the_rating_is_written_in_whole_stars(photo, attributes, half_stars, stars):
    attributes["user.baloo.rating"] = half_stars
    export_metadata(photo, TEXTS, {})
    assert read(photo)["Xmp.xmp.Rating"] == stars


def test_the_copies_of_the_rating_follow_it(photo, attributes):
    write(photo, {"Xmp.xmp.Rating": "0", "Xmp.MicrosoftPhoto.Rating": "0"},
          {"Exif.Image.Rating": 0, "Exif.Image.RatingPercent": 0})
    attributes["user.baloo.rating"] = "8"
    assert export_metadata(photo, TEXTS, {}).status == WRITTEN
    values = read(photo)
    assert values["Exif.Image.Rating"] == values["Xmp.xmp.Rating"] == "4"
    assert values["Exif.Image.RatingPercent"] == "75"
    assert values["Xmp.MicrosoftPhoto.Rating"] == "75"
    assert export_metadata(photo, TEXTS, {}).status == UNCHANGED
    attributes["user.baloo.rating"] = None
    export_metadata(photo, TEXTS, {})
    values = read(photo)
    assert values["Exif.Image.Rating"] == "0"
    assert "Xmp.xmp.Rating" not in values


@pytest.mark.parametrize("xmp, exif", [
    ({"Xmp.xmp.Rating": "2"}, {}), ({"Xmp.xmp.Rating": "-1"}, {}),
    ({}, {"Exif.Image.Rating": 2})])
def test_the_rating_of_another_program_is_kept(photo, attributes, xmp, exif):
    write(photo, xmp, exif)
    attributes["user.baloo.rating"] = "8"
    assert export_metadata(photo, TEXTS, {}) == (UNCHANGED, (RATING,))
    assert export_metadata(photo, TEXTS._replace(replace=True), {}) == (WRITTEN, ())
    assert read(photo)["Xmp.xmp.Rating"] == "4"


def test_attributes_that_cannot_be_read_do_not_remove_anything(photo, attributes, monkeypatch):
    attributes["user.xdg.tags"] = "Beach"
    export_metadata(photo, ONLY_TAGS, {})

    def fail(path, name):
        raise OSError("The disk is not connected")
    monkeypatch.setattr(exportmetadata.XattrManager, "read_attribute", staticmethod(fail))
    with pytest.raises(OSError):
        export_metadata(photo, ONLY_TAGS, {})
    assert read(photo)["Xmp.dc.subject"] == ["Beach"]


def test_originals_and_formats_without_xmp_are_not_written(tmp_path, attributes):
    attributes["user.xdg.tags"] = "Beach"
    for name, kind in (("photo.nef", "JPEG"), ("photo.gif", "GIF"), ("photo.bmp", "BMP")):
        path = str(tmp_path / name)
        Image.new("RGB", (8, 8)).save(path, kind)
        before = open(path, "rb").read()
        assert export_metadata(path, ALL, {}).status == UNSUPPORTED
        assert open(path, "rb").read() == before


@pytest.mark.parametrize("extension", ["png", "webp", "tiff", "jp2"])
def test_other_formats(tmp_path, attributes, extension):
    path = str(tmp_path / f"photo.{extension}")
    try:
        Image.new("RGB", (32, 32), "navy").save(path)
    except (KeyError, OSError):
        pytest.skip("Pillow cannot write this format")
    attributes["user.xdg.tags"] = "Theme/Montaña"
    assert export_metadata(path, ALL, {}).status == WRITTEN
    assert read(path)["Xmp.dc.subject"] == ["Montaña"]
    with Image.open(path) as image:
        assert image.convert("RGB").getpixel((3, 3))[2] > 100


def test_metadata_that_does_not_fit_gives_a_clear_error(photo, attributes):
    attributes["user.xdg.comment"] = "x" * 70_000
    before = open(photo, "rb").read()
    with pytest.raises(OSError, match="size limit"):
        export_metadata(photo, TEXTS, {})
    assert open(photo, "rb").read() == before


def test_what_was_written_is_given_to_keep_the_calculated_data(
        photo, attributes, monkeypatch):
    attributes["user.xdg.tags"] = "Beach"
    rewrites = []
    old_digest = filerewrites.file_digest(photo)
    export_metadata(photo, ONLY_TAGS, {}, rewrites)
    export_metadata(photo, ONLY_TAGS, {}, rewrites)
    [rewrite] = rewrites
    assert rewrite.path == photo
    assert rewrite.old_digest == old_digest
    assert rewrite.new_digest == filerewrites.file_digest(photo)
    assert rewrite.after == filerewrites.FileState.of(os.stat(photo))

    calls = []

    class Cache:
        def keep_rewritten_files(self, files):
            calls.append(files)
    cache = Cache()
    monkeypatch.setattr(filerewrites, "_duplicate_cache", lambda: cache)
    filerewrites.keep_calculated_data(rewrites)
    assert calls == [rewrites]


CATEGORIES = ('<Categories><Category Assigned="0">Person<Category Assigned="1">Old'
              '</Category></Category><Category Assigned="1">Trip</Category></Categories>')


def write_as_digikam(path):
    """Write two tags in the seven places of digiKam."""
    write(path, {
        "Xmp.digiKam.TagsList": ["Person/Old", "Trip"],
        "Xmp.MicrosoftPhoto.LastKeywordXMP": ["Person/Old", "Trip"],
        "Xmp.lr.hierarchicalSubject": ["Person|Old", "Trip"],
        "Xmp.mediapro.CatalogSets": ["Person|Old", "Trip"],
        "Xmp.acdsee.categories": CATEGORIES,
        "Xmp.dc.subject": ["Old", "Trip"]},
        iptc=[("Iptc.Application2.Keywords", "Old"),
              ("Iptc.Application2.Keywords", "Trip")])


def tag_places(path):
    """Return the contents of the places of digiKam, with full tags."""
    values = read(path)
    return [
        values.get("Xmp.digiKam.TagsList"),
        values.get("Xmp.MicrosoftPhoto.LastKeywordXMP"),
        [tag.replace("|", "/") for tag in values.get("Xmp.lr.hierarchicalSubject", ())],
        [tag.replace("|", "/") for tag in values.get("Xmp.mediapro.CatalogSets", ())],
        exportmetadata._read_categories(values["Xmp.acdsee.categories"])], [
        values.get("Xmp.dc.subject"), values.get("Iptc.Application2.Keywords")]


def test_every_place_of_digikam_follows_the_tags(photo, attributes):
    write_as_digikam(photo)
    attributes["user.xdg.tags"] = "Person/Ana García,Trip"
    assert export_metadata(photo, ONLY_TAGS, {}) == (WRITTEN, (TAGS,))
    full, names = tag_places(photo)
    assert full[:4] == [["Person/Old", "Trip", "Person/Ana García"]] * 4
    assert sorted(full[4]) == ["Person/Ana García", "Person/Old", "Trip"]
    assert names == [["Old", "Trip", "Ana García"]] * 2
    attributes["user.xdg.tags"] = None
    assert export_metadata(photo, ONLY_TAGS, {}) == (WRITTEN, ())
    full, names = tag_places(photo)
    assert full == [["Person/Old", "Trip"]] * 5
    assert names == [["Old", "Trip"]] * 2


def test_replacing_leaves_only_the_tags_of_bagheera(photo, attributes):
    write_as_digikam(photo)
    attributes["user.xdg.tags"] = "Person/Ana García,Trip"
    replace = ONLY_TAGS._replace(replace=True)
    assert export_metadata(photo, replace, {}) == (WRITTEN, ())
    full, names = tag_places(photo)
    assert [sorted(tags) for tags in full] == [["Person/Ana García", "Trip"]] * 5
    assert [sorted(tags) for tags in names] == [["Ana García", "Trip"]] * 2
    assert export_metadata(photo, replace, {}) == (UNCHANGED, ())
    # They all belong to Bagheera now.
    attributes["user.xdg.tags"] = "Person/Ana García"
    export_metadata(photo, ONLY_TAGS, {})
    full, names = tag_places(photo)
    assert full == [["Person/Ana García"]] * 5
    assert names == [["Ana García"]] * 2


def test_replacing_keeps_what_bagheera_does_not_have(photo, attributes):
    write_as_digikam(photo)
    write(photo, {"Xmp.iptcExt.PersonInImage": ["Eva"]})
    before = open(photo, "rb").read()
    assert export_metadata(photo, ALL._replace(replace=True), {}) == (UNCHANGED, ())
    assert open(photo, "rb").read() == before


def test_the_levels_above_a_tag_are_not_of_another_program(photo, attributes):
    write(photo, {"Xmp.digiKam.TagsList": ["Person", "Person/Ana"]})
    attributes["user.xdg.tags"] = "Person/Ana"
    assert export_metadata(photo, ONLY_TAGS, {}).kept == ()


def test_a_level_of_another_program_with_a_slash_is_kept(photo, attributes):
    write(photo, {"Xmp.lr.hierarchicalSubject": ["Music|AC/DC"]})
    attributes["user.xdg.tags"] = "Trip"
    export_metadata(photo, ONLY_TAGS, {})
    assert read(photo)["Xmp.lr.hierarchicalSubject"] == ["Music|AC/DC", "Trip"]


def test_categories_that_are_not_xml_are_left(photo, attributes):
    write(photo, {"Xmp.acdsee.categories": "<Categories"})
    attributes["user.xdg.tags"] = "Trip"
    export_metadata(photo, ONLY_TAGS, {})
    assert read(photo)["Xmp.acdsee.categories"] == "<Categories"


def test_the_people_of_other_programs_can_be_replaced(photo, attributes):
    details = "Xmp.iptcExt.PersonInImageWDetails"
    write(photo, {
        "Xmp.iptcExt.PersonInImage": ["Eva", "Old"],
        details: exiv2.XmpTextValue('type="Bag"'),
        details + "[1]/iptcExt:PersonName": {"x-default": "Old"},
        details + "[2]/iptcExt:PersonName": {"x-default": "Eva"},
        details + "[2]/iptcExt:PersonDescription": {"x-default": "A friend"}})
    attributes["user.xdg.tags"] = "Person/Eva"
    assert export_metadata(photo, ONLY_PEOPLE, {}) == (UNCHANGED, (PEOPLE,))
    replace = ONLY_PEOPLE._replace(replace=True)
    assert export_metadata(photo, replace, {}) == (WRITTEN, ())
    values = read(photo)
    assert values["Xmp.iptcExt.PersonInImage"] == ["Eva"]
    assert values[details + "[1]/iptcExt:PersonDescription"] == {"x-default": "A friend"}
    assert details + "[2]" not in values


def test_every_copy_of_the_description_follows_it(photo, attributes):
    write(photo, {"Xmp.dc.description": {"x-default": "Old"},
                  "Xmp.tiff.ImageDescription": {"x-default": "Old"},
                  "Xmp.exif.UserComment": {"x-default": "Another"}},
          {"Exif.Photo.UserComment": exiv2.CommentValue("charset=Ascii Old")},
          [("Iptc.Application2.Caption", "Old")])
    attributes["user.xdg.comment"] = "Montaña"
    export_metadata(photo, TEXTS._replace(replace=True), {})
    values = read(photo)
    assert values["Xmp.tiff.ImageDescription"] == {"x-default": "Montaña"}
    assert values["Xmp.exif.UserComment"] == {"x-default": "Another"}
    assert values["Exif.Photo.UserComment"] == "charset=Unicode Montaña"
    assert values["Iptc.Application2.Caption"] == ["Montaña"]
    attributes["user.xdg.comment"] = None
    export_metadata(photo, TEXTS, {})
    values = read(photo)
    assert not {"Xmp.dc.description", "Xmp.tiff.ImageDescription",
                "Exif.Photo.UserComment", "Iptc.Application2.Caption"} & values.keys()


@pytest.mark.skipif(shutil.which("exiftool") is None, reason="exiftool is missing")
def test_exiftool_reads_what_was_written(photo, attributes):
    attributes.update({"user.xdg.tags": "Person/Ana,Theme/Montaña",
                       "user.xdg.comment": "En la montaña", "user.baloo.rating": "6"})
    export_metadata(photo, ALL, linked_ana(ids={"wikidata": "Q1001"}))
    [values] = json.loads(subprocess.run(
        ["exiftool", "-json", "-struct", "-validate", "-warning", "-XMP:all", photo],
        capture_output=True, text=True, check=True).stdout)
    assert values["TagsList"] == ["Person/Ana", "Theme/Montaña"]
    assert values["HierarchicalSubject"] == ["Person|Ana", "Theme|Montaña"]
    assert values["Subject"] == ["Ana", "Montaña"]
    assert values["PersonInImage"] == ["Ana García"]
    assert values["PersonInImageWDetails"] == [
        {"PersonId": [ANA_URL], "PersonName": "Ana García"}]
    assert values["Description"] == "En la montaña"
    assert values["Rating"] == 3
