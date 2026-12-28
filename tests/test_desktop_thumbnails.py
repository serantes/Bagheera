"""The thumbnails shared with Dolphin and other programs."""
import hashlib
import os
import threading

import pytest
from PySide6.QtCore import QSize, QUrl
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from bagheeragui.gui import app as gui
from bagheeragui.gui import thumbnails

ICON = QSize(24, 24)


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    folder = tmp_path / "cache" / "thumbnails"
    folder.parent.mkdir()
    monkeypatch.setattr(thumbnails, "CACHE_FOLDER", str(folder))
    return folder


def _image(path, color="red", size=(400, 200), **texts):
    image = QImage(*size, QImage.Format_RGB32)
    image.fill(QColor(color))
    for key, text in texts.items():
        image.setText(key, text)
    assert image.save(str(path))
    return str(path)


def _color(image):
    color = image.pixelColor(image.width() // 2, image.height() // 2)
    return color.red(), color.green(), color.blue()


def _name(path):
    """The name given by the standard, for the paths that need no escapes."""
    return hashlib.md5(f"file://{path}".encode()).hexdigest() + ".png"


def _add(cache, path, color, size="large", **changes):
    """Add the thumbnail another program would make."""
    folder = cache / size
    folder.mkdir(parents=True, exist_ok=True)
    thumbnail = QImage(256, 128, QImage.Format_RGB32)
    thumbnail.fill(QColor(color))
    texts = {"Thumb::URI": f"file://{path}",
             "Thumb::MTime": str(int(os.stat(path).st_mtime)), **changes}
    for key, text in texts.items():
        thumbnail.setText(key, text)
    assert thumbnail.save(str(folder / _name(path)))
    return folder / _name(path)


def _files(folder):
    return sorted(path for path in folder.rglob("*") if path.is_file())


def test_the_thumbnail_of_an_image_is_made_once(cache, tmp_path, monkeypatch):
    path = _image(tmp_path / "a.png", Description="secret")
    first = thumbnails.load_thumbnail(path, ICON)
    assert (first.width(), first.height()) == (24, 12) and _color(first) == (255, 0, 0)

    kept = cache / "normal" / _name(path)
    assert _files(cache) == [kept]
    assert kept.stat().st_mode & 0o777 == 0o600
    assert kept.parent.stat().st_mode & 0o777 == cache.stat().st_mode & 0o777 == 0o700
    image = QImage(str(kept))
    assert (image.width(), image.height()) == (128, 64)
    assert {key: image.text(key) for key in image.textKeys()} == {
        "Thumb::URI": f"file://{path}", "Software": "Bagheera Search",
        "Thumb::MTime": str(int(os.stat(path).st_mtime))}

    monkeypatch.setattr(thumbnails, "_make", None)  # Not made again.
    assert thumbnails.load_thumbnail(path, ICON) == first


@pytest.mark.parametrize("size", ["normal", "large", "x-large", "xx-large"])
@pytest.mark.parametrize("name", ["a.png", "a.mkv"])
def test_the_thumbnail_of_another_program_is_used(cache, tmp_path, size, name):
    path = tmp_path / name
    _image(path) if name == "a.png" else path.write_bytes(b"video")
    kept = _add(cache, path, "blue", size)
    image = thumbnails.load_thumbnail(str(path), ICON)
    assert (image.width(), image.height()) == (24, 12) and _color(image) == (0, 0, 255)
    assert _files(cache) == [kept]


@pytest.mark.parametrize("changes", [
    {"Thumb::MTime": "1"}, {"Thumb::MTime": ""}, {"Thumb::URI": "file:///other.png"}])
def test_an_old_thumbnail_is_not_used(cache, tmp_path, changes):
    path = _image(tmp_path / "a.png")
    _add(cache, path, "blue", "normal", **changes)
    assert _color(thumbnails.load_thumbnail(path, ICON)) == (255, 0, 0)
    # The one made takes its place.
    assert _color(QImage(str(cache / "normal" / _name(path)))) == (255, 0, 0)


def test_a_file_that_changes_has_another_thumbnail(cache, tmp_path):
    path = _image(tmp_path / "a.png")
    thumbnails.load_thumbnail(path, ICON)
    _image(path, "blue")
    os.utime(path, (2_000_000_000, 2_000_000_000.7))
    assert _color(thumbnails.load_thumbnail(path, ICON)) == (0, 0, 255)
    assert len(_files(cache)) == 1


def test_a_damaged_thumbnail_is_made_again(cache, tmp_path):
    path = _image(tmp_path / "a.png")
    kept = _add(cache, path, "blue", "normal")
    kept.write_bytes(kept.read_bytes()[:-60])
    assert _color(thumbnails.load_thumbnail(path, ICON)) == (255, 0, 0)
    assert _color(QImage(str(kept))) == (255, 0, 0)


def test_a_link_has_the_thumbnail_of_its_file(cache, tmp_path):
    path = _image(tmp_path / "a.png")
    link = tmp_path / "link.png"
    link.symlink_to(path)
    assert not thumbnails.load_thumbnail(str(link), ICON).isNull()
    assert _files(cache) == [cache / "normal" / _name(path)]


def test_the_links_among_the_folders_are_left_as_in_kde(cache, tmp_path):
    _image(tmp_path / "a.png")
    (tmp_path / "folder").symlink_to(tmp_path)
    path = f"{tmp_path}/folder/a.png"
    assert not thumbnails.load_thumbnail(path, ICON).isNull()
    assert _files(cache) == [cache / "normal" / _name(path)]


def test_the_volume_is_that_of_the_file_and_not_of_a_link(cache, tmp_path, monkeypatch):
    _image(tmp_path / "a.png")
    (tmp_path / "folder").symlink_to(tmp_path)
    asked = []

    def volume(path):
        asked.append(path)
        return Volume(b"fuse.cryfs")

    monkeypatch.setattr(thumbnails, "QStorageInfo", volume)
    monkeypatch.setattr(thumbnails.os, "stat", _on_another_device(cache.parent))
    assert not thumbnails.load_thumbnail(f"{tmp_path}/folder/a.png", ICON).isNull()
    assert asked == [f"{tmp_path}/a.png"] and not cache.exists()


def test_the_address_is_written_as_the_desktop_does(cache, tmp_path):
    path = _image(tmp_path / "ñ [1] #2 100%, (a)'s & b;c?.png")
    thumbnails.load_thumbnail(path, ICON)
    kept, = _files(cache)
    address = QImage(str(kept)).text("Thumb::URI")
    assert address.endswith("/%C3%B1%20%5B1%5D%20%232%20100%25,%20(a)'s%20&%20b;c%3F.png")
    assert kept.name == hashlib.md5(address.encode()).hexdigest() + ".png"
    assert QUrl(address).toLocalFile() == path


def test_a_small_image_is_not_made_larger_in_the_cache(cache, tmp_path):
    path = _image(tmp_path / "a.png", size=(16, 8))
    assert thumbnails.load_thumbnail(path, ICON).size() == QSize(24, 12)
    kept, = _files(cache)
    assert QImage(str(kept)).size() == QSize(16, 8)


def test_the_transparency_is_kept(cache, tmp_path):
    image = QImage(300, 300, QImage.Format_ARGB32)
    image.fill(QColor(0, 255, 0, 0))
    path = tmp_path / "a.png"
    assert image.save(str(path))
    for _ in range(2):  # Made, and read.
        shown = thumbnails.load_thumbnail(str(path), ICON)
        assert shown.hasAlphaChannel() and shown.pixelColor(5, 5).alpha() == 0


@pytest.mark.parametrize("make", [
    lambda path: path.write_text("text"), lambda path: path.mkdir(),
    lambda path: None, lambda path: path.write_bytes(b"\x89PNG\r\n\x1a\n cut"),
    lambda path: os.mkfifo(path),
])
def test_what_has_no_thumbnail_adds_nothing(cache, tmp_path, make):
    path = tmp_path / "a.png"
    make(path)
    assert thumbnails.load_thumbnail(str(path), ICON).isNull()
    assert not _files(cache)


def test_an_image_of_the_cache_is_not_added_to_it(cache, tmp_path):
    kept = _add(cache, _image(tmp_path / "a.png"), "blue")
    assert not thumbnails.load_thumbnail(str(kept), ICON).isNull()
    assert _files(cache) == [kept]


class Volume:
    """What Qt tells about a volume."""

    def __init__(self, kind=b"xfs", device=b"/dev/null", valid=True):
        self.fileSystemType = lambda: kind
        self.device = lambda: device
        self.isValid = lambda: valid


def test_the_thumbnails_of_an_encrypted_volume_are_not_kept(cache, tmp_path, monkeypatch):
    path = _image(tmp_path / "a.png")
    monkeypatch.setattr(thumbnails, "QStorageInfo", lambda path: Volume(b"fuse.cryfs"))
    monkeypatch.setattr(thumbnails.os, "stat", _on_another_device(cache.parent))
    assert _color(thumbnails.load_thumbnail(path, ICON)) == (255, 0, 0)
    assert not cache.exists()

    # That of another volume is.
    monkeypatch.setattr(thumbnails, "QStorageInfo", lambda path: Volume(b"nfs4", b"nas:/x"))
    thumbnails.load_thumbnail(path, ICON)
    assert len(_files(cache)) == 1


def _on_another_device(folder, stat=os.stat):
    def changed(path, **options):
        info = stat(path, **options)
        if path != str(folder):
            return info
        return os.stat_result([*info[:2], info.st_dev + 1, *info[3:]])
    return changed


@pytest.mark.parametrize("volume, encrypted", [
    (Volume(b"fuse.gocryptfs", b"gocryptfs"), True), (Volume(b"ecryptfs"), True),
    (Volume(b"nfs4", b"nas:/photos"), False), (Volume(b"tmpfs", b"tmpfs"), False),
    (Volume(valid=False), True),
])
def test_the_kinds_of_volumes(volume, encrypted):
    assert thumbnails._is_encrypted(volume) is encrypted


@pytest.mark.parametrize("uuid, below, encrypted", [
    ("CRYPT-LUKS2-1234-name", None, True), ("LVM-1234", None, False),
    ("LVM-1234", "CRYPT-LUKS1-1234-name", True), (None, None, False),
    (None, "LVM-1234", False),
])
def test_the_volumes_of_the_device_mapper(tmp_path, monkeypatch, uuid, below, encrypted):
    """An encrypted partition, or a volume made of one."""
    number = os.stat("/dev/null").st_rdev
    device = tmp_path / f"{os.major(number)}:{os.minor(number)}"
    for folder, text in ((device, uuid), (device / "slaves" / "dm-7", below)):
        if text:
            (folder / "dm").mkdir(parents=True)
            (folder / "dm" / "uuid").write_text(text + "\n")
    find, read = thumbnails.glob.glob, open
    root = "/sys/dev/block/"
    monkeypatch.setattr(thumbnails.glob, "glob", lambda pattern: find(
        pattern.replace(root, f"{tmp_path}/")))
    monkeypatch.setattr(thumbnails, "open", lambda path, **options: read(
        path.replace(root, f"{tmp_path}/"), **options), raising=False)
    assert thumbnails._is_encrypted(Volume()) is encrypted


def test_a_cache_that_cannot_be_written_only_shows_the_thumbnail(cache, tmp_path):
    path = _image(tmp_path / "a.png")
    cache.write_text("not a folder")
    assert _color(thumbnails.load_thumbnail(path, ICON)) == (255, 0, 0)


def test_a_write_that_fails_leaves_nothing(cache, tmp_path, monkeypatch):
    path = _image(tmp_path / "a.png")

    def fail(*_paths):
        raise OSError("disk full")

    monkeypatch.setattr(thumbnails.os, "replace", fail)
    assert _color(thumbnails.load_thumbnail(path, ICON)) == (255, 0, 0)
    assert not _files(cache)


def test_the_same_file_from_several_threads(cache, tmp_path):
    path = _image(tmp_path / "a.png", size=(2000, 1000))
    shown = []
    threads = [threading.Thread(
        target=lambda: shown.append(_color(thumbnails.load_thumbnail(path, ICON))))
        for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert shown == [(255, 0, 0)] * 8
    assert _files(cache) == [cache / "normal" / _name(path)]


@pytest.mark.parametrize("value, folder", [
    ("/x/cache", "/x/cache/thumbnails"), ("", "/home/me/.cache/thumbnails"),
    ("relative", "/home/me/.cache/thumbnails")])
def test_the_folder_of_the_cache(monkeypatch, value, folder):
    monkeypatch.setenv("HOME", "/home/me")
    monkeypatch.setenv("XDG_CACHE_HOME", value)
    assert thumbnails._cache_folder() == folder


def test_the_table_shows_the_thumbnails_of_the_cache(cache, tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(gui, "load_app_config", dict)
    monkeypatch.setattr(gui, "save_app_config", lambda config: None)
    video = tmp_path / "a.mkv"
    video.write_bytes(b"video")
    _add(cache, video, "blue")
    window = gui.BagheeraSearchWindow()
    window.show()
    window._display_results([{"path": str(video), "type": "Video"},
                             {"path": _image(tmp_path / "b.png"), "type": "Image"}])
    window._load_visible_thumbnails()
    assert window._thumb_pool.waitForDone(5000)
    app.processEvents()
    table = window.results_table
    assert [_color(table.item(row, 0).icon().pixmap(ICON).toImage())
            for row in range(2)] == [(0, 0, 255), (255, 0, 0)]
    window.close()
    window.deleteLater()
