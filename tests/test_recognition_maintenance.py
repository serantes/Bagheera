"""Finding the reference faces whose image no longer exists."""
import threading
import time

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from bagheeraview.core import recognitionmaintenance
from bagheeraview.core.personrecognition import PersonRecognitionDB
from bagheeraview.core.recognitionmaintenance import (
    ReferenceFaceChecker, SourceCheck, check_reference_faces,
    classify_source_paths, confirm_reference_faces_deletion)
from bagheeraview.core.utils import folder_is_available

REGION = {"x": 0.5, "y": 0.5, "w": 0.4, "h": 0.4}


@pytest.fixture
def library(tmp_path):
    """A folder with one image left, a deleted image and unreachable ones."""
    folder = tmp_path / "photos"
    folder.mkdir()
    (folder / "kept.jpg").touch()
    empty = tmp_path / "unmounted"
    empty.mkdir()
    return {
        "kept": str(folder / "kept.jpg"),
        "deleted": str(folder / "deleted.jpg"),
        "empty_folder": str(empty / "a.jpg"),
        "no_folder": str(tmp_path / "gone" / "b.jpg"),
    }


def test_folder_is_available(tmp_path):
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "x").touch()
    (tmp_path / "empty").mkdir()

    assert folder_is_available(str(tmp_path / "full"))
    assert not folder_is_available(str(tmp_path / "empty"))
    assert not folder_is_available(str(tmp_path / "missing"))


def test_classify_source_paths(library):
    progress = []

    missing, unavailable = classify_source_paths(
        library.values(), progress=lambda done, total: progress.append((done, total)))

    assert missing == {library["deleted"]}
    assert unavailable == {library["empty_folder"], library["no_folder"]}
    assert progress[-1] == (4, 4)


def test_classify_source_paths_can_be_stopped(library):
    assert classify_source_paths(library.values(), should_stop=lambda: True) is None


def test_check_reference_faces_maps_the_faces(library):
    sources = {
        "face_kept": library["kept"],
        "face_deleted_1": library["deleted"],
        "face_deleted_2": library["deleted"],
        "face_unmounted": library["empty_folder"],
    }

    result = check_reference_faces(sources)

    assert result.missing == {"face_deleted_1": library["deleted"],
                              "face_deleted_2": library["deleted"]}
    assert result.unavailable == {"face_unmounted": library["empty_folder"]}
    assert result.images == 3


def _run(checker):
    finished, failed = [], []
    checker.check_finished.connect(finished.append)
    checker.check_failed.connect(failed.append)
    checker.start()
    assert checker.wait(10000)
    QApplication.processEvents()
    return finished, failed


def test_checker_reports_the_faces_of_missing_images(tmp_path, library):
    db = PersonRecognitionDB(db_path=str(tmp_path / "db"))
    try:
        encoding = [i / 128 for i in range(128)]
        db.add_face("face_kept", encoding, "Person/A",
                    source={"path": library["kept"], **REGION})
        db.add_face("face_deleted", [1 - v for v in encoding], "Person/B",
                    source={"path": library["deleted"], **REGION})

        finished, failed = _run(ReferenceFaceChecker(db))

        assert failed == []
        assert len(finished) == 1
        assert finished[0].missing == {"face_deleted": library["deleted"]}
        assert finished[0].unavailable == {}
    finally:
        db.close()


def test_checker_reports_errors():
    class BrokenDatabase:
        def source_paths(self):
            raise RuntimeError("cannot read")

    finished, failed = _run(ReferenceFaceChecker(BrokenDatabase()))

    assert finished == []
    assert failed == ["cannot read"]


def test_checker_stops_at_once_while_a_check_is_blocked(monkeypatch):
    release = threading.Event()
    started = threading.Event()

    def blocked_check(_sources, should_stop, _progress):
        # A status call on a disconnected mount that does not return.
        started.set()
        release.wait(10)
        return None if should_stop() else SourceCheck()

    class Database:
        def source_paths(self):
            return {"face": "/mnt/offline/a.jpg"}

    monkeypatch.setattr(recognitionmaintenance, "check_reference_faces",
                        blocked_check)
    checker = ReferenceFaceChecker(Database())
    finished = []
    checker.check_finished.connect(finished.append)
    checker.start()
    try:
        assert started.wait(5)
        begin = time.monotonic()
        checker.stop()
        assert time.monotonic() - begin < 2
        QApplication.processEvents()
        assert finished == []
    finally:
        release.set()


def _answer(monkeypatch, button_text, check_box=False):
    """Make the confirmation dialog click a button as soon as it is shown."""
    shown = {}

    def fake_exec(box):
        checkbox = box.checkBox()
        shown["text"] = box.text()
        shown["checkbox"] = checkbox
        if checkbox is not None and check_box:
            checkbox.setChecked(True)
        for button in box.buttons():
            if button.text().replace("&", "") == button_text:
                shown["enabled"] = button.isEnabled()
                if button.isEnabled():
                    button.click()
                break
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    return shown


def test_confirmation_deletes_the_faces_of_missing_images(monkeypatch):
    result = SourceCheck(missing={"face_a": "/p/a.jpg"},
                         unavailable={"face_b": "/mnt/b.jpg"}, images=2)
    shown = _answer(monkeypatch, "Delete")

    assert confirm_reference_faces_deletion(None, result) == {"face_a": "/p/a.jpg"}
    assert "1 reference face belongs to an image" in shown["text"]
    assert "1 reference face is in a folder that is not available" in shown["text"]


def test_confirmation_can_include_unavailable_folders(monkeypatch):
    result = SourceCheck(missing={"face_a": "/p/a.jpg"},
                         unavailable={"face_b": "/mnt/b.jpg"}, images=2)
    _answer(monkeypatch, "Delete", check_box=True)

    assert confirm_reference_faces_deletion(None, result) == {
        "face_a": "/p/a.jpg", "face_b": "/mnt/b.jpg"}


def test_confirmation_can_be_cancelled(monkeypatch):
    result = SourceCheck(missing={"face_a": "/p/a.jpg"}, images=1)
    shown = _answer(monkeypatch, "Cancel")

    assert confirm_reference_faces_deletion(None, result) == {}
    assert shown["checkbox"] is None


def test_confirmation_is_translated(monkeypatch, ui_language):
    ui_language("es")
    result = SourceCheck(missing={"face_a": "/p/a.jpg", "face_b": "/p/b.jpg"},
                         images=2)
    shown = _answer(monkeypatch, "Eliminar")

    assert confirm_reference_faces_deletion(None, result) == result.missing
    assert "2 caras de referencia pertenecen a imágenes que ya no existen." \
        in shown["text"]


def test_unavailable_faces_need_the_option(monkeypatch):
    result = SourceCheck(unavailable={"face_b": "/mnt/b.jpg"}, images=1)

    shown = _answer(monkeypatch, "Delete")
    assert confirm_reference_faces_deletion(None, result) == {}
    assert shown["enabled"] is False
    assert "No reference face belongs to a deleted image." in shown["text"]

    _answer(monkeypatch, "Delete", check_box=True)
    assert confirm_reference_faces_deletion(None, result) == {"face_b": "/mnt/b.jpg"}
