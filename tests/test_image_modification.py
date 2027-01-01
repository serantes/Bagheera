import io
import os
import shutil
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image, ImageOps
from PySide6.QtWidgets import QApplication

from bagheeraview.core import app, constants, duplicatecache, filerewrites
from bagheeraview.core.xmpmanager import XmpManager


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp, monkeypatch):
    warnings = []
    monkeypatch.setattr(
        app.QMessageBox, "warning",
        lambda _parent, _title, message: warnings.append(message))
    window = SimpleNamespace(
        path=None, warnings=warnings, cache=Mock(),
        _path_to_model_index={}, _mark_path_as_app_modified=Mock())
    window.get_current_selected_path = lambda: window.path
    window._can_modify_image = lambda path: app.MainWindow._can_modify_image(
        window, path)
    window._modify_image_safely = lambda path, transform, orientations: (
        app.MainWindow._modify_image_safely(window, path, transform, orientations))
    return window


def _edit(window, action):
    if action == "rotate":
        app.MainWindow.rotate_current_image(window, 90)
    elif action == "rotate_left":
        app.MainWindow.rotate_current_image(window, -90)
    else:
        app.MainWindow.flip_current_image(window, horizontal=action == "horizontal")


@pytest.mark.parametrize("action", ["rotate", "rotate_left", "horizontal", "vertical"])
@pytest.mark.parametrize(
    "kind", ["nef", "unknown", "mismatched", "animated", "hardlink", "webp", "16bit"])
def test_unsupported_image_is_left_untouched(window, tmp_path, action, kind):
    extension = {"nef": ".NEF", "unknown": ".xyz", "mismatched": ".jpg",
                 "animated": ".png", "hardlink": ".png", "webp": ".webp",
                 "16bit": ".png"}[kind]
    path = tmp_path / f"image{extension}"
    image = Image.new("RGB", (20, 10), "red")
    if kind == "animated":
        image.save(path, format="PNG", save_all=True,
                   append_images=[Image.new("RGB", (20, 10), "blue")])
    elif kind == "16bit":
        Image.new("I;16", (20, 10), 1000).save(path)
    elif kind == "webp":
        image.save(path, format="WEBP")
    elif kind == "nef":
        image.save(path, format="TIFF")
    else:
        image.save(path, format="PNG")
    if kind == "hardlink":
        os.link(path, tmp_path / "linked.png")
    original = path.read_bytes()
    original_stat = path.stat()
    window.path = str(path)

    _edit(window, action)

    assert path.read_bytes() == original
    assert path.stat().st_mtime_ns == original_stat.st_mtime_ns
    assert len(window.warnings) == 1
    assert str(path) in window.warnings[0]
    window._mark_path_as_app_modified.assert_not_called()
    window.cache.invalidate_path.assert_not_called()
    assert list(tmp_path.glob(".bagheera-edit-*")) == []


@pytest.mark.parametrize("action", ["rotate", "horizontal", "vertical"])
def test_supported_png_is_transformed_without_losing_file_metadata(
        window, tmp_path, action):
    pytest.importorskip("exiv2")
    path = tmp_path / "image.png"
    image = Image.new("RGB", (20, 10), "red")
    image.paste("blue", (10, 0, 20, 10))
    image.save(path)
    os.chmod(path, 0o640)
    try:
        os.setxattr(path, "user.bagheera_test", b"test-tag")
    except OSError:
        pytest.skip("Filesystem does not support user extended attributes")
    before = path.stat()
    window.path = str(path)
    operations = {
        "rotate": Image.Transpose.ROTATE_270,
        "horizontal": Image.Transpose.FLIP_LEFT_RIGHT,
        "vertical": Image.Transpose.FLIP_TOP_BOTTOM,
    }

    _edit(window, action)

    assert not window.warnings
    with Image.open(path) as result:
        assert result.size == image.transpose(operations[action]).size
        assert result.convert("RGB").tobytes() == \
            image.transpose(operations[action]).tobytes()
    assert path.stat().st_mode & 0o777 == 0o640
    assert path.stat().st_mtime_ns == before.st_mtime_ns + app.TURNED_MTIME_STEP_NS
    assert os.getxattr(path, "user.bagheera_test") == b"test-tag"
    window.cache.invalidate_path.assert_called_once_with(str(path))
    assert list(tmp_path.glob(".bagheera-edit-*")) == []


@pytest.mark.parametrize("extension", ["bmp", "tiff"])
def test_other_supported_raster_formats_remain_readable(window, tmp_path, extension):
    pytest.importorskip("exiv2")
    path = tmp_path / f"image.{extension}"
    Image.new("RGB", (20, 10), "red").save(path)
    window.path = str(path)

    _edit(window, "rotate")

    assert not window.warnings
    with Image.open(path) as image:
        assert image.size == (10, 20)
        image.load()


def test_oriented_png_edit_uses_displayed_orientation(window, tmp_path):
    pytest.importorskip("exiv2")
    path = tmp_path / "image.png"
    original = Image.new("RGB", (20, 10), "red")
    original.paste("blue", (10, 0, 20, 10))
    exif = original.getexif()
    exif[274] = 6
    original.save(path, exif=exif)
    with Image.open(path) as image:
        expected = ImageOps.exif_transpose(image).transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    window.path = str(path)

    _edit(window, "horizontal")

    assert not window.warnings
    with Image.open(path) as image:
        actual = ImageOps.exif_transpose(image)
        assert actual.size == expected.size
        assert actual.tobytes() == expected.tobytes()


@pytest.mark.parametrize("action", ["rotate", "horizontal", "vertical"])
@pytest.mark.parametrize("orientation", [1, 2, 6, 8])
@pytest.mark.skipif(not shutil.which("exiftool"), reason="ExifTool is unavailable")
def test_supported_jpeg_uses_orientation_without_reencoding(
        window, tmp_path, action, orientation):
    path = tmp_path / "image.jpg"
    image = Image.new("RGB", (20, 10), "red")
    image.paste("blue", (10, 0, 20, 10))
    exif = image.getexif()
    exif[274] = orientation
    image.save(path, quality=100, exif=exif)
    with Image.open(path) as source:
        original = source.copy()
        displayed = ImageOps.exif_transpose(source)
    window.path = str(path)

    _edit(window, action)

    assert not window.warnings
    with Image.open(path) as result:
        assert result.tobytes() == original.tobytes()
        actual = ImageOps.exif_transpose(result)
        operation = {
            "rotate": Image.Transpose.ROTATE_270,
            "horizontal": Image.Transpose.FLIP_LEFT_RIGHT,
            "vertical": Image.Transpose.FLIP_TOP_BOTTOM,
        }[action]
        expected = displayed.transpose(operation)
        assert actual.size == expected.size
        assert actual.tobytes() == expected.tobytes()


@pytest.mark.parametrize("action", ["rotate", "horizontal"])
def test_failed_encoder_leaves_original_intact(window, tmp_path, monkeypatch, action):
    pytest.importorskip("exiv2")
    path = tmp_path / "image.png"
    Image.new("RGB", (20, 10), "red").save(path)
    original = path.read_bytes()
    window.path = str(path)

    def failed_save(_image, output):
        with open(output, "wb") as file:
            file.write(b"incomplete image")
        return False

    monkeypatch.setattr(app.QImage, "save", failed_save)
    _edit(window, action)

    assert path.read_bytes() == original
    assert len(window.warnings) == 1
    window._mark_path_as_app_modified.assert_not_called()
    window.cache.invalidate_path.assert_not_called()
    assert list(tmp_path.glob(".bagheera-edit-*")) == []


def test_unverified_encoder_output_is_not_committed(window, tmp_path, monkeypatch):
    pytest.importorskip("exiv2")
    path = tmp_path / "image.png"
    Image.new("RGB", (20, 10), "red").save(path)
    original = path.read_bytes()
    window.path = str(path)
    save = app.QImage.save

    def wrong_save(image, output):
        wrong = image.copy()
        wrong.fill(0xFF0000FF)
        return save(wrong, output)

    monkeypatch.setattr(app.QImage, "save", wrong_save)
    _edit(window, "horizontal")

    assert path.read_bytes() == original
    assert len(window.warnings) == 1
    window._mark_path_as_app_modified.assert_not_called()
    assert list(tmp_path.glob(".bagheera-edit-*")) == []


def test_missing_exiv2_blocks_png_edit(window, tmp_path, monkeypatch):
    path = tmp_path / "image.png"
    Image.new("RGB", (20, 10), "red").save(path)
    original = path.read_bytes()
    window.path = str(path)
    monkeypatch.setitem(sys.modules, "exiv2", None)

    _edit(window, "rotate")

    assert path.read_bytes() == original
    assert len(window.warnings) == 1
    window._mark_path_as_app_modified.assert_not_called()


@pytest.mark.parametrize("action", ["rotate", "horizontal"])
def test_missing_exiftool_blocks_jpeg_edit(window, tmp_path, monkeypatch, action):
    path = tmp_path / "image.jpg"
    Image.new("RGB", (20, 10), "red").save(path)
    original = path.read_bytes()
    window.path = str(path)
    monkeypatch.setattr(app.shutil, "which", lambda _name: None)

    _edit(window, action)

    assert path.read_bytes() == original
    assert len(window.warnings) == 1
    window._mark_path_as_app_modified.assert_not_called()
    assert list(tmp_path.glob(".bagheera-edit-*")) == []


@pytest.mark.skipif(not shutil.which("exiftool"), reason="ExifTool is unavailable")
def test_failed_exiftool_cannot_damage_original(window, tmp_path, monkeypatch):
    path = tmp_path / "image.jpg"
    Image.new("RGB", (20, 10), "red").save(path)
    original = path.read_bytes()
    window.path = str(path)

    def failing_exiftool(command, **_kwargs):
        if "-s3" in command:
            return SimpleNamespace(stdout="1\n-\n")
        with open(command[-1], "wb") as file:
            file.write(b"incomplete image")
        raise app.subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(app.subprocess, "run", failing_exiftool)
    _edit(window, "rotate")

    assert path.read_bytes() == original
    assert len(window.warnings) == 1
    window._mark_path_as_app_modified.assert_not_called()
    assert list(tmp_path.glob(".bagheera-edit-*")) == []


def test_symlink_still_points_to_transformed_image(window, tmp_path):
    pytest.importorskip("exiv2")
    path = tmp_path / "image.png"
    link = tmp_path / "link.png"
    Image.new("RGB", (20, 10), "red").save(path)
    link.symlink_to(path.name)
    window.path = str(link)

    _edit(window, "rotate")

    assert not window.warnings
    assert link.is_symlink()
    with Image.open(path) as image:
        assert image.size == (10, 20)


@pytest.mark.parametrize("extension", ["jpg", "png"])
@pytest.mark.parametrize("action, expected", [
    ("rotate", (.7, .2, .2, .1)), ("rotate_left", (.3, .8, .2, .1)),
    ("horizontal", (.8, .3, .1, .2)), ("vertical", (.2, .7, .1, .2))])
def test_regions_follow_the_image(window, tmp_path, extension, action, expected):
    """They stayed where they were: the faces got the names of other places."""
    pytest.importorskip("exiv2")
    if extension == "jpg" and not shutil.which("exiftool"):
        pytest.skip("exiftool is not installed")
    path = str(tmp_path / f"image.{extension}")
    Image.new("RGB", (20, 10), "red").save(path)
    XmpManager.save_regions(path, [
        {"name": "Ana", "type": "Face", "x": .2, "y": .3, "w": .1, "h": .2}])
    before = os.stat(path)
    window.path = path
    _edit(window, action)
    assert not window.warnings
    region, = XmpManager.load_regions(path)
    assert region["name"] == "Ana"
    assert [region[key] for key in "xywh"] == pytest.approx(expected)
    assert os.stat(path).st_mtime_ns == before.st_mtime_ns + app.TURNED_MTIME_STEP_NS


def _write(path, exif=(), xmp=(), thumbnail=False):
    """Write metadata in a new image, each (key, value) with its usual type."""
    import exiv2
    image = exiv2.ImageFactory.open(path)
    image.readMetadata()
    if thumbnail:
        data = io.BytesIO()
        Image.new("RGB", (8, 4), "red").save(data, "JPEG")
        exiv2.ExifThumb(image.exifData()).setJpegThumbnail(data.getvalue())
    for container, values in ((image.exifData(), exif), (image.xmpData(), xmp)):
        for key, value in dict(values).items():
            container[key] = str(value)
    image.writeMetadata()


def _read(path):
    """Return the EXIF and XMP metadata as texts."""
    import exiv2
    image = exiv2.ImageFactory.open(path)
    image.readMetadata()
    return {datum.key(): datum.toString()
            for container in (image.exifData(), image.xmpData())
            for datum in container}


@pytest.mark.skipif(not shutil.which("exiftool"), reason="ExifTool is unavailable")
def test_other_programs_can_see_that_a_photo_was_turned(window, tmp_path):
    """Only the orientation changes, which takes the same space."""
    pytest.importorskip("exiv2")
    path = str(tmp_path / "image.jpg")
    Image.new("RGB", (20, 10), "red").save(path)
    _write(path, {"Exif.Image.Orientation": 6})
    os.utime(path, ns=(1_700_000_000_123_456_789, 1_600_000_000_987_654_321))
    window.path = path
    before = os.stat(path)
    for turns in range(1, 5):
        _edit(window, "rotate")
        after = os.stat(path)
        assert after.st_size == before.st_size
        assert after.st_mtime_ns == before.st_mtime_ns + turns * 2_000_000_000
    assert not window.warnings


@pytest.mark.skipif(not shutil.which("exiftool"), reason="ExifTool is unavailable")
@pytest.mark.parametrize("before, after", [
    ((6, 6, 6), ("3", "3", "3")),
    # They did not agree: the image was shown with the one of EXIF.
    ((1, 8, 6), ("6", "6", "3")),
    # It could not be turned.
    ((None, 6, None), ("6", "6", None)),
    # Without one, Qt shows the image with that of the thumbnail.
    ((None, None, 6), ("3", None, "3")),
    ((6, None, 1), ("3", None, "6")),
    ((None, None, None), ("6", None, None)),
])
def test_every_orientation_of_a_jpeg_changes(window, tmp_path, before, after):
    """Those of EXIF, XMP and the thumbnail."""
    pytest.importorskip("exiv2")
    path = str(tmp_path / "image.jpg")
    Image.new("RGB", (20, 10), "red").save(path)
    exif, xmp, thumbnail = before
    _write(path, {key: value for key, value in (
        ("Exif.Image.Orientation", exif), ("Exif.Thumbnail.Orientation", thumbnail))
        if value}, {"Xmp.tiff.ImageWidth": 20} | (
            {"Xmp.tiff.Orientation": xmp} if xmp else {}), thumbnail=bool(thumbnail))
    window.path = path
    _edit(window, "rotate")
    assert not window.warnings
    metadata = _read(path)
    assert tuple(metadata.get(key) for key in (
        "Exif.Image.Orientation", "Xmp.tiff.Orientation",
        "Exif.Thumbnail.Orientation")) == after
    # The pixels stored are the same.
    assert metadata["Xmp.tiff.ImageWidth"] == "20"
    assert ("Exif.Thumbnail.JPEGInterchangeFormat" in metadata) == bool(thumbnail)


@pytest.mark.parametrize("extension", ["png", "tiff"])
@pytest.mark.parametrize("action", ["rotate", "horizontal"])
@pytest.mark.parametrize("in_exif, in_xmp", [(6, 6), (None, 6), (6, None)])
def test_an_image_encoded_again_is_not_turned_twice(
        window, tmp_path, extension, action, in_exif, in_xmp):
    """Its pixels are turned: the orientation it had is no longer true."""
    pytest.importorskip("exiv2")
    path = str(tmp_path / f"image.{extension}")
    Image.new("RGB", (20, 10), "red").save(path)
    exif = {"Exif.Photo.PixelXDimension": 20, "Exif.Photo.PixelYDimension": 10,
            "Exif.Image.Artist": "Ana"}
    xmp = {"Xmp.tiff.ImageWidth": 20, "Xmp.tiff.ImageLength": 10,
           "Xmp.exif.PixelXDimension": 20, "Xmp.exif.PixelYDimension": 10,
           "Xmp.dc.source": "book"}
    if in_exif:
        exif["Exif.Image.Orientation"] = in_exif
    if in_xmp:
        xmp["Xmp.tiff.Orientation"] = in_xmp
    _write(path, exif, xmp, thumbnail=extension == "png")
    window.path = path
    _edit(window, action)
    assert not window.warnings

    metadata = _read(path)
    with Image.open(path) as image:
        # What Pillow and Qt show is what is stored.
        assert ImageOps.exif_transpose(image).size == image.size
        width, height = map(str, image.size)
    assert metadata.get("Exif.Image.Orientation", "1") == "1"
    assert metadata.get("Xmp.tiff.Orientation") == ("1" if in_xmp else None)
    for key, value in {
            "Exif.Photo.PixelXDimension": width, "Exif.Photo.PixelYDimension": height,
            "Xmp.tiff.ImageWidth": width, "Xmp.tiff.ImageLength": height,
            "Xmp.exif.PixelXDimension": width, "Xmp.exif.PixelYDimension": height,
            "Exif.Image.Artist": "Ana", "Xmp.dc.source": "book"}.items():
        assert metadata[key] == value, key
    assert not any(key.startswith("Exif.Thumbnail.") for key in metadata)


@pytest.mark.parametrize("extension", ["jpg", "png"])
@pytest.mark.parametrize("is_open", [True, False])
def test_turning_a_photo_keeps_its_ignored_pairs(
        window, tmp_path, monkeypatch, extension, is_open):
    pytest.importorskip("exiv2")
    if extension == "jpg" and not shutil.which("exiftool"):
        pytest.skip("exiftool is not installed")
    for module in (constants, duplicatecache):
        monkeypatch.setattr(
            module, "DUPLICATE_CACHE_PATH", str(tmp_path / "duplicates"))
    monkeypatch.setattr(filerewrites, "_duplicate_cache", None)
    paths = [str(tmp_path / f"{name}.{extension}") for name in ("one", "two", "three")]
    for path in paths:
        Image.new("RGB", (20, 10), "red").save(path)
    cache = duplicatecache.DuplicateCache()
    try:
        cache.mark_as_exception(paths[0], paths[1], True, 100)
        cache.mark_as_exception(paths[1], paths[2], True, 100)
        if not is_open:
            cache.lmdb_close()
        for path, action in ((paths[1], "rotate"), (paths[0], "horizontal"),
                             (paths[1], "rotate_left")):
            window.path = path
            _edit(window, action)
        assert not window.warnings
        if not is_open:
            cache = duplicatecache.DuplicateCache()
        assert cache.is_exception(paths[0], paths[1])
        assert cache.is_exception(paths[1], paths[2])
        os.chmod(paths[1], 0o600)  # As a tag: the contents are compared.
        assert cache.is_exception(paths[0], paths[1])
        # Another image with the same name is not the one ignored.
        Image.new("RGB", (30, 10), "blue").save(paths[1])
        assert not cache.is_exception(paths[0], paths[1])
    finally:
        cache.lmdb_close()


@pytest.mark.skipif(not shutil.which("exiftool"), reason="ExifTool is unavailable")
def test_the_bodies_are_not_repeated(window, tmp_path):
    """ExifTool writes the XMP data again, with other prefixes."""
    pytest.importorskip("exiv2")
    path = str(tmp_path / "image.jpg")
    Image.new("RGB", (20, 10), "red").save(path)
    _write(path, xmp={"Xmp.tiff.Orientation": 1})
    XmpManager.save_regions(path, [
        {"name": "Eva", "type": "Body", "x": .2, "y": .3, "w": .1, "h": .2}])
    window.path = path
    for _turn in range(2):
        _edit(window, "rotate")
    assert not window.warnings
    region, = XmpManager.load_regions(path)
    assert (region["name"], region["type"]) == ("Eva", "Body")
    assert [region[key] for key in "xywh"] == pytest.approx([.8, .7, .1, .2])


def _stored_boxes(path):
    import exiv2
    image = exiv2.ImageFactory.open(path)
    image.readMetadata()
    xmp = {datum.key(): datum.toString() for datum in image.xmpData()}
    return [float(xmp["Xmp.mwg-rs.Regions/mwg-rs:RegionList[1]/mwg-rs:Area/"
                      f"stArea:{side}"]) for side in "xywh"]


@pytest.mark.parametrize("action", [
    "rotate", "rotate_left", "horizontal", "vertical"])
@pytest.mark.parametrize("orientation", [1, 6])
def test_changing_the_orientation_does_not_move_the_stored_regions(
        window, tmp_path, action, orientation):
    """The pixels of the JPEG stay, and the other programs turn the regions."""
    pytest.importorskip("exiv2")
    if not shutil.which("exiftool"):
        pytest.skip("exiftool is not installed")
    path = str(tmp_path / "image.jpg")
    exif = Image.Exif()
    exif[274] = orientation
    Image.new("RGB", (20, 10), "red").save(path, exif=exif)
    XmpManager.save_regions(path, [
        {"name": "Ana", "type": "Face", "x": .2, "y": .3, "w": .1, "h": .2}])
    before = _stored_boxes(path)
    window.path = path
    _edit(window, action)
    assert not window.warnings
    assert _stored_boxes(path) == pytest.approx(before)


def test_regions_of_a_png_with_orientation_follow_it(window, tmp_path):
    """The viewer shows it without its orientation, which the edit applies."""
    pytest.importorskip("exiv2")
    path = str(tmp_path / "image.png")
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (20, 10), "red").save(path, exif=exif)
    XmpManager.save_regions(path, [
        {"name": "Ana", "type": "Face", "x": .2, "y": .3, "w": .1, "h": .2}])
    window.path = path
    _edit(window, "rotate")
    assert not window.warnings
    with Image.open(path) as image:
        assert image.size == (20, 10)
    region, = XmpManager.load_regions(path)
    # Turned 90 degrees by its orientation and another 90 by the edit.
    assert [region[key] for key in "xywh"] == pytest.approx([.8, .7, .1, .2])


@pytest.mark.parametrize("shown_tier, requested", [(128, False), (512, True)])
def test_the_thumbnail_of_the_size_shown_is_made_again(
        window, tmp_path, shown_tier, requested):
    """Only the smallest one is made at once."""
    window.path = str(tmp_path / "image.png")
    Image.new("RGB", (40, 20), "red").save(window.path)
    window.current_thumb_size = 300
    window._get_tier_for_size = {300: shown_tier}.get
    window._queue_thumbnail_refresh = Mock()

    _edit(window, "rotate")

    assert not window.warnings
    assert window.cache.set_thumbnail.call_args.args[3] == 128
    assert window._queue_thumbnail_refresh.call_args_list == (
        [((window.path,),)] if requested else [])
