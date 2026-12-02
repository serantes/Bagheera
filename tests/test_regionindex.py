"""Region index: stored region lists, change notifications and loading."""
import os
import threading
import time
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from bagheeraview.core import regionindex, xmpmanager
from bagheeraview.core.regionindex import RegionIndex, read_file_regions
from bagheeraview.core.regionutils import file_cache_key


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class FakeStore:
    """In-memory replacement of the LMDB region list storage."""

    def __init__(self):
        self.records = {}

    def get_regions_record(self, file_key):
        return self.records.get(file_key)

    def set_regions_record(self, dev, inode, stamp, path, payload):
        self.records[file_key_of(dev, inode)] = (stamp, path, payload)


def file_key_of(dev, inode):
    return file_cache_key(dev, inode)


FACE = {"name": "Joe", "type": "Face", "x": 0.3, "y": 0.3, "w": 0.2, "h": 0.2}
PET = {"name": "Rex", "type": "Pet", "x": 0.7, "y": 0.7, "w": 0.2, "h": 0.2}


@pytest.fixture
def image(tmp_path):
    path = tmp_path / "photo.jpg"
    path.write_bytes(b"image")
    return str(path)


@pytest.fixture
def xmp_regions(monkeypatch):
    """Serve XMP regions per path and count the reads."""
    data = {"reads": 0, "regions": {}}

    def load_regions(path, strict=False):
        data["reads"] += 1
        return [dict(region) for region in data["regions"].get(path, [])]

    monkeypatch.setattr(regionindex.XmpManager, "load_regions",
                        staticmethod(load_regions))
    return data


def test_read_file_regions_uses_the_store_while_ctime_matches(image, xmp_regions):
    store = FakeStore()
    xmp_regions["regions"][image] = [FACE]
    first = read_file_regions(image, store)
    assert [r.name for r in first.regions] == ["Joe"]
    assert xmp_regions["reads"] == 1

    second = read_file_regions(image, store)
    assert second.regions == first.regions
    assert xmp_regions["reads"] == 1  # Served from the store.

    # Writing metadata changes st_ctime: the XMP data is read again.
    time.sleep(0.01)
    os.chmod(image, 0o600)
    xmp_regions["regions"][image] = [FACE, PET]
    third = read_file_regions(image, store)
    assert [r.name for r in third.regions] == ["Joe", "Rex"]
    assert xmp_regions["reads"] == 2


def test_read_file_regions_missing_file(tmp_path):
    assert read_file_regions(str(tmp_path / "missing.jpg")) is None


def _make_index(store=None):
    index = RegionIndex(store, start_loader=False)
    changes = []
    index.files_changed.connect(lambda paths: changes.append(sorted(paths)))
    return index, changes


def _save(index, path, regions):
    """Follow a file (its read is requested) and report a save of it."""
    index.ensure([path])
    index.update_from_save(path, regions)


def test_update_from_save_applies_written_regions_without_reading(
        qapp, image, xmp_regions):
    store = FakeStore()
    index, changes = _make_index(store)
    try:
        _save(index, image, [FACE, PET])
        index.flush()
        assert [r.name for r in index.get(image).regions] == ["Joe", "Rex"]
        assert changes == [[image]]
        assert xmp_regions["reads"] == 0
        # The stored list is valid for the next session.
        assert read_file_regions(image, store).regions == \
            index.get(image).regions
        assert xmp_regions["reads"] == 0
    finally:
        index.stop()


def test_update_from_save_of_a_file_not_followed_only_stores_it(
        qapp, image, xmp_regions, monkeypatch):
    metadata_reads = []
    monkeypatch.setattr(regionindex, "load_common_metadata",
                        lambda path: metadata_reads.append(path))
    store = FakeStore()
    index, changes = _make_index(store)
    try:
        index.update_from_save(image, [FACE, PET])
        index.flush()
        assert index.get(image) is None
        assert changes == []
        assert metadata_reads == []
        # The stored list is still valid when the file is read later.
        assert len(store.records) == 1
        assert xmp_regions["reads"] == 0
    finally:
        index.stop()


def test_xmp_manager_notifies_the_index(qapp, image):
    index, changes = _make_index()
    try:
        index.ensure([image])
        xmpmanager._notify_regions_saved(image, [FACE])
        QApplication.processEvents()
        index.flush()
        assert [r.name for r in index.get(image).regions] == ["Joe"]
        assert changes == [[image]]
    finally:
        index.stop()
    # A stopped index is no longer notified.
    xmpmanager._notify_regions_saved(image, [FACE, PET])
    QApplication.processEvents()
    assert len(index.get(image).regions) == 1


def test_listener_failures_do_not_stop_other_listeners(image):
    calls = []

    def broken(path, regions):
        raise ValueError("boom")

    def working(path, regions):
        calls.append((path, regions))

    xmpmanager.add_regions_saved_listener(broken)
    xmpmanager.add_regions_saved_listener(working)
    try:
        xmpmanager._notify_regions_saved(image, [FACE])
    finally:
        xmpmanager.remove_regions_saved_listener(broken)
        xmpmanager.remove_regions_saved_listener(working)
    assert calls == [(image, [FACE])]


def test_tags_changed_notifies_and_refreshes_the_stamp(qapp, image):
    store = FakeStore()
    index, changes = _make_index(store)
    try:
        _save(index, image, [FACE])
        index.flush()
        changes.clear()
        time.sleep(0.01)
        os.chmod(image, 0o600)  # Writing the tags changes st_ctime.
        index.tags_changed([image, "/not/indexed.jpg"])
        index.flush()
        assert changes == [[image]]
        assert index.get(image).stamp == os.stat(image).st_ctime
        stamp = next(iter(store.records.values()))[0]
        assert stamp == os.stat(image).st_ctime
    finally:
        index.stop()


def test_forget_and_rename(qapp, image, tmp_path):
    index, changes = _make_index()
    try:
        _save(index, image, [FACE])
        index.flush()
        moved = str(tmp_path / "moved.jpg")
        os.rename(image, moved)
        changes.clear()
        index.rename(image, moved)
        index.flush()
        assert index.get(image) is None
        assert index.get(moved).path == moved
        assert changes == [sorted([image, moved])]

        changes.clear()
        index.forget([moved])
        index.flush()
        assert index.get(moved) is None
        assert changes == [[moved]]
    finally:
        index.stop()


def test_loader_reads_files_in_the_background(qapp, tmp_path, xmp_regions):
    paths = []
    for number in range(5):
        path = tmp_path / f"{number}.jpg"
        path.write_bytes(b"x")
        paths.append(str(path))
        xmp_regions["regions"][str(path)] = [FACE]
    index = RegionIndex(FakeStore())
    progress = []
    index.progress_changed.connect(lambda *args: progress.append(args))
    changed = set()
    index.files_changed.connect(changed.update)
    try:
        index.ensure(paths, priority_paths=paths[-1:])
        assert index.is_loading()
        deadline = time.monotonic() + 10
        while changed != set(paths) and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(0.01)
        assert changed == set(paths)
        assert all(index.is_loaded(path) for path in paths)
        assert not index.is_loading()
        assert progress[-1] == (0, 0)
        # Loaded files are not requested again.
        index.ensure(paths)
        assert not index.is_loading()
    finally:
        index.stop()


@pytest.mark.parametrize("stage", ["stat", "regions", "metadata"])
def test_loader_stops_during_blocked_io_without_using_store_afterward(
        qapp, image, monkeypatch, stage):
    entered, release, completed = (threading.Event() for _ in range(3))
    store = FakeStore()
    store_closed = threading.Event()
    writes = []
    original_write = store.set_regions_record

    def write(*args):
        assert not store_closed.is_set()
        writes.append(args)
        original_write(*args)

    def block():
        entered.set()
        release.wait(5)
        completed.set()

    original_stat = os.stat

    def stat(path, *args, **kwargs):
        if stage == "stat" and path == image:
            block()
        return original_stat(path, *args, **kwargs)

    def regions(_path):
        if stage == "regions":
            block()
        return [FACE]

    def metadata(_path):
        if stage == "metadata":
            block()
        return SimpleNamespace(tags=[], rating=0)

    monkeypatch.setattr(store, "set_regions_record", write)
    monkeypatch.setattr(regionindex.os, "stat", stat)
    monkeypatch.setattr(regionindex.XmpManager, "load_regions", regions)
    monkeypatch.setattr(regionindex, "load_common_metadata", metadata)
    loader = regionindex.RegionIndexLoader(store)
    loader.request([image])
    loader.start()
    try:
        assert entered.wait(5)
        start = time.monotonic()
        loader.stop()
        assert time.monotonic() - start < 2
        assert not loader.isRunning()
        store_closed.set()
        release.set()
        assert completed.wait(5)
        assert writes == []
    finally:
        release.set()
        loader.stop()


def test_failed_refresh_keeps_existing_regions_and_can_be_retried(
        qapp, image, xmp_regions, monkeypatch):
    index = RegionIndex(None)
    failures = []
    index.read_failed.connect(lambda path, error: failures.append((path, error)))
    try:
        _save(index, image, [FACE])
        previous = index.get(image)

        def fail(_path):
            raise RuntimeError("storage unavailable")

        monkeypatch.setattr(regionindex.XmpManager, "load_regions", fail)
        index.ensure([image], refresh=True)
        deadline = time.monotonic() + 5
        while not failures and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(0.01)
        assert failures == [(image, "storage unavailable")]
        assert index.get(image) == previous
        assert not index.is_loading()

        monkeypatch.setattr(regionindex.XmpManager, "load_regions",
                            lambda _path: [PET])
        index.ensure([image], refresh=True)
        deadline = time.monotonic() + 5
        while index.is_loading() and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(0.01)
        assert not index.is_loading()
        assert [region.name for region in index.get(image).regions] == ["Rex"]
    finally:
        index.stop()


def test_invalidate_reads_a_file_again(qapp, image, xmp_regions):
    index = RegionIndex(FakeStore())
    changed = []
    index.files_changed.connect(changed.extend)
    try:
        _save(index, image, [FACE])
        index.flush()
        changed.clear()
        xmp_regions["regions"][image] = [FACE, PET]
        index.invalidate(image)
        deadline = time.monotonic() + 10
        while not changed and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(0.01)
        assert [r.name for r in index.get(image).regions] == ["Joe", "Rex"]
    finally:
        index.stop()


def test_results_of_superseded_requests_are_ignored(qapp, image):
    """A read started before an invalidation must not win over the new one."""
    from bagheeraview.core.regionutils import FileRegions, regions_from_dicts
    index = RegionIndex(None, start_loader=False)
    try:
        index.ensure([image])
        first_token = index._expected[image]
        index.invalidate(image)  # The file changed while it was being read.
        second_token = index._expected[image]
        assert second_token != first_token
        old = FileRegions(image, 1, 1, 0.0, regions_from_dicts([FACE]))
        new = FileRegions(image, 1, 1, 1.0, regions_from_dicts([FACE, PET]))
        index._on_loaded([(image, old, first_token)])
        assert index.get(image) is None and index.is_loading()
        index._on_loaded([(image, new, second_token)])
        assert index.get(image) is new and not index.is_loading()
    finally:
        index.stop()


@pytest.fixture
def file_tags(monkeypatch):
    """Serve file tags per path instead of reading extended attributes."""
    tags = {}

    def load_common_metadata(path):
        return type("Result", (), {"tags": list(tags.get(path, [])),
                                   "rating": 3})()

    monkeypatch.setattr(regionindex, "load_common_metadata",
                        load_common_metadata)
    return tags


def test_files_with_regions_keep_their_tags(image, tmp_path, xmp_regions,
                                            file_tags):
    file_tags[image] = ["Person/Joe"]
    xmp_regions["regions"][image] = [FACE]
    file_regions = read_file_regions(image, FakeStore())
    assert file_regions.item_data() == (os.stat(image).st_mtime,
                                        ["Person/Joe"], 3)
    # Files without regions do not need their tags.
    empty = tmp_path / "empty.jpg"
    empty.write_bytes(b"x")
    assert read_file_regions(str(empty)).item_data() is None


def test_tags_changed_reads_the_tags_again(qapp, image, xmp_regions,
                                           file_tags):
    index, changes = _make_index()
    try:
        file_tags[image] = ["Person/Joe"]
        _save(index, image, [FACE])
        assert index.item_data(image)[1] == ["Person/Joe"]
        file_tags[image] = ["Person/Joseph"]
        index.tags_changed([image])
        assert index.item_data(image)[1] == ["Person/Joseph"]
    finally:
        index.stop()


def test_refresh_reports_only_changed_files(qapp, tmp_path, xmp_regions,
                                            file_tags):
    paths = []
    for number in range(3):
        path = tmp_path / f"{number}.jpg"
        path.write_bytes(b"x")
        paths.append(str(path))
        xmp_regions["regions"][str(path)] = [FACE]
    index = RegionIndex(FakeStore())
    changed = []
    index.files_changed.connect(changed.extend)
    try:
        index.ensure(paths)
        assert _wait_for_index(index)
        index.flush()
        changed.clear()
        time.sleep(0.01)
        os.chmod(paths[1], 0o600)  # Changed by another application.
        xmp_regions["regions"][paths[1]] = [FACE, PET]
        index.ensure(paths, refresh=True)
        assert index.is_loading()
        assert all(index.is_loaded(path) for path in paths)
        assert _wait_for_index(index)
        index.flush()
        assert changed == [paths[1]]
        assert len(index.get(paths[1]).regions) == 2
    finally:
        index.stop()


def _wait_for_index(index, timeout=10.0):
    deadline = time.monotonic() + timeout
    while index.is_loading() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    QApplication.processEvents()
    return not index.is_loading()


@pytest.fixture
def library(tmp_path):
    """Folders with images, hidden entries and a blacklisted folder."""
    files = ["a.jpg", "notes.txt", ".hidden.jpg", "sub/b.png",
             ".private/c.jpg", "skip/d.jpg", "skip/keep/e.jpg"]
    for name in files:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    return tmp_path


def _names(paths, root):
    return sorted(os.path.relpath(path, root) for path in paths)


def test_library_scanner_reports_the_images(qapp, library):
    from bagheeraview.core.regionindex import RegionLibraryScanner
    scanner = RegionLibraryScanner(((str(library),), (), False, False), 7)
    found, finished = [], []
    scanner.paths_found.connect(lambda paths, gen: found.extend(
        (path, gen) for path in paths))
    scanner.scan_finished.connect(lambda gen, total: finished.append(
        (gen, total)))
    try:
        scanner.start()
        deadline = time.monotonic() + 10
        while not finished and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(0.01)
        assert finished == [(7, 4)]
        assert {gen for _path, gen in found} == {7}
        assert _names([path for path, _gen in found], str(library)) == [
            "a.jpg", "skip/d.jpg", "skip/keep/e.jpg", "sub/b.png"]
    finally:
        scanner.cancel()
