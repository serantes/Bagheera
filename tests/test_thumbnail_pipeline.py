"""Thumbnail encoding, decoding and PNG orientation off the GUI thread."""
import struct
import zlib
from io import BytesIO

import pytest
from PIL import Image, ImageFile, PngImagePlugin
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from bagheeraview.core import imagescanner


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def _png_chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + \
        struct.pack(">I", zlib.crc32(kind + data))


def _exif(orientation):
    exif = Image.Exif()
    exif[274] = orientation
    return exif.tobytes()


def _png(path, size=(64, 40), late_chunk=None, pnginfo=None, exif=None):
    """Save a PNG, with a chunk after its image data when given."""
    image = Image.new("RGB", size)
    for x in range(size[0] // 2):
        for y in range(size[1]):
            image.putpixel((x, y), (230, 30, 30))
    output = BytesIO()
    options = {"pnginfo": pnginfo} if pnginfo else {}
    if exif:
        options["exif"] = exif
    image.save(output, format="PNG", **options)
    data = output.getvalue()
    if late_chunk is not None:
        iend = data.rindex(b"IEND") - 4
        data = data[:iend] + _png_chunk(*late_chunk) + data[iend:]
    path.write_bytes(data)
    return str(path)


def _no_decoding(monkeypatch):
    def fail(self):
        raise AssertionError("the PNG pixels were decoded")
    monkeypatch.setattr(PngImagePlugin.PngImageFile, "load", fail)


# Orientation of PNG files.

def test_plain_png_has_no_late_metadata(tmp_path):
    assert not imagescanner._png_has_late_metadata(_png(tmp_path / "a.png"))


@pytest.mark.parametrize("kind", [b"eXIf", b"tEXt", b"zTXt", b"iTXt"])
def test_metadata_after_the_image_data_is_found(tmp_path, kind):
    path = _png(tmp_path / "a.png", late_chunk=(kind, b"x"))
    assert imagescanner._png_has_late_metadata(path)


def test_metadata_before_the_image_data_is_not_late(tmp_path):
    path = _png(tmp_path / "a.png", exif=_exif(6))
    assert not imagescanner._png_has_late_metadata(path)


@pytest.mark.parametrize("content", [b"", b"GIF89a", b"\x89PNG\r\n\x1a\n\0"])
def test_files_that_are_not_complete_pngs_are_left_to_pillow(tmp_path, content):
    path = tmp_path / "a.png"
    path.write_bytes(content)
    # An empty or foreign file counts as having late metadata; a PNG cut
    # inside its first chunk header just ends.
    expected = content != b"\x89PNG\r\n\x1a\n\0"
    assert imagescanner._png_has_late_metadata(str(path)) == expected
    assert imagescanner._png_has_late_metadata(str(tmp_path / "missing.png"))


def test_orientation_of_a_png_without_exif_does_not_decode_it(
        tmp_path, monkeypatch):
    path = _png(tmp_path / "a.png")
    _no_decoding(monkeypatch)
    assert imagescanner._pillow_orientation(path) is None


def test_orientation_before_the_image_data_is_read_without_decoding(
        tmp_path, monkeypatch):
    path = _png(tmp_path / "a.png", exif=_exif(6))
    _no_decoding(monkeypatch)
    assert imagescanner._pillow_orientation(path) == 6


def test_xmp_orientation_before_the_image_data_is_read_without_decoding(
        tmp_path, monkeypatch):
    info = PngImagePlugin.PngInfo()
    info.add_itxt("XML:com.adobe.xmp",
                  '<x:xmpmeta><rdf:Description tiff:Orientation="8"/>'
                  '</x:xmpmeta>')
    path = _png(tmp_path / "a.png", pnginfo=info)
    _no_decoding(monkeypatch)
    assert imagescanner._pillow_orientation(path) == 8


def test_orientation_after_the_image_data_is_still_read(tmp_path):
    path = _png(tmp_path / "a.png", late_chunk=(b"eXIf", _exif(6)))
    assert imagescanner._pillow_orientation(path) == 6


def test_thumbnail_of_a_png_with_late_exif_is_rotated(qapp, tmp_path):
    path = _png(tmp_path / "a.png", late_chunk=(b"eXIf", _exif(6)))
    thumbnail = imagescanner.generate_thumbnail(path, 64)
    # 64x40 rotated 90 degrees clockwise: the red left half ends on top.
    assert (thumbnail.width(), thumbnail.height()) == (40, 64)
    assert thumbnail.pixelColor(20, 5).red() > 200
    assert thumbnail.pixelColor(20, 58).red() < 50


# Decoding cached thumbnails.

def _thumbnail(fmt):
    image = QImage(37, 23, fmt)
    for y in range(image.height()):
        for x in range(image.width()):
            image.setPixel(x, y, 0x80000000 | (x * 6 << 16) | (y * 11 << 8) | 90)
    return image


def _qt_decoded(data):
    image = QImage()
    assert image.loadFromData(data, "PNG")
    return image


@pytest.mark.parametrize("fmt", [
    QImage.Format_RGB32, QImage.Format_ARGB32,
    QImage.Format_ARGB32_Premultiplied, QImage.Format_Grayscale8])
def test_cached_thumbnails_decode_as_qt_decodes_them(qapp, monkeypatch, fmt):
    data = imagescanner.ThumbnailCache._image_to_bytes(_thumbnail(fmt))
    expected = _qt_decoded(data)

    class NoQtDecoding(QImage):
        def loadFromData(self, *_args):
            raise AssertionError("Qt decoded the thumbnail")

    monkeypatch.setattr(imagescanner, "QImage", NoQtDecoding)
    decoded = imagescanner.decode_thumbnail_png(data)

    assert decoded.format() == expected.format()
    assert decoded == expected


@pytest.mark.parametrize("fmt", [QImage.Format_Grayscale16, QImage.Format_RGBA64])
def test_other_png_modes_are_left_to_qt(qapp, fmt):
    data = imagescanner.ThumbnailCache._image_to_bytes(_thumbnail(fmt))
    assert imagescanner.decode_thumbnail_png(data) == _qt_decoded(data)


def test_indexed_thumbnails_are_left_to_qt(qapp):
    indexed = _thumbnail(QImage.Format_RGB32).convertToFormat(
        QImage.Format_Indexed8)
    data = imagescanner.ThumbnailCache._image_to_bytes(indexed)
    assert imagescanner.decode_thumbnail_png(data) == _qt_decoded(data)


def test_damaged_thumbnail_data_gives_a_null_image(qapp):
    assert imagescanner.decode_thumbnail_png(b"\x89PNG\r\n\x1a\nbroken").isNull()


@pytest.mark.parametrize("load_truncated", [False, True])
def test_thumbnails_pillow_cannot_decode_are_left_to_qt(
        qapp, monkeypatch, load_truncated):
    # face_recognition turns LOAD_TRUNCATED_IMAGES on when it is imported.
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", load_truncated)
    data = imagescanner.ThumbnailCache._image_to_bytes(
        _thumbnail(QImage.Format_RGB32))
    truncated = data[:len(data) // 2]
    expected = QImage()
    expected.loadFromData(truncated, "PNG")
    assert imagescanner.decode_thumbnail_png(truncated) == expected
