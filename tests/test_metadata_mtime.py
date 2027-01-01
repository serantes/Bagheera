import errno
import os
import threading
from types import SimpleNamespace

import pytest
from PIL import Image

from bagheeraview.core import metadatamanager, xattrmanager, xmpmanager
from bagheeraview.core.utils import preserve_mtime


def test_preserve_mtime_restores_nanoseconds_when_operation_raises(tmp_path):
    path = tmp_path / "image.jpg"
    path.write_bytes(b"image data")
    original_mtime_ns = 1_700_000_000_123_456_789
    original_atime_ns = 1_600_000_000_987_654_321
    os.utime(path, ns=(original_atime_ns, original_mtime_ns))

    with pytest.raises(RuntimeError, match="write failed"):
        with preserve_mtime(path):
            os.utime(
                path,
                ns=(original_mtime_ns + 1_000_000_000,
                    original_mtime_ns + 2_000_000_000))
            raise RuntimeError("write failed")

    stat_result = path.stat()
    assert stat_result.st_atime_ns == original_atime_ns
    assert stat_result.st_mtime_ns == original_mtime_ns


def test_metadata_writes_preserve_original_file_timestamps(tmp_path, monkeypatch):
    path = tmp_path / "image.jpg"
    path.write_bytes(b"image data")
    original_mtime_ns = 1_700_000_000_123_456_789
    original_atime_ns = 1_600_000_000_987_654_321
    os.utime(path, ns=(original_atime_ns, original_mtime_ns))

    class FakeExif(dict):
        _end = object()

        def __iter__(self):
            return iter([
                SimpleNamespace(key=lambda key=key: key, toString=lambda value=value: value)
                for key, value in self.items()])

        def findKey(self, key):
            return key if key in self else self._end

        def end(self):
            return self._end

        def erase(self, key):
            del self[key]

    exif = FakeExif()
    iptc = FakeExif()
    xmp = FakeExif()

    class FakeImage:
        def __init__(self, filename):
            self.filename = filename

        def readMetadata(self):
            stat_result = os.stat(self.filename)
            os.utime(
                self.filename,
                ns=(stat_result.st_atime_ns + 2_000_000_000,
                    stat_result.st_mtime_ns + 3_000_000_000))

        def exifData(self):
            return exif

        def iptcData(self):
            return iptc

        def xmpData(self):
            return xmp

        def writeMetadata(self):
            stat_result = os.stat(self.filename)
            os.utime(
                self.filename,
                ns=(stat_result.st_atime_ns + 4_000_000_000,
                    stat_result.st_mtime_ns + 5_000_000_000))

    monkeypatch.setattr(
        metadatamanager, "exiv2",
        SimpleNamespace(
            ImageFactory=SimpleNamespace(open=FakeImage),
            ExifKey=lambda key: key,
            IptcKey=lambda key: key,
            XmpKey=lambda key: key))
    monkeypatch.setattr(metadatamanager, "HAVE_EXIV2", True)
    monkeypatch.setattr(metadatamanager, "warn_without_baloo", lambda: None)
    monkeypatch.setattr(
        metadatamanager, "mark_app_modified", lambda _path: None)

    metadatamanager.MetadataManager.write_metadata(str(path), {})
    stat_result = path.stat()
    assert stat_result.st_atime_ns == original_atime_ns
    assert stat_result.st_mtime_ns == original_mtime_ns

    metadatamanager.MetadataManager.write_gps(str(path), 38.2, 128.4)
    stat_result = path.stat()
    assert stat_result.st_atime_ns == original_atime_ns
    assert stat_result.st_mtime_ns == original_mtime_ns

    metadatamanager.MetadataManager.clear_gps(str(path))
    stat_result = path.stat()
    assert stat_result.st_atime_ns == original_atime_ns
    assert stat_result.st_mtime_ns == original_mtime_ns


@pytest.mark.parametrize("error_number, succeeds", [
    (errno.ENODATA, True), (errno.EACCES, False), (errno.EIO, False),
])
def test_removing_xattr_only_ignores_missing_attribute(
        tmp_path, monkeypatch, error_number, succeeds):
    path = tmp_path / "image.jpg"
    path.touch()
    monkeypatch.setattr(os, "removexattr", lambda *_: (
        (_ for _ in ()).throw(OSError(error_number, "removal failed"))))
    monkeypatch.setattr(xattrmanager, "warn_without_baloo", lambda: None)
    monkeypatch.setattr(xattrmanager, "mark_app_modified", lambda *_: None)

    if succeeds:
        xattrmanager.XattrManager.set_attribute(str(path), "user.test", None)
    else:
        with pytest.raises(OSError, match="removal failed"):
            xattrmanager.XattrManager.set_attribute(str(path), "user.test", None)


@pytest.mark.parametrize("failure", ["remove", "assign"])
def test_metadata_transform_failure_never_writes(tmp_path, monkeypatch, failure):
    path = tmp_path / "image.jpg"
    path.touch()
    writes = []

    class Container:
        def __iter__(self):
            return iter([SimpleNamespace(key=lambda: "Exif.old",
                                         toString=lambda: "old value")])

        def findKey(self, key):
            return key

        def end(self):
            return None

        def erase(self, _key):
            if failure == "remove":
                raise ValueError("remove failed")

        def __setitem__(self, _key, _value):
            raise ValueError("assign failed")

    container = Container()
    image = SimpleNamespace(
        readMetadata=lambda: None, exifData=lambda: container,
        iptcData=lambda: [], xmpData=lambda: [],
        writeMetadata=lambda: writes.append(True))
    monkeypatch.setattr(metadatamanager, "HAVE_EXIV2", True)
    monkeypatch.setattr(metadatamanager, "_is_jpeg_segment_too_large", lambda _: False)
    monkeypatch.setattr(metadatamanager, "exiv2", SimpleNamespace(
        ImageFactory=SimpleNamespace(open=lambda _: image),
        ExifKey=lambda key: key, IptcKey=lambda key: key, XmpKey=lambda key: key))

    with pytest.raises(ValueError, match=f"{failure} failed"):
        metadatamanager.MetadataManager.write_metadata(
            str(path), {"Exif.new": "value"})
    assert writes == []


@pytest.mark.parametrize("method,args", [
    ("write_metadata", ({},)), ("clear_gps", ()),
])
def test_metadata_write_requires_exiv2(monkeypatch, method, args):
    monkeypatch.setattr(metadatamanager, "HAVE_EXIV2", False)
    with pytest.raises(RuntimeError, match="exiv2"):
        getattr(metadatamanager.MetadataManager, method)("/photo.jpg", *args)


@pytest.mark.parametrize("failure", ["erase", "write"])
def test_clear_gps_propagates_failures_without_notifying_success(
        tmp_path, monkeypatch, failure):
    path = tmp_path / "image.jpg"
    path.touch()
    writes, notified = [], []

    class Exif:
        def __iter__(self):
            return iter([SimpleNamespace(key=lambda: "Exif.GPSInfo.GPSLatitude")])

        def findKey(self, key):
            return key

        def end(self):
            return None

        def erase(self, _key):
            if failure == "erase":
                raise ValueError("erase failed")

    def write():
        writes.append(True)
        if failure == "write":
            raise OSError("write failed")

    image = SimpleNamespace(readMetadata=lambda: None, exifData=Exif,
                            xmpData=list, writeMetadata=write)
    monkeypatch.setattr(metadatamanager, "HAVE_EXIV2", True)
    monkeypatch.setattr(metadatamanager, "exiv2", SimpleNamespace(
        ImageFactory=SimpleNamespace(open=lambda _: image), ExifKey=lambda key: key,
        XmpKey=lambda key: key))
    monkeypatch.setattr(metadatamanager, "warn_without_baloo",
                        lambda: notified.append("baloo"))
    monkeypatch.setattr(metadatamanager, "mark_app_modified",
                        lambda _path: notified.append("modified"))

    with pytest.raises((ValueError, OSError), match=f"{failure} failed"):
        metadatamanager.MetadataManager.clear_gps(str(path))
    assert writes == ([] if failure == "erase" else [True])
    assert notified == []


@pytest.mark.parametrize("operation", ["metadata", "gps", "clear_gps", "regions"])
def test_exiv2_write_failure_only_damages_staged_copy(
        tmp_path, monkeypatch, operation):
    path = tmp_path / "image.jpg"
    original = b"original image"
    path.write_bytes(original)
    notified = []

    class Container(dict):
        def findKey(self, _key):
            return None

        def end(self):
            return None

    class FakeImage:
        def __init__(self, filename):
            self.filename = filename

        def readMetadata(self):
            pass

        def exifData(self):
            return Container()

        def iptcData(self):
            return Container()

        def xmpData(self):
            return Container()

        def mimeType(self):
            return "image/jpeg"

        def pixelWidth(self):
            return 32

        def pixelHeight(self):
            return 32

        def writeMetadata(self):
            with open(self.filename, "wb") as file:
                file.write(b"partial image")
            raise OSError("exiv2 write failed")

    fake = SimpleNamespace(
        ImageFactory=SimpleNamespace(open=FakeImage),
        XmpProperties=SimpleNamespace(registerNs=lambda *_: None),
        ExifKey=lambda key: key, IptcKey=lambda key: key, XmpKey=lambda key: key)
    monkeypatch.setattr(metadatamanager, "exiv2", fake)
    monkeypatch.setattr(metadatamanager, "HAVE_EXIV2", True)
    monkeypatch.setattr(xmpmanager, "exiv2", fake)
    monkeypatch.setattr(metadatamanager, "_is_jpeg_segment_too_large", lambda _: False)
    monkeypatch.setattr(xmpmanager, "_is_jpeg_segment_too_large", lambda _: False)
    for module in (metadatamanager, xmpmanager):
        monkeypatch.setattr(module, "warn_without_baloo", lambda: notified.append("baloo"))
        monkeypatch.setattr(module, "mark_app_modified", lambda *_: notified.append("modified"))
    monkeypatch.setattr(metadatamanager.tempfile, "tempdir", str(tmp_path))

    operations = {
        "metadata": lambda: metadatamanager.MetadataManager.write_metadata(str(path), {}),
        "gps": lambda: metadatamanager.MetadataManager.write_gps(str(path), 38, -9),
        "clear_gps": lambda: metadatamanager.MetadataManager.clear_gps(str(path)),
        "regions": lambda: xmpmanager.XmpManager.save_regions(str(path), []),
    }
    with pytest.raises(OSError, match="exiv2 write failed"):
        operations[operation]()
    assert path.read_bytes() == original
    assert notified == []
    assert sorted(p.name for p in tmp_path.iterdir()) == ["image.jpg"]


def test_staged_write_rejects_changes_to_original(tmp_path):
    path = tmp_path / "image.jpg"
    path.write_bytes(b"old")
    exiv2 = SimpleNamespace(ImageFactory=SimpleNamespace(
        open=lambda _: SimpleNamespace(
            readMetadata=lambda: None, xmpData=lambda: [])))

    with pytest.raises(OSError, match="original file changed"):
        with metadatamanager._staged_metadata_write(str(path), exiv2) as temporary:
            with open(temporary, "wb") as file:
                file.write(b"staged")
            path.write_bytes(b"changed externally")

    assert path.read_bytes() == b"changed externally"


def test_staged_write_rejects_unreadable_result(tmp_path):
    path = tmp_path / "image.jpg"
    path.write_bytes(b"old")

    def fail_validation():
        raise OSError("invalid staged metadata")

    exiv2 = SimpleNamespace(ImageFactory=SimpleNamespace(
        open=lambda _: SimpleNamespace(readMetadata=fail_validation)))
    with pytest.raises(OSError, match="invalid staged metadata"):
        with metadatamanager._staged_metadata_write(str(path), exiv2) as temporary:
            with open(temporary, "wb") as file:
                file.write(b"invalid")
    assert path.read_bytes() == b"old"


def test_metadata_edits_serialize_across_hardlinks(tmp_path):
    path = tmp_path / "image.jpg"
    linked = tmp_path / "linked.jpg"
    path.write_bytes(b"initial")
    os.link(path, linked)
    exiv2 = SimpleNamespace(ImageFactory=SimpleNamespace(
        open=lambda _: SimpleNamespace(
            readMetadata=lambda: None, xmpData=lambda: [])))
    first_entered, release_first, second_entered = (
        threading.Event() for _ in range(3))
    errors = []

    def edit(filename, data, entered, wait=None):
        try:
            with metadatamanager._staged_metadata_write(str(filename), exiv2) as temporary:
                entered.set()
                if wait is not None and not wait.wait(5):
                    raise TimeoutError("first edit was not released")
                with open(temporary, "wb") as file:
                    file.write(data)
        except Exception as exc:
            errors.append(exc)

    first = threading.Thread(target=edit, args=(path, b"first", first_entered, release_first))
    second = threading.Thread(target=edit, args=(linked, b"second", second_entered))
    first.start()
    try:
        assert first_entered.wait(5)
        second.start()
        assert not second_entered.wait(0.2)
    finally:
        release_first.set()
        first.join(5)
        if second.ident is not None:
            second.join(5)
    assert not first.is_alive() and not second.is_alive()
    assert errors == []
    assert second_entered.is_set()
    assert path.read_bytes() == linked.read_bytes() == b"second"


def test_inplace_copy_failure_warns_about_partial_write(tmp_path, monkeypatch):
    path = tmp_path / "image.jpg"
    path.write_bytes(b"original")
    exiv2 = SimpleNamespace(ImageFactory=SimpleNamespace(
        open=lambda _: SimpleNamespace(
            readMetadata=lambda: None, xmpData=lambda: [])))
    write = os.write

    def fail_commit(fd, _data):
        write(fd, b"partial")
        raise OSError("disk full")

    monkeypatch.setattr(os, "write", fail_commit)
    with pytest.raises(OSError, match="original file may be partially modified"):
        with metadatamanager._staged_metadata_write(str(path), exiv2) as temporary:
            with open(temporary, "wb") as file:
                file.write(b"staged contents")
    assert path.read_bytes().startswith(b"partial")


def test_inplace_copy_handles_short_writes(tmp_path, monkeypatch):
    path = tmp_path / "image.jpg"
    path.write_bytes(b"old contents")
    exiv2 = SimpleNamespace(ImageFactory=SimpleNamespace(
        open=lambda _: SimpleNamespace(
            readMetadata=lambda: None, xmpData=lambda: [])))
    write = os.write
    monkeypatch.setattr(os, "write", lambda fd, data: write(fd, data[:2]))
    with metadatamanager._staged_metadata_write(str(path), exiv2) as temporary:
        with open(temporary, "wb") as file:
            file.write(b"new")
    assert path.read_bytes() == b"new"


def test_real_metadata_writes_preserve_hardlinks_and_attributes(tmp_path, monkeypatch):
    if not metadatamanager.HAVE_EXIV2:
        pytest.skip("exiv2 is not available")
    path = tmp_path / "image.jpg"
    linked = tmp_path / "linked.jpg"
    Image.new("RGB", (16, 16)).save(path)
    os.link(path, linked)
    os.setxattr(path, "user.bagheera-test", b"preserved")
    os.chmod(path, 0o640)
    timestamp = 1_700_000_000_123_456_789
    os.utime(path, ns=(timestamp, timestamp))
    initial = path.stat()
    monkeypatch.setattr(metadatamanager, "warn_without_baloo", lambda: None)
    monkeypatch.setattr(metadatamanager, "mark_app_modified", lambda *_: None)
    monkeypatch.setattr(xmpmanager, "warn_without_baloo", lambda: None)
    monkeypatch.setattr(xmpmanager, "mark_app_modified", lambda *_: None)

    metadatamanager.MetadataManager.write_metadata(
        str(path), {"Exif.Image.Artist": "Bagheera test"})
    assert metadatamanager.MetadataManager.read_all_metadata(
        str(linked))["Exif.Image.Artist"] == "Bagheera test"
    metadatamanager.MetadataManager.write_gps(str(path), 38.2, -9.1)
    assert metadatamanager.MetadataManager.read_gps(str(linked)) == pytest.approx((38.2, -9.1))
    assert xmpmanager.XmpManager.save_regions(str(path), [
        {"name": "Test", "x": 0.5, "y": 0.5, "w": 0.2, "h": 0.2}])
    assert xmpmanager.XmpManager.load_regions(str(linked), strict=True)[0]["name"] == "Test"
    metadatamanager.MetadataManager.clear_gps(str(path))
    assert metadatamanager.MetadataManager.read_gps(str(linked)) is None
    assert metadatamanager.MetadataManager.read_all_metadata(
        str(linked))["Exif.Image.Artist"] == "Bagheera test"

    final = path.stat()
    assert (final.st_dev, final.st_ino, final.st_nlink) == (
        initial.st_dev, initial.st_ino, initial.st_nlink)
    assert linked.stat().st_ino == initial.st_ino
    assert final.st_mode == initial.st_mode
    assert final.st_mtime_ns == timestamp
    assert os.getxattr(path, "user.bagheera-test") == b"preserved"
    with Image.open(linked) as image:
        image.verify()


def _real_metadata(path):
    exiv2 = metadatamanager.exiv2
    image = exiv2.ImageFactory.open(str(path))
    image.readMetadata()
    return {datum.key(): (datum.typeName(), datum.count(),
                          [datum.toString(n) for n in range(datum.count())])
            for datum in list(image.exifData()) + list(image.xmpData())}


def test_saving_edited_metadata_only_rewrites_changed_keys(tmp_path, monkeypatch):
    if not metadatamanager.HAVE_EXIV2:
        pytest.skip("exiv2 is not available")
    exiv2 = metadatamanager.exiv2
    path = tmp_path / "image.jpg"
    Image.new("RGB", (16, 16)).save(path)
    image = exiv2.ImageFactory.open(str(path))
    image.readMetadata()
    xmp = image.xmpData()
    xmp["Xmp.dc.subject"] = exiv2.XmpTextValue("type=Bag")
    xmp["Xmp.dc.subject[1]"] = "uno"
    xmp["Xmp.dc.subject[2]"] = "dos"
    xmp["Xmp.dc.title"] = 'lang="x-default" Title'
    exif = image.exifData()
    exif["Exif.Image.Artist"] = "Artist"
    exif["Exif.Image.Software"] = ""
    image.writeMetadata()
    monkeypatch.setattr(metadatamanager, "warn_without_baloo", lambda: None)
    monkeypatch.setattr(metadatamanager, "mark_app_modified", lambda *_: None)
    manager = metadatamanager.MetadataManager
    before = _real_metadata(path)

    # Saving without changes leaves arrays and empty values untouched.
    for _ in range(2):
        loaded = manager.read_all_metadata(str(path))
        manager.write_metadata(str(path), dict(loaded), loaded)
        assert _real_metadata(path) == before
    manager.write_metadata(str(path), manager.read_all_metadata(str(path)))
    assert _real_metadata(path) == before

    # An edited array is replaced, keeping its type; a removed key goes.
    loaded = manager.read_all_metadata(str(path))
    edited = dict(loaded, **{"Xmp.dc.subject": "tres, cuatro, cinco"})
    del edited["Exif.Image.Artist"]
    manager.write_metadata(str(path), edited, loaded)
    after = _real_metadata(path)
    assert after["Xmp.dc.subject"] == ("XmpBag", 3, ["tres", "cuatro", "cinco"])
    assert "Exif.Image.Artist" not in after
    assert after["Exif.Image.Software"] == before["Exif.Image.Software"]
    assert after["Xmp.dc.title"] == before["Xmp.dc.title"]
