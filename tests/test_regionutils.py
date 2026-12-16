"""Pure helpers of the region browser: geometry keys, names and trees."""
import pytest
from PySide6.QtGui import QImage, QTransform

from bagheeraview.core.regionutils import (
    FileRegions, RegionSelection, clamp_region_geometry, file_cache_key,
    normalize_region_type, region_geom_key, region_tag_tree,
    region_type_for_tag, regions_from_dicts, regions_from_json,
    regions_to_json, resolve_region_tag, transform_region)

CONFIG = {"person_tags": "Person", "pet_tags": "Pets", "body_tags": "",
          "object_tags": "", "landmark_tags": ""}


def test_normalize_region_type():
    assert normalize_region_type(None) == "Face"
    assert normalize_region_type("") == "Face"
    assert normalize_region_type("pet") == "Pet"
    assert normalize_region_type("LANDMARK") == "Landmark"
    assert normalize_region_type("BarCode") == "BarCode"


def test_clamp_region_geometry():
    assert clamp_region_geometry(0.5, 0.5, 0.2, 0.2) == (0.5, 0.5, 0.2, 0.2)
    # Boxes are moved inside the image and their size limited to 1.
    assert clamp_region_geometry(0.05, 0.99, 0.2, 2.0) == (0.1, 0.5, 0.2, 1.0)
    assert clamp_region_geometry(0.5, 0.5, 0.0, 0.2) is None
    assert clamp_region_geometry(float("nan"), 0.5, 0.1, 0.1) is None
    assert clamp_region_geometry("x", 0.5, 0.1, 0.1) is None


def test_geometry_key_is_stable_against_text_rounding():
    key = region_geom_key(0.25, 0.5, 0.1, 0.2)
    assert key == region_geom_key(0.2500000001, 0.5, 0.1, 0.2)
    assert key != region_geom_key(0.2501, 0.5, 0.1, 0.2)
    assert len(key) == 16


def test_file_cache_key_matches_metadata_cache_format():
    assert file_cache_key(5, 1) == "5-0100000000000000"
    assert file_cache_key(5, b"\x01" + b"\0" * 7) == "5-0100000000000000"


def test_regions_from_dicts_validates_dedupes_and_keeps_indexes():
    regions = regions_from_dicts([
        {"name": "Ana", "type": "face", "x": 0.2, "y": 0.2, "w": 0.1, "h": 0.1},
        {"name": "Ana", "type": "Face", "x": 0.2, "y": 0.2, "w": 0.1, "h": 0.1},
        {"name": "Bad", "x": 0.5, "y": 0.5, "w": 0, "h": 0.1},
        {"x": 0.7, "y": 0.7, "w": 0.1, "h": 0.1},
    ])
    assert [(r.index, r.type, r.name) for r in regions] == [
        (0, "Face", "Ana"), (3, "Face", "")]


def test_regions_json_round_trip():
    regions = regions_from_dicts([
        {"name": "Rex", "type": "Pet", "x": 0.3, "y": 0.4, "w": 0.2, "h": 0.1}])
    assert regions_from_json(regions_to_json(regions)) == regions


def test_resolve_region_tag_prefers_the_roots_of_the_type():
    tags = ["Friends/Joe", "Person/Family/Joe", "Place/Home"]
    assert resolve_region_tag("Joe", "Face", tags, CONFIG) == \
        "Person/Family/Joe"
    # Without a tag below the roots, any matching tag is used.
    assert resolve_region_tag("Joe", "Pet", tags, CONFIG) == "Friends/Joe"
    assert resolve_region_tag("Ann", "Face", tags, CONFIG) is None
    assert resolve_region_tag("", "Face", tags, CONFIG) is None
    assert resolve_region_tag("Person/Family/Joe", "Face", tags, CONFIG) == \
        "Person/Family/Joe"


def test_region_type_for_tag():
    assert region_type_for_tag("Person/Joe", CONFIG) == "Face"
    assert region_type_for_tag("Person", CONFIG) == "Face"
    assert region_type_for_tag("Pets/Rex", CONFIG) == "Pet"
    assert region_type_for_tag("Places/Home", CONFIG) is None
    assert region_type_for_tag("PersonX/Joe", CONFIG) is None


def test_region_selection_matches():
    tag = RegionSelection("Face", "Person/Family")
    assert tag.matches("Face", "Person/Family")
    assert tag.matches("Face", "Person/Family/Joe")
    assert not tag.matches("Face", "Person/Familyless")
    assert not tag.matches("Pet", "Person/Family/Joe")
    assert not tag.matches("Face", None)
    whole_type = RegionSelection("Face")
    assert whole_type.matches("Face", None)
    assert whole_type.matches("Face", "Other/Tag")
    unnamed = RegionSelection("Face", unnamed=True)
    assert unnamed.matches("Face", None)
    assert not unnamed.matches("Face", "Person/Joe")


def test_region_tag_tree_counts_types_tags_and_unnamed(monkeypatch):
    from bagheeraview.core import regionutils
    monkeypatch.setattr(
        regionutils, "get_region_roots",
        lambda key, config=None: {"person_tags": ["Person"],
                                  "pet_tags": ["Pets"]}.get(key, []))
    files = {
        "/a.jpg": FileRegions("/a.jpg", 1, 1, 0.0, regions_from_dicts([
            {"name": "Joe", "type": "Face", "x": 0.2, "y": 0.2, "w": 0.1, "h": 0.1},
            {"name": "", "type": "Face", "x": 0.6, "y": 0.6, "w": 0.1, "h": 0.1},
            {"name": "Rex", "type": "Pet", "x": 0.8, "y": 0.8, "w": 0.1, "h": 0.1},
        ])),
        "/b.jpg": FileRegions("/b.jpg", 1, 2, 0.0, regions_from_dicts([
            {"name": "Ann", "type": "Face", "x": 0.2, "y": 0.2, "w": 0.1, "h": 0.1},
        ])),
    }
    items = [("/a.jpg", ["Person/Family/Joe", "Pets/Rex"]),
             ("/b.jpg", ["Person/Ann"]),
             ("/c.jpg", ["Person/Zoe"])]
    tree = region_tag_tree(items, files.get)
    assert tree["Face"] == {"total": 3, "unnamed": 1, "tags": {
        "Person": 2, "Person/Family": 1, "Person/Family/Joe": 1,
        "Person/Ann": 1}}
    assert tree["Pet"] == {"total": 1, "unnamed": 0,
                           "tags": {"Pets": 1, "Pets/Rex": 1}}


def test_oriented_pil_image_applies_the_exif_orientation(tmp_path):
    from PIL import Image
    from bagheeraview.core.regionutils import oriented_pil_image
    stored = Image.new("RGB", (40, 80), (255, 0, 0))
    stored.paste((0, 0, 255), (0, 40, 40, 80))
    for orientation, size, left_color in ((1, (40, 80), None),
                                          (6, (80, 40), "blue"),
                                          (8, (80, 40), "red")):
        exif = Image.Exif()
        exif[274] = orientation
        path = tmp_path / f"o{orientation}.jpg"
        stored.save(path, quality=95, exif=exif.tobytes())
        with Image.open(path) as image:
            oriented = oriented_pil_image(image)
            assert oriented.size == size
            if left_color is None:
                assert oriented is image  # Nothing to apply: no copy.
                continue
            red, _green, blue = oriented.convert("RGB").getpixel((10, 20))
            assert (blue > 200) == (left_color == "blue")
            assert (red > 200) == (left_color == "red")


def test_region_tag_tree_cache_resolves_only_changed_files(monkeypatch):
    from bagheeraview.core import regionutils
    regions = {
        "/a.jpg": FileRegions("/a.jpg", 1, 1, 0.0, regions_from_dicts([
            {"name": "Joe", "type": "Face", "x": 0.2, "y": 0.5,
             "w": 0.1, "h": 0.1}])),
        "/b.jpg": FileRegions("/b.jpg", 1, 2, 0.0, regions_from_dicts([
            {"name": "Ann", "type": "Face", "x": 0.2, "y": 0.5,
             "w": 0.1, "h": 0.1}])),
    }
    calls = []
    original = regionutils.resolve_region_tag

    def counting(*args, **kwargs):
        calls.append(args[0])
        return original(*args, **kwargs)

    monkeypatch.setattr(regionutils, "resolve_region_tag", counting)
    cache = {}
    items = [("/a.jpg", ["Person/Joe"]), ("/b.jpg", ["Person/Ann"])]
    first = region_tag_tree(items, regions.get, CONFIG, cache=cache)
    assert sorted(calls) == ["Ann", "Joe"]
    calls.clear()
    assert region_tag_tree(items, regions.get, CONFIG, cache=cache) == first
    assert calls == []
    # Only the file whose tags changed is resolved again.
    items[1] = ("/b.jpg", ["Person/Anna"])
    tree = region_tag_tree(items, regions.get, CONFIG, cache=cache)
    assert calls == ["Ann"]
    assert tree["Face"]["unnamed"] == 1
    assert tree["Face"]["tags"] == {"Person": 1, "Person/Joe": 1}


@pytest.mark.parametrize("transform", [
    QTransform().rotate(90), QTransform().rotate(180), QTransform().rotate(-90),
    QTransform().scale(-1, 1), QTransform().scale(1, -1)],
    ids=["right", "half turn", "left", "mirror", "upside down"])
def test_transformed_region_follows_the_pixels(transform):
    """The region covers the same part of the image as before."""
    image = QImage(80, 40, QImage.Format_RGB32)
    image.fill(0)
    for x in range(8, 24):  # 16x8 pixels from (8, 28).
        for y in range(28, 36):
            image.setPixel(x, y, 0xffffff)
    region = {"name": "Ana", "type": "Face",
              "x": 16 / 80, "y": 32 / 40, "w": 16 / 80, "h": 8 / 40}

    result = image.transformed(transform)
    moved = transform_region(region, transform)
    width, height = result.width(), result.height()
    white = [(x, y) for x in range(width) for y in range(height)
             if result.pixel(x, y) & 0xffffff]
    left, top = min(white)
    right, bottom = max(white)
    assert (moved["name"], moved["type"]) == ("Ana", "Face")
    assert [(moved["x"] - moved["w"] / 2) * width,
            (moved["y"] - moved["h"] / 2) * height,
            (moved["x"] + moved["w"] / 2) * width,
            (moved["y"] + moved["h"] / 2) * height] == pytest.approx(
                [left, top, right + 1, bottom + 1])
