"""The viewer reads the XMP regions of the next image in the preloader.

Reading them opens the file with exiv2; the interface thread did it on every
image change. The preloaded regions are used while the file's st_ctime is
the one read before them (writing metadata always changes it).
"""
import os
import threading
import time

import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from bagheeraview.core import imagecontroller
from bagheeraview.core.imagecontroller import ImageController

REGION = {"name": "Ana", "type": "Face", "x": 0.5, "y": 0.5, "w": 0.2,
          "h": 0.2}


@pytest.fixture
def images(tmp_path):
    QApplication.instance() or QApplication([])
    paths = []
    for name in ("a.png", "b.png"):
        image = QImage(16, 16, QImage.Format_RGB32)
        image.fill(0)
        path = str(tmp_path / name)
        assert image.save(path)
        paths.append(path)
    return paths


@pytest.fixture
def region_reads(monkeypatch):
    reads = []

    def load_regions(path, strict=False):
        reads.append((path, threading.current_thread()))
        return [dict(REGION)]

    monkeypatch.setattr(imagecontroller.XmpManager, "load_regions",
                        load_regions)
    return reads


def _wait_for_preload(controller, index):
    deadline = time.monotonic() + 5
    while controller._cached_next_index != index and \
            time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    assert controller._cached_next_index == index


def test_preloaded_regions_are_used(images, region_reads):
    controller = ImageController(list(images), 0)
    try:
        controller.load_image()
        _wait_for_preload(controller, 1)
        region_reads.clear()

        controller.index = 1
        controller.load_image()

        assert all(thread is not threading.main_thread()
                   for _path, thread in region_reads)
        assert [region["name"] for region in controller.regions] == ["Ana"]
    finally:
        controller.cleanup()


def test_changed_file_regions_are_read_again(images, region_reads):
    controller = ImageController(list(images), 0)
    try:
        controller.load_image()
        _wait_for_preload(controller, 1)
        region_reads.clear()
        # Another program wrote the metadata: st_ctime changes.
        time.sleep(0.01)
        os.utime(images[1])

        controller.index = 1
        controller.load_image()

        assert (images[1], threading.main_thread()) in region_reads
    finally:
        controller.cleanup()


def test_preloader_stop_does_not_wait_for_blocked_read(images, monkeypatch):
    entered, release = threading.Event(), threading.Event()

    def blocked_read(_path):
        entered.set()
        release.wait(5)
        return QImage()

    monkeypatch.setattr(imagecontroller, "read_image", blocked_read)
    worker = imagecontroller.ImagePreloader()
    worker.start()
    try:
        worker.request_load(images[0], 0)
        assert entered.wait(5)
        started = time.monotonic()
        worker.stop()
        assert time.monotonic() - started < 2
        assert worker.isFinished()
    finally:
        release.set()
        worker.stop()
