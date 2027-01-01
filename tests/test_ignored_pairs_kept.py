"""Writing the metadata of a photo does not forget its ignored pairs."""
import os

import pytest
from PIL import Image

pytest.importorskip("exiv2")

from bagheeraview.core import (  # noqa: E402
    constants, duplicatecache, filerewrites, metadatamanager)
from bagheeraview.core.duplicatecache import DuplicateCache  # noqa: E402
from bagheeraview.core.metadatamanager import MetadataManager  # noqa: E402
from bagheeraview.core.xmpmanager import XmpManager  # noqa: E402

ANA = {"x": .5, "y": .5, "w": .2, "h": .2, "name": "Ana", "type": "Face"}


WRITERS = {
    "regions": lambda path: XmpManager.save_regions(path, [ANA]),
    "properties": lambda path: MetadataManager.write_metadata(
        path, {"Xmp.dc.source": "book"}, {}),
    "location": lambda path: MetadataManager.write_gps(path, 43.3, -8.4),
    "no location": MetadataManager.clear_gps,
}


@pytest.fixture
def open_cache(tmp_path, monkeypatch):
    for module in (constants, duplicatecache):
        monkeypatch.setattr(
            module, "DUPLICATE_CACHE_PATH", str(tmp_path / "duplicates"))
    monkeypatch.setattr(filerewrites, "_duplicate_cache", None)
    caches = []

    def create():
        caches.append(DuplicateCache())
        return caches[-1]
    yield create
    for cache in caches:
        cache.lmdb_close()


@pytest.fixture
def photos(tmp_path):
    paths = []
    for name in ("one.jpg", "two.jpg", "three.jpg"):
        paths.append(str(tmp_path / name))
        Image.new("RGB", (64, 48), "navy").save(paths[-1])
        MetadataManager.write_gps(paths[-1], 40.4, -3.7)
    return paths


def records(cache):
    with cache.ignored_pairs_transaction() as (txn, pairs_db):
        return dict(txn.cursor(db=pairs_db))


@pytest.mark.parametrize("name", WRITERS)
@pytest.mark.parametrize("is_open", [True, False])
def test_ignored_pairs_are_kept(open_cache, photos, name, is_open):
    """Also in the applications that do not have the database open."""
    one, two, three = photos
    cache = open_cache()
    cache.mark_as_exception(one, two, True, 100)
    cache.mark_as_exception(two, three, True, 100)
    if not is_open:
        cache.lmdb_close()
    for path in (one, two):
        with open(path, "rb") as file:
            before = file.read()
        WRITERS[name](path)
        with open(path, "rb") as file:
            assert file.read() != before
    if not is_open:
        cache = open_cache()
    stored = records(cache)
    assert cache.is_exception(one, two) and cache.is_exception(two, three)
    assert records(cache) == stored  # There was nothing left to update.
    os.chmod(one, 0o600)  # As a tag: the contents are compared.
    assert cache.is_exception(one, two)


def test_a_path_through_a_link(open_cache, photos, tmp_path):
    cache = open_cache()
    cache.mark_as_exception(photos[0], photos[1], True, 100)
    os.symlink(tmp_path, tmp_path / "link")
    WRITERS["regions"](str(tmp_path / "link" / "one.jpg"))
    assert cache.is_exception(photos[0], photos[1])


def test_other_changes_still_count(open_cache, photos):
    """The photo was another one before writing its metadata."""
    cache = open_cache()
    cache.mark_as_exception(photos[0], photos[1], True, 100)
    Image.new("RGB", (64, 48), "red").save(photos[0])
    WRITERS["regions"](photos[0])
    assert not cache.is_exception(photos[0], photos[1])


def test_a_pair_deleted_meanwhile_comes_back(open_cache, photos, monkeypatch):
    """A search for duplicates saw the photo before its pair was updated."""
    cache = open_cache()
    cache.mark_as_exception(photos[0], photos[1], True, 100)
    keep = metadatamanager.keep_ignored_pairs

    def after_a_search(rewrite, pairs):
        assert not cache.is_exception(photos[0], photos[1])
        assert not records(cache)
        keep(rewrite, pairs)

    monkeypatch.setattr(metadatamanager, "keep_ignored_pairs", after_a_search)
    WRITERS["regions"](photos[0])
    assert cache.is_exception(photos[0], photos[1])


def test_a_photo_without_pairs_is_not_read_again(open_cache, photos, monkeypatch):
    cache = open_cache()
    cache.mark_as_exception(photos[0], photos[1], True, 100)
    read = []
    monkeypatch.setattr(metadatamanager, "file_digest", read.append)
    WRITERS["regions"](photos[2])
    assert read == []


def test_an_edit_that_fails_changes_nothing(open_cache, photos, monkeypatch):
    cache = open_cache()
    cache.mark_as_exception(photos[0], photos[1], True, 100)
    stored = records(cache)

    def fail(*_args, **_options):
        raise OSError("disk full")

    monkeypatch.setattr(XmpManager, "write_regions", staticmethod(fail))
    with pytest.raises(OSError, match="disk full"):
        XmpManager.save_regions(photos[0], [ANA])
    assert records(cache) == stored
    assert cache.is_exception(photos[0], photos[1])


@pytest.mark.parametrize("is_open", [True, False])
def test_the_photo_is_saved_without_the_database(
        open_cache, photos, monkeypatch, caplog, is_open):
    import lmdb
    cache = open_cache()
    cache.mark_as_exception(photos[0], photos[1], True, 100)
    if is_open:
        def fail(*_args):
            raise lmdb.DiskError("damaged")
        monkeypatch.setattr(cache, "ignored_pairs_transaction", fail)
    else:
        cache.lmdb_close()
        with open(os.path.join(constants.DUPLICATE_CACHE_PATH, "data.mdb"), "wb") as file:
            file.write(b"damaged" * 2000)
    WRITERS["regions"](photos[0])
    assert XmpManager.load_regions(photos[0]) == [ANA]
    assert "ignored pairs" in caplog.text


def test_nothing_is_created_without_a_database(open_cache, photos):
    WRITERS["regions"](photos[0])
    assert not os.path.exists(constants.DUPLICATE_CACHE_PATH)


def test_exporting_the_metadata_keeps_all_that_is_known(
        open_cache, photos, monkeypatch):
    """Written in another thread, with the database open in this one."""
    from PySide6.QtCore import QEventLoop, QTimer
    from bagheeraview.core import exportdialog, exportmetadata
    monkeypatch.setattr(
        exportmetadata.XattrManager, "read_attribute",
        staticmethod(lambda path, name: "Trip" if name == "user.xdg.tags" else None))

    def stamps():
        return tuple(filerewrites.FileState.of(os.stat(path)).content_stamp
                     for path in photos[:2])
    cache = open_cache()
    cache.mark_as_exception(photos[0], photos[2], True, 100)
    cache.set_pixel_verified_pairs({tuple(photos[:2]): stamps()})
    before = stamps()

    thread = exportdialog.ExportThread(
        photos, exportmetadata.ExportOptions(tags=True))
    loop = QEventLoop()
    thread.finished.connect(loop.quit)
    QTimer.singleShot(10_000, loop.quit)
    thread.start()
    loop.exec()
    thread.wait()
    assert thread.counts[exportmetadata.WRITTEN] == 3
    assert stamps() != before
    assert cache.is_exception(photos[0], photos[2])
    assert cache.pixel_verified_pairs() == {tuple(photos[:2]): stamps()}
