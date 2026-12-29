import sqlite3
import sys
import io
import base64
import hashlib
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

from bagheeraview.core import app, faiss_worker, imageviewer, similardialog
from bagheeraview.core.imageviewer import FaceCanvas, ImageViewer
from bagheeraview.core.i18n import i18nc


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _mark_embeddings_current(conn, paths):
    conn.executemany(
        "INSERT INTO embedding_file_states VALUES (?, ?)",
        [(path, faiss_worker._embedding_stamp_text(
            faiss_worker._embedding_file_stamp(path))) for path in paths])


def test_model_download_preserves_existing_file_after_failure(tmp_path, monkeypatch):
    from bagheeraview.core import modeldownload

    dest = tmp_path / "model.tflite"
    dest.write_bytes(b"existing model")

    class Response(io.BytesIO):
        headers = {"Content-Length": "100",
                   "x-goog-hash": "md5=" + base64.b64encode(
                       hashlib.md5(b"xxxxTFL3partial", usedforsecurity=False).digest()
                   ).decode()}

    monkeypatch.setattr(
        modeldownload.urllib.request, "urlopen",
        lambda *_args, **_kwargs: Response(b"xxxxTFL3partial"))
    with pytest.raises(OSError, match="Incomplete"):
        modeldownload.download_model(
            "https://example.invalid", str(dest),
            hashlib.sha256(b"xxxxTFL3partial").hexdigest())
    assert dest.read_bytes() == b"existing model"
    assert not list(tmp_path.glob(".model-*"))


def test_model_download_cancellation_preserves_existing_file(tmp_path, monkeypatch):
    from bagheeraview.core import modeldownload

    dest = tmp_path / "model.tflite"
    dest.write_bytes(b"existing model")
    cancelled = False

    class Response(io.BytesIO):
        headers = {"x-goog-hash": "md5=" + base64.b64encode(
            hashlib.md5(b"xxxxTFL3partial", usedforsecurity=False).digest()
        ).decode()}

        def read(self, size=-1):
            nonlocal cancelled
            cancelled = True
            return super().read(size)

    monkeypatch.setattr(
        modeldownload.urllib.request, "urlopen",
        lambda *_args, **_kwargs: Response(b"xxxxTFL3partial"))
    with pytest.raises(RuntimeError, match="cancelled"):
        modeldownload.download_model(
            "https://example.invalid", str(dest),
            hashlib.sha256(b"xxxxTFL3partial").hexdigest(), lambda: cancelled)
    assert dest.read_bytes() == b"existing model"
    assert not list(tmp_path.glob(".model-*"))


@pytest.mark.parametrize("blocked_at", ["open", "read"])
def test_stopping_model_downloader_abandons_blocked_network(
        qapp, tmp_path, monkeypatch, blocked_at):
    from bagheeraview.core import modeldownload, settings

    dest = tmp_path / "model.tflite"
    dest.write_bytes(b"existing model")
    old_body = b"xxxxTFL3old model"
    new_body = b"xxxxTFL3new model"
    entered, release, closed = threading.Event(), threading.Event(), threading.Event()

    class Response(io.BytesIO):
        headers = {}

        def __init__(self, body, blocked):
            super().__init__(body)
            self.blocked = blocked

        def read(self, size=-1):
            if self.blocked and blocked_at == "read":
                entered.set()
                if not release.wait(5):
                    raise TimeoutError("network read was not released")
            return super().read(size)

        def close(self):
            super().close()
            if self.blocked:
                closed.set()

    def open_url(request, **_kwargs):
        old = request.full_url.endswith("/old")
        if old and blocked_at == "open":
            entered.set()
            if not release.wait(5):
                raise TimeoutError("network open was not released")
        return Response(old_body if old else new_body, old)

    monkeypatch.setattr(modeldownload.urllib.request, "urlopen", open_url)
    worker = settings.ModelDownloader(
        "https://example.invalid/old", str(dest),
        hashlib.sha256(old_body).hexdigest())
    notifications = []
    worker.download_complete.connect(lambda *args: notifications.append(args))
    worker.start()
    try:
        assert entered.wait(5)
        holder = SimpleNamespace(downloader_thread=worker)
        started = time.monotonic()
        settings.SettingsDialog._stop_downloader_thread(holder)
        assert time.monotonic() - started < 2
        assert not worker.isRunning()
        assert holder.downloader_thread is None
        assert dest.read_bytes() == b"existing model"
        assert not list(tmp_path.glob(".model-*"))

        modeldownload.download_model(
            "https://example.invalid/new", str(dest),
            hashlib.sha256(new_body).hexdigest())
        assert dest.read_bytes() == new_body
        release.set()
        assert closed.wait(5)
        qapp.processEvents()
        assert notifications == []
        assert dest.read_bytes() == new_body
        assert not list(tmp_path.glob(".model-*"))
    finally:
        release.set()
        worker.stop()
        worker.wait(5000)
        closed.wait(5)


def test_model_download_streams_multiple_chunks(tmp_path, monkeypatch):
    from bagheeraview.core import modeldownload

    body = b"xxxxTFL3" + b"x" * (64 * 1024 * 3)

    class Response(io.BytesIO):
        headers = {"Content-Length": str(len(body))}

    monkeypatch.setattr(modeldownload.urllib.request, "urlopen",
                        lambda *_args, **_kwargs: Response(body))
    dest = tmp_path / "model.tflite"
    modeldownload.download_model(
        "https://example.invalid", str(dest), hashlib.sha256(body).hexdigest())
    assert dest.read_bytes() == body


@pytest.mark.parametrize("model", ["face", "pet"])
def test_settings_cancel_button_stops_blocked_download(
        qapp, qtbot, tmp_path, monkeypatch, model):
    from bagheeraview.core import modeldownload, settings

    entered, release, closed = threading.Event(), threading.Event(), threading.Event()
    body = b"xxxxTFL3model"
    dest = tmp_path / "model.tflite"
    prefix = "MEDIAPIPE_FACE" if model == "face" else "MEDIAPIPE_OBJECT"
    monkeypatch.setattr(settings, prefix + "_MODEL_PATH", str(dest))
    monkeypatch.setattr(settings, prefix + "_MODEL_SHA256",
                        hashlib.sha256(body).hexdigest())

    class Response(io.BytesIO):
        headers = {}

        def read(self, size=-1):
            entered.set()
            if not release.wait(5):
                raise TimeoutError("network read was not released")
            return super().read(size)

        def close(self):
            super().close()
            closed.set()

    monkeypatch.setattr(modeldownload.urllib.request, "urlopen",
                        lambda *_args, **_kwargs: Response(body))
    error_dialog = Mock()
    monkeypatch.setattr(QMessageBox, "critical", error_dialog)
    dialog = settings.SettingsDialog()
    try:
        if model == "face":
            dialog.start_model_download()
        else:
            dialog.start_pet_model_download()
        worker = dialog.downloader_thread
        assert entered.wait(5)
        button = dialog.progress_dialog.findChild(QPushButton)
        assert button is not None
        qtbot.mouseClick(button, Qt.LeftButton)
        qtbot.waitUntil(lambda: not worker.isRunning(), timeout=2000)
        qapp.processEvents()
        error_dialog.assert_not_called()
        assert not dest.exists()
        assert not list(tmp_path.glob(".model-*"))
    finally:
        release.set()
        dialog.close()
        assert closed.wait(5)


def test_settings_closing_ignores_queued_download_completion(
        qapp, tmp_path, monkeypatch):
    from bagheeraview.core import modeldownload, settings

    body = b"xxxxTFL3model"
    monkeypatch.setattr(settings, "MEDIAPIPE_FACE_MODEL_PATH",
                        str(tmp_path / "model.tflite"))
    monkeypatch.setattr(settings, "MEDIAPIPE_FACE_MODEL_SHA256",
                        hashlib.sha256(body).hexdigest())

    class Response(io.BytesIO):
        headers = {}

    monkeypatch.setattr(modeldownload.urllib.request, "urlopen",
                        lambda *_args, **_kwargs: Response(body))
    success_dialog = Mock()
    monkeypatch.setattr(QMessageBox, "information", success_dialog)
    dialog = settings.SettingsDialog()
    dialog.start_model_download()
    worker = dialog.downloader_thread
    try:
        assert worker.wait(2000)
        dialog.close()
        qapp.processEvents()
        success_dialog.assert_not_called()
        assert dialog.downloader_thread is None
    finally:
        dialog.close()


def test_cancellation_during_model_validation_prevents_publication(tmp_path, monkeypatch):
    from bagheeraview.core import modeldownload

    dest = tmp_path / "model.tflite"
    dest.write_bytes(b"existing model")
    body = b"xxxxTFL3contents"
    cancelled = False

    class Response(io.BytesIO):
        headers = {}

    def validate(_path, _digest):
        nonlocal cancelled
        cancelled = True
        return True

    monkeypatch.setattr(modeldownload.urllib.request, "urlopen",
                        lambda *_args, **_kwargs: Response(body))
    monkeypatch.setattr(modeldownload, "model_is_valid", validate)
    with pytest.raises(RuntimeError, match="cancelled"):
        modeldownload.download_model(
            "https://example.invalid", str(dest),
            hashlib.sha256(body).hexdigest(), lambda: cancelled)
    assert dest.read_bytes() == b"existing model"
    assert not list(tmp_path.glob(".model-*"))


@pytest.mark.parametrize("stage", ["existing", "temporary"])
def test_cancelled_model_validation_releases_lock_without_late_publication(
        tmp_path, monkeypatch, stage):
    from bagheeraview.core import modeldownload

    dest = tmp_path / "model.tflite"
    original_body = b"existing model"
    old_body = b"xxxxTFL3old"
    new_body = b"xxxxTFL3new"
    dest.write_bytes(original_body)
    entered, release, exited, stop = (threading.Event() for _ in range(4))
    original_validate = modeldownload.model_is_valid

    def validate(path, digest):
        should_block = (str(path) == str(dest)) == (stage == "existing")
        if should_block and not entered.is_set():
            entered.set()
            if not release.wait(5):
                raise TimeoutError("validation was not released")
            try:
                return original_validate(path, digest)
            finally:
                exited.set()
        return original_validate(path, digest)

    class Response(io.BytesIO):
        headers = {}

    def open_url(request, **_kwargs):
        return Response(old_body if request.full_url.endswith("/old") else new_body)

    monkeypatch.setattr(modeldownload, "model_is_valid", validate)
    monkeypatch.setattr(modeldownload.urllib.request, "urlopen", open_url)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            modeldownload.download_model, "https://example.invalid/old", str(dest),
            hashlib.sha256(old_body).hexdigest(), stop.is_set, stage == "existing")
        try:
            assert entered.wait(5)
            started = time.monotonic()
            stop.set()
            with pytest.raises(RuntimeError, match="cancelled"):
                future.result(timeout=2)
            assert time.monotonic() - started < 2
            assert dest.read_bytes() == original_body
            assert not list(tmp_path.glob(".model-*"))
            modeldownload.download_model(
                "https://example.invalid/new", str(dest),
                hashlib.sha256(new_body).hexdigest())
            assert dest.read_bytes() == new_body
            release.set()
            assert exited.wait(5)
            assert dest.read_bytes() == new_body
            assert not list(tmp_path.glob(".model-*"))
        finally:
            stop.set()
            release.set()
            exited.wait(5)


def test_stopping_settings_downloader_during_model_validation(
        qapp, tmp_path, monkeypatch):
    from bagheeraview.core import modeldownload, settings

    dest = tmp_path / "model.tflite"
    dest.write_bytes(b"existing model")
    body = b"xxxxTFL3model"
    entered, release, exited = (threading.Event() for _ in range(3))

    class Response(io.BytesIO):
        headers = {}

    def validate(_path, _digest):
        entered.set()
        if not release.wait(5):
            raise TimeoutError("validation was not released")
        exited.set()
        return True

    monkeypatch.setattr(modeldownload, "model_is_valid", validate)
    monkeypatch.setattr(modeldownload.urllib.request, "urlopen",
                        lambda *_args, **_kwargs: Response(body))
    worker = settings.ModelDownloader(
        "https://example.invalid", str(dest), hashlib.sha256(body).hexdigest())
    notifications = []
    worker.download_complete.connect(lambda *args: notifications.append(args))
    worker.start()
    try:
        assert entered.wait(5)
        holder = SimpleNamespace(downloader_thread=worker)
        started = time.monotonic()
        settings.SettingsDialog._stop_downloader_thread(holder)
        assert time.monotonic() - started < 2
        assert not worker.isRunning()
        assert dest.read_bytes() == b"existing model"
        assert not list(tmp_path.glob(".model-*"))
        qapp.processEvents()
        assert notifications == []
        release.set()
        assert exited.wait(5)
        assert dest.read_bytes() == b"existing model"
    finally:
        release.set()
        worker.stop()
        worker.wait(5000)
        exited.wait(5)


def test_cancellable_model_validation_propagates_io_errors(tmp_path, monkeypatch):
    from bagheeraview.core import modeldownload

    def fail(_path, _digest):
        raise PermissionError("access denied")

    monkeypatch.setattr(modeldownload, "model_is_valid", fail)
    with pytest.raises(PermissionError, match="access denied"):
        modeldownload.model_is_valid_cancellable(
            str(tmp_path / "model"), "digest", lambda: False)


@pytest.mark.parametrize("consumer", ["similar", "pairs"])
@pytest.mark.parametrize("stage", ["validation", "network"])
def test_search_cancels_blocked_model_operation(
        qapp, tmp_path, monkeypatch, consumer, stage):
    from bagheeraview.core import modeldownload

    path = str(tmp_path / "source.png")
    faiss_worker.PIL.Image.new("RGB", (4, 4), "red").save(path)
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "embeddings.db"))
    monkeypatch.setattr(faiss_worker, "MODEL_PATH", str(tmp_path / "model.tflite"))
    entered, release, exited, stop = (threading.Event() for _ in range(4))

    def wait_for_release():
        entered.set()
        if not release.wait(5):
            raise TimeoutError("model operation was not released")
        exited.set()

    if stage == "validation":
        def validate(_path, _digest):
            wait_for_release()
            return False

        monkeypatch.setattr(modeldownload, "model_is_valid", validate)
    else:
        class Response(io.BytesIO):
            headers = {}

        def open_url(*_args, **_kwargs):
            wait_for_release()
            return Response(b"xxxxTFL3model")

        monkeypatch.setattr(modeldownload, "model_is_valid", lambda *_args: False)
        monkeypatch.setattr(modeldownload.urllib.request, "urlopen", open_url)
    worker = None
    pool = None
    try:
        if consumer == "similar":
            worker = faiss_worker.FAISSSimilarSearchWorker(
                path, 80, "", "", visible_paths=[path])
            results, errors = [], []
            worker.results_found.connect(results.append)
            worker.error.connect(errors.append)
            worker.start()
        else:
            pool = ThreadPoolExecutor(max_workers=1)
            searcher = faiss_worker.FaissPairSearcher(
                [path], 80, is_running_callback=lambda: not stop.is_set())
            future = pool.submit(searcher.run)
        assert entered.wait(5)
        started = time.monotonic()
        if worker:
            worker.stop()
            qapp.processEvents()
            assert not worker.isRunning()
            assert results == [] and errors == []
        else:
            stop.set()
            assert future.result(timeout=2) == []
            assert searcher.neighbor_snapshot is None
        assert time.monotonic() - started < 2
        with sqlite3.connect(faiss_worker.DB_PATH, timeout=1) as conn:
            conn.execute("BEGIN IMMEDIATE")
            assert conn.execute("SELECT * FROM embeddings").fetchall() == []
        assert not list(tmp_path.glob(".model-*"))
        release.set()
        assert exited.wait(5)
        assert not os.path.exists(faiss_worker.MODEL_PATH)
    finally:
        stop.set()
        release.set()
        if worker:
            worker.stop()
        if pool:
            pool.shutdown(wait=True)
        exited.wait(5)


def test_concurrent_model_download_is_published_once(tmp_path, monkeypatch):
    from bagheeraview.core import modeldownload

    dest = str(tmp_path / "model.tflite")
    body = b"xxxxTFL3contents"
    calls = []

    class Response(io.BytesIO):
        headers = {"Content-Length": str(len(body)),
                   "x-goog-hash": "md5=" + base64.b64encode(
                       hashlib.md5(body, usedforsecurity=False).digest()).decode()}

    def open_url(*_args, **_kwargs):
        calls.append(True)
        return Response(body)

    monkeypatch.setattr(modeldownload.urllib.request, "urlopen", open_url)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(modeldownload.download_model,
                               "https://example.invalid", dest,
                               hashlib.sha256(body).hexdigest(),
                               only_if_missing=True) for _ in range(2)]
        for future in futures:
            future.result(timeout=5)
    assert len(calls) == 1
    assert (tmp_path / "model.tflite").read_bytes() == body


def test_model_download_rejects_wrong_server_checksum(tmp_path, monkeypatch):
    from bagheeraview.core import modeldownload

    dest = tmp_path / "model.tflite"
    dest.write_bytes(b"existing model")
    body = b"xxxxTFL3contents"

    class Response(io.BytesIO):
        headers = {"Content-Length": str(len(body)),
                   "x-goog-hash": "md5=AAAAAAAAAAAAAAAAAAAAAA=="}

    monkeypatch.setattr(modeldownload.urllib.request, "urlopen",
                        lambda *_args, **_kwargs: Response(body))
    with pytest.raises((ValueError, OSError), match="checksum"):
        modeldownload.download_model("https://example.invalid", str(dest),
                                     hashlib.sha256(body).hexdigest())
    assert dest.read_bytes() == b"existing model"
    assert not list(tmp_path.glob(".model-*"))


def test_pinned_model_download_does_not_require_server_md5(tmp_path, monkeypatch):
    from bagheeraview.core import modeldownload

    dest = tmp_path / "model.tflite"
    body = b"xxxxTFL3contents"

    class Response(io.BytesIO):
        headers = {}

    monkeypatch.setattr(modeldownload.urllib.request, "urlopen",
                        lambda *_args, **_kwargs: Response(body))
    modeldownload.download_model(
        "https://example.invalid", str(dest), hashlib.sha256(body).hexdigest())
    assert dest.read_bytes() == body


def test_model_download_rejects_wrong_pinned_sha256(tmp_path, monkeypatch):
    from bagheeraview.core import modeldownload

    dest = tmp_path / "model.tflite"
    dest.write_bytes(b"existing model")
    body = b"xxxxTFL3contents"

    class Response(io.BytesIO):
        headers = {
            "Content-Length": str(len(body)),
            "x-goog-hash": "md5=" + base64.b64encode(
                hashlib.md5(body, usedforsecurity=False).digest()).decode()}

    monkeypatch.setattr(modeldownload.urllib.request, "urlopen",
                        lambda *_args, **_kwargs: Response(body))
    with pytest.raises(ValueError, match="SHA-256"):
        modeldownload.download_model("https://example.invalid", str(dest), "0" * 64)
    assert dest.read_bytes() == b"existing model"
    assert not list(tmp_path.glob(".model-*"))


def test_existing_model_is_rechecked_after_change(tmp_path):
    from bagheeraview.core import modeldownload

    path = tmp_path / "model.tflite"
    body = b"xxxxTFL3contents"
    digest = hashlib.sha256(body).hexdigest()
    path.write_bytes(body)
    assert modeldownload.model_is_valid(path, digest)
    original = path.stat()
    path.write_bytes(b"xxxxTFL3corrupt!")
    os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
    assert not modeldownload.model_is_valid(path, digest)


def test_invalid_existing_model_is_replaced_after_verified_download(tmp_path, monkeypatch):
    from bagheeraview.core import modeldownload

    dest = tmp_path / "model.tflite"
    dest.write_bytes(b"xxxxTFL3corrupt!")
    body = b"xxxxTFL3contents"

    class Response(io.BytesIO):
        headers = {
            "Content-Length": str(len(body)),
            "x-goog-hash": "md5=" + base64.b64encode(
                hashlib.md5(body, usedforsecurity=False).digest()).decode()}

    monkeypatch.setattr(modeldownload.urllib.request, "urlopen",
                        lambda *_args, **_kwargs: Response(body))
    digest = hashlib.sha256(body).hexdigest()
    modeldownload.download_model(
        "https://example.invalid", str(dest), digest, only_if_missing=True)
    assert dest.read_bytes() == body
    assert modeldownload.model_is_valid(dest, digest)


def test_embedding_cleanup_preserves_unavailable_paths(tmp_path, monkeypatch):
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE embeddings (path TEXT PRIMARY KEY, mtime REAL, embedding BLOB)")
    missing = str(tmp_path / "missing.jpg")
    unavailable = str(tmp_path / "unmounted" / "photo.jpg")
    (tmp_path / "still-here").touch()
    db.executemany("INSERT INTO embeddings VALUES (?, 1, ?)",
                   [(missing, b"vector"), (unavailable, b"vector")])
    faiss_worker.ensure_generation_table(db)
    db.executemany("INSERT INTO embedding_file_states VALUES (?, ?)",
                   [(missing, "old"), (unavailable, "old")])
    faiss_worker._refresh_embeddings(db, [])
    assert db.execute("SELECT path FROM embeddings").fetchall() == [(unavailable,)]
    assert db.execute("SELECT path FROM embedding_file_states").fetchall() == [(unavailable,)]
    db.close()


@pytest.mark.parametrize("count", [2048, 2049, 2050])
def test_large_similarity_search_uses_cpu_to_return_all_results(
        qapp, tmp_path, monkeypatch, count):
    paths = [str(tmp_path / f"{index}.jpg") for index in range(count)]
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "vectors.db"))
    vector = np.zeros(1024, dtype=np.float32)
    vector[0] = 1
    monkeypatch.setattr(faiss_worker, "_embedding_file_stamp",
                        lambda _path: (1, 2, 3, 4, 5))
    conn = faiss_worker._open_embeddings_db()
    conn.executemany("INSERT INTO embeddings VALUES (?, 1, ?)",
                     [(path, vector.tobytes()) for path in paths])
    _mark_embeddings_current(conn, paths)
    conn.commit()
    conn.close()
    monkeypatch.setattr(faiss_worker.os.path, "isfile", lambda _: True)
    monkeypatch.setattr(faiss_worker, "_refresh_embeddings", Mock())

    def build_index(vectors):
        index = faiss_worker.faiss.IndexFlatIP(1024)
        index.add(vectors)
        return index

    build = Mock(side_effect=build_index)
    monkeypatch.setattr(faiss_worker, "_build_faiss_index", build)
    worker = faiss_worker.FAISSSimilarSearchWorker(
        paths[0], 80, "", "", visible_paths=paths)
    results, errors = [], []
    worker.results_found.connect(results.append)
    worker.error.connect(errors.append)
    worker.run()
    assert not errors
    assert len(results[0]) == len(paths) - 1
    if count > faiss_worker._GPU_MAX_K:
        build.assert_not_called()
    else:
        build.assert_called_once()


def test_similar_dialog_is_imported_on_request(monkeypatch):
    module = ModuleType("bagheeraview.core.similardialog")
    dialog = Mock()
    module.SimilarImagesDialog = Mock(return_value=dialog)
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(app, "HAVE_IMAGEHASH", True)
    window = object()
    query = object()

    app.MainWindow.find_similar_images(window, "/image.png", query_image=query)

    module.SimilarImagesDialog.assert_called_once_with(
        "/image.png", window, query_image=query)
    dialog.show.assert_called_once_with()


def test_similar_dialog_import_failure_is_reported(monkeypatch):
    module = ModuleType("bagheeraview.core.similardialog")
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(app, "HAVE_IMAGEHASH", True)
    warning = Mock()
    monkeypatch.setattr(app.QMessageBox, "warning", warning)
    window = object()

    app.MainWindow.find_similar_images(window, "/image.png")

    warning.assert_called_once()
    assert warning.call_args.args[0] is window
    assert i18nc("@info", "Similar image search failed: %1").split("%1")[0] in warning.call_args.args[2]


def test_crop_search_menu_uses_original_selected_pixels(qapp, monkeypatch):
    source = QImage(100, 80, QImage.Format_RGB32)
    source.fill(QColor("red"))
    for y in range(10, 30):
        for x in range(20, 50):
            source.setPixelColor(x, y, QColor("blue"))
    controller = SimpleNamespace(
        pixmap_original=QPixmap.fromImage(source),
        rotation=90, flip_h=False, flip_v=False,
        get_current_path=lambda: "/original.png")
    canvas = SimpleNamespace(
        crop_rect=QRect(50, 20, 20, 30),
        width=lambda: 80, height=lambda: 100,
        controller=controller)
    canvas.map_to_source = lambda rect: FaceCanvas.map_to_source(canvas, rect)
    viewer = SimpleNamespace(
        active_pane=SimpleNamespace(
            canvas=canvas, controller=controller, crop_mode=True),
        main_win=SimpleNamespace(find_similar_images=Mock()),
        save_cropped_image=Mock())
    viewer._cropped_image = lambda: ImageViewer._cropped_image(viewer)

    class Menu:
        def __init__(self, _parent):
            self.actions = []

        def addAction(self, *args):
            action = object()
            self.actions.append((args[-1], action))
            return action

        def exec(self, _pos):
            assert [text for text, _action in self.actions] == [
                i18nc("@action:inmenu", "Save Selection..."), i18nc("@action:inmenu", "Find similar images"),
                i18nc("@label", "Close")]
            return self.actions[1][1]

        def deleteLater(self):
            pass

    monkeypatch.setattr(imageviewer, "QMenu", Menu)
    monkeypatch.setattr(imageviewer, "HAVE_IMAGEHASH", True)

    ImageViewer.show_crop_menu(viewer, QPoint())

    args = viewer.main_win.find_similar_images.call_args
    assert args.args == ("/original.png",)
    selected = args.kwargs["query_image"]
    assert (selected.width(), selected.height()) == (30, 20)
    assert selected.pixelColor(0, 0) == QColor("blue")
    assert selected.pixelColor(29, 19) == QColor("blue")
    viewer.save_cropped_image.assert_not_called()


def test_crop_query_is_recomputed_without_changing_cached_embeddings(
        qapp, tmp_path, monkeypatch):
    source = str(tmp_path / "source.png")
    other = str(tmp_path / "other.png")
    for path in (source, other):
        with open(path, "wb") as file:
            file.write(b"placeholder")
    db_path = tmp_path / "embeddings.db"
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(db_path))
    conn = faiss_worker._open_embeddings_db()
    full_vector = np.zeros(1024, dtype=np.float32)
    full_vector[0] = 1
    selection_vector = np.zeros(1024, dtype=np.float32)
    selection_vector[1] = 1
    conn.executemany(
        "INSERT INTO embeddings VALUES (?, ?, ?)",
        [(source, 1, full_vector.tobytes()),
         (other, 1, selection_vector.tobytes())])
    _mark_embeddings_current(conn, [source, other])
    conn.commit()
    conn.close()
    refresh = Mock()
    embed = Mock(return_value=selection_vector)
    monkeypatch.setattr(faiss_worker, "_refresh_embeddings", refresh)
    monkeypatch.setattr(faiss_worker, "_embed_single_image", embed)
    query = QImage(3, 2, QImage.Format_RGB32)
    query.fill(QColor("blue"))

    for _ in range(2):
        worker = faiss_worker.FAISSSimilarSearchWorker(
            source, 80, "", "", visible_paths=[source, other],
            query_image=query)
        results = []
        errors = []
        worker.results_found.connect(results.append)
        worker.error.connect(errors.append)
        worker.run()
        assert errors == []
        assert results == [[(other, 100)]]

    assert embed.call_count == 2
    assert all(call.args == (source, query)
               and call.kwargs["is_running_callback"]()
               for call in embed.call_args_list)
    assert refresh.call_count == 2
    embed.return_value = full_vector
    worker = faiss_worker.FAISSSimilarSearchWorker(
        source, 80, "", "", visible_paths=[source, other], query_image=query)
    source_results = []
    worker.results_found.connect(source_results.append)
    worker.run()
    assert source_results == [[(source, 100)]]
    conn = sqlite3.connect(db_path)
    rows = dict(conn.execute("SELECT path, embedding FROM embeddings"))
    conn.close()
    assert rows == {
        source: full_vector.tobytes(), other: selection_vector.tobytes()}


def test_full_image_search_still_uses_cached_query_and_excludes_source(
        qapp, tmp_path, monkeypatch):
    source = str(tmp_path / "source.png")
    other = str(tmp_path / "other.png")
    for path in (source, other):
        with open(path, "wb") as file:
            file.write(b"placeholder")
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "embeddings.db"))
    vector = np.zeros(1024, dtype=np.float32)
    vector[0] = 1
    conn = faiss_worker._open_embeddings_db()
    conn.executemany(
        "INSERT INTO embeddings VALUES (?, ?, ?)",
        [(source, 1, vector.tobytes()), (other, 1, vector.tobytes())])
    _mark_embeddings_current(conn, [source, other])
    conn.commit()
    conn.close()
    monkeypatch.setattr(faiss_worker, "_refresh_embeddings", Mock())
    embed = Mock()
    monkeypatch.setattr(faiss_worker, "_embed_single_image", embed)
    worker = faiss_worker.FAISSSimilarSearchWorker(
        source, 80, "", "", visible_paths=[source, other])
    results = []
    worker.results_found.connect(results.append)

    worker.run()

    assert results == [[(other, 100)]]
    embed.assert_not_called()


def test_cancelled_embedding_refresh_does_not_emit_similarity_results(tmp_path, monkeypatch):
    path = str(tmp_path / "source.png")
    with open(path, "wb") as file:
        file.write(b"placeholder")
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "embeddings.db"))
    worker = faiss_worker.FAISSSimilarSearchWorker(path, 80, "", "", visible_paths=[path])
    monkeypatch.setattr(faiss_worker, "_refresh_embeddings",
                        lambda *_args, **_kwargs: setattr(worker, "_is_running", False))
    results = []
    worker.results_found.connect(results.append)
    worker.run()
    assert results == []


@pytest.mark.parametrize("blocked_at", ["visible", "target", "cache_cleanup"])
def test_stopping_similarity_search_abandons_blocked_path_checks(
        qapp, tmp_path, monkeypatch, blocked_at):
    source = str(tmp_path / "source.png")
    other = str(tmp_path / "other.png")
    outside = str(tmp_path / "outside.png")
    for path in (source, other, outside):
        with open(path, "wb") as file:
            file.write(b"placeholder")
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "embeddings.db"))
    conn = faiss_worker._open_embeddings_db()
    if blocked_at == "cache_cleanup":
        conn.execute("INSERT INTO embeddings VALUES (?, 1, ?)", (outside, b"old"))
        conn.commit()
    conn.close()
    entered, release, completed = threading.Event(), threading.Event(), threading.Event()

    def wait_for_release():
        entered.set()
        if not release.wait(5):
            raise TimeoutError("path check was not released")
        completed.set()

    if blocked_at == "visible":
        original_isfile = os.path.isfile

        def isfile(path):
            if path == source:
                wait_for_release()
            return original_isfile(path)

        monkeypatch.setattr(faiss_worker.os.path, "isfile", isfile)
    elif blocked_at == "target":
        original_exists = os.path.exists

        def exists(path):
            if path == source:
                wait_for_release()
            return original_exists(path)

        monkeypatch.setattr(faiss_worker.os.path, "exists", exists)
    else:
        def check_paths(_paths, _stopped, _progress=None):
            wait_for_release()
            return SimpleNamespace(gone={outside})

        monkeypatch.setattr(faiss_worker, "check_paths", check_paths)

    visible = [other] if blocked_at == "target" else [source]
    worker = faiss_worker.FAISSSimilarSearchWorker(source, 80, "", "", visible_paths=visible)
    results, errors = [], []
    worker.results_found.connect(results.append)
    worker.error.connect(errors.append)
    worker.start()
    try:
        assert entered.wait(5)
        started = time.monotonic()
        worker.stop()
        assert time.monotonic() - started < 2
        assert not worker.isRunning()
        qapp.processEvents()
        assert results == [] and errors == []
        with sqlite3.connect(faiss_worker.DB_PATH, timeout=1) as conn:
            conn.execute("BEGIN IMMEDIATE")
            if blocked_at == "cache_cleanup":
                assert conn.execute(
                    "SELECT embedding FROM embeddings WHERE path = ?",
                    (outside,)).fetchone() == (b"old",)
        release.set()
        assert completed.wait(5)
        if blocked_at == "cache_cleanup":
            with sqlite3.connect(faiss_worker.DB_PATH) as conn:
                assert conn.execute(
                    "SELECT embedding FROM embeddings WHERE path = ?",
                    (outside,)).fetchone() == (b"old",)
    finally:
        release.set()
        worker.stop()
        completed.wait(5)


def test_pair_search_cancellation_during_initial_path_check(tmp_path, monkeypatch):
    path = str(tmp_path / "image.png")
    with open(path, "wb") as file:
        file.write(b"placeholder")
    entered, release, exited, stop = (threading.Event() for _ in range(4))
    original_isfile = os.path.isfile

    def isfile(checked_path):
        if checked_path == path:
            entered.set()
            if not release.wait(5):
                raise TimeoutError("path check was not released")
            exited.set()
        return original_isfile(checked_path)

    monkeypatch.setattr(faiss_worker.os.path, "isfile", isfile)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            lambda: faiss_worker.FaissPairSearcher(
                [path], 80, is_running_callback=lambda: not stop.is_set()).run())
        try:
            assert entered.wait(5)
            stop.set()
            assert future.result(timeout=2) == []
        finally:
            release.set()
            assert exited.wait(5)


@pytest.mark.parametrize("consumer", ["similar", "pairs"])
@pytest.mark.parametrize("stage", ["open", "read", "write", "commit", "prune"])
def test_search_cancels_sqlite_lock_without_partial_changes(
        qapp, tmp_path, monkeypatch, consumer, stage):
    source = str(tmp_path / "source.png")
    faiss_worker.PIL.Image.new("RGB", (4, 4), "red").save(source)
    db_path = str(tmp_path / "embeddings.db")
    monkeypatch.setattr(faiss_worker, "DB_PATH", db_path)
    conn = faiss_worker._open_embeddings_db()
    vector = np.ones(1024, dtype=np.float32).tobytes()
    conn.execute("INSERT INTO embeddings VALUES (?, ?, ?)",
                 (source, os.path.getmtime(source), vector))
    if stage not in ("write", "commit"):
        _mark_embeddings_current(conn, [source])
    missing = str(tmp_path / "missing.png")
    if stage == "prune":
        conn.execute("INSERT INTO embeddings VALUES (?, ?, ?)", (missing, 1, b"old"))
        conn.execute("INSERT INTO embedding_file_states VALUES (?, ?)", (missing, "old"))
    conn.commit()
    expected_rows = conn.execute("SELECT * FROM embeddings ORDER BY path").fetchall()
    expected_states = conn.execute(
        "SELECT * FROM embedding_file_states ORDER BY path").fetchall()
    conn.close()
    holder = sqlite3.connect(db_path)
    if stage == "open":
        holder.execute("BEGIN EXCLUSIVE")
    elif stage == "read":
        pass
    elif stage == "commit":
        holder.execute("BEGIN")
        holder.execute("SELECT * FROM embeddings").fetchall()
    else:
        holder.execute("BEGIN IMMEDIATE")

    entered = threading.Event()
    read_ready, release_read = threading.Event(), threading.Event()
    connect = sqlite3.connect

    class TracedCursor(sqlite3.Cursor):
        def execute(self, sql, parameters=()):
            if stage == "read" and "SELECT e.path, s.stamp, e.embedding" in sql:
                read_ready.set()
                if not release_read.wait(5):
                    raise TimeoutError("read was not released")
                entered.set()
            return super().execute(sql, parameters)

        def executemany(self, sql, parameters):
            if stage == "prune" and sql.startswith("DELETE FROM embeddings"):
                entered.set()
            return super().executemany(sql, parameters)

    class TracedConnection(sqlite3.Connection):
        writing = False

        def cursor(self, factory=TracedCursor):
            return super().cursor(factory)

        def execute(self, sql, parameters=()):
            if stage == "open" and "CREATE TABLE IF NOT EXISTS embeddings" in sql:
                entered.set()
            if sql.startswith("INSERT OR REPLACE INTO embeddings"):
                self.writing = True
                if stage == "write":
                    entered.set()
            return super().execute(sql, parameters)

        def commit(self):
            if stage == "commit" and self.writing:
                entered.set()
            return super().commit()

    monkeypatch.setattr(sqlite3, "connect",
                        lambda *args, **kwargs: connect(
                            *args, factory=TracedConnection, **kwargs))

    class Embedder:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def embed(self, _image):
            return SimpleNamespace(
                embeddings=[SimpleNamespace(embedding=np.ones(1024, dtype=np.float32))])

    vision = SimpleNamespace(
        ImageEmbedderOptions=lambda **kwargs: kwargs,
        ImageEmbedder=SimpleNamespace(create_from_options=lambda _options: Embedder()))
    python = SimpleNamespace(BaseOptions=lambda **kwargs: kwargs, vision=vision)
    mp = SimpleNamespace(ImageFormat=SimpleNamespace(SRGB="srgb"),
                         Image=lambda **kwargs: kwargs["data"],
                         tasks=SimpleNamespace(python=python))
    monkeypatch.setitem(sys.modules, "mediapipe", mp)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks", mp.tasks)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks.python", python)
    monkeypatch.setattr(faiss_worker, "_download_model_if_needed", lambda **_kwargs: None)
    stopped = threading.Event()
    worker = None
    pool = None
    try:
        if consumer == "similar":
            worker = faiss_worker.FAISSSimilarSearchWorker(
                source, 80, "", "", visible_paths=[source])
            results, errors = [], []
            worker.results_found.connect(results.append)
            worker.error.connect(errors.append)
            worker.start()
        else:
            searcher = faiss_worker.FaissPairSearcher(
                [source], 80, is_running_callback=lambda: not stopped.is_set())
            pool = ThreadPoolExecutor(max_workers=1)
            future = pool.submit(searcher.run)
        if stage == "read":
            assert read_ready.wait(5)
            holder.execute("BEGIN EXCLUSIVE")
            release_read.set()
        assert entered.wait(5)
        started = time.monotonic()
        if worker:
            worker.stop()
            assert not worker.isRunning()
            qapp.processEvents()
            assert results == [] and errors == []
        else:
            stopped.set()
            assert future.result(timeout=2) == []
            assert searcher.neighbor_snapshot is None
        assert time.monotonic() - started < 2
        holder.rollback()
        assert holder.execute(
            "SELECT * FROM embeddings ORDER BY path").fetchall() == expected_rows
        assert holder.execute(
            "SELECT * FROM embedding_file_states ORDER BY path").fetchall() == expected_states
    finally:
        stopped.set()
        release_read.set()
        holder.rollback()
        holder.close()
        if worker:
            worker.stop()
        if pool:
            pool.shutdown(wait=True)


def test_embedding_sqlite_lock_retries_after_release(tmp_path, monkeypatch):
    source = str(tmp_path / "source.png")
    faiss_worker.PIL.Image.new("RGB", (4, 4), "red").save(source)
    db_path = str(tmp_path / "embeddings.db")
    monkeypatch.setattr(faiss_worker, "DB_PATH", db_path)
    conn = faiss_worker._open_embeddings_db()
    conn.execute("INSERT INTO embeddings VALUES (?, ?, ?)",
                 (source, os.path.getmtime(source),
                  np.ones(1024, dtype=np.float32).tobytes()))
    _mark_embeddings_current(conn, [source])
    conn.commit()
    conn.close()
    holder = sqlite3.connect(db_path)
    holder.execute("BEGIN EXCLUSIVE")
    entered = threading.Event()
    attempts = []
    connect = sqlite3.connect

    class TracedConnection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if "CREATE TABLE IF NOT EXISTS embeddings" in sql:
                attempts.append(True)
                entered.set()
            return super().execute(sql, parameters)

    monkeypatch.setattr(sqlite3, "connect",
                        lambda *args, **kwargs: connect(
                            *args, factory=TracedConnection, **kwargs))
    searcher = faiss_worker.FaissPairSearcher([source], 80)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(searcher.run)
        try:
            assert entered.wait(5)
            time.sleep(0.25)
            holder.rollback()
            assert future.result(timeout=5) == []
            assert searcher.neighbor_snapshot is not None
            assert len(attempts) >= 2
        finally:
            holder.rollback()
            holder.close()


def test_embedding_batch_rechecks_file_after_sqlite_lock_retry(tmp_path, monkeypatch):
    path = str(tmp_path / "source.png")
    faiss_worker.PIL.Image.new("RGB", (4, 4), "red").save(path)
    db_path = str(tmp_path / "embeddings.db")
    monkeypatch.setattr(faiss_worker, "DB_PATH", db_path)
    conn = faiss_worker._open_embeddings_db()
    conn.execute("INSERT INTO embeddings VALUES (?, ?, ?)",
                 (path, os.path.getmtime(path), b"old"))
    _mark_embeddings_current(conn, [path])
    conn.commit()
    previous = conn.execute("SELECT * FROM embeddings").fetchall()
    states = conn.execute("SELECT * FROM embedding_file_states").fetchall()
    conn.close()
    entry = (path, b"new", 0,
             faiss_worker._embedding_file_stamp(path))
    holder = sqlite3.connect(db_path)
    holder.execute("BEGIN IMMEDIATE")
    entered = threading.Event()
    connect = sqlite3.connect

    class TracedConnection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if sql.startswith("INSERT OR REPLACE INTO embeddings"):
                entered.set()
            return super().execute(sql, parameters)

    monkeypatch.setattr(sqlite3, "connect",
                        lambda *args, **kwargs: connect(
                            *args, factory=TracedConnection, **kwargs))

    def store():
        conn = faiss_worker._open_embeddings_db(lambda: True)
        try:
            return faiss_worker._store_embedding_batch(conn, [entry], lambda: True)
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(store)
        try:
            assert entered.wait(5)
            original = os.stat(path)
            faiss_worker.PIL.Image.new("RGB", (4, 4), "blue").save(path)
            os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
            with pytest.raises(RuntimeError, match="changed during similarity analysis"):
                future.result(timeout=2)
            holder.rollback()
            assert holder.execute("SELECT * FROM embeddings").fetchall() == previous
            assert holder.execute("SELECT * FROM embedding_file_states").fetchall() == states
        finally:
            holder.rollback()
            holder.close()


def test_embedding_sqlite_interrupted_query_reports_cancellation(tmp_path, monkeypatch):
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "embeddings.db"))
    entered, stop = threading.Event(), threading.Event()

    def query():
        conn = faiss_worker._open_embeddings_db(lambda: not stop.is_set())
        conn.set_trace_callback(lambda sql: entered.set() if sql.startswith("WITH RECURSIVE") else None)
        try:
            with pytest.raises(faiss_worker._EmbeddingDatabaseCancelled):
                faiss_worker._run_embedding_sql(
                    conn, lambda: conn.execute(
                        "WITH RECURSIVE numbers(n) AS (VALUES(0) UNION ALL "
                        "SELECT n+1 FROM numbers WHERE n < 1000000000) "
                        "SELECT sum(n) FROM numbers").fetchone(),
                    lambda: not stop.is_set())
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(query)
        try:
            assert entered.wait(5)
            time.sleep(0.02)
            stop.set()
            future.result(timeout=2)
        finally:
            stop.set()


def test_embedding_sqlite_lock_timeout_is_reported(tmp_path, monkeypatch):
    db_path = str(tmp_path / "embeddings.db")
    monkeypatch.setattr(faiss_worker, "DB_PATH", db_path)
    conn = faiss_worker._open_embeddings_db()
    conn.close()
    holder = sqlite3.connect(db_path)
    holder.execute("BEGIN EXCLUSIVE")
    try:
        started = time.monotonic()
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            faiss_worker._open_embeddings_db(lambda: True)
        elapsed = time.monotonic() - started
        assert 4.5 <= elapsed < 8
    finally:
        holder.rollback()
        holder.close()


def test_embedding_sqlite_non_lock_errors_are_propagated(tmp_path, monkeypatch):
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "embeddings.db"))
    conn = faiss_worker._open_embeddings_db(lambda: True)
    try:
        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            faiss_worker._run_embedding_sql(
                conn, lambda: conn.execute("SELECT * FROM missing_table").fetchall(),
                lambda: True)
    finally:
        conn.close()


def test_embedding_stamp_failure_is_reported(tmp_path, monkeypatch):
    path = str(tmp_path / "source.png")

    def fail(_path):
        raise PermissionError("access denied")

    monkeypatch.setattr(faiss_worker, "_embedding_file_stamp", fail)
    with pytest.raises(RuntimeError, match="changed during similarity analysis") as error:
        faiss_worker._embedding_stamps([path], lambda: True)
    assert isinstance(error.value.__cause__, PermissionError)


@pytest.mark.parametrize(
    "consumer,stage",
    [("similar", stage) for stage in (
        "refresh_stamp", "load_stamp", "snapshot_stamp",
        "generate_stat", "image_read", "before_store", "query_read")] +
    [("pairs", stage) for stage in (
        "refresh_stamp", "load_stamp", "snapshot_stamp",
        "generate_stat", "image_read", "before_store")])
def test_search_cancels_blocked_embedding_file_io(
        qapp, tmp_path, monkeypatch, consumer, stage):
    path = str(tmp_path / "source.png")
    faiss_worker.PIL.Image.new("RGB", (4, 4), "red").save(path)
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "embeddings.db"))
    conn = faiss_worker._open_embeddings_db()
    vector = np.ones(1024, dtype=np.float32).tobytes()
    initial = None if stage == "query_read" else vector
    conn.execute("INSERT INTO embeddings VALUES (?, ?, ?)",
                 (path, os.path.getmtime(path), initial))
    needs_generation = stage in ("generate_stat", "image_read", "before_store")
    if not needs_generation:
        _mark_embeddings_current(conn, [path])
    conn.commit()
    original_rows = conn.execute("SELECT * FROM embeddings").fetchall()
    original_states = conn.execute("SELECT * FROM embedding_file_states").fetchall()
    conn.close()
    entered, release, exited, stop = (threading.Event() for _ in range(4))

    def wait_for_release():
        entered.set()
        if not release.wait(5):
            raise TimeoutError("file I/O was not released")
        exited.set()

    original_stamp = faiss_worker._embedding_file_stamp
    calls = 0
    block_call = {"refresh_stamp": 1, "load_stamp": 2,
                  "snapshot_stamp": 3, "before_store": 2}.get(stage)

    def file_stamp(checked_path):
        nonlocal calls
        calls += 1
        if calls == block_call:
            wait_for_release()
        return original_stamp(checked_path)

    monkeypatch.setattr(faiss_worker, "_embedding_file_stamp", file_stamp)
    if stage == "generate_stat":
        original_stat = os.stat

        def stat(checked_path, *args, **kwargs):
            if checked_path == path and threading.current_thread().name == "EmbeddingImageIO":
                wait_for_release()
            return original_stat(checked_path, *args, **kwargs)

        monkeypatch.setattr(faiss_worker.os, "stat", stat)
    if stage in ("image_read", "query_read"):
        original_read = faiss_worker._read_rgb_image

        def read_image(checked_path):
            wait_for_release()
            return original_read(checked_path)

        monkeypatch.setattr(faiss_worker, "_read_rgb_image", read_image)

    class Embedder:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def embed(self, _image):
            return SimpleNamespace(
                embeddings=[SimpleNamespace(embedding=np.ones(1024, dtype=np.float32))])

    vision = SimpleNamespace(
        ImageEmbedderOptions=lambda **kwargs: kwargs,
        ImageEmbedder=SimpleNamespace(create_from_options=lambda _options: Embedder()))
    python = SimpleNamespace(BaseOptions=lambda **kwargs: kwargs, vision=vision)
    mp = SimpleNamespace(ImageFormat=SimpleNamespace(SRGB="srgb"),
                         Image=lambda **kwargs: kwargs["data"],
                         tasks=SimpleNamespace(python=python))
    monkeypatch.setitem(sys.modules, "mediapipe", mp)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks", mp.tasks)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks.python", python)
    monkeypatch.setattr(faiss_worker, "_download_model_if_needed", lambda **_kwargs: None)

    worker = None
    pool = None
    try:
        if consumer == "similar":
            worker = faiss_worker.FAISSSimilarSearchWorker(
                path, 80, "", "", visible_paths=[path])
            results, errors = [], []
            worker.results_found.connect(results.append)
            worker.error.connect(errors.append)
            worker.start()
        else:
            pool = ThreadPoolExecutor(max_workers=1)
            searcher = faiss_worker.FaissPairSearcher(
                [path], 80, is_running_callback=lambda: not stop.is_set())
            future = pool.submit(searcher.run)
        assert entered.wait(5)
        started = time.monotonic()
        if worker:
            worker.stop()
            assert not worker.isRunning()
            qapp.processEvents()
            assert results == [] and errors == []
        else:
            stop.set()
            assert future.result(timeout=2) == []
            assert searcher.neighbor_snapshot is None
        assert time.monotonic() - started < 2
        with sqlite3.connect(faiss_worker.DB_PATH, timeout=1) as conn:
            conn.execute("BEGIN IMMEDIATE")
            assert conn.execute("SELECT * FROM embeddings").fetchall() == original_rows
            assert conn.execute("SELECT * FROM embedding_file_states").fetchall() == original_states
            conn.execute("UPDATE embeddings SET mtime = mtime WHERE path = ?", (path,))
        release.set()
        assert exited.wait(5)
        with sqlite3.connect(faiss_worker.DB_PATH) as conn:
            assert conn.execute("SELECT * FROM embeddings").fetchall() == original_rows
            assert conn.execute("SELECT * FROM embedding_file_states").fetchall() == original_states
    finally:
        release.set()
        stop.set()
        if worker:
            worker.stop()
        if pool:
            pool.shutdown(wait=True)
        exited.wait(5)


def test_stopping_crop_search_abandons_blocked_model_download(
        qapp, tmp_path, monkeypatch):
    from bagheeraview.core import modeldownload

    path = str(tmp_path / "source.png")
    with open(path, "wb") as file:
        file.write(b"placeholder")
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "embeddings.db"))
    monkeypatch.setattr(faiss_worker, "MODEL_PATH", str(tmp_path / "model.tflite"))
    conn = faiss_worker._open_embeddings_db()
    conn.execute("INSERT INTO embeddings VALUES (?, 1, ?)",
                 (path, np.ones(1024, dtype=np.float32).tobytes()))
    _mark_embeddings_current(conn, [path])
    conn.commit()
    conn.close()
    entered, release, closed = threading.Event(), threading.Event(), threading.Event()

    class Response(io.BytesIO):
        headers = {}

        def read(self, size=-1):
            entered.set()
            if not release.wait(5):
                raise TimeoutError("network read was not released")
            return super().read(size)

        def close(self):
            super().close()
            closed.set()

    monkeypatch.setattr(modeldownload.urllib.request, "urlopen",
                        lambda *_args, **_kwargs: Response(b"xxxxTFL3model"))
    worker = faiss_worker.FAISSSimilarSearchWorker(
        path, 80, "", "", visible_paths=[path],
        query_image=QImage(2, 2, QImage.Format_RGB32))
    results, errors = [], []
    worker.results_found.connect(results.append)
    worker.error.connect(errors.append)
    worker.start()
    try:
        assert entered.wait(5)
        started = time.monotonic()
        worker.stop()
        assert time.monotonic() - started < 2
        assert not worker.isRunning()
        qapp.processEvents()
        assert results == [] and errors == []
        assert not os.path.exists(faiss_worker.MODEL_PATH)
    finally:
        release.set()
        worker.stop()
        assert closed.wait(5)


def test_in_memory_query_embedding_preserves_rgb_with_padded_rows(
        qapp, monkeypatch):
    captured = []
    vector = np.ones(1024, dtype=np.float32)

    class Embedder:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def embed(self, image):
            captured.append(image)
            return SimpleNamespace(
                embeddings=[SimpleNamespace(embedding=vector)])

    vision = SimpleNamespace(
        ImageEmbedderOptions=lambda **kwargs: kwargs,
        ImageEmbedder=SimpleNamespace(
            create_from_options=lambda _options: Embedder()))
    python = SimpleNamespace(
        BaseOptions=lambda **kwargs: kwargs, vision=vision)
    mp = SimpleNamespace(
        ImageFormat=SimpleNamespace(SRGB="srgb"),
        Image=lambda **kwargs: kwargs["data"], tasks=SimpleNamespace(python=python))
    monkeypatch.setitem(sys.modules, "mediapipe", mp)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks", mp.tasks)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks.python", python)
    monkeypatch.setattr(faiss_worker, "_download_model_if_needed", Mock())
    query = QImage(3, 2, QImage.Format_RGB32)
    query.fill(QColor(11, 22, 33))

    result = faiss_worker._embed_single_image("/unused.png", query)

    np.testing.assert_array_equal(result, vector)
    np.testing.assert_array_equal(captured[0], np.full(
        (2, 3, 3), [11, 22, 33], dtype=np.uint8))


def test_rescan_passes_same_selection_to_new_worker(qapp, monkeypatch):
    query = QImage(3, 2, QImage.Format_RGB32)
    worker = SimpleNamespace(
        progress_update=SimpleNamespace(connect=Mock()),
        results_found=SimpleNamespace(connect=Mock()),
        error=SimpleNamespace(connect=Mock()),
        finished=SimpleNamespace(connect=Mock()),
        start=Mock())
    create_worker = Mock(return_value=worker)
    monkeypatch.setattr(similardialog, "FAISSSimilarSearchWorker", create_worker)
    dialog = SimpleNamespace(
        worker=None, target_path="/source.png", query_image=query,
        table=SimpleNamespace(setRowCount=Mock()),
        btn_search=SimpleNamespace(setEnabled=Mock()),
        progress_bar=SimpleNamespace(show=Mock(), setRange=Mock()),
        visible_only_check=SimpleNamespace(isChecked=lambda: True),
        threshold_spin=SimpleNamespace(value=lambda: 65),
        main_win=SimpleNamespace(
            proxy_model=SimpleNamespace(
                get_visible_paths=lambda: ["/source.png", "/other.png"])),
        on_progress=Mock(), on_results_found=Mock(),
        on_search_error=Mock(), _clear_preview=Mock(), on_finished=Mock())

    similardialog.SimilarImagesDialog.start_search(dialog)

    assert create_worker.call_args.kwargs["query_image"] is query
    assert create_worker.call_args.kwargs["visible_paths"] == [
        "/source.png", "/other.png"]
    worker.start.assert_called_once_with()


def test_failed_selection_embedding_is_reported(qapp, tmp_path, monkeypatch):
    source = tmp_path / "source.png"
    source.write_bytes(b"placeholder")
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "embeddings.db"))
    conn = faiss_worker._open_embeddings_db()
    conn.execute("INSERT INTO embeddings VALUES (?, 1, NULL)", (str(source),))
    _mark_embeddings_current(conn, [str(source)])
    conn.commit()
    conn.close()
    monkeypatch.setattr(faiss_worker, "_refresh_embeddings", Mock())
    monkeypatch.setattr(faiss_worker, "_embed_single_image", Mock(return_value=None))
    worker = faiss_worker.FAISSSimilarSearchWorker(
        str(source), 80, "", "", visible_paths=[str(source)],
        query_image=QImage(2, 2, QImage.Format_RGB32))
    errors = []
    results = []
    worker.error.connect(errors.append)
    worker.results_found.connect(results.append)

    worker.run()

    assert errors == ["Could not calculate selection embedding"]
    assert results == []


def test_similarity_index_is_reused_until_its_records_change(
        qapp, tmp_path, monkeypatch):
    paths = [str(tmp_path / f"{index}.jpg") for index in range(4)]
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "vectors.db"))
    stamps = {path: (1, index, 3, 4, 5) for index, path in enumerate(paths)}
    monkeypatch.setattr(faiss_worker, "_embedding_file_stamp", stamps.__getitem__)
    monkeypatch.setattr(faiss_worker.os.path, "isfile", lambda _: True)
    monkeypatch.setattr(faiss_worker, "_refresh_embeddings", Mock())

    def unit(*values):
        vector = np.zeros(1024, dtype=np.float32)
        vector[:len(values)] = values
        return vector

    vectors = {paths[0]: unit(1), paths[1]: unit(1, 0.1),
               paths[2]: unit(0, 1), paths[3]: unit(1, 1)}
    conn = faiss_worker._open_embeddings_db()
    conn.executemany("INSERT INTO embeddings VALUES (?, 1, ?)",
                     [(path, vector.tobytes()) for path, vector in vectors.items()])
    _mark_embeddings_current(conn, paths)
    conn.commit()
    conn.close()
    loads = Mock(wraps=faiss_worker._load_embedding_vectors)
    monkeypatch.setattr(faiss_worker, "_load_embedding_vectors", loads)

    def search(scope=paths):
        worker = faiss_worker.FAISSSimilarSearchWorker(
            paths[0], 50, "", "", visible_paths=scope)
        results, errors = [], []
        worker.results_found.connect(results.append)
        worker.error.connect(errors.append)
        worker.run()
        assert not errors
        return dict(results[0])

    first = search()
    assert set(first) == {paths[1], paths[3]}
    assert loads.call_count == 1
    assert search() == first
    assert loads.call_count == 1

    # A narrower scope builds its own index.
    assert set(search(paths[:2])) == {paths[1]}
    assert loads.call_count == 2

    # A regenerated vector changes the file stamp: the index is rebuilt.
    stamps[paths[2]] = (1, 2, 30, 4, 5)
    conn = faiss_worker._open_embeddings_db()
    conn.execute("UPDATE embeddings SET embedding = ? WHERE path = ?",
                 (unit(1).tobytes(), paths[2]))
    conn.execute("UPDATE embedding_file_states SET stamp = ? WHERE path = ?",
                 (faiss_worker._embedding_stamp_text(stamps[paths[2]]), paths[2]))
    conn.commit()
    conn.close()
    assert set(search()) == {paths[1], paths[2], paths[3]}
    assert loads.call_count == 3

    # An invalidation raises the generation: the index is rebuilt.
    conn = faiss_worker._open_embeddings_db()
    conn.execute("INSERT INTO embedding_generations(path, generation) VALUES (?, 1)",
                 (paths[3],))
    conn.commit()
    conn.close()
    assert set(search()) == {paths[1], paths[2], paths[3]}
    assert loads.call_count == 4

    faiss_worker.release_similar_index()
    search()
    assert loads.call_count == 5


def test_similarity_search_reports_every_phase(qapp, tmp_path, monkeypatch):
    paths = [str(tmp_path / f"{index:03}.jpg") for index in range(450)]
    for path in paths:
        open(path, "wb").close()
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "vectors.db"))
    monkeypatch.setattr(faiss_worker, "_PROGRESS_INTERVAL", 0)
    vector = np.zeros(1024, dtype=np.float32)
    vector[0] = 1
    conn = faiss_worker._open_embeddings_db()
    conn.executemany("INSERT INTO embeddings VALUES (?, 1, ?)",
                     [(path, vector.tobytes()) for path in paths])
    _mark_embeddings_current(conn, paths)
    conn.commit()
    conn.close()
    faiss_worker.release_similar_index()
    worker = faiss_worker.FAISSSimilarSearchWorker(
        paths[0], 50, [str(tmp_path)], [])
    updates, results, errors = [], [], []
    worker.progress_update.connect(lambda *args: updates.append(args))
    worker.results_found.connect(results.append)
    worker.error.connect(errors.append)
    try:
        worker.run()
    finally:
        faiss_worker.release_similar_index()

    assert not errors and len(results[0]) == 449
    messages = [message for _done, _total, message in updates]
    phases = [
        "Listing images: 450 found", "Checking images 200/450",
        "Checking images 400/450", "Reading the AI cache 400/450",
        "Reading the AI cache 450/450", "Loading AI vectors 400/450",
        "Loading AI vectors 450/450", "Searching similar images...",
        "Verifying the results 400/450", "Verifying the results 450/450"]
    positions = [messages.index(phase) for phase in phases]
    assert positions == sorted(positions)
    assert (200, 450, "Checking images 200/450") in updates


@pytest.mark.parametrize("cached", [False, True])
def test_similarity_search_reports_the_model_download(
        qapp, tmp_path, monkeypatch, cached):
    path = str(tmp_path / "a.jpg")
    open(path, "wb").close()
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "vectors.db"))
    monkeypatch.setattr(faiss_worker, "model_is_valid_cancellable",
                        lambda *_args: cached)
    updates = []

    def download(*_args, **_kwargs):
        # The message is shown before the download starts.
        assert updates[-1] == (0, 0, "Downloading the AI model...")
        raise OSError("no network")

    monkeypatch.setattr(faiss_worker, "download_model", download)
    monkeypatch.setattr(faiss_worker, "_generate_embeddings",
                        Mock(side_effect=OSError("stop here")))
    worker = faiss_worker.FAISSSimilarSearchWorker(
        path, 50, "", "", visible_paths=[path])
    errors = []
    worker.progress_update.connect(lambda *args: updates.append(args))
    worker.error.connect(errors.append)
    worker.run()

    assert errors == ["stop here" if cached else "no network"]
    assert ("Downloading the AI model..."
            in [message for *_, message in updates]) is not cached


def test_vector_changed_after_stamp_check_is_reported(qapp, tmp_path, monkeypatch):
    path = str(tmp_path / "a.jpg")
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "vectors.db"))
    monkeypatch.setattr(faiss_worker, "_embedding_file_stamp",
                        lambda _path: (1, 2, 3, 4, 5))
    conn = faiss_worker._open_embeddings_db()
    conn.execute("INSERT INTO embeddings VALUES (?, 1, ?)",
                 (path, np.ones(1024, dtype=np.float32).tobytes()))
    _mark_embeddings_current(conn, [path])
    conn.commit()
    stamp = faiss_worker._embedding_stamp_text((1, 2, 3, 4, 5))
    assert faiss_worker._load_embedding_vectors(conn, {path: (stamp, 0)})[0][0] == path
    with pytest.raises(RuntimeError, match="changed"):
        faiss_worker._load_embedding_vectors(conn, {path: (stamp, 1)})
    with pytest.raises(RuntimeError, match="changed"):
        faiss_worker._load_embedding_vectors(
            conn, {path: (stamp, 0), path + "x": (stamp, 0)})
    conn.close()
