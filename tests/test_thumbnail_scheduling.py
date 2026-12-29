import gc
import json
import os
import random
import struct
import threading
import time
import weakref
from collections import deque
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QObject, Signal, Qt
from PySide6.QtGui import QColor, QIcon, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bagheeraview.core import (
    app, filesystemwatcher, imagescanner, imageviewer, metadatamanager,
    utils)
from bagheeraview.core.constants import (
    APP_CONFIG, IMAGE_DATA_ROLE, ITEM_TYPE_ROLE,
)
from bagheeraview.core.i18n import i18nc


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def _same_colour(colour, expected):
    """Whether two colours are equal but for the rounding of a JPEG."""
    return all(abs(one - other) <= 3 for one, other in zip(
        colour.getRgb(), QColor(expected).getRgb()))


def test_filmstrip_reuses_file_identity_for_cache_lookup(qapp, tmp_path):
    path = tmp_path / "photo.jpg"
    path.touch()
    st = path.stat()
    cache = Mock()
    cache.get_thumbnail.return_value = SimpleNamespace(image=QImage())
    loader = imageviewer.FilmstripLoader(cache, [(0, str(path))], 128)
    loader.start()
    assert loader.wait(5000)
    cache.get_thumbnail.assert_called_once_with(
        str(path), 128, curr_mtime=st.st_mtime,
        inode=st.st_ino, device_id=st.st_dev)


def test_filmstrip_priority_tracks_changed_targets_without_losing_items():
    rng = random.Random(12)
    indices = rng.sample(range(3000), 300)
    items = [(index, str(index)) for index in indices]
    pending = imageviewer._FilmstripPriority(reversed(items))
    remaining = set(indices)
    while remaining:
        target = rng.randrange(-100, 3100)
        index, path = pending.pop_nearest(target)
        assert path == str(index)
        assert abs(index - target) == min(abs(item - target) for item in remaining)
        remaining.remove(index)
    assert pending.remaining == 0


def test_filmstrip_loader_reprioritizes_after_current_read(qapp, tmp_path):
    paths = [tmp_path / f"{index}.jpg" for index in range(10)]
    for path in paths:
        path.touch()
    entered, release = threading.Event(), threading.Event()
    seen = []

    def get_thumbnail(path, *_args, **_kwargs):
        seen.append(path)
        if len(seen) == 1:
            entered.set()
            release.wait(5)
        return SimpleNamespace(image=QImage())

    cache = SimpleNamespace(get_thumbnail=get_thumbnail)
    loader = imageviewer.FilmstripLoader(
        cache, [(index, str(path)) for index, path in enumerate(paths)], 128)
    loader.start()
    try:
        assert entered.wait(5)
        loader.set_target_index(9)
        release.set()
        assert loader.wait(5000)
        assert seen[:2] == [str(paths[0]), str(paths[9])]
        assert set(seen) == {str(path) for path in paths}
        assert loader.items == []
    finally:
        release.set()
        loader.stop()


def test_filmstrip_stop_abandons_blocked_stat_without_touching_cache(
        qapp, tmp_path, monkeypatch):
    path = str(tmp_path / "photo.jpg")
    (tmp_path / "photo.jpg").touch()
    entered, release, completed = (threading.Event() for _ in range(3))
    original_stat = os.stat

    def blocked_stat(name, *args, **kwargs):
        if name == path:
            entered.set()
            release.wait(5)
            completed.set()
        return original_stat(name, *args, **kwargs)

    monkeypatch.setattr(imageviewer.os, "stat", blocked_stat)
    cache = Mock()
    loader = imageviewer.FilmstripLoader(cache, [(0, path)], 128)
    loader.start()
    try:
        assert entered.wait(5)
        begin = time.monotonic()
        loader.stop()
        assert time.monotonic() - begin < 2
        assert not loader.isRunning()
        release.set()
        assert completed.wait(5)
        cache.get_thumbnail.assert_not_called()
    finally:
        release.set()
        loader.stop()


def test_generator_replaces_priority_without_losing_background_work():
    generator = imagescanner.ThumbnailGenerator(
        None, ["a", "b", "c", "d", "e"], 128, None)

    generator.prioritize(["c", "d", "c"])
    assert generator._take_batch(1) == ["c"]
    generator.prioritize(["e"])
    assert generator._take_batch(2) == ["e", "a"]
    assert generator._take_batch(3) == ["b", "d"]
    assert generator._take_batch(1) == []


def test_generator_can_requeue_a_changed_inflight_image():
    generator = imagescanner.ThumbnailGenerator(
        None, ["a", "b"], 128, None)

    assert generator._take_batch(1) == ["a"]
    assert generator.add_paths(["a", "c"])
    generator.prioritize(["a", "c"])
    assert generator._take_batch(3) == ["a", "c", "b"]
    assert generator._take_batch(1) == []
    assert not generator.add_paths(["d"])


def test_changed_image_is_queued_without_discarding_background_work():
    generator = Mock(size=128)
    generator.isRunning.return_value = True
    generator.add_paths.return_value = True
    window = SimpleNamespace(
        _is_loading=False, current_thumb_size=128,
        _get_tier_for_size=lambda size: size,
        thumbnail_generator=generator,
        _priority_thumbnail_paths=lambda: ["visible"],
        generate_missing_thumbnails=Mock())

    app.MainWindow._queue_thumbnail_refresh(window, "changed")

    generator.add_paths.assert_called_once_with(["changed"])
    generator.prioritize.assert_called_once_with(["changed", "visible"])
    window.generate_missing_thumbnails.assert_not_called()


def test_regeneration_restarts_active_background_work_after_invalidation(qapp):
    events = []
    generator = Mock(force_thumbnail_refresh=False)
    generator.isRunning.return_value = True
    # The old generation is not waited for (its results are ignored).
    generator.stop.side_effect = lambda timeout_ms=None: events.append(
        ("stop", timeout_ms))
    cache = Mock()
    cache.invalidate_path.side_effect = lambda path: events.append(("invalidate", path))
    restarted = Mock()
    window = SimpleNamespace(
        thumbnail_generator=generator, _thumbnail_generation=0, cache=cache,
        found_items_data=[("changed", None), ("other", None)],
        _model_update_queue=deque(), _path_to_model_index={},
        thumbnail_view=Mock(), current_thumb_size=128,
        _get_tier_for_size=lambda size: size,
        get_all_image_paths=lambda: ["changed", "other"],
        _priority_thumbnail_paths=lambda: ["other"])

    def start(paths, size, force_thumbnail_refresh=False):
        events.append(("start", paths, size, force_thumbnail_refresh))
        window.thumbnail_generator = restarted

    window._start_thumbnail_generator = start
    app.MainWindow.regenerate_thumbnail(window, "changed")

    assert events == [
        ("stop", 0), ("invalidate", "changed"),
        ("start", ["changed", "other"], 128, False),
    ]
    restarted.prioritize.assert_called_once_with(["changed", "other"])
    assert isinstance(window._model_update_queue, deque)


def test_metadata_only_batches_are_cached(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    path = tmp_path / "image.png"
    path.touch()
    stat = path.stat()
    cache = imagescanner.ThumbnailCache()
    try:
        cache._batch_write_to_lmdb([
            (stat.st_dev, struct.pack("Q", stat.st_ino), None, stat.st_mtime,
             -1, None, (["Person/Ada"], 4, str(path)))
        ])
        assert cache.get_metadata(stat.st_dev, stat.st_ino, stat.st_mtime) == (
            ["Person/Ada"], 4, str(path))
    finally:
        cache.lmdb_close()


@pytest.mark.parametrize(
    ("extension", "legacy_usable"),
    [(".jpg", True), (".png", False), (".webp", False), (".nrw", False)])
def test_legacy_orientation_sensitive_thumbnails_are_regenerated(
        qapp, tmp_path, monkeypatch, extension, legacy_usable):
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    path = tmp_path / f"image{extension}"
    path.touch()
    stat = path.stat()
    inode = struct.pack("Q", stat.st_ino)
    image = QImage(16, 16, QImage.Format_RGB32)
    image.fill(Qt.red)
    cache = imagescanner.ThumbnailCache()
    try:
        path_bytes = str(path).encode()
        payload = (struct.pack("d", stat.st_mtime) + b"PTH\0" +
                   struct.pack("I", len(path_bytes)) + path_bytes +
                   cache._image_to_bytes(image))
        with cache._lmdb_env.begin(write=True) as txn:
            db = cache._get_device_db(stat.st_dev, 128, write=True, txn=txn)
            txn.put(inode, payload, db=db)
        assert bool(cache.get_thumbnail(str(path), 128).image) == legacy_usable

        if not legacy_usable:
            cache._batch_write_to_lmdb([
                (stat.st_dev, inode, image, stat.st_mtime, 128, str(path))])
            assert cache.get_thumbnail(str(path), 128).image
    finally:
        cache.lmdb_close()


def test_invalidation_waits_for_inflight_disk_write(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    path = tmp_path / "image.png"
    image = QImage(16, 16, QImage.Format_RGB32)
    image.fill(Qt.red)
    assert image.save(str(path))
    stat = path.stat()
    other_path = tmp_path / "other.png"
    assert image.save(str(other_path))
    other_stat = other_path.stat()
    cache = imagescanner.ThumbnailCache()
    writing = threading.Event()
    release = threading.Event()
    invalidated = threading.Event()
    original_write = cache._batch_write_to_lmdb

    def delayed_write(batch):
        writing.set()
        if not release.wait(10):
            raise TimeoutError("thumbnail write was not released")
        original_write(batch)

    monkeypatch.setattr(cache, "_batch_write_to_lmdb", delayed_write)
    thread = None
    try:
        cache.set_thumbnail(str(path), image, stat.st_mtime, 128,
                            inode=stat.st_ino, device_id=stat.st_dev)
        assert writing.wait(5)
        cache.set_thumbnail(str(path), image, stat.st_mtime, 256,
                            inode=stat.st_ino, device_id=stat.st_dev)
        cache.set_thumbnail(str(other_path), image, other_stat.st_mtime, 128,
                            inode=other_stat.st_ino, device_id=other_stat.st_dev)

        def invalidate():
            cache.invalidate_path(str(path))
            invalidated.set()

        thread = threading.Thread(target=invalidate)
        thread.start()
        assert not invalidated.wait(0.1)
        release.set()
        thread.join(5)
        assert invalidated.is_set()
        assert not cache.get_thumbnail(str(path), 128).image
        assert not cache._check_disk_cache(
            str(path), [128, 256], stat.st_mtime, stat.st_dev,
            struct.pack("Q", stat.st_ino)).image
        cache.lmdb_close()
        cache.lmdb_open()
        assert not cache.get_thumbnail(str(path), 256).image
        assert cache._check_disk_cache(
            str(other_path), [128], other_stat.st_mtime,
            other_stat.st_dev, struct.pack("Q", other_stat.st_ino)).image
    finally:
        release.set()
        if thread:
            thread.join(10)
        cache.lmdb_close()


@pytest.mark.parametrize(
    ("force_refresh", "expected_generations"), [(False, 0), (True, 1)])
def test_thumbnail_generator_tracks_cache_hits_and_regeneration(
        qapp, tmp_path, monkeypatch, force_refresh, expected_generations):
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    path = tmp_path / "image.png"
    image = QImage(16, 16, QImage.Format_RGB32)
    image.fill(Qt.red)
    assert image.save(str(path))
    stat = path.stat()
    cache = imagescanner.ThumbnailCache()
    pool = imagescanner.ThreadPoolManager()
    generated = Mock(return_value=image)
    monkeypatch.setattr(imagescanner, "generate_thumbnail", generated)
    generator = None
    try:
        cache.set_thumbnail(str(path), image, stat.st_mtime, 128,
                            inode=stat.st_ino, device_id=stat.st_dev)
        generator = imagescanner.ThumbnailGenerator(
            cache, [str(path)], 128, pool,
            force_thumbnail_refresh=force_refresh)
        generator.start()
        deadline = time.monotonic() + 10
        while generator.isRunning() and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        assert not generator.isRunning()
        assert generated.call_count == expected_generations
        assert generator.generated_count == expected_generations
    finally:
        if generator and generator.isRunning():
            generator.stop()
        cache.lmdb_close()


def _wait_for(predicate, timeout=10):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    return predicate()


@pytest.fixture
def image_window(qapp, tmp_path, monkeypatch):
    """The main window with three images and their thumbnails."""
    images = tmp_path / "images"
    images.mkdir()
    for name in "abc":
        image = QImage(16, 16, QImage.Format_RGB32)
        image.fill(Qt.green)
        assert image.save(str(images / f"{name}.png"))
    monkeypatch.setattr(app, "CONFIG_PATH", str(tmp_path / "config"))
    monkeypatch.setattr(app, "HISTORY_PATH", str(tmp_path / "history"))
    monkeypatch.setattr(app, "BOOKMARKS_PATH", str(tmp_path / "bookmarks"))
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    monkeypatch.setattr(filesystemwatcher, "HAVE_WATCHDOG", False)
    monkeypatch.setattr(metadatamanager, "set_app_modified_callback", lambda _: None)
    monkeypatch.setattr(app.MainWindow, "save_config", lambda self: None)
    window = app.MainWindow(
        imagescanner.ThumbnailCache(), [str(images)],
        imagescanner.ThreadPoolManager(), None)
    assert _wait_for(lambda: not window._is_loading
                     and window.thumbnail_generator is not None
                     and not window.thumbnail_generator.isRunning())
    try:
        yield window
    finally:
        window.perform_shutdown()
        window.deleteLater()
        qapp.processEvents()


def test_the_generators_replaced_are_freed(image_window):
    """What was connected to their signals kept them, each with its paths."""
    window = image_window
    generators = []
    for size in (256, 512, 128, 256):
        generators.append(weakref.ref(window.thumbnail_generator))
        window.generate_missing_thumbnails(size, force_thumbnail_refresh=True)
        assert _wait_for(lambda: not window.thumbnail_generator.isRunning())
        QApplication.processEvents()
        # The current one still tells what it does.
        assert window.thumbnail_generator.generated_count == 3
        assert window.status_lbl.text() == i18nc(
            "@label", "High-res thumbnails generated.")
        window.status_lbl.clear()
    gc.collect()
    assert [generator() for generator in generators] == [None] * 4


def test_a_generator_replaced_while_it_runs_ends_before_it_is_freed(
        image_window, monkeypatch):
    """Destroying a thread that is running aborts the application."""
    window = image_window
    entered, release = threading.Event(), threading.Event()

    def blocked(_self):
        if not entered.is_set():
            entered.set()
            release.wait(10)

    monkeypatch.setattr(
        imagescanner.ThumbnailGenerator, "_leave_out_stored", blocked)
    try:
        window.generate_missing_thumbnails(256)
        assert entered.wait(5)
        replaced = weakref.ref(window.thumbnail_generator)
        window.generate_missing_thumbnails(512, force_thumbnail_refresh=True)
        assert window.thumbnail_generator is not replaced()
        assert _wait_for(lambda: not window.thumbnail_generator.isRunning())
        QApplication.processEvents()
        gc.collect()
        assert replaced().isRunning()
        assert replaced() in utils.lingering_threads()

        # Nothing that it says is shown now.
        window.status_lbl.setText("unchanged")
        replaced().generated_count = 1
        replaced().progress.emit(1, 3)
        replaced().generation_complete.emit()
        QApplication.processEvents()
        assert window.status_lbl.text() == "unchanged"
    finally:
        release.set()
    assert _wait_for(lambda: replaced() is None)


def test_context_regeneration_replaces_cached_tiers_and_updates_view(
        qapp, tmp_path, monkeypatch):
    images = tmp_path / "images"
    images.mkdir()
    path = str(images / "image.png")
    image = QImage(16, 16, QImage.Format_RGB32)
    image.fill(Qt.green)
    assert image.save(path)
    old_image = QImage(16, 16, QImage.Format_RGB32)
    old_image.fill(Qt.red)

    monkeypatch.setattr(app, "CONFIG_PATH", str(tmp_path / "config"))
    monkeypatch.setattr(app, "HISTORY_PATH", str(tmp_path / "history"))
    monkeypatch.setattr(app, "BOOKMARKS_PATH", str(tmp_path / "bookmarks"))
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    monkeypatch.setattr(filesystemwatcher, "HAVE_WATCHDOG", False)
    monkeypatch.setattr(metadatamanager, "set_app_modified_callback", lambda _: None)
    monkeypatch.setattr(app.MainWindow, "save_config", lambda self: None)
    cache = imagescanner.ThumbnailCache()
    pool = imagescanner.ThreadPoolManager()
    window = None
    try:
        window = app.MainWindow(cache, [str(images)], pool, None)
        deadline = time.monotonic() + 10
        while (window._is_loading or window.thumbnail_generator is None or
               window.thumbnail_generator.isRunning()) and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        qapp.processEvents()
        assert not window._is_loading
        assert not window.thumbnail_generator.isRunning()

        stat = os.stat(path)
        for size in (128, 256, 512):
            assert cache.set_thumbnail(path, old_image, stat.st_mtime, size,
                                       inode=stat.st_ino, device_id=stat.st_dev)
        cache.mark_broken(path, window._current_thumb_tier, stat.st_mtime,
                          stat.st_ino, stat.st_dev, "old error")
        window.found_items_data[0] = (path, old_image, *window.found_items_data[0][2:])
        item = window.thumbnail_model.itemFromIndex(
            app._model_index(window._path_to_model_index[path]))
        item.setData(old_image, IMAGE_DATA_ROLE)
        window.regenerate_thumbnail(path)
        deadline = time.monotonic() + 10
        while window.thumbnail_generator.isRunning() and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        qapp.processEvents()
        assert not window.thumbnail_generator.isRunning()
        assert window.thumbnail_generator.generated_count == 1
        assert window.status_lbl.text() == i18nc("@label", "High-res thumbnails generated.")
        assert item.data(IMAGE_DATA_ROLE) is None
        assert window.found_items_data[0][1] is None
        result = cache.get_thumbnail(path, window._current_thumb_tier)
        assert _same_colour(result.image.pixelColor(0, 0),
                            image.pixelColor(0, 0))
        assert cache.get_broken_info(path, window._current_thumb_tier,
                                     stat.st_mtime, stat.st_ino, stat.st_dev) is None

        window.status_lbl.setText("unchanged")
        window._start_thumbnail_generator([path], window._current_thumb_tier)
        deadline = time.monotonic() + 10
        while window.thumbnail_generator.isRunning() and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        qapp.processEvents()
        assert not window.thumbnail_generator.isRunning()
        assert window.status_lbl.text() == "unchanged"

        cache.lmdb_close()
        cache.lmdb_open()
        result = cache._check_disk_cache(
            path, [window._current_thumb_tier], stat.st_mtime, stat.st_dev,
            struct.pack("Q", stat.st_ino))
        assert _same_colour(result.image.pixelColor(0, 0),
                            image.pixelColor(0, 0))
        for size in (128, 256, 512):
            if size != window._current_thumb_tier:
                assert not cache._check_disk_cache(
                    path, [size], stat.st_mtime, stat.st_dev,
                    struct.pack("Q", stat.st_ino)).image
    finally:
        if window is not None:
            window.perform_shutdown()
            window.deleteLater()
        else:
            cache.lmdb_close()
        qapp.processEvents()


def test_stale_scanner_results_do_not_start_old_generation(qapp, tmp_path, monkeypatch):
    class Scanner(QObject):
        images_found = Signal(list)
        directories_found = Signal(str, list)
        progress_percent = Signal(int)
        progress_msg = Signal(str)
        more_files_available = Signal(int, int)
        finished_scan = Signal(int)

        def __init__(self, *_args, **_kwargs):
            super().__init__()

        def set_auto_load(self, _enabled):
            pass

        def start(self):
            pass

        def stop(self):
            pass

        def isRunning(self):
            return False

    monkeypatch.setattr(app, "CONFIG_PATH", str(tmp_path / "config"))
    monkeypatch.setattr(app, "HISTORY_PATH", str(tmp_path / "history"))
    monkeypatch.setattr(app, "BOOKMARKS_PATH", str(tmp_path / "bookmarks"))
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    monkeypatch.setattr(filesystemwatcher, "HAVE_WATCHDOG", False)
    monkeypatch.setattr(metadatamanager, "set_app_modified_callback", lambda _: None)
    monkeypatch.setattr(app.MainWindow, "save_config", lambda self: None)
    monkeypatch.setattr(app, "ImageScanner", Scanner)
    cache = imagescanner.ThumbnailCache()
    pool = imagescanner.ThreadPoolManager()
    window = app.MainWindow(cache, [], pool, None)
    try:
        window.start_scan([str(tmp_path)])
        old_scanner = window.scanner
        window.start_scan([str(tmp_path)])

        old_scanner.images_found.emit([
            (str(tmp_path / "old.png"), None, 1, [], 0, 1, 1)])
        old_scanner.finished_scan.emit(1)

        assert not window.found_items_data
        assert window._is_loading
        assert window.thumbnail_generator is None
    finally:
        window.perform_shutdown()
        window.deleteLater()
        qapp.processEvents()


def test_thousand_placeholders_are_added_before_generation(qapp, tmp_path, monkeypatch):
    images = tmp_path / "images"
    images.mkdir()
    for index in range(1000):
        (images / f"{index:04}.png").touch()

    monkeypatch.setattr(app, "CONFIG_PATH", str(tmp_path / "config"))
    monkeypatch.setattr(app, "HISTORY_PATH", str(tmp_path / "history"))
    monkeypatch.setattr(app, "BOOKMARKS_PATH", str(tmp_path / "bookmarks"))
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    monkeypatch.setattr(filesystemwatcher, "HAVE_WATCHDOG", False)
    monkeypatch.setattr(metadatamanager, "set_app_modified_callback", lambda _: None)
    monkeypatch.setattr(app.MainWindow, "save_config", lambda self: None)
    monkeypatch.setitem(APP_CONFIG, "generation_threads", 4)
    monkeypatch.setitem(APP_CONFIG, "scan_batch_size", 64)

    generation_started = threading.Event()
    release_generation = threading.Event()

    def run_worker(worker):
        try:
            if worker.target_sizes == []:
                stat = os.stat(worker.path)
                worker.result = (worker.path, None, stat.st_mtime, [], 0,
                                 stat.st_ino, stat.st_dev)
            else:
                generation_started.set()
                release_generation.wait(10)
        finally:
            if worker.emitter:
                worker.emitter.emit_progress()
            if worker.semaphore:
                worker.semaphore.release()

    monkeypatch.setattr(imagescanner.ScannerWorker, "run", run_worker)
    cache = imagescanner.ThumbnailCache()
    pool = imagescanner.ThreadPoolManager()
    window = None
    try:
        window = app.MainWindow(cache, [str(images)], pool, None)
        deadline = time.monotonic() + 15
        while not generation_started.is_set() and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        assert generation_started.is_set(), (
            f"discovered {len(window.scanner.all_files)}, "
            f"loaded {len(window.found_items_data)}, "
            f"model rows {window.proxy_model.rowCount()}")
        assert len(window.found_items_data) == 1000
        assert sum(
            window.proxy_model.index(row, 0).data(ITEM_TYPE_ROLE) == "thumbnail"
            for row in range(window.proxy_model.rowCount())
        ) == 1000
    finally:
        release_generation.set()
        if window is not None:
            window.perform_shutdown()
            window.deleteLater()
        else:
            cache.lmdb_close()
        qapp.processEvents()


def test_scan_populates_all_placeholders_before_prioritized_generation(
        qapp, tmp_path, monkeypatch):
    images = tmp_path / "images"
    images.mkdir()
    image = QImage(16, 16, QImage.Format_RGB32)
    image.fill(Qt.red)
    for index in reversed(range(40)):
        assert image.save(str(images / f"{index:03}.png"))

    monkeypatch.setattr(app, "CONFIG_PATH", str(tmp_path / "config"))
    monkeypatch.setattr(app, "HISTORY_PATH", str(tmp_path / "history"))
    monkeypatch.setattr(app, "BOOKMARKS_PATH", str(tmp_path / "bookmarks"))
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    monkeypatch.setattr(filesystemwatcher, "HAVE_WATCHDOG", False)
    monkeypatch.setattr(metadatamanager, "set_app_modified_callback", lambda _: None)
    monkeypatch.setattr(app.MainWindow, "save_config", lambda self: None)
    monkeypatch.setitem(APP_CONFIG, "scan_full_on_start", False)
    monkeypatch.setitem(APP_CONFIG, "scan_batch_size", 16)
    monkeypatch.setitem(APP_CONFIG, "generation_threads", 1)

    first_started = threading.Event()
    release_first = threading.Event()
    calls = []

    def generate(path, size):
        calls.append(path)
        if len(calls) == 1:
            first_started.set()
            if not release_first.wait(10):
                raise TimeoutError("thumbnail test did not release first worker")
        return image.copy()

    monkeypatch.setattr(imagescanner, "generate_thumbnail", generate)
    cache = imagescanner.ThumbnailCache()
    pool = imagescanner.ThreadPoolManager()
    window = None
    try:
        window = app.MainWindow(cache, [str(images)], pool, None)
        deadline = time.monotonic() + 10
        while not first_started.is_set() and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        assert first_started.is_set()
        assert not window._is_loading
        assert len(window.found_items_data) == 40
        assert sum(
            window.proxy_model.index(row, 0).data(ITEM_TYPE_ROLE) == "thumbnail"
            for row in range(window.proxy_model.rowCount())
        ) == 40
        assert calls[0] in window._viewport_thumbnail_paths()

        window.thumbnail_view.scrollToBottom()
        QTest.qWait(100)
        visible = window._viewport_thumbnail_paths()
        assert visible
        assert str(images / "039.png") in visible
        assert calls[0] not in visible
        window._prioritize_visible_thumbnails()
        release_first.set()

        deadline = time.monotonic() + 30
        while window.thumbnail_generator.isRunning() and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        assert not window.thumbnail_generator.isRunning(), (
            f"generated {len(calls)} thumbnails; pool active "
            f"{pool.get_pool().activeThreadCount()}")
        assert calls[1] in visible
        assert len(calls) == len(set(calls)) == 40
    finally:
        release_first.set()
        if window is not None:
            window.perform_shutdown()
            window.deleteLater()
        else:
            cache.lmdb_close()
        qapp.processEvents()


@pytest.mark.parametrize("scan_max_level", [0, 2])
@pytest.mark.parametrize("filmstrip_state", ["visible", "during_generation", "after_generation"])
@pytest.mark.parametrize("filmstrip_position", ["bottom", "left"])
def test_direct_viewer_filmstrip_loads_and_prioritizes_visible_thumbnails(
        qapp, tmp_path, monkeypatch, scan_max_level, filmstrip_state,
        filmstrip_position):
    images = tmp_path / "images"
    images.mkdir()
    image = QImage(16, 16, QImage.Format_RGB32)
    image.fill(Qt.red)
    paths = [str(images / f"{index:03}.png") for index in range(40)]
    for path in paths:
        assert image.save(path)

    monkeypatch.setattr(app, "CONFIG_PATH", str(tmp_path / "config"))
    monkeypatch.setattr(app, "HISTORY_PATH", str(tmp_path / "history"))
    monkeypatch.setattr(app, "BOOKMARKS_PATH", str(tmp_path / "bookmarks"))
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    monkeypatch.setattr(filesystemwatcher, "HAVE_WATCHDOG", False)
    monkeypatch.setattr(metadatamanager, "set_app_modified_callback", lambda _: None)
    monkeypatch.setattr(app.MainWindow, "save_config", lambda self: None)
    monkeypatch.setattr(app.ImageViewer, "inhibit_screensaver", lambda self: None)
    monkeypatch.setattr(app.ImageViewer, "uninhibit_screensaver", lambda self: None)
    monkeypatch.setitem(APP_CONFIG, "scan_max_level", scan_max_level)
    monkeypatch.setitem(APP_CONFIG, "generation_threads", 1)
    (tmp_path / "config").write_text(
        json.dumps({"show_filmstrip": filmstrip_state == "visible",
                    "filmstrip_position": filmstrip_position}))

    first_started = threading.Event()
    release_first = threading.Event()
    calls = []
    generate_thumbnail = imagescanner.generate_thumbnail

    def generate(path, size):
        calls.append(path)
        if len(calls) == 1:
            first_started.set()
            if not release_first.wait(10):
                raise TimeoutError("filmstrip test did not release first worker")
        return generate_thumbnail(path, size)

    monkeypatch.setattr(imagescanner, "generate_thumbnail", generate)
    cache = imagescanner.ThumbnailCache()
    pool = imagescanner.ThreadPoolManager()
    window = None
    try:
        cached_path = paths[10]
        stat = os.stat(cached_path)
        cache._batch_write_to_lmdb([
            (stat.st_dev, struct.pack("Q", stat.st_ino), image,
             stat.st_mtime, 128, cached_path)])
        window = app.MainWindow(cache, [paths[0]], pool, None)
        deadline = time.monotonic() + 10
        while not first_started.is_set() and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        assert first_started.is_set()
        viewer = window.active_viewer
        assert not window.isVisible()
        if filmstrip_state != "visible":
            assert viewer.filmstrip.model().rowCount() == 0
            if filmstrip_state == "after_generation":
                release_first.set()
                deadline = time.monotonic() + 10
                while window.thumbnail_generator.isRunning() and time.monotonic() < deadline:
                    qapp.processEvents()
                    time.sleep(0.005)
                assert not window.thumbnail_generator.isRunning()
            viewer.toggle_filmstrip()
        model = viewer.filmstrip.model()
        assert model.rowCount() == len(paths)
        assert [model.path(i) for i in range(len(paths))] == paths

        deadline = time.monotonic() + 0.3
        while time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        assert model.is_loaded(10)
        viewer.filmstrip.scrollTo(model.index(len(paths) - 1, 0))
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
            if viewer.filmstrip.visualRect(model.index(39, 0)).intersects(
                    viewer.filmstrip.viewport().rect()):
                break
        visible = [
            paths[i] for i in range(len(paths))
            if viewer.filmstrip.visualRect(model.index(i, 0)).intersects(
                viewer.filmstrip.viewport().rect())]
        assert paths[-1] in visible
        deadline = time.monotonic() + 0.1
        while time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        release_first.set()

        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            qapp.processEvents()
            if (not window.thumbnail_generator.isRunning()
                    and all(model.is_loaded(i) for i in range(len(paths)))):
                break
            time.sleep(0.005)
        if filmstrip_state != "after_generation":
            assert calls[1] in visible
        assert set(calls) == set(paths) - {cached_path}
        assert all(model.is_loaded(i) for i in range(len(paths)))
        assert all(
            _same_colour(model.icon(i).pixmap(16, 16).toImage()
                         .pixelColor(8, 8), Qt.red) for i in range(len(paths)))

        model.discard_thumbnail(paths[0])
        viewer._on_filmstrip_thumb_loaded(0, paths[1], image)
        assert not model.is_loaded(0)
        viewer.refresh_after_delete(paths[1:], 0)
        assert [model.path(i) for i in range(len(paths) - 1)] == paths[1:]
    finally:
        release_first.set()
        if window is not None:
            window.perform_shutdown()
            window.deleteLater()
        else:
            cache.lmdb_close()
        qapp.processEvents()


def test_scanner_processes_a_prioritized_path_only_once(qapp, monkeypatch):
    """A path both prioritized (twice) and next in sequence is scanned once."""
    processed = []
    lock = threading.Lock()

    def run_worker(worker):
        try:
            with lock:
                processed.append(worker.path)
            worker.result = (worker.path, None, 0, [], 0, 1, 1)
        finally:
            if worker.semaphore:
                worker.semaphore.release()

    monkeypatch.setattr(imagescanner.ScannerWorker, "run", run_worker)
    monkeypatch.setitem(APP_CONFIG, "scan_batch_size", 64)
    paths = [f"/photos/{name}.jpg" for name in "abcd"]
    scanner = imagescanner.ImageScanner(None, ["/photos"])
    scanner.all_files = list(paths)
    scanner._seen_files = set(paths)
    scanner.prioritize([paths[0], paths[0], paths[2]])
    found = []
    scanner.images_found.connect(found.extend)

    scanner._process_images(0, 0)

    assert sorted(processed) == paths
    assert scanner.count == len(paths)
    assert sorted(item[0] for item in found) == paths


def test_cache_samples_system_memory_at_most_once_per_interval(monkeypatch):
    import psutil

    calls = []
    memory = SimpleNamespace(available=50, total=100)
    monkeypatch.setattr(psutil, "virtual_memory",
                        lambda: calls.append(1) or memory)
    cache = SimpleNamespace(_thumbnail_cache={}, _cache_bytes_size=0,
                            _last_memory_check=0.0)

    for _ in range(100):
        imagescanner.ThumbnailCache._ensure_cache_limit(cache)
    assert len(calls) == 1

    cache._last_memory_check -= imagescanner._MEMORY_CHECK_INTERVAL
    imagescanner.ThumbnailCache._ensure_cache_limit(cache)
    assert len(calls) == 2


def test_filmstrip_loader_stops_outside_its_radius(qapp, tmp_path):
    paths = []
    for n in range(10):
        path = tmp_path / f"{n}.jpg"
        path.touch()
        paths.append((n, str(path)))
    cache = Mock()
    cache.get_thumbnail.return_value = SimpleNamespace(image=QImage())
    loader = imageviewer.FilmstripLoader(cache, paths, 128, radius=2)
    loader.set_target_index(5)
    loader.start()
    assert loader.wait(5000)
    loaded = sorted(int(os.path.basename(call.args[0])[:-4])
                    for call in cache.get_thumbnail.call_args_list)
    assert loaded == [3, 4, 5, 6, 7]


def test_filmstrip_loader_reports_thumbnails_not_generated_yet(qapp, tmp_path):
    paths = []
    for n in range(3):
        path = tmp_path / f"{n}.jpg"
        path.touch()
        paths.append((n, str(path)))
    found = QImage(4, 4, QImage.Format_RGB32)
    cache = Mock()
    cache.get_thumbnail.side_effect = lambda path, *_a, **_k: SimpleNamespace(
        image=found if path.endswith("1.jpg") else QImage())
    loader = imageviewer.FilmstripLoader(cache, paths, 128)
    loaded, missing = [], []
    loader.thumbnail_loaded.connect(lambda row, _p, _i: loaded.append(row),
                                    Qt.DirectConnection)
    loader.thumbnail_missing.connect(lambda row, _p: missing.append(row),
                                     Qt.DirectConnection)
    loader.start()
    assert loader.wait(5000)
    assert loaded == [1] and sorted(missing) == [0, 2]


def test_direct_viewer_filmstrip_bounds_memory_and_loads_around_position(
        qapp, tmp_path, monkeypatch):
    images = tmp_path / "images"
    images.mkdir()
    image = QImage(16, 16, QImage.Format_RGB32)
    image.fill(Qt.red)
    paths = [str(images / f"{index:03}.png") for index in range(40)]
    for path in paths:
        assert image.save(path)

    monkeypatch.setattr(app, "CONFIG_PATH", str(tmp_path / "config"))
    monkeypatch.setattr(app, "HISTORY_PATH", str(tmp_path / "history"))
    monkeypatch.setattr(app, "BOOKMARKS_PATH", str(tmp_path / "bookmarks"))
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    monkeypatch.setattr(filesystemwatcher, "HAVE_WATCHDOG", False)
    monkeypatch.setattr(metadatamanager, "set_app_modified_callback", lambda _: None)
    monkeypatch.setattr(app.MainWindow, "save_config", lambda self: None)
    monkeypatch.setattr(app.ImageViewer, "inhibit_screensaver", lambda self: None)
    monkeypatch.setattr(app.ImageViewer, "uninhibit_screensaver", lambda self: None)
    monkeypatch.setattr(imageviewer, "FILMSTRIP_LOAD_RADIUS", 3)
    monkeypatch.setitem(APP_CONFIG, "generation_threads", 1)
    (tmp_path / "config").write_text(json.dumps({"show_filmstrip": True}))
    # The filmstrip only asks for the thumbnails near the shown image.

    cache = imagescanner.ThumbnailCache()
    pool = imagescanner.ThreadPoolManager()
    window = None

    def wait_for(condition, timeout=20):
        deadline = time.monotonic() + timeout
        while not condition():
            assert time.monotonic() < deadline, "timed out"
            qapp.processEvents()
            time.sleep(0.005)

    try:
        window = app.MainWindow(cache, [paths[0]], pool, None)
        viewer = window.active_viewer
        model = viewer.filmstrip.model()
        wait_for(lambda: model.rowCount() == len(paths))
        wait_for(lambda: window.thumbnail_generator is None
                 or not window.thumbnail_generator.isRunning())
        wait_for(lambda: all(model.is_loaded(i) for i in range(4)))
        # Thumbnails generated by the main window far from the position are
        # not kept by the filmstrip.
        assert {i for i in range(len(paths)) if model.is_loaded(i)} <= set(range(4))

        viewer.sync_filmstrip_selection(39)
        wait_for(lambda: all(model.is_loaded(i) for i in range(36, 40)))
        loaded = {i for i in range(len(paths)) if model.is_loaded(i)}
        assert loaded <= set(range(4)) | set(range(36, 40))
    finally:
        if window is not None:
            window.perform_shutdown()
            window.deleteLater()
        else:
            cache.lmdb_close()
        qapp.processEvents()


def test_filmstrip_window_starts_loading_only_when_the_center_lacks_thumbnails(
        qapp, monkeypatch):
    model = imageviewer.FilmstripModel(QIcon())
    model.set_paths([f"/{n}" for n in range(400)])
    image = QImage(4, 4, QImage.Format_RGB32)
    for n in range(0, 300):
        model.set_thumbnail(f"/{n}", image)
    started = []
    viewer = SimpleNamespace(
        filmstrip=SimpleNamespace(isHidden=lambda: False, model=lambda: model),
        controller=SimpleNamespace(index=0), filmstrip_loader=None,
        _filmstrip_load_radius=lambda: 200, _filmstrip_window=(0, -1),
        _start_filmstrip_loader=lambda center, radius: started.append(center))
    monkeypatch.setattr(imageviewer, "run_when_few_lingering",
                        lambda _kind, callback, key: callback())
    load = imageviewer.ImageViewer._load_filmstrip_window
    # Rows 300-399 lack thumbnails, but they are far from the center.
    load(viewer, 150)
    assert started == [] and viewer._filmstrip_window == (-50, 350)
    load(viewer, 199)
    assert started == []
    # Near the center: the whole window is loaded.
    load(viewer, 250)
    assert started == [250]


@pytest.fixture
def disk_cache(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    cache = imagescanner.ThumbnailCache()
    try:
        yield cache
    finally:
        cache.lmdb_close()


def _stored_images(cache, folder, names):
    """Store thumbnails of new files; return (path, mtime, inode, device)s."""
    files, batch = [], []
    image = QImage(8, 8, QImage.Format_RGB32)
    image.fill(Qt.red)
    for name in names:
        path = folder / name
        path.write_bytes(b"image")
        stat = path.stat()
        files.append((str(path), stat.st_mtime, stat.st_ino, stat.st_dev))
        batch.append((stat.st_dev, struct.pack("Q", stat.st_ino), image,
                      stat.st_mtime, 128, str(path), None))
    cache._batch_write_to_lmdb(batch)
    return files


def test_generator_opens_only_the_files_without_a_stored_thumbnail(
        disk_cache, tmp_path, monkeypatch):
    files = _stored_images(disk_cache, tmp_path, ["a.png", "b.png", "c.png"])
    files[1] = (files[1][0], files[1][1] + 5, *files[1][2:])  # Changed.
    processed = []

    def run_worker(worker):
        processed.append(worker.path)
        worker.done = True
        worker.semaphore.release()

    monkeypatch.setattr(imagescanner.ScannerWorker, "run", run_worker)
    paths = [data[0] for data in files] + [str(tmp_path / "unknown.png")]

    def generate(added=(), **arguments):
        processed.clear()
        generator = imagescanner.ThumbnailGenerator(
            disk_cache, paths, 128, imagescanner.ThreadPoolManager(),
            **arguments)
        generator.add_paths(added)
        generator.run()
        return sorted(processed)

    assert generate(known_files=files) == [paths[1], paths[3]]
    # Files queued because they changed are always read.
    assert generate([paths[0]], known_files=files) == [
        paths[0], paths[1], paths[3]]
    assert generate() == paths
    assert generate(known_files=files, force_thumbnail_refresh=True) == paths


def test_preloaded_thumbnails_wait_for_those_asked_for(
        disk_cache, tmp_path, qapp):
    files = _stored_images(
        disk_cache, tmp_path, [f"{number}.png" for number in range(4)])
    loaded, read = [], []
    disk_cache.thumbnail_loaded.connect(lambda path, _size: loaded.append(path))
    release = threading.Event()
    get_thumbnail = disk_cache.get_thumbnail

    def slow(path, *args, **kwargs):
        if not kwargs.get("async_load"):
            read.append(path)
            release.wait(10)
        return get_thumbnail(path, *args, **kwargs)

    disk_cache.get_thumbnail = slow
    disk_cache.preload([(path, 128, mtime, inode, device)
                        for path, mtime, inode, device in files[:3]])
    deadline = time.monotonic() + 10
    while not read and time.monotonic() < deadline:
        time.sleep(0.005)
    path, mtime, inode, device = files[3]
    get_thumbnail(path, 128, curr_mtime=mtime, inode=inode, device_id=device,
                  async_load=True)
    release.set()
    while len(read) < 4 and time.monotonic() < deadline:
        time.sleep(0.005)
    time.sleep(0.05)
    qapp.processEvents()
    assert read == [files[0][0], path, files[1][0], files[2][0]]
    assert loaded == [path]
    for path, mtime, inode, device in files:
        assert disk_cache.get_available_tier(path, 128, mtime) == 128


def test_a_smaller_thumbnail_is_announced_only_once(disk_cache, tmp_path, qapp):
    """Whoever shows it asks for the larger one each time that it is painted."""
    (path, mtime, inode, device), = _stored_images(disk_cache, tmp_path, ["a.png"])
    announced = []

    def ask():
        disk_cache.get_thumbnail(path, 512, curr_mtime=mtime, inode=inode,
                                 device_id=device, async_load=True)

    def repaint(changed, _size):
        announced.append(changed)
        ask()

    def wait_for(count):
        deadline = time.monotonic() + 10
        while len(announced) < count and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        for _turn in range(20):  # No more than those.
            qapp.processEvents()
            time.sleep(0.005)
        assert announced == [path] * count

    disk_cache.thumbnail_loaded.connect(repaint)
    ask()
    wait_for(1)
    assert disk_cache.get_available_tier(path, 512, mtime) == 128

    # The larger one is made meanwhile.
    image = QImage(16, 16, QImage.Format_RGB32)
    image.fill(Qt.blue)
    disk_cache._batch_write_to_lmdb([
        (device, struct.pack("Q", inode), image, mtime, 512, path, None)])
    disk_cache.thumbnail_loaded.disconnect(repaint)
    disk_cache.thumbnail_loaded.connect(lambda changed, _size: announced.append(changed))
    ask()
    wait_for(2)
    assert disk_cache.get_available_tier(path, 512, mtime) == 512
