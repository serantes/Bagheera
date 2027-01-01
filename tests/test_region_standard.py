"""The regions in the files follow the MWG standard, and other programs agree.

They are relative to the stored image, before its EXIF orientation, and the
rest of Bagheera works with the image as it is shown.
"""
import json
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image
from PySide6.QtGui import QImageReader

from bagheeraview.core import metadatamanager, xmpmanager
from bagheeraview.core.imagecontroller import read_image
from bagheeraview.core.regionutils import shown_region, stored_region
from bagheeraview.core.xmpmanager import XmpManager

exiv2 = pytest.importorskip("exiv2")

ORIENTATIONS = range(1, 9)
BOX = {"x": .25, "y": .2, "w": .2, "h": .3}
STORED = "Xmp.mwg-rs.Regions/mwg-rs:RegionList"
MP = "Xmp.MP.RegionInfo/MPRI:Regions"
DIMENSIONS = "Xmp.mwg-rs.Regions/mwg-rs:AppliedToDimensions/stDim"


def box(region):
    return pytest.approx([region[side] for side in "xywh"])


def metadata(path):
    """Return the XMP data of a file, by key."""
    image = exiv2.ImageFactory.open(path)
    image.readMetadata()
    return {datum.key(): datum.toString() for datum in image.xmpData()}


def stored_box(path, index=1):
    xmp = metadata(path)
    return [float(xmp[f"{STORED}[{index}]/mwg-rs:Area/stArea:{side}"])
            for side in "xywh"]


def write(path, orientation=None, regions=(), copy=(), size=None, mark=False,
          other=None):
    """Write metadata as another program, or an older Bagheera, would do."""
    image = exiv2.ImageFactory.open(path)
    image.readMetadata()
    xmp = image.xmpData()
    if orientation:
        image.exifData()["Exif.Image.Orientation"] = str(orientation)
    if size:
        for name, value in zip(("w", "h", "unit"), (*map(str, size), "pixel")):
            xmp[f"{DIMENSIONS}:{name}"] = value
    if mark:
        xmp["Xmp.bagheera.RegionsRelativeTo"] = "StoredImage"
    if regions:
        xmp[STORED] = exiv2.XmpTextValue('type="Bag"')
    for i, region in enumerate(regions, 1):
        for key, name in (("name", "Name"), ("type", "Type")):
            if key in region:
                xmp[f"{STORED}[{i}]/mwg-rs:{name}"] = region[key]
        for side in "xywhd":
            if side in region:
                xmp[f"{STORED}[{i}]/mwg-rs:Area/stArea:{side}"] = str(region[side])
        xmp[f"{STORED}[{i}]/mwg-rs:Area/stArea:unit"] = region.get(
            "unit", "normalized")
        for key, value in region.get("fields", {}).items():
            xmp[f"{STORED}[{i}]/{key}"] = value
    if copy:
        xmp[MP] = exiv2.XmpTextValue('type="Bag"')
    for i, (name, area) in enumerate(copy, 1):
        xmp[f"{MP}[{i}]/MPReg:PersonDisplayName"] = name
        if area:
            x, y, w, h = (area[side] for side in "xywh")
            xmp[f"{MP}[{i}]/MPReg:Rectangle"] = f"{x - w / 2}, {y - h / 2}, {w}, {h}"
    for key, value in (other or {}).items():
        xmp[key] = value
    image.writeMetadata()


@pytest.fixture
def photo(tmp_path):
    def create(extension="jpg", size=(40, 30)):
        path = str(tmp_path / f"photo.{extension}")
        Image.new("RGB", size, "red").save(path)
        return path
    return create


@pytest.mark.parametrize("orientation", ORIENTATIONS)
def test_conversion_follows_the_pixels(photo, orientation):
    """A region covers the same pixels in the stored image and as shown."""
    path = photo()
    image = Image.new("RGB", (40, 30), "black")
    image.paste("white", (4, 3, 12, 15))  # Center (.2, .3), size (.2, .4).
    image.save(path, quality=100)
    write(path, orientation)
    stored = {"x": .2, "y": .3, "w": .2, "h": .4}

    shown = shown_region(stored, orientation)
    image = read_image(path)
    x, y = (round(shown[side] * length) for side, length in
            (("x", image.width()), ("y", image.height())))
    half_w = shown["w"] * image.width() / 2
    half_h = shown["h"] * image.height() / 2
    assert image.pixelColor(x, y).lightness() > 200
    for dx, dy in ((half_w, 0), (-half_w, 0), (0, half_h), (0, -half_h)):
        inside = image.pixelColor(round(x + dx * .6), round(y + dy * .6))
        outside = image.pixelColor(round(x + dx * 1.6), round(y + dy * 1.6))
        assert inside.lightness() > 200 and outside.lightness() < 60
    assert stored_region(shown, orientation) == pytest.approx(stored)


@pytest.mark.parametrize("extension", ["jpg", "tif", "png", "webp"])
def test_orientation_is_the_one_the_viewer_applies(photo, extension):
    path = photo(extension)
    write(path, 6)
    image = exiv2.ImageFactory.open(path)
    image.readMetadata()
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    turned = reader.read().height() == 40
    assert xmpmanager._shown_orientation(image, path) == (6 if turned else 1)


@pytest.mark.parametrize("orientation", ORIENTATIONS)
def test_saved_regions_are_relative_to_the_stored_image(photo, orientation):
    path = photo()
    write(path, orientation)
    region = dict(BOX, name="Ana García", type="Face")

    assert XmpManager.save_regions(path, [region])

    assert stored_box(path) == box(stored_region(BOX, orientation))
    loaded, = XmpManager.load_regions(path, strict=True)
    assert [loaded[side] for side in "xywh"] == box(BOX)
    assert (loaded["name"], loaded["type"]) == ("Ana García", "Face")
    # Reading and saving again changes nothing.
    before = metadata(path)
    assert XmpManager.save_regions(path, [loaded])
    assert metadata(path) == before


def test_size_of_the_image_is_noted(photo):
    path = photo()
    write(path, 6, [dict(BOX, name="Ana", type="Face")], size=(999, 1))
    XmpManager.save_regions(path, XmpManager.load_regions(path))
    xmp = metadata(path)
    assert [xmp[f"{DIMENSIONS}:{name}"] for name in ("w", "h", "unit")] == [
        "40", "30", "pixel"]


@pytest.mark.skipif(not shutil.which("exiftool"), reason="exiftool is missing")
def test_exiftool_reads_the_same(photo):
    path = photo()
    write(path, 6)
    XmpManager.save_regions(path, [dict(BOX, name="Ana", type="Face")])
    output = json.loads(subprocess.run(
        ["exiftool", "-j", "-struct", "-RegionInfo", path],
        capture_output=True, text=True, check=True).stdout)[0]["RegionInfo"]
    assert output["AppliedToDimensions"] == {"W": 40, "H": 30, "Unit": "pixel"}
    region, = output["RegionList"]
    stored = stored_region(BOX, 6)
    assert [region["Area"][side.upper()] for side in "xywh"] == box(stored)


def test_deleting_the_regions_leaves_nothing(photo):
    path = photo()
    write(path, regions=[dict(BOX, name="Ana", type="Face")], size=(40, 30),
          copy=[("Ana", BOX)], other={"Xmp.dc.source": "book"})
    assert XmpManager.save_regions(path, [])
    assert metadata(path) == {"Xmp.dc.source": "book"}
    assert XmpManager.save_regions(path, [dict(BOX, name="Ana", type="Face")])
    assert len(XmpManager.load_regions(path, strict=True)) == 1


# Who wrote each region of a photo that is shown turned.

def test_regions_of_an_older_version_are_read_as_they_were(photo):
    """It wrote them relative to the image shown, without noting its size."""
    path = photo()
    write(path, 6, [dict(BOX, name="Ana", type="Face")])
    region, = XmpManager.load_regions(path, strict=True)
    assert [region[side] for side in "xywh"] == box(BOX)
    XmpManager.save_regions(path, [region])
    assert stored_box(path) == box(stored_region(BOX, 6))
    region, = XmpManager.load_regions(path, strict=True)
    assert [region[side] for side in "xywh"] == box(BOX)


@pytest.mark.parametrize("size", [None, (40, 30)])
def test_regions_are_told_apart_by_the_copy_of_digikam(photo, size):
    """digiKam follows the standard; Bagheera never changed its copy. Both may
    be in the same file, and the size does not tell who wrote a region."""
    path = photo()
    other = {"x": .6, "y": .7, "w": .1, "h": .15}
    write(path, 8, [dict(BOX, name="Ana", type="Face"),
                    dict(other, name="Eva", type="Face")],
          copy=[("Ana", BOX)], size=size)
    ana, eva = XmpManager.load_regions(path, strict=True)
    assert [ana[side] for side in "xywh"] == box(shown_region(BOX, 8))
    assert [eva[side] for side in "xywh"] == box(other)


def test_regions_of_other_programs_follow_the_standard(photo):
    path = photo()
    write(path, 3, [dict(BOX, name="Ana", type="Face")], size=(40, 30))
    region, = XmpManager.load_regions(path, strict=True)
    assert [region[side] for side in "xywh"] == box(shown_region(BOX, 3))


def test_the_mark_wins(photo):
    """A body is not in the copy of digiKam, but it was written with it."""
    path = photo()
    write(path, 6, [dict(BOX, name="Ana", type="Body")],
          copy=[("Eva", dict(BOX, x=.8))], mark=True)
    region, = XmpManager.load_regions(path, strict=True)
    assert [region[side] for side in "xywh"] == box(shown_region(BOX, 6))


# What other programs wrote is kept.

def test_fields_that_bagheera_does_not_use_are_kept(photo):
    path = photo()
    bag = exiv2.XmpArrayValue(exiv2.TypeId.xmpBag)
    for item in ("Smith, John", "beach"):
        bag.read(item)
    title = exiv2.LangAltValue()
    title.read('lang="x-default" Sea, sun')
    write(path, regions=[dict(BOX, name="Ana", type="Face", fields={
        "mwg-rs:Description": "On the left, smiling", "mwg-rs:Rotation": "0.3",
        "mwg-rs:Extensions/dc:subject": bag,
        "mwg-rs:Extensions/dc:title": title,
        "mwg-rs:Extensions/xmp:Label": "red"})])
    before = metadata(path)
    region, = XmpManager.load_regions(path, strict=True)

    XmpManager.save_regions(path, [dict(BOX, name="Eva", type="Pet"), region])

    after = metadata(path)
    for key, value in before.items():
        if "[1]/" in key:
            assert after[key.replace("[1]/", "[2]/", 1)] == value
    image = exiv2.ImageFactory.open(path)
    image.readMetadata()
    assert next(datum.count() for datum in image.xmpData()
                if datum.key().endswith("dc:subject")) == 2


def test_circles_are_kept_and_not_shown(photo):
    path = photo()
    circle = {"name": "Eva", "type": "Face", "x": .1, "y": .1, "d": .05}
    write(path, regions=[circle, dict(BOX, name="Ana", type="Face")])
    region, = XmpManager.load_regions(path, strict=True)
    assert region["name"] == "Ana"
    XmpManager.save_regions(path, [])
    xmp = metadata(path)
    assert xmp[f"{STORED}[1]/mwg-rs:Name"] == "Eva"
    assert xmp[f"{STORED}[1]/mwg-rs:Area/stArea:d"] == "0.05"
    assert f"{STORED}[2]" not in xmp


def test_values_in_pixels_are_converted(photo):
    path = photo()
    write(path, regions=[{"name": "Ana", "type": "Face", "unit": "pixel",
                          "x": 20, "y": 15, "w": 8, "h": 9}], size=(40, 30))
    region, = XmpManager.load_regions(path, strict=True)
    assert [region[side] for side in "xywh"] == pytest.approx([.5, .5, .2, .3])
    XmpManager.save_regions(path, [region])
    assert stored_box(path) == pytest.approx([.5, .5, .2, .3])


def test_a_region_without_type_does_not_get_one(photo):
    path = photo()
    write(path, regions=[dict(BOX, name="Ana")])
    XmpManager.save_regions(path, XmpManager.load_regions(path))
    assert f"{STORED}[1]/mwg-rs:Type" not in metadata(path)


# The copy of the faces in the format of Microsoft.

def copied(path):
    xmp = metadata(path)
    return [(xmp.get(f"{MP}[{i}]/MPReg:PersonDisplayName"),
             xmp.get(f"{MP}[{i}]/MPReg:Rectangle"))
            for i in range(1, 9) if f"{MP}[{i}]" in xmp]


def test_the_copy_follows_the_regions(photo):
    path = photo()
    other = {"x": .7, "y": .7, "w": .2, "h": .2}
    write(path, 6, [dict(BOX, name="Ana", type="Face"),
                    dict(other, name="Eva", type="Face")],
          copy=[("Ana", BOX), ("Eva", other)],
          other={f"{MP}[1]/MPReg:PersonEmailDigest": "abc"})
    ana, _eva = XmpManager.load_regions(path, strict=True)
    ana["name"] = "Hanako"
    XmpManager.save_regions(path, [ana, dict(BOX, name="Eva", type="Body")])
    assert copied(path) == [("Hanako", "0.15, 0.05, 0.2, 0.3")]
    assert metadata(path)[f"{MP}[1]/MPReg:PersonEmailDigest"] == "abc"


def test_a_copy_is_not_made(photo):
    path = photo()
    XmpManager.save_regions(path, [dict(BOX, name="Ana", type="Face")])
    assert not copied(path)


def test_faces_unknown_to_bagheera_stay_in_the_copy(photo):
    """Unless the regions of Bagheera are wanted instead."""
    path = photo()
    write(path, copy=[("Eva", dict(BOX, x=.8)), ("Hanako", None)])
    regions = [dict(BOX, name="Ana", type="Face")]
    XmpManager.save_regions(path, regions)
    assert [name for name, _box in copied(path)] == ["Ana", "Eva", "Hanako"]
    XmpManager.write_regions(path, regions, replace_copy=True)
    assert [name for name, _box in copied(path)] == ["Ana", "Hanako"]


# exiv2 cannot decode XMP data in several threads at once.

def test_reading_in_several_threads_loses_nothing(tmp_path):
    """It fails with files that use different prefixes for a namespace."""
    paths = []
    for i, prefix in enumerate(("dc", "zz") * 4):
        path = tmp_path / f"{i}.jpg"
        Image.new("RGB", (40, 30), "red").save(path)
        segment = (
            b"http://ns.adobe.com/xap/1.0/\0"
            b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
            b'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            b'<rdf:Description rdf:about="" xmlns:PP="http://purl.org/dc/elements/1.1/">'
            b"<PP:source>book</PP:source></rdf:Description></rdf:RDF></x:xmpmeta>"
        ).replace(b"PP", prefix.encode())
        data = path.read_bytes()
        path.write_bytes(data[:2] + b"\xff\xe1"
                         + (len(segment) + 2).to_bytes(2, "big") + segment + data[2:])
        paths.append(str(path))
    with ThreadPoolExecutor(8) as executor:
        counts = list(executor.map(
            lambda path: len(metadatamanager.open_metadata(path, exiv2).xmpData()),
            paths * 200))
    assert counts == [1] * 1600


def test_a_blocked_read_does_not_stop_the_others(photo, monkeypatch):
    """The file is read before taking the lock that all of them share."""
    path = photo()
    blocked, release = threading.Event(), threading.Event()

    def slow_open(name, *args, **kwargs):
        if name == "/stuck/photo.jpg":
            blocked.set()
            release.wait(10)
            raise FileNotFoundError(name)
        return open(name, *args, **kwargs)

    monkeypatch.setattr(metadatamanager, "open", slow_open, raising=False)

    def stuck_read():
        with pytest.raises(Exception):
            metadatamanager.open_metadata("/stuck/photo.jpg", exiv2)

    thread = threading.Thread(target=stuck_read)
    thread.start()
    try:
        assert blocked.wait(5)
        assert metadatamanager.open_metadata(path, exiv2) is not None
    finally:
        release.set()
        thread.join()


@pytest.mark.parametrize("edit", [
    lambda path: XmpManager.save_regions(path, [dict(BOX, name="Ana")]),
    lambda path: metadatamanager.MetadataManager.write_gps(path, 1, 2),
    lambda path: metadatamanager.MetadataManager.clear_gps(path),
    lambda path: metadatamanager.MetadataManager.write_metadata(
        path, {"Exif.Image.Artist": "Ana"})])
def test_xmp_that_cannot_be_read_is_not_erased(photo, edit):
    path = photo()
    write(path, other={"Xmp.dc.source": "book"})
    with open(path, "rb") as file:
        broken = file.read().replace(b"</rdf:RDF>", b"</rdf:RDX>", 1)
    with open(path, "wb") as file:
        file.write(broken)
    with pytest.raises(OSError, match="cannot be read"):
        edit(path)
    with open(path, "rb") as file:
        assert file.read() == broken


def test_an_empty_xmp_packet_can_be_written(photo):
    path = photo()
    image = exiv2.ImageFactory.open(path)
    image.readMetadata()
    image.setXmpPacket(
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf='
        '"http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description '
        'rdf:about=""/></rdf:RDF></x:xmpmeta>')
    image.writeXmpFromPacket(True)
    image.writeMetadata()
    assert XmpManager.save_regions(path, [dict(BOX, name="Ana", type="Face")])
