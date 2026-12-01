"""The main window keeps the reference faces in step with its images."""
import os
import threading
import time
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from bagheeraview.core import (
    app, filesystemwatcher, imagescanner, metadatamanager,
    recognitionmaintenance)
from bagheeraview.core.personrecognition import PersonRecognitionDB
from bagheeraview.core.recognitionmaintenance import SourceCheck

REGION = {"x": 0.5, "y": 0.5, "w": 0.4, "h": 0.4}


@pytest.fixture
def window(tmp_path, monkeypatch):
    qapp = QApplication.instance() or QApplication([])
    monkeypatch.setattr(app, "CONFIG_PATH", str(tmp_path / "config"))
    monkeypatch.setattr(app, "HISTORY_PATH", str(tmp_path / "history"))
    monkeypatch.setattr(app, "BOOKMARKS_PATH", str(tmp_path / "bookmarks"))
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    monkeypatch.setattr(filesystemwatcher, "HAVE_WATCHDOG", False)
    monkeypatch.setattr(metadatamanager, "set_app_modified_callback", lambda _: None)
    monkeypatch.setattr(app.MainWindow, "save_config", lambda self: None)
    cache = imagescanner.ThumbnailCache()
    win = app.MainWindow(cache, [], imagescanner.ThreadPoolManager(), None)
    try:
        yield win
    finally:
        win.perform_shutdown()
        win.deleteLater()
        qapp.processEvents()


@pytest.fixture
def faces():
    """The shared person recognition database (in the test folder)."""
    database = PersonRecognitionDB.get_instance()
    try:
        yield database
    finally:
        database.close()


def _image(folder, name):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    with open(path, "wb"):
        pass
    return path


def _add(database, face_id, path, seed):
    encoding = [((seed * 7 + i) % 13) / 13.0 for i in range(128)]
    assert database.add_face(face_id, encoding, "Person/Ana",
                             source={"path": path, **REGION})


def _load(win, paths):
    win.found_items_data = [(p, None, 1000.0 + i, [], 0, i + 1, 1)
                            for i, p in enumerate(paths)]
    win._known_paths = set(paths)
    win.rebuild_view(full_reset=True)


def _wait_for_maintenance(win, timeout=10):
    deadline = time.monotonic() + timeout
    while getattr(win, "recognition_checker", None) is not None:
        assert time.monotonic() < deadline, "maintenance did not finish"
        QApplication.processEvents()
        time.sleep(0.01)


def test_rename_moves_the_reference_faces(window, faces, tmp_path):
    old = _image(str(tmp_path / "photos"), "a.jpg")
    new = os.path.join(str(tmp_path / "photos"), "renamed.jpg")
    _add(faces, "face_a", old, 1)
    _load(window, [old])

    os.rename(old, new)
    window.propagate_rename(old, new)

    assert faces.source_paths() == {"face_a": new}


def test_move_moves_the_reference_faces(window, faces, tmp_path, monkeypatch):
    old = _image(str(tmp_path / "photos"), "a.jpg")
    target = str(tmp_path / "unified")
    os.makedirs(target)
    _add(faces, "face_a", old, 1)
    _load(window, [old])
    monkeypatch.setattr(window, "get_selected_paths", lambda: [old])
    monkeypatch.setattr(app.QFileDialog, "getExistingDirectory",
                        lambda *_args, **_kwargs: target)

    window.move_current_image()

    assert faces.source_paths() == {"face_a": os.path.join(target, "a.jpg")}


def test_move_over_an_image_deletes_its_reference_faces(
        window, faces, tmp_path, monkeypatch):
    moved = _image(str(tmp_path / "photos"), "a.jpg")
    target = str(tmp_path / "unified")
    replaced = _image(target, "a.jpg")
    _add(faces, "face_moved", moved, 1)
    _add(faces, "face_replaced", replaced, 2)
    _load(window, [moved])
    monkeypatch.setattr(window, "get_selected_paths", lambda: [moved])
    monkeypatch.setattr(app.QFileDialog, "getExistingDirectory",
                        lambda *_args, **_kwargs: target)
    monkeypatch.setattr(app.QMessageBox, "question",
                        lambda *_args, **_kwargs: QMessageBox.Yes)

    window.move_current_image()

    assert faces.source_paths() == {"face_moved": replaced}


def test_delete_removes_the_reference_faces(window, faces, tmp_path, monkeypatch):
    doomed = _image(str(tmp_path / "photos"), "a.jpg")
    kept = _image(str(tmp_path / "photos"), "b.jpg")
    _add(faces, "face_doomed", doomed, 1)
    _add(faces, "face_kept", kept, 2)
    _load(window, [doomed, kept])
    monkeypatch.setattr(window, "get_selected_paths", lambda: [doomed])

    def fake_trash(cmd, **_kwargs):
        for target in cmd[3:]:
            os.remove(target)
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(app.subprocess, "run", fake_trash)

    window.delete_current_image(permanent=False)

    assert faces.source_paths() == {"face_kept": kept}


def test_maintenance_deletes_the_faces_of_missing_images(
        window, faces, tmp_path, monkeypatch):
    kept = _image(str(tmp_path / "photos"), "kept.jpg")
    deleted = os.path.join(str(tmp_path / "photos"), "deleted.jpg")
    _add(faces, "face_kept", kept, 1)
    _add(faces, "face_deleted", deleted, 2)
    asked = []

    def accept(_parent, result):
        asked.append(result)
        return dict(result.missing)

    monkeypatch.setattr(app, "confirm_reference_faces_deletion", accept)

    window.person_recognition_maintenance()
    _wait_for_maintenance(window)

    assert [result.missing for result in asked] == [{"face_deleted": deleted}]
    assert faces.source_paths() == {"face_kept": kept}
    assert window.status_lbl.text() == "Deleted 1 reference face."


def test_maintenance_when_everything_is_up_to_date(window, faces, tmp_path, monkeypatch):
    _add(faces, "face_kept", _image(str(tmp_path / "photos"), "kept.jpg"), 1)
    monkeypatch.setattr(app, "confirm_reference_faces_deletion",
                        lambda *_args: pytest.fail("nothing to confirm"))

    window.person_recognition_maintenance()
    _wait_for_maintenance(window)

    assert window.status_lbl.text() == "Person recognition data is up to date."


def test_maintenance_without_person_recognition_data(window):
    window.person_recognition_maintenance()

    assert getattr(window, "recognition_checker", None) is None
    assert window.status_lbl.text() == "There is no person recognition data."
    assert PersonRecognitionDB._instance is None


def test_no_dialog_once_the_shutdown_started(window, monkeypatch):
    monkeypatch.setattr(app, "confirm_reference_faces_deletion",
                        lambda *_args: pytest.fail("dialog during shutdown"))
    window._is_shutting_down = True
    try:
        window._on_recognition_check_finished(
            SourceCheck(missing={"face_a": "/p/a.jpg"}, images=1))
    finally:
        # Let the fixture shut the window down for real.
        window._is_shutting_down = False


def test_shutdown_does_not_wait_for_a_blocked_check(window, faces, tmp_path, monkeypatch):
    _add(faces, "face_a", str(tmp_path / "offline" / "a.jpg"), 1)
    release = threading.Event()
    started = threading.Event()

    def blocked_check(_sources, should_stop, _progress):
        started.set()
        release.wait(10)
        return None if should_stop() else SourceCheck()

    monkeypatch.setattr(recognitionmaintenance, "check_reference_faces",
                        blocked_check)
    try:
        window.person_recognition_maintenance()
        assert started.wait(5)
        window.person_recognition_maintenance()
        assert window.status_lbl.text() == \
            "Person recognition maintenance is already running."

        begin = time.monotonic()
        window.perform_shutdown()
        assert time.monotonic() - begin < 3
    finally:
        release.set()
