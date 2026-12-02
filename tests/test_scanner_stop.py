"""The scanners stop at once even while a worker is stuck reading a file.

Reading a file on a slow or disconnected mount can take minutes, and the
interface waits for the scanners when it stops them (changing folder,
closing the application).
"""
import threading
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QRunnable, QThreadPool
from PySide6.QtWidgets import QApplication

from bagheeraview.core import imagescanner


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
