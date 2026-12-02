"""Library folders: one whitelist/blacklist rule for every feature."""
import os
import random
import threading
import time

import pytest
from PySide6.QtWidgets import QApplication

from bagheeraview.core import imagelibrary
from bagheeraview.core.constants import APP_CONFIG, IMAGE_EXTENSIONS
from bagheeraview.core.duplicatecache import DuplicateDetector
from bagheeraview.core.faiss_worker import FAISSSimilarSearchWorker
from bagheeraview.core.imagelibrary import (
    is_path_allowed, iter_library_images, iter_library_images_background,
    library_settings, parse_folder_list)
from bagheeraview.core.regionindex import RegionLibraryScanner
from bagheeraview.core.settings import DuplicateFileCounter


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def test_parse_folder_list():
    assert parse_folder_list("") == ()
    assert parse_folder_list(None) == ()
    assert parse_folder_list(" /a , ~/b,/a/,, ") == (
        "/a", os.path.expanduser("~/b"))
    assert parse_folder_list(["/a", " /b "]) == ("/a", "/b")


def test_library_settings():
    config = {"duplicate_whitelist": "/a,/b", "duplicate_blacklist": "/a/x",
              "scan_hidden_dirs": True}
    assert library_settings(config) == (("/a", "/b"), ("/a/x",), True, False)


def test_the_closest_entry_decides():
    whitelist, blacklist = ["/p", "/p/x/keep"], ["/p/x", "/p/x/keep/no"]
    assert is_path_allowed("/p/a.jpg", whitelist, blacklist)
    assert not is_path_allowed("/p/x/a.jpg", whitelist, blacklist)
    assert is_path_allowed("/p/x/keep/a.jpg", whitelist, blacklist)
    assert not is_path_allowed("/p/x/keep/no/a.jpg", whitelist, blacklist)
    assert not is_path_allowed("/other/a.jpg", whitelist, blacklist)
    # "/p/xy" is not inside "/p/x".
    assert is_path_allowed("/p/xy/a.jpg", whitelist, blacklist)
    # An entry in both lists counts as blacklisted.
    assert not is_path_allowed("/p/a.jpg", ["/p"], ["/p"])


def _make(root, names):
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")


def _names(paths, root):
    return sorted(os.path.relpath(path, root) for path in paths)


def test_iter_library_images(tmp_path):
    _make(tmp_path, ["a.jpg", "notes.txt", ".hidden.jpg", "sub/b.png",
                     ".private/c.jpg", "skip/d.jpg", "skip/keep/e.jpg",
                     "skip/keep/no/f.jpg"])
    root = str(tmp_path)
    skip = str(tmp_path / "skip")

    # Blacklisted folder inside a whitelisted one; overlapping entries list
    # each image once.
    settings = ((root, str(tmp_path / "sub")), (skip,), False, False)
    assert _names(iter_library_images(settings), root) == ["a.jpg", "sub/b.png"]

    # Hidden files and folders follow the scanner settings.
    settings = ((root,), (skip,), True, True)
    assert _names(iter_library_images(settings), root) == [
        ".hidden.jpg", ".private/c.jpg", "a.jpg", "sub/b.png"]

    # A whitelisted folder inside a blacklisted one is included, and a
    # blacklisted folder inside it is excluded again.
    settings = ((root, str(tmp_path / "skip/keep")),
                (skip, str(tmp_path / "skip/keep/no")), False, False)
    assert _names(iter_library_images(settings), root) == [
        "a.jpg", "skip/keep/e.jpg", "sub/b.png"]

    # Image files can be whitelisted, even inside a blacklisted folder.
    settings = ((str(tmp_path / "skip/d.jpg"),), (skip,), False, False)
    assert _names(iter_library_images(settings), root) == ["skip/d.jpg"]

    # An entry in both lists is excluded; deeper whitelisted entries are not.
    settings = ((skip, str(tmp_path / "skip/keep")), (skip,), False, False)
    assert _names(iter_library_images(settings), root) == [
        "skip/keep/e.jpg", "skip/keep/no/f.jpg"]


def test_iter_library_images_matches_the_rule(tmp_path):
    """The walk gives the images is_path_allowed accepts, for random lists."""
    folders = ["a", "a/b", "a/b/c", "a/d", "e", "e/f", "e/f/g"]
    _make(tmp_path, [f"{folder}/{index}.jpg" for folder in folders
                     for index in range(2)])
    every_image = [os.path.join(dirpath, name)
                   for dirpath, _dirs, files in os.walk(tmp_path)
                   for name in files]
    entries = [str(tmp_path / folder) for folder in folders] + [
        str(tmp_path / "a/b/0.jpg"), str(tmp_path / "e/f/g/1.jpg")]
    rng = random.Random(1234)
    for _attempt in range(200):
        whitelist = rng.sample(entries, rng.randint(1, 4))
        blacklist = rng.sample(entries, rng.randint(0, 4))
        walked = list(iter_library_images(
            (whitelist, blacklist, False, False)))
        assert len(walked) == len(set(walked))
        expected = {path for path in every_image
                    if is_path_allowed(path, whitelist, blacklist)}
        assert set(walked) == expected, (whitelist, blacklist)


def test_every_feature_lists_the_same_images(qapp, tmp_path, monkeypatch):
    _make(tmp_path, ["a.jpg", "sub/b.jpg", "skip/d.jpg", "skip/keep/e.jpg"])
    whitelist = [str(tmp_path), str(tmp_path / "sub"),
                 str(tmp_path / "skip/keep")]
    blacklist = [str(tmp_path / "skip")]
    monkeypatch.setitem(APP_CONFIG, "duplicate_whitelist", ",".join(whitelist))
    monkeypatch.setitem(APP_CONFIG, "duplicate_blacklist", ",".join(blacklist))
    monkeypatch.setitem(APP_CONFIG, "scan_hidden_dirs", False)
    monkeypatch.setitem(APP_CONFIG, "scan_hidden_files", False)
    expected = ["a.jpg", "skip/keep/e.jpg", "sub/b.jpg"]
    root = str(tmp_path)

    # Duplicate detection.
    detector = DuplicateDetector([], None, None, library=library_settings())
    assert detector._list_library()
    assert _names(detector.paths_to_scan, root) == expected
    # Image count of the settings dialog.
    counter = DuplicateFileCounter(whitelist, set(blacklist),
                                   IMAGE_EXTENSIONS)
    counts = []
    counter.finished.connect(counts.append)
    counter.run()
    assert counts == [len(expected)]
    # Similar image search.
    worker = FAISSSimilarSearchWorker(
        str(tmp_path / "a.jpg"), 80, ",".join(whitelist), ",".join(blacklist))
    assert _names(worker._get_all_images(), root) == expected
    # Region browser and batch region detection (all the images).
    assert _names(iter_library_images(library_settings()), root) == expected


def test_background_walk_lists_the_same_images(tmp_path):
    _make(tmp_path, ["a.jpg", "sub/b.jpg", "skip/d.jpg", "skip/keep/e.jpg",
                     "notes.txt"])
    settings = ((str(tmp_path), str(tmp_path / "skip/keep")),
                (str(tmp_path / "skip"),), False, False)

    assert list(iter_library_images_background(settings, lambda: False)) == \
        list(iter_library_images(settings))


def test_background_walk_stops_while_a_folder_is_listed(monkeypatch):
    listing = threading.Event()
    release = threading.Event()

    def slow_walk(_settings, _should_stop, _extensions):
        yield "/library/first.jpg"
        listing.set()
        release.wait(10)  # A folder of a slow mount being listed.
        yield "/library/late.jpg"

    monkeypatch.setattr(imagelibrary, "iter_library_images", slow_walk)
    stop = threading.Event()
    walk = iter_library_images_background(None, stop.is_set)
    try:
        assert next(walk) == "/library/first.jpg"
        assert listing.wait(5)
        stop.set()
        started = time.monotonic()
        assert list(walk) == []
        assert time.monotonic() - started < 2
    finally:
        release.set()


def test_background_walk_raises_the_walk_errors(monkeypatch):
    def broken_walk(_settings, _should_stop, _extensions):
        yield "/library/first.jpg"
        raise OSError("unreadable folder")

    monkeypatch.setattr(imagelibrary, "iter_library_images", broken_walk)
    walk = iter_library_images_background(None, lambda: False)

    assert next(walk) == "/library/first.jpg"
    with pytest.raises(OSError, match="unreadable folder"):
        next(walk)


def test_walk_reports_unreadable_directory(tmp_path, monkeypatch):
    def denied(_path):
        raise PermissionError("directory unavailable")

    monkeypatch.setattr(os, "scandir", denied)
    with pytest.raises(PermissionError, match="directory unavailable"):
        list(iter_library_images(((str(tmp_path),), (), False, False)))


def test_failed_region_scan_reports_error_not_success(qapp, monkeypatch):
    def broken(*_args):
        yield "/first.jpg"
        raise OSError("listing failed")

    monkeypatch.setattr(imagelibrary, "iter_library_images", broken)
    worker = RegionLibraryScanner((("/library",), (), False, False), 42)
    finished, failed = [], []
    worker.scan_finished.connect(lambda *args: finished.append(args))
    worker.scan_failed.connect(lambda *args: failed.append(args))
    worker.run()
    assert not finished
    assert failed == [(42, "listing failed")]


def test_failed_library_count_reports_error(qapp, monkeypatch):
    def broken(*_args):
        raise OSError("listing failed")
        yield

    monkeypatch.setattr(imagelibrary, "iter_library_images", broken)
    worker = DuplicateFileCounter(["/library"], [], IMAGE_EXTENSIONS)
    errors = []
    worker.count_failed.connect(errors.append)
    worker.run()
    assert errors == ["listing failed"]


def test_background_walk_can_stop_with_full_queue(monkeypatch):
    monkeypatch.setattr(imagelibrary, "_BACKGROUND_QUEUE_SIZE", 1)
    monkeypatch.setattr(
        imagelibrary, "iter_library_images",
        lambda *_: iter(str(i) for i in range(1000)))
    stop = threading.Event()
    walk = iter_library_images_background(None, stop.is_set)
    assert next(walk) == "0"
    stop.set()
    walk.close()


def test_abandoned_walks_are_bounded_and_slots_are_released(monkeypatch):
    entered, release = threading.Event(), threading.Event()
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(imagelibrary, "_background_walk_slots", slots)

    def blocked(*_args):
        entered.set()
        release.wait(5)
        yield "/photo.jpg"

    monkeypatch.setattr(imagelibrary, "iter_library_images", blocked)
    stop = threading.Event()
    walk = iter_library_images_background(None, stop.is_set)
    result = []
    consumer = threading.Thread(target=lambda: result.extend(walk))
    consumer.start()
    try:
        assert entered.wait(5)
        stop.set()
        consumer.join(2)
        assert not consumer.is_alive()
        with pytest.raises(RuntimeError, match="Too many library scans"):
            list(iter_library_images_background(None, lambda: False))
        assert list(iter_library_images_background(None, lambda: True)) == []
    finally:
        release.set()
        consumer.join(5)
    assert slots.acquire(timeout=5)
    slots.release()


@pytest.mark.parametrize(
    ("make_thread", "stop"),
    [(lambda: RegionLibraryScanner((("/library",), (), False, False), 1),
      "cancel"),
     (lambda: DuplicateFileCounter(["/library"], set(), IMAGE_EXTENSIONS),
      "stop")],
    ids=["region-browser", "settings-count"])
def test_library_threads_stop_while_a_folder_is_listed(
        qapp, monkeypatch, make_thread, stop):
    listing = threading.Event()
    release = threading.Event()

    def slow_walk(_settings, _should_stop, _extensions):
        listing.set()
        release.wait(10)  # A folder of a slow mount being listed.
        yield "/library/late.jpg"

    monkeypatch.setattr(imagelibrary, "iter_library_images", slow_walk)
    thread = make_thread()
    try:
        thread.start()
        assert listing.wait(5)
        started = time.monotonic()
        getattr(thread, stop)()  # Waits for the thread.
        assert thread.isFinished()
        assert time.monotonic() - started < 2
    finally:
        release.set()


def test_background_walk_waits_for_a_free_slot(monkeypatch):
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(imagelibrary, "_background_walk_slots", slots)
    monkeypatch.setattr(imagelibrary, "iter_library_images",
                        lambda *_args: iter(["/photo.jpg"]))
    assert slots.acquire(blocking=False)
    stop = threading.Event()
    results = {}

    def consume(key, should_stop):
        results[key] = list(iter_library_images_background(None, should_stop))

    waiting = threading.Thread(target=consume, args=("waiting", lambda: False))
    cancelled = threading.Thread(target=consume, args=("cancelled", stop.is_set))
    waiting.start()
    cancelled.start()
    waiting.join(0.3)
    assert waiting.is_alive() and cancelled.is_alive()
    stop.set()
    cancelled.join(2)
    assert results.get("cancelled") == []
    slots.release()
    waiting.join(5)
    assert results.get("waiting") == ["/photo.jpg"]


def test_background_walk_does_not_run_far_ahead_of_its_consumer(monkeypatch):
    monkeypatch.setattr(imagelibrary, "_BACKGROUND_QUEUE_SIZE", 8)
    produced = []

    def listing(*_args):
        for i in range(100):
            produced.append(i)
            yield str(i)

    monkeypatch.setattr(imagelibrary, "iter_library_images", listing)
    walk = iter_library_images_background(None, lambda: False)
    consumed = 0
    for _ in range(20):
        next(walk)
        consumed += 1
        time.sleep(0.02)
        # The queue holds at most 8 paths, plus the one being sent.
        assert len(produced) <= consumed + 9
    assert [int(p) for p in walk] == list(range(20, 100))
