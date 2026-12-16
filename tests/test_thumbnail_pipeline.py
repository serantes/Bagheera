"""Thumbnail encoding, decoding and PNG orientation off the GUI thread."""
import struct
import time
import zlib
from io import BytesIO

import pytest
from PIL import Image, ImageFile, PngImagePlugin
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QThread, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from bagheeraview.core import imagescanner


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def cache(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    thumbnail_cache = imagescanner.ThumbnailCache()
    yield thumbnail_cache
    thumbnail_cache.lmdb_close()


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
    assert image.loadFromData(data)
    return image


def _png_bytes(image):
    """Encode a thumbnail as version 1.5 did."""
    data = QByteArray()
    buffer = QBuffer(data)
    assert buffer.open(QIODevice.WriteOnly) and image.save(buffer, "PNG")
    return data.data()


def _looks_like(image, expected, tolerance=24):
    """Whether two images are equal but for the loss of a JPEG."""
    assert image.size() == expected.size()
    for y in range(image.height()):
        for x in range(image.width()):
            one, other = image.pixelColor(x, y), expected.pixelColor(x, y)
            if max(abs(one.red() - other.red()), abs(one.green() - other.green()),
                   abs(one.blue() - other.blue())) > tolerance:
                return False
    return True


@pytest.mark.parametrize("fmt", [
    QImage.Format_RGB32, QImage.Format_ARGB32,
    QImage.Format_ARGB32_Premultiplied, QImage.Format_Grayscale8])
def test_cached_thumbnails_decode_as_qt_decodes_them(qapp, monkeypatch, fmt):
    """Those of previous versions: always PNG."""
    data = _png_bytes(_thumbnail(fmt))
    expected = _qt_decoded(data)

    class NoQtDecoding(QImage):
        def loadFromData(self, *_args):
            raise AssertionError("Qt decoded the thumbnail")

    monkeypatch.setattr(imagescanner, "QImage", NoQtDecoding)
    decoded = imagescanner.decode_thumbnail(data)

    assert decoded.format() == expected.format()
    assert decoded == expected


@pytest.mark.parametrize("fmt, kind, result", [
    (QImage.Format_RGB32, b"\xff\xd8", QImage.Format_RGB32),
    (QImage.Format_RGB888, b"\xff\xd8", QImage.Format_RGB32),
    (QImage.Format_BGR888, b"\xff\xd8", QImage.Format_RGB32),
    (QImage.Format_Grayscale8, b"\xff\xd8", QImage.Format_Grayscale8),
    (QImage.Format_ARGB32, b"\x89PNG", QImage.Format_ARGB32)])
def test_opaque_thumbnails_are_stored_as_jpeg(qapp, fmt, kind, result):
    image = _thumbnail(QImage.Format_RGB32).convertToFormat(fmt) \
        if fmt != QImage.Format_ARGB32 else _thumbnail(fmt)
    data = imagescanner.ThumbnailCache._image_to_bytes(image)
    assert data.startswith(kind)
    decoded = imagescanner.decode_thumbnail(data)
    assert decoded.format() == result
    assert _looks_like(decoded, image)
    if kind != b"\x89PNG":
        # Cut short: Qt says what to do, Pillow does not fill the rest.
        cut = data[:len(data) // 3]
        expected = QImage()
        expected.loadFromData(cut, "JPG")
        assert imagescanner.decode_thumbnail(cut) == expected


@pytest.mark.parametrize("fmt", [QImage.Format_Grayscale16, QImage.Format_RGBA64])
def test_other_png_modes_are_left_to_qt(qapp, fmt):
    data = imagescanner.ThumbnailCache._image_to_bytes(_thumbnail(fmt))
    assert imagescanner.decode_thumbnail(data) == _qt_decoded(data)


def test_indexed_thumbnails_are_left_to_qt(qapp):
    indexed = _thumbnail(QImage.Format_RGB32).convertToFormat(
        QImage.Format_Indexed8)
    data = imagescanner.ThumbnailCache._image_to_bytes(indexed)
    assert imagescanner.decode_thumbnail(data) == _qt_decoded(data)


def test_damaged_thumbnail_data_gives_a_null_image(qapp):
    assert imagescanner.decode_thumbnail(b"\x89PNG\r\n\x1a\nbroken").isNull()


@pytest.mark.parametrize("load_truncated", [False, True])
def test_thumbnails_pillow_cannot_decode_are_left_to_qt(
        qapp, monkeypatch, load_truncated):
    # face_recognition turns LOAD_TRUNCATED_IMAGES on when it is imported.
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", load_truncated)
    data = _png_bytes(_thumbnail(QImage.Format_RGB32))
    truncated = data[:len(data) // 2]
    expected = QImage()
    expected.loadFromData(truncated, "PNG")
    assert imagescanner.decode_thumbnail(truncated) == expected


# Encoding new thumbnails in the workers.

def _identity(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_mtime


@pytest.mark.parametrize("block", [True, False])
def test_only_workers_queue_the_png_already_encoded(
        cache, tmp_path, monkeypatch, block):
    path = tmp_path / "image.png"
    path.touch()
    dev, inode, mtime = _identity(path)
    queued = []
    monkeypatch.setattr(cache._cache_writer, "enqueue",
                        lambda item, block=False: queued.append(item))
    image = _thumbnail(QImage.Format_RGB32)

    assert cache.set_thumbnail(str(path), image, mtime, 128, inode=inode,
                               device_id=dev, block=block)

    assert len(queued) == 1 and len(queued[0]) == 7
    png = queued[0][6]
    if block:
        assert png == imagescanner.ThumbnailCache._image_to_bytes(image)
    else:
        assert png is None


def test_writer_stores_the_png_it_receives_without_encoding(
        cache, tmp_path, monkeypatch):
    path = tmp_path / "image.png"
    path.touch()
    dev, inode, mtime = _identity(path)
    image = _thumbnail(QImage.Format_RGB32)
    png = imagescanner.ThumbnailCache._image_to_bytes(image)

    def fail(_img):
        raise AssertionError("the writer encoded the thumbnail again")

    monkeypatch.setattr(cache, "_image_to_bytes", fail)
    key = struct.pack("Q", inode)
    cache._batch_write_to_lmdb([(dev, key, image, mtime, 128, str(path), png)])

    stored = cache._check_disk_cache(str(path), [128], mtime, dev, key)
    assert stored.image == imagescanner.decode_thumbnail(png)


def test_writer_still_encodes_the_thumbnails_of_other_producers(
        cache, tmp_path):
    path = tmp_path / "image.png"
    path.touch()
    dev, inode, mtime = _identity(path)
    image = _thumbnail(QImage.Format_RGB32)
    key = struct.pack("Q", inode)

    cache._batch_write_to_lmdb([(dev, key, image, mtime, 256, str(path))])
    cache._batch_write_to_lmdb([(dev, key, image, mtime, 512, str(path), None)])

    for size in (256, 512):
        assert _looks_like(cache._check_disk_cache(
            str(path), [size], mtime, dev, key).image, image)


def test_writer_thread_does_not_run_at_idle_priority(cache):
    writer = cache._cache_writer
    deadline = time.monotonic() + 5
    while writer.priority() == QThread.InheritPriority and \
            time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    assert writer.priority() == QThread.LowPriority


def test_a_thumbnail_round_trips_through_the_cache(cache, tmp_path):
    path = tmp_path / "image.png"
    path.touch()
    dev, inode, mtime = _identity(path)
    image = _thumbnail(QImage.Format_ARGB32).scaled(
        30, 30, Qt.KeepAspectRatio, Qt.SmoothTransformation)

    assert cache.set_thumbnail(str(path), image, mtime, 128, inode=inode,
                               device_id=dev, block=True)
    cache.lmdb_close()
    cache.lmdb_open()

    stored = cache._check_disk_cache(
        str(path), [128], mtime, dev, struct.pack("Q", inode)).image
    assert stored.format() == QImage.Format_ARGB32
    assert stored == image.convertToFormat(QImage.Format_ARGB32)
