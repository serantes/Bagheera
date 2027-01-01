"""The position of a photo is changed and removed in every place that has it."""
import json
import math
import shutil
import subprocess

import pytest
from PIL import Image

from bagheeraview.core import gpsmetadata, metadatamanager
from bagheeraview.core.metadatamanager import MetadataManager

exiv2 = pytest.importorskip("exiv2")

FORMATS = ("jpg", "png", "tif", "webp")
HOME = (48.25, -2.5)
NEAR = (48.2504, -2.5004)  # 53 meters from HOME.
FAR = (-33.5, 151.25)
CREATED = "Xmp.iptcExt.LocationCreated"
SHOWN = "Xmp.iptcExt.LocationShown"

COORDINATES = {
    "Exif.GPSInfo.GPSLatitude": "48/1 15/1 0/1",
    "Exif.GPSInfo.GPSLatitudeRef": "N",
    "Exif.GPSInfo.GPSLongitude": "2/1 30/1 0/1",
    "Exif.GPSInfo.GPSLongitudeRef": "W",
}
MOMENT = {
    "Exif.GPSInfo.GPSDateStamp": "2020:06:01",
    "Exif.GPSInfo.GPSTimeStamp": "10/1 30/1 0/1",
}
DIRECTION = {
    "Exif.GPSInfo.GPSImgDirection": "90/1",
    "Exif.GPSInfo.GPSImgDirectionRef": "T",
}
ABOUT_THE_PLACE = {
    "Exif.GPSInfo.GPSAltitude": "120/1",
    "Exif.GPSInfo.GPSAltitudeRef": "0",
    "Exif.GPSInfo.GPSSatellites": "08",
    "Exif.GPSInfo.GPSProcessingMethod": "charset=Ascii GPS",
    "Exif.GPSInfo.GPSAreaInformation": "charset=Ascii Springfield",
    "Exif.GPSInfo.GPSDestLatitude": "48/1 16/1 0/1",
    "Exif.GPSInfo.GPSHPositioningError": "5/1",
}
XMP_COPY = {
    "Xmp.exif.GPSLatitude": "48,15.0N",
    "Xmp.exif.GPSLongitude": "2,30.0W",
    "Xmp.exif.GPSAltitude": "120/1",
    "Xmp.exif.GPSTimeStamp": "2020-06-01T10:30:00Z",
}
IPTC_PLACE = {
    "Iptc.Application2.City": "Springfield",
    "Iptc.Application2.CountryName": "Exampleland",
    "Iptc.Application2.CountryCode": "EXL",
}
XMP_PLACE = {
    "Xmp.iptc.Location": "Main Square",
    "Xmp.photoshop.City": "Springfield",
    "Xmp.photoshop.Country": "Exampleland",
}
OTHER = {
    "Exif.Image.Artist": "Ana García",
    "Exif.Photo.DateTimeOriginal": "2020:06:01 12:30:00",
    "Xmp.dc.title": 'lang="x-default" A day out',
}


@pytest.fixture(autouse=True)
def no_notices(monkeypatch):
    monkeypatch.setattr(metadatamanager, "warn_without_baloo", lambda: None)
    monkeypatch.setattr(metadatamanager, "mark_app_modified", lambda *_: None)


def write(path, *groups, location=None):
    """Write metadata as another program would do."""
    image = exiv2.ImageFactory.open(str(path))
    image.readMetadata()
    containers = {"Exif": image.exifData(), "Iptc": image.iptcData(),
                  "Xmp": image.xmpData()}
    for group in groups:
        for key, value in group.items():
            containers[key.partition(".")[0]][key] = value
    for root, fields in (location or {}).items():
        xmp = containers["Xmp"]
        xmp[root] = exiv2.XmpTextValue('type="Bag"')
        xmp[f"{root}[1]"] = exiv2.XmpTextValue('type="Struct"')
        for name, value in fields.items():
            xmp[f"{root}[1]/{name}"] = value
    image.writeMetadata()


def metadata(path):
    """Return all the metadata of a file, by key."""
    image = exiv2.ImageFactory.open(str(path))
    image.readMetadata()
    return {datum.key(): datum.toString()
            for data in (image.exifData(), image.iptcData(), image.xmpData())
            for datum in data}


def has(path, group):
    found = metadata(path)
    return {key: found.get(key) for key in group} == group


@pytest.fixture(params=FORMATS)
def photo(request, tmp_path):
    path = tmp_path / f"photo.{request.param}"
    Image.new("RGB", (40, 30), "red").save(path)
    return path


@pytest.fixture
def jpeg(tmp_path):
    path = tmp_path / "photo.jpg"
    Image.new("RGB", (40, 30), "red").save(path)
    return path


def near(position):
    return pytest.approx(position, abs=1e-7)


def test_writing_a_first_position(photo):
    write(photo, OTHER)
    MetadataManager.write_gps(str(photo), *HOME)
    assert MetadataManager.read_gps(str(photo)) == near(HOME)
    found = metadata(photo)
    assert found["Exif.GPSInfo.GPSVersionID"] == "2 3 0 0"
    assert found["Exif.GPSInfo.GPSMapDatum"] == "WGS-84"
    # The copy in XMP is not created.
    assert not [key for key in found if key.startswith("Xmp.exif.GPS")]
    assert has(photo, OTHER)


def test_moving_to_another_place_forgets_the_old_one(photo):
    write(photo, OTHER, COORDINATES, MOMENT, DIRECTION, ABOUT_THE_PLACE, XMP_COPY,
          {"Exif.GPSInfo.GPSVersionID": "2 2 0 0"})
    MetadataManager.write_gps(str(photo), *FAR)
    assert MetadataManager.read_gps(str(photo)) == near(FAR)
    found = metadata(photo)
    assert not set(found) & set(ABOUT_THE_PLACE)
    assert "Xmp.exif.GPSAltitude" not in found
    assert found["Xmp.exif.GPSLatitude"] == "33,30.000000S"
    assert found["Xmp.exif.GPSLongitude"] == "151,15.000000E"
    assert found["Xmp.exif.GPSTimeStamp"] == XMP_COPY["Xmp.exif.GPSTimeStamp"]
    assert found["Exif.GPSInfo.GPSVersionID"] == "2 2 0 0"
    assert has(photo, OTHER | MOMENT | DIRECTION)


def test_a_small_correction_keeps_the_rest(photo):
    write(photo, OTHER, COORDINATES, MOMENT, DIRECTION, ABOUT_THE_PLACE, XMP_COPY)
    MetadataManager.write_gps(str(photo), *NEAR)
    assert MetadataManager.read_gps(str(photo)) == near(NEAR)
    assert has(photo, OTHER | MOMENT | DIRECTION | ABOUT_THE_PLACE)
    found = metadata(photo)
    assert found["Xmp.exif.GPSLatitude"] == "48,15.024000N"
    assert found["Xmp.exif.GPSAltitude"] == "120/1"


def test_data_without_coordinates_is_of_an_unknown_place(jpeg):
    write(jpeg, ABOUT_THE_PLACE, MOMENT)
    MetadataManager.write_gps(str(jpeg), *HOME)
    assert not set(metadata(jpeg)) & set(ABOUT_THE_PLACE)
    assert has(jpeg, MOMENT)


def test_the_references_in_xmp_follow_the_coordinates(jpeg):
    write(jpeg, COORDINATES, XMP_COPY, {
        "Xmp.exif.GPSLatitudeRef": "North", "Xmp.exif.GPSLongitudeRef": "West"})
    MetadataManager.write_gps(str(jpeg), *FAR)
    found = metadata(jpeg)
    assert found["Xmp.exif.GPSLatitudeRef"] == "S"
    assert found["Xmp.exif.GPSLongitudeRef"] == "E"


def test_moving_removes_the_coordinates_of_the_iptc_location(jpeg):
    place = {"exif:GPSLatitude": "48,15.0N", "exif:GPSLongitude": "2,30.0W"}
    write(jpeg, COORDINATES, location={
        CREATED: place | {"iptcExt:City": "Springfield"}, SHOWN: place})
    MetadataManager.write_gps(str(jpeg), *FAR)
    found = metadata(jpeg)
    assert f"{CREATED}[1]/exif:GPSLatitude" not in found
    assert found[f"{CREATED}[1]/iptcExt:City"] == "Springfield"
    # The place shown is not that of the camera.
    assert found[f"{SHOWN}[1]/exif:GPSLatitude"] == "48,15.0N"


def test_clearing_leaves_no_trace_of_the_position(photo):
    exiv2.XmpProperties.registerNs("http://www.dji.com/drone-dji/1.0/", "drone-dji")
    place = {"exif:GPSLatitude": "48,15.0N", "exif:GPSLongitude": "2,30.0W"}
    write(photo, OTHER, COORDINATES, MOMENT, DIRECTION, ABOUT_THE_PLACE, XMP_COPY,
          XMP_PLACE, {
              "Xmp.drone-dji.GpsLatitude": "+48.25",
              "Xmp.drone-dji.GpsLongtitude": "-2.5",
              "Xmp.drone-dji.Latitude": "48.25",
              "Xmp.drone-dji.GimbalYawDegree": "+12.5"},
          location={CREATED: place, SHOWN: place | {"iptcExt:City": "Springfield"}})
    before = metadata(photo)
    MetadataManager.clear_gps(str(photo))
    assert MetadataManager.read_gps(str(photo)) is None
    found = metadata(photo)
    assert not [key for key in found
                if "gps" in key.lower() or "latitude" in key.lower()]
    assert has(photo, OTHER | XMP_PLACE)
    assert found["Xmp.drone-dji.GimbalYawDegree"] == "+12.5"
    # An empty list is not left behind, and the names are kept.
    assert not [key for key in found if key.startswith(CREATED)]
    assert found[f"{SHOWN}[1]/iptcExt:City"] == "Springfield"
    gone = {key for key in before if key not in found}
    assert all("gps" in key.lower() or "latitude" in key.lower()
               or key.startswith(CREATED) for key in gone), gone


@pytest.mark.skipif(shutil.which("exiftool") is None, reason="exiftool not installed")
def test_another_program_finds_no_position_after_clearing(photo):
    write(photo, OTHER, COORDINATES, MOMENT, DIRECTION, ABOUT_THE_PLACE, XMP_COPY)

    def seen():
        output = subprocess.run(
            ["exiftool", "-json", "-a", "-G1", str(photo)], check=True,
            capture_output=True, text=True).stdout
        return [key for key in json.loads(output)[0]
                if "gps" in key.lower() or "warning" in key.lower()]
    assert seen()
    MetadataManager.clear_gps(str(photo))
    assert seen() == []


def test_the_place_names_are_removed_only_when_asked(jpeg):
    write(jpeg, OTHER, COORDINATES, IPTC_PLACE, XMP_PLACE,
          {"Iptc.Application2.Headline": "A day out"},
          location={SHOWN: {"iptcExt:City": "Shelbyville"}})
    names = ["Springfield", "Exampleland", "Main Square", "Shelbyville"]
    assert MetadataManager.read_place_names(str(jpeg)) == names
    MetadataManager.clear_gps(str(jpeg))
    assert MetadataManager.read_place_names(str(jpeg)) == names
    MetadataManager.clear_gps(str(jpeg), place_names=True)
    assert MetadataManager.read_place_names(str(jpeg)) == []
    found = metadata(jpeg)
    assert not set(found) & set(IPTC_PLACE | XMP_PLACE)
    assert not [key for key in found if key.startswith(SHOWN)]
    assert has(jpeg, OTHER | {"Iptc.Application2.Headline": "A day out"})


def test_a_country_code_alone_is_a_place_name(jpeg):
    write(jpeg, {"Iptc.Application2.CountryCode": "EXL"})
    assert MetadataManager.read_place_names(str(jpeg)) == ["EXL"]


def test_a_code_in_the_iptc_location_is_a_place_name(jpeg):
    write(jpeg, location={CREATED: {
        "iptcExt:CountryCode": "EXL", "exif:GPSLatitude": "48,15.0N"}})
    assert MetadataManager.read_place_names(str(jpeg)) == ["EXL"]


def test_the_location_name_is_shown_without_its_language(jpeg):
    write(jpeg, location={CREATED: {
        "iptcExt:LocationName": exiv2.LangAltValue(
            'lang="x-default" Main Square, lang="es" Plaza Mayor')}})
    assert MetadataManager.read_place_names(str(jpeg)) == ["Main Square"]


def test_place_names_in_an_old_encoding_are_found(jpeg):
    image = exiv2.ImageFactory.open(str(jpeg))
    image.readMetadata()
    image.iptcData()["Iptc.Application2.City"] = exiv2.DataValue(
        "Málaga".encode("latin-1"), exiv2.ByteOrder.invalidByteOrder, exiv2.TypeId.string)
    image.writeMetadata()
    assert len(MetadataManager.read_place_names(str(jpeg))) == 1


def test_the_place_noted_by_a_samsung_camera_is_removed(jpeg):
    city = b"Exampleland\0\0\0STATE\0\0\0\0SPRINGFIELD\0\0\0\0"
    notes = {"LocalLocationName": city, "LocationName": b"SPRINGFIELD\0\0\0",
             "0x0032": b"MAIN SQUARE\0\0", "0x0034": "MAIN SQUARE".encode("utf-16-le"),
             "0x0036": b"Exampleland//STATE//SPRINGFIELD\0"}
    image = exiv2.ImageFactory.open(str(jpeg))
    image.readMetadata()
    exif = image.exifData()
    exif["Exif.Image.Make"] = "SAMSUNG"
    exif["Exif.Samsung2.0x0002"] = exiv2.ULongValue(8192)
    for name, content in notes.items():
        exif[f"Exif.Samsung2.{name}"] = exiv2.DataValue(
            content, exiv2.ByteOrder.invalidByteOrder,
            exiv2.TypeId.undefined if name == "0x0034" else exiv2.TypeId.asciiString)
    image.writeMetadata()
    write(jpeg, COORDINATES)

    names = ["MAIN SQUARE", "SPRINGFIELD", "STATE", "Exampleland"]
    assert MetadataManager.read_place_names(str(jpeg)) == names
    MetadataManager.clear_gps(str(jpeg))
    assert MetadataManager.read_place_names(str(jpeg)) == names
    MetadataManager.clear_gps(str(jpeg), place_names=True)
    assert MetadataManager.read_place_names(str(jpeg)) == []
    content = jpeg.read_bytes()
    for name in ("MAIN SQUARE", "SPRINGFIELD", "STATE", "Exampleland"):
        assert name.encode() not in content
        assert name.encode("utf-16-le") not in content
    found = metadata(jpeg)
    assert found["Exif.Samsung2.0x0002"] == "8192"
    assert found["Exif.Image.Make"] == "SAMSUNG"
    assert {f"Exif.Samsung2.{name}" for name in notes} <= set(found)


def test_a_position_only_in_xmp_is_read_and_moved(jpeg):
    write(jpeg, XMP_COPY)
    assert MetadataManager.read_gps(str(jpeg)) == near(HOME)
    assert MetadataManager.read_gps_and_datetime(str(jpeg))[0] == near(HOME)
    MetadataManager.write_gps(str(jpeg), *FAR)
    found = metadata(jpeg)
    assert found["Exif.GPSInfo.GPSLatitude"] == "33/1 30/1 0/10000"
    assert found["Xmp.exif.GPSLatitude"] == "33,30.000000S"
    MetadataManager.clear_gps(str(jpeg))
    assert MetadataManager.read_gps(str(jpeg)) is None


@pytest.mark.parametrize("text, reference, expected", [
    ("48,15.5N", None, 48 + 15.5 / 60),
    ("48,15,30S", None, -(48 + 15 / 60 + 30 / 3600)),
    ("48.5", "South", -48.5),
    ("48,15.5", None, None),
    ("north", None, None),
    (None, None, None),
])
def test_xmp_coordinates(text, reference, expected):
    found = gpsmetadata._xmp_degrees(text, reference, "S")
    assert found == (expected if expected is None else pytest.approx(expected))


@pytest.mark.parametrize("text, reference, expected", [
    ("48/1 15/1 30/1", "N", 48 + 15 / 60 + 30 / 3600),
    ("48/1 155/10 0/1", "S", -(48 + 15.5 / 60)),
    ("48/1 15/1 0/0", "N", 48.25),
    ("48 15 30", None, 48 + 15 / 60 + 30 / 3600),
    ("0/0 0/0 0/0", "N", None),
    ("48/1 15/1", "N", None),
    ("a b c", "N", None),
    (None, None, None),
])
def test_exif_coordinates(text, reference, expected):
    found = gpsmetadata._exif_degrees(text, reference, "S")
    assert found == (expected if expected is None else pytest.approx(expected))


def test_coordinates_out_of_the_earth_are_not_read(jpeg):
    write(jpeg, COORDINATES, {"Exif.GPSInfo.GPSLatitude": "148/1 15/1 0/1"})
    assert MetadataManager.read_gps(str(jpeg)) is None
    write(jpeg, XMP_COPY)
    assert MetadataManager.read_gps(str(jpeg)) == near(HOME)


@pytest.mark.parametrize("longitude, expected", [
    (190, -170), (-190, 170), (360, 0), (545.5, -174.5), (180, 180), (-180, -180)])
def test_the_longitude_is_kept_in_range(longitude, expected):
    assert gpsmetadata.normalize_position(10, longitude) == (10, pytest.approx(expected))


@pytest.mark.parametrize("position", [
    (91, 0), (-90.1, 0), (math.nan, 0), (0, math.nan), (0, math.inf)])
def test_a_wrong_position_does_not_touch_the_photo(jpeg, position):
    write(jpeg, COORDINATES)
    content = jpeg.read_bytes()
    with pytest.raises(ValueError):
        MetadataManager.write_gps(str(jpeg), *position)
    assert jpeg.read_bytes() == content


@pytest.mark.parametrize("degrees", [
    0, 1e-9, 12 + 59.99999999 / 60, 12 + 34 / 60 + 59.999999 / 3600, 89.9999999999, 180])
def test_a_coordinate_never_has_sixty_seconds(degrees):
    parts = gpsmetadata._exif_coordinate(degrees)
    values = [int(n) / int(d) for n, d in (part.split("/") for part in parts.split())]
    assert values[1] < 60 and values[2] < 60
    assert gpsmetadata._exif_degrees(parts, "N", "S") == near(degrees)
    text = gpsmetadata._xmp_coordinate(degrees, "N")
    assert float(text[:-1].split(",")[1]) < 60
    assert gpsmetadata._xmp_degrees(text, None, "S") == near(degrees)


def test_the_distance_between_two_places():
    assert gpsmetadata._distance(HOME, HOME) == 0
    assert 40 < gpsmetadata._distance(HOME, NEAR) < 70
    # One degree of latitude, and both sides of the 180th meridian.
    assert gpsmetadata._distance((0, 0), (1, 0)) == pytest.approx(111195, rel=1e-3)
    assert gpsmetadata._distance((0, 179.9999), (0, -179.9999)) < 30
