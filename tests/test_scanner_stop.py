"""The scanners stop at once even while a worker is stuck reading a file.

Reading a file on a slow or disconnected mount can take minutes, and the
interface waits for the scanners when it stops them (changing folder,
closing the application).
"""
import threading
import time
import os
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image
from PySide6.QtCore import QMutex, QRunnable, QSemaphore, QThreadPool
from PySide6.QtWidgets import QApplication

from bagheeraview.core import duplicatecache, imagescanner, utils
from bagheeraview.core.constants import APP_CONFIG


@pytest.fixture
def stuck_worker(monkeypatch):
    """Replace ScannerWorker with one that blocks until released."""
    started = threading.Event()
    release = threading.Event()

    class StuckWorker(QRunnable):
        def __init__(self, _cache, path, semaphore=None, **_kwargs):
            super().__init__()
            self.path = path
            self.semaphore = semaphore
            self.done = False
            self.result = None
            self.thumbnail_generated = False

        def shutdown(self):
            pass  # A blocked read does not see the flag.

        def run(self):
            started.set()
            release.wait(10)
            self.done = True
            if self.semaphore:
                self.semaphore.release()

    monkeypatch.setattr(imagescanner, "ScannerWorker", StuckWorker)
    workers = SimpleNamespace(started=started, release=release)
    try:
        yield workers
    finally:
        release.set()
        QThreadPool.globalInstance().waitForDone(5000)


def _stopped_within(thread, seconds):
    thread.join(seconds)
    return not thread.is_alive()


def test_hash_workers_release_pool_when_io_is_blocked(
        tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    path = tmp_path / "photo.png"
    Image.new("RGB", (16, 16)).save(path)
    started, release, hashed = (threading.Event() for _ in range(3))
    original_open = Image.open
    original_hash = duplicatecache.imagehash.dhash

    def blocked_open(*args, **kwargs):
        started.set()
        release.wait(5)
        return original_open(*args, **kwargs)

    def hash_image(image):
        try:
            return original_hash(image)
        finally:
            hashed.set()

    monkeypatch.setattr(duplicatecache.PIL.Image, "open", blocked_open)
    monkeypatch.setattr(duplicatecache.imagehash, "dhash", hash_image)
    monkeypatch.setattr(utils, "_abandonable_slots", threading.BoundedSemaphore(1))
    detector = SimpleNamespace(_is_running=True)
    results, errors = {}, []
    semaphore = QSemaphore()
    pool = QThreadPool()
    pool.setMaxThreadCount(2)
    for _ in range(2):
        pool.start(duplicatecache.HashWorker(
            str(path), detector, results, QMutex(), semaphore, errors))
    try:
        assert started.wait(5)
        detector._is_running = False
        assert pool.waitForDone(2000)
        assert semaphore.available() == 2
        assert results == {}
        assert errors == []
        release.set()
        assert hashed.wait(5)
        assert results == {}
    finally:
        detector._is_running = False
        release.set()
        assert pool.waitForDone(5000)


@pytest.mark.parametrize("blocked_call", ["open", "fstat"])
def test_scanner_worker_releases_pool_during_blocked_image_open(
        tmp_path, monkeypatch, blocked_call):
    QApplication.instance() or QApplication([])
    path = str(tmp_path / "image.jpg")
    (tmp_path / "image.jpg").touch()
    entered, release, closed = (threading.Event() for _ in range(3))
    original_open, original_fstat, original_close = os.open, os.fstat, os.close
    opened = []

    def open_file(name, flags, *args, **kwargs):
        if name != path:
            return original_open(name, flags, *args, **kwargs)
        if blocked_call == "open":
            entered.set()
            release.wait(5)
        fd = original_open(name, flags, *args, **kwargs)
        opened.append(fd)
        return fd

    def stat_file(fd):
        if opened and fd == opened[0] and blocked_call == "fstat":
            entered.set()
            release.wait(5)
        return original_fstat(fd)

    def close_file(fd):
        original_close(fd)
        if opened and fd == opened[0]:
            closed.set()

    monkeypatch.setattr(imagescanner.os, "open", open_file)
    monkeypatch.setattr(imagescanner.os, "fstat", stat_file)
    monkeypatch.setattr(imagescanner.os, "close", close_file)
    cache = Mock()
    semaphore, pool = QSemaphore(), QThreadPool()
    worker = imagescanner.ScannerWorker(cache, path, semaphore=semaphore)
    worker.setAutoDelete(False)
    pool.start(worker)
    try:
        assert entered.wait(2)
        worker.shutdown()
        assert pool.waitForDone(2000)
        assert semaphore.available() == 1
        assert worker.done and worker.result is None
        cache.assert_not_called()
        assert not cache.method_calls
        assert not closed.is_set()
        release.set()
        assert closed.wait(2)
        assert not cache.method_calls
    finally:
        release.set()
        assert pool.waitForDone(5000)


def test_cancelled_scanner_open_closes_the_late_descriptor(tmp_path, monkeypatch):
    path = str(tmp_path / "image.jpg")
    (tmp_path / "image.jpg").touch()
    release, descriptors, closed = threading.Event(), [], threading.Event()

    def blocked_open(name, flags):
        release.wait(5)
        fd = os.open(name, flags)
        descriptors.append(fd)
        return fd

    def close(fd):
        os.close(fd)
        closed.set()

    monkeypatch.setattr(imagescanner, "os", SimpleNamespace(
        open=blocked_open, fstat=os.fstat, close=close, O_RDONLY=os.O_RDONLY))
    stop = threading.Event()
    threading.Timer(0.2, stop.set).start()
    assert imagescanner._open_scan_image(path, stop.is_set) is None
    release.set()
    assert closed.wait(5)
    with pytest.raises(OSError):
        os.fstat(descriptors[0])


def test_scanner_open_returns_the_descriptor(tmp_path):
    path = tmp_path / "image.jpg"
    path.write_bytes(b"data")
    fd, stat_result = imagescanner._open_scan_image(str(path), lambda: False)
    try:
        assert stat_result.st_size == 4 and os.read(fd, 4) == b"data"
    finally:
        os.close(fd)


def test_hash_workers_wait_for_bounded_capacity(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    paths = [tmp_path / f"{number}.png" for number in range(2)]
    for path in paths:
        Image.new("RGB", (16, 16)).save(path)
    monkeypatch.setattr(utils, "_abandonable_slots", threading.BoundedSemaphore(1))
    detector = SimpleNamespace(_is_running=True)
    results, errors = {}, []
    mutex, semaphore = QMutex(), QSemaphore()
    pool = QThreadPool()
    pool.setMaxThreadCount(2)
    for path in paths:
        pool.start(duplicatecache.HashWorker(
            str(path), detector, results, mutex, semaphore, errors))
    assert pool.waitForDone(5000)
    assert semaphore.available() == 2
    assert set(results) == {str(path) for path in paths}
    assert errors == []


def test_image_scanner_stops_waiting_for_a_stuck_worker(stuck_worker):
    QApplication.instance() or QApplication([])
    scanner = imagescanner.ImageScanner(None, ["/slow/mount"])
    scanner.all_files = ["/slow/mount/a.jpg"]
    scanner._seen_files = set(scanner.all_files)
    thread = threading.Thread(target=scanner._process_images, args=(0, 10),
                              daemon=True)
    thread.start()
    assert stuck_worker.started.wait(5)

    scanner._is_running = False
    assert _stopped_within(thread, 3)

    # The worker is kept alive while it runs, then forgotten.
    pool = scanner.pool
    stuck = [w for w in imagescanner._abandoned_workers
             if w.path == "/slow/mount/a.jpg"]
    assert len(stuck) == 1
    assert scanner._current_workers == []
    stuck_worker.release.set()
    assert pool.waitForDone(5000)
    imagescanner._abandon_workers(pool, [])
    assert stuck[0] not in imagescanner._abandoned_workers


def test_thumbnail_generator_stop_returns_with_a_stuck_worker(stuck_worker):
    QApplication.instance() or QApplication([])
    manager = SimpleNamespace(get_pool=QThreadPool.globalInstance)
    generator = imagescanner.ThumbnailGenerator(
        None, ["/slow/mount/a.jpg"], 256, manager)
    generator.start()
    assert stuck_worker.started.wait(5)

    began = time.monotonic()
    generator.stop()

    assert time.monotonic() - began < 3
    assert not generator.isRunning()


def test_viewers_get_the_files_sorted_without_resorting(monkeypatch):
    """New paths are merged into the sorted list of the previous update."""
    from PySide6.QtCore import QObject

    QApplication.instance() or QApplication([])

    class FakeViewer(QObject):
        def __init__(self):
            super().__init__()
            self.lists = []

        def update_image_list(self, files):
            self.lists.append(files)

    monkeypatch.setattr(imagescanner, "ImageViewer", FakeViewer)
    viewer = FakeViewer()
    scanner = SimpleNamespace(_viewers=[viewer], _last_update_time=0.0,
                              all_files=["/c", "/a"], _sorted_files=[],
                              _sorted_count=0)

    imagescanner.ImageScanner._update_viewers(scanner, force=True)
    scanner.all_files += ["/b", "/0"]
    imagescanner.ImageScanner._update_viewers(scanner, force=True)
    QApplication.processEvents()

    assert viewer.lists == [["/a", "/c"], ["/0", "/a", "/b", "/c"]]
    # A viewer changing its list (a rename) does not change the scanner's.
    viewer.lists[-1][0] = "/renamed"
    assert scanner._sorted_files == ["/0", "/a", "/b", "/c"]


@pytest.fixture
def scan_workers(monkeypatch):
    """Run ScannerWorker without files; the first path waits until released."""
    started = []
    lock = threading.Lock()
    release_first = threading.Event()

    def run_worker(worker):
        try:
            with lock:
                started.append(worker.path)
            if worker.path.endswith("/00.jpg"):
                release_first.wait(10)
            worker.result = (worker.path, None, 0, [], 0, 1, 1)
        finally:
            worker.done = True
            if worker.semaphore:
                worker.semaphore.release()

    monkeypatch.setattr(imagescanner.ScannerWorker, "run", run_worker)
    monkeypatch.setitem(APP_CONFIG, "generation_threads", 2)  # Chunks of 4.
    monkeypatch.setitem(APP_CONFIG, "scan_batch_size", 1000)
    workers = SimpleNamespace(started=started, release_first=release_first)
    try:
        yield workers
    finally:
        release_first.set()


def _scanner(count):
    QApplication.instance() or QApplication([])
    paths = [f"/photos/{index:02d}.jpg" for index in range(count)]
    scanner = imagescanner.ImageScanner(None, ["/photos"])
    scanner.all_files = list(paths)
    scanner._seen_files = set(paths)
    return scanner, paths


def test_next_chunk_runs_while_a_slow_file_holds_the_current_one(scan_workers):
    """Threads that finish early start on the next chunk; results stay in order."""
    scanner, paths = _scanner(12)
    found = []
    scanner.images_found.connect(found.extend)
    thread = threading.Thread(target=scanner._process_images, args=(0, 0),
                              daemon=True)
    thread.start()
    deadline = time.monotonic() + 5
    # The first file is held, but the files of the second chunk are started.
    while not set(paths[4:8]) <= set(scan_workers.started) and \
            time.monotonic() < deadline:
        time.sleep(0.01)
    assert set(paths[4:8]) <= set(scan_workers.started)

    scan_workers.release_first.set()
    thread.join(5)
    assert not thread.is_alive()
    QApplication.processEvents()  # Signals emitted from the other thread.
    assert sorted(scan_workers.started) == paths  # Each file once.
    assert [item[0] for item in found] == paths  # In order.
    assert scanner.count == len(paths)
    assert scanner.index == len(paths)


def test_load_limit_handles_the_chunk_queued_ahead(scan_workers):
    """Stopping at the load limit processes the queued chunk first."""
    scan_workers.release_first.set()
    scanner, paths = _scanner(20)
    found, more = [], []
    scanner.images_found.connect(found.extend)
    scanner.more_files_available.connect(
        lambda index, total: more.append((index, total)))

    scanner._process_images(0, 4)

    loaded = [item[0] for item in found]
    assert loaded == paths[:len(loaded)]
    assert more == [(len(loaded), len(paths))]
    assert scanner.index == len(loaded)

    scanner._process_images(scanner.index, 0)
    assert [item[0] for item in found] == paths
    assert sorted(scan_workers.started) == paths  # Nothing scanned twice.


def _fd_is_open(fd):
    try:
        os.fstat(fd)
    except OSError:
        return False
    return True


def _image_files(tmp_path, count):
    paths = []
    for number in range(count):
        path = tmp_path / f"{number}.jpg"
        path.write_bytes(b"x" * number)
        paths.append(str(path))
    return paths


def _wait_until(condition, seconds=5):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.01)


def test_open_ahead_hands_over_the_files_of_its_window(tmp_path):
    files = _image_files(tmp_path, 6) + [str(tmp_path / "notes.txt")]
    opener = imagescanner._OpenAhead(files, 0, depth=3)
    try:
        opener.advance(0)
        fd, stat_result = opener.take(files[2], lambda: False)
        try:
            assert stat_result.st_size == 2
        finally:
            os.close(fd)
        # Out of the window, or not an image: the worker opens it itself.
        assert opener.take(files[4], lambda: False) is None
        assert opener.take(files[6], lambda: False) is None
        opener.advance(3)
        fd, _ = opener.take(files[4], lambda: False)
        os.close(fd)
    finally:
        opener.close()


def test_open_ahead_closes_the_files_nobody_took(tmp_path, monkeypatch):
    files = _image_files(tmp_path, 4)
    opened = []
    real_open = os.open

    def tracked_open(path, flags, *args):
        fd = real_open(path, flags, *args)
        if path in files:
            opened.append(fd)
        return fd

    monkeypatch.setattr(imagescanner.os, "open", tracked_open)
    opener = imagescanner._OpenAhead(files, 0, depth=4)
    opener.advance(0)
    _wait_until(lambda: len(opened) == 4 and not opener._running)
    fd, _ = opener.take(files[1], lambda: False)
    os.close(fd)
    # Files left behind by the scan (processed by priority) are closed.
    opener.release_before(1)
    assert not _fd_is_open(opened[0])
    assert opener.take(files[0], lambda: False) is None
    assert _fd_is_open(opened[2]) and _fd_is_open(opened[3])
    opener.close()
    assert not any(_fd_is_open(fd) for fd in opened[2:])


def test_open_ahead_closes_files_opened_after_it_closed(tmp_path, monkeypatch):
    files = _image_files(tmp_path, 2)
    release, entered, opened = threading.Event(), threading.Event(), []
    real_open = os.open

    def blocked_open(path, flags, *args):
        if path in files:
            entered.set()
            release.wait(5)
            opened.append(real_open(path, flags, *args))
            return opened[-1]
        return real_open(path, flags, *args)

    monkeypatch.setattr(imagescanner.os, "open", blocked_open)
    opener = imagescanner._OpenAhead(files, 0, depth=2)
    opener.advance(0)
    assert entered.wait(5)
    opener.close()
    release.set()
    _wait_until(lambda: not opener._running)
    assert len(opened) == 1 and not _fd_is_open(opened[0])


def test_open_ahead_does_not_stall_workers_on_a_blocked_file(tmp_path, monkeypatch):
    files = _image_files(tmp_path, 3)
    release = threading.Event()
    real_open = os.open

    def blocked_open(path, flags, *args):
        if path == files[0]:
            release.wait(5)
        return real_open(path, flags, *args)

    monkeypatch.setattr(imagescanner.os, "open", blocked_open)
    monkeypatch.setattr(imagescanner, "_OPENED_AHEAD_WAIT_SECONDS", 0.2)
    opener = imagescanner._OpenAhead(files, 0, depth=3)
    try:
        opener.advance(0)
        begin = time.monotonic()
        assert opener.take(files[1], lambda: False) is None
        assert 0.15 < time.monotonic() - begin < 2
        # The others no longer wait for a blocked opener.
        begin = time.monotonic()
        assert opener.take(files[2], lambda: False) is None
        assert time.monotonic() - begin < 0.1
        # A worker stopping does not wait either.
        opener._stalled = False
        begin = time.monotonic()
        assert opener.take(files[2], lambda: True) is None
        assert time.monotonic() - begin < 0.1
    finally:
        release.set()
        opener.close()


def test_open_ahead_reports_open_errors(tmp_path):
    missing = str(tmp_path / "missing.jpg")
    opener = imagescanner._OpenAhead([missing], 0, depth=1)
    try:
        opener.advance(0)
        with pytest.raises(FileNotFoundError):
            opener.take(missing, lambda: False)
    finally:
        opener.close()


def test_open_ahead_without_a_free_slot_leaves_files_to_workers(tmp_path, monkeypatch):
    files = _image_files(tmp_path, 1)
    monkeypatch.setattr(utils, "_abandonable_slots", threading.BoundedSemaphore(1))
    utils._abandonable_slots.acquire()
    opener = imagescanner._OpenAhead(files, 0, depth=1)
    opener.advance(0)
    begin = time.monotonic()
    assert opener.take(files[0], lambda: False) is None
    assert time.monotonic() - begin < 0.1
    opener.close()


def _open_files_in(folder):
    found = []
    for fd in os.listdir("/proc/self/fd"):
        try:
            target = os.readlink(f"/proc/self/fd/{fd}")
        except OSError:
            continue
        if target.startswith(str(folder) + os.sep):
            found.append(target)
    return found


def test_scan_leaves_no_image_open(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    folder = tmp_path / "photos"
    folder.mkdir()
    for number in range(150):
        Image.new("RGB", (8, 8), (number, 0, 0)).save(folder / f"{number:03}.png")
    cache = imagescanner.ThumbnailCache()
    pool = QThreadPool()
    pool.setMaxThreadCount(2)
    try:
        for prioritized in (False, True):
            scanner = imagescanner.ImageScanner(
                cache, [str(folder)], thread_pool_manager=None, viewers=[],
                target_sizes=[], scan_max_level=0)
            scanner.pool = pool
            scanner.set_auto_load(True)
            found, finished = [], []
            scanner.images_found.connect(found.extend)
            scanner.finished_scan.connect(finished.append)
            if prioritized:
                # Files processed first by priority are left behind by the
                # scan position; their files opened ahead must be closed.
                scanner.images_found.connect(lambda _batch: scanner.prioritize(
                    [str(folder / f"{n:03}.png") for n in range(149, 100, -7)]))
            scanner.start()
            deadline = time.monotonic() + 30
            while not finished:
                assert time.monotonic() < deadline
                app.processEvents()
                time.sleep(0.005)
            scanner.stop()
            assert len({item[0] for item in found}) == 150
            _wait_until(lambda: not _open_files_in(folder))
    finally:
        cache.lmdb_close()


def _scan(scanner):
    """Run a scan and return its results, in order."""
    app = QApplication.instance()
    found, finished = [], []
    scanner.images_found.connect(found.extend)
    scanner.finished_scan.connect(finished.append)
    scanner.start()
    try:
        _wait_until(lambda: app.processEvents() or finished, 30)
    finally:
        scanner.stop()
    return found


def test_scan_reads_the_cached_metadata_without_workers(tmp_path, monkeypatch):
    """Only the files with no metadata in the cache need a worker."""
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    started = []
    run_worker = imagescanner.ScannerWorker.run
    monkeypatch.setattr(
        imagescanner.ScannerWorker, "run",
        lambda worker: started.append(worker.path) or run_worker(worker))
    folder = tmp_path / "photos"
    folder.mkdir()
    paths = []
    for number in range(300):
        path = folder / f"{number:03}.png"
        path.write_bytes(b"x")
        paths.append(str(path))
    cache = imagescanner.ThumbnailCache()

    def scan():
        scanner = imagescanner.ImageScanner(
            cache, [str(folder)], viewers=[], target_sizes=[],
            directory_navigation=True)
        scanner.set_auto_load(True)
        return sorted(_scan(scanner))

    def cached(path):
        stat = os.stat(path)
        return cache.get_metadata(stat.st_dev, stat.st_ino, stat.st_ctime)[0]

    try:
        first = scan()
        assert [item[0] for item in first] == paths
        assert sorted(started) == paths
        _wait_until(lambda: all(cached(path) is not None for path in paths))

        started.clear()
        stat = os.stat(paths[7])
        cache.set_metadata(stat.st_dev, stat.st_ino, stat.st_ctime,
                           ["cat"], 8, paths[7])
        _wait_until(lambda: cached(paths[7]) == ["cat"])
        os.chmod(paths[50], 0o640)  # Its cached metadata is outdated.

        second = scan()
        assert started == [paths[50]]
        assert second[7] == (paths[7], None, stat.st_mtime, ["cat"], 8,
                             stat.st_ino, stat.st_dev)
        assert second[:7] + second[8:] == first[:7] + first[8:]
        assert not _open_files_in(folder)
    finally:
        cache.lmdb_close()


def test_a_failed_scan_still_finishes(scan_workers, monkeypatch):
    """The window waits for the end of the scan, whatever happens in it."""
    scan_workers.release_first.set()
    scanner, paths = _scanner(4)
    monkeypatch.setattr(scanner, "scan_files", Mock(side_effect=ValueError))
    monkeypatch.setattr(scanner, "_process_chunks",
                        Mock(side_effect=ValueError))
    assert _scan(scanner) == []  # It does not time out.


def test_open_ahead_peeks_and_drops_files(tmp_path):
    files = _image_files(tmp_path, 3) + [str(tmp_path / "missing.jpg")]
    opener = imagescanner._OpenAhead(files, 0, depth=4)
    opener.advance(0)

    ready = opener.peek(files, lambda: False)

    assert set(ready) == set(files)
    assert [ready[path].st_size for path in files[:3]] == [0, 1, 2]
    assert isinstance(ready[files[3]], OSError)
    opener.drop(files[:2])
    assert _open_files_in(tmp_path) == [files[2]]
    assert opener.take(files[0], lambda: False) is None
    fd, _stat = opener.take(files[2], lambda: False)
    os.close(fd)
    opener.close()


def test_url_with_encoded_characters_is_scanned(tmp_path, monkeypatch):
    folder = tmp_path / "my photos"
    folder.mkdir()
    (folder / "a.jpg").touch()
    cache = SimpleNamespace(get_directory_cache=lambda _path: (0, []),
                            set_directory_cache=lambda *_args: None)
    scanner = imagescanner.ImageScanner(
        cache, [(folder.as_uri())], scan_max_level=0)
    scanner.scan_files()
    assert scanner.all_files == [str(folder / "a.jpg")]
