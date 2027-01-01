import time
from types import SimpleNamespace
from threading import Event

import pytest
import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWidget

from bagheeraview.core import batchregions
from bagheeraview.core.app import MainWindow
from bagheeraview.core import imagecontroller, modeldownload, personrecognition, widgets
from bagheeraview.core import xmpmanager
from bagheeraview.core.constants import ITEM_TYPE_ROLE, PATH_ROLE
from bagheeraview.core.i18n import i18nc


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp):
    window = QWidget()
    rows = [("header", None), ("thumbnail", "/a.jpg"),
            ("thumbnail", "/b.jpg"), ("thumbnail", "/a.jpg")]
    window.proxy_model = SimpleNamespace(
        rowCount=lambda: len(rows), index=lambda row, _: row,
        data=lambda row, role: rows[row][0] if role == ITEM_TYPE_ROLE
        else rows[row][1] if role == PATH_ROLE else None,
    )
    window.face_names_history = []
    window.viewers = []
    window.batch_regions_dialog = None
    window.update_metadata_for_path = lambda *_args: None
    return window


def face(x=0.3):
    return {"x": x, "y": 0.3, "w": 0.2, "h": 0.2, "name": "", "type": "Face"}


def library(monkeypatch, whitelist):
    """Use `whitelist` as the library of the dialog."""
    monkeypatch.setattr(batchregions, "library_settings",
                        lambda: (tuple(whitelist), (), False, False))


def wait_for_listing(dialog):
    deadline = time.monotonic() + 10
    while dialog.is_listing() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    assert not dialog.is_listing()


def wait_for_event(event, timeout=2):
    deadline = time.monotonic() + timeout
    while not event.is_set() and time.monotonic() < deadline:
        QTest.qWait(10)
    return event.is_set()


def test_scope_count_uses_visible_thumbnails_or_library(window, tmp_path,
                                                        monkeypatch):
    for name in ("all.jpg", "sub/other.jpg", "notes.txt"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(b"x")
    library(monkeypatch, [str(tmp_path)])
    dialog = batchregions.BatchRegionsDialog(window)
    assert dialog.paths == ["/a.jpg", "/b.jpg"]
    assert dialog.count_label.text().endswith("2")

    # The library is listed in the background; Accept waits for it.
    dialog.displayed_check.setChecked(False)
    assert dialog.is_listing()
    assert not dialog.accept_button.isEnabled()
    wait_for_listing(dialog)
    assert dialog.paths == [str(tmp_path / "all.jpg"),
                            str(tmp_path / "sub/other.jpg")]
    assert dialog.count_label.text().endswith("2")
    assert dialog.accept_button.isEnabled()

    library(monkeypatch, [])
    dialog.update_paths()
    assert dialog.paths is None
    assert dialog.count_label.text().endswith("0")


def test_closing_the_dialog_stops_the_library_listing(window, tmp_path,
                                                      monkeypatch):
    (tmp_path / "a.jpg").write_bytes(b"x")
    library(monkeypatch, [str(tmp_path)])
    dialog = batchregions.BatchRegionsDialog(window)
    dialog.show()
    dialog.displayed_check.setChecked(False)
    scanner = dialog._library_scanner
    assert scanner is not None

    dialog.reject()

    assert not dialog.is_listing()
    assert scanner.isFinished()
    assert dialog.accept_button.isEnabled()


def test_batch_regions_window_is_modeless_and_reused(window):
    MainWindow.show_batch_regions(window)
    dialog = window.batch_regions_dialog

    assert dialog.isVisible()
    assert not dialog.isModal()

    MainWindow.show_batch_regions(window)
    assert window.batch_regions_dialog is dialog

    dialog.close()


def test_pets_require_tag_and_missing_whitelist_warn(window, monkeypatch):
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[-1]))
    dialog = batchregions.BatchRegionsDialog(window)
    dialog.region_combo.setCurrentIndex(1)
    dialog.start()
    assert warnings[-1] == i18nc("@label", "A forced tag is required for pets.")
    library(monkeypatch, [])
    dialog.displayed_check.setChecked(False)
    dialog.start()
    assert warnings[-1] == i18nc("@info", "The library has no folders. Add them in Settings > Library.")


def prepare_save(dialog, monkeypatch, existing):
    writes, tags = [], []
    monkeypatch.setattr(batchregions.XmpManager, "load_regions",
                        lambda _path, strict=False: list(existing))
    monkeypatch.setattr(batchregions.XmpManager, "save_regions",
                        lambda path, regions: writes.append((path, regions)) or True)
    monkeypatch.setattr(batchregions, "load_common_metadata",
                        lambda _path: SimpleNamespace(tags=["Other"], rating=3))
    dialog.controller = SimpleNamespace(
        _current_tags=[], _current_rating=0,
        toggle_tag=lambda tag, add: tags.append((tag, add)))
    return writes, tags


def test_forced_face_is_saved_for_recognition_and_preserves_existing(
        window, monkeypatch):
    dialog = batchregions.BatchRegionsDialog(window)
    existing = [dict(face(), name="Cat", type="Pet")]
    writes, tags = prepare_save(dialog, monkeypatch, existing)
    dialog.region_type = "Face"
    dialog.forced_tag = "People/Forced"
    dialog.recognition_enabled = True
    stored = []
    identified = []
    db = SimpleNamespace(
        identify_person=lambda encoding: identified.append(encoding) or (
            "People/Existing", "face-1"),
        add_faces=lambda faces: stored.extend(faces))
    monkeypatch.setattr(batchregions.PersonRecognitionDB, "get_instance",
                        lambda: db)
    dialog.save_detections("/a.jpg", [face()], [[2]])
    assert writes[0][1] == [existing[0], dict(face(), name="Forced")]
    assert tags == [("People/Forced", True)]
    assert identified == [[2]]
    assert len(stored) == 1
    assert stored[0][1] == [2]
    assert stored[0][2] == "People/Forced"
    assert stored[0][3] == {
        "path": "/a.jpg", "x": 0.3, "y": 0.3, "w": 0.2, "h": 0.2}


@pytest.mark.parametrize("region_type", ["Face", "Pet"])
def test_existing_region_of_scanned_type_skips_image(
        window, monkeypatch, region_type):
    dialog = batchregions.BatchRegionsDialog(window)
    existing = [dict(face(), name="Existing", type=region_type)]
    writes, tags = prepare_save(dialog, monkeypatch, existing)
    dialog.region_type = region_type
    dialog.forced_tag = "People/Forced"
    dialog.recognition_enabled = True
    monkeypatch.setattr(
        batchregions.PersonRecognitionDB, "get_instance",
        lambda: pytest.fail("skipped images must not identify faces"))

    detected = [dict(face(), type=region_type)]
    dialog.save_detections("/a.jpg", detected, [[1]] if region_type == "Face" else [])

    assert writes == []
    assert tags == []


@pytest.mark.parametrize("region_type", ["Face", "Pet"])
def test_batch_advances_without_detecting_existing_region_type(
        window, monkeypatch, region_type):
    """The existing regions are checked by the detection thread.

    Reading them opens the file, which the interface thread must not do
    for every image of a library (possibly on a slow mount).
    """
    import threading

    dialog = batchregions.BatchRegionsDialog(window)
    dialog.paths = ["/a.jpg"]
    dialog.position = 0
    dialog.region_type = region_type
    dialog.recognition_enabled = False
    dialog.controller = imagecontroller.ImageController([], 0)
    readers = []

    def load_regions(_path, strict=False):
        readers.append(threading.current_thread())
        return [dict(face(), type=region_type)]

    monkeypatch.setattr(batchregions.XmpManager, "load_regions", load_regions)
    monkeypatch.setattr(
        batchregions.ImageController, "detect_faces",
        lambda *_args, **_kwargs: pytest.fail("the image must be skipped"))
    monkeypatch.setattr(
        batchregions.ImageController, "detect_pets",
        lambda *_args, **_kwargs: pytest.fail("the image must be skipped"))
    monkeypatch.setattr(dialog, "save_detections",
                        lambda *_args: pytest.fail("nothing to save"))
    scheduled = []
    monkeypatch.setattr(batchregions.QTimer, "singleShot",
                        lambda _delay, callback: scheduled.append(callback))

    try:
        dialog.next_image()
        worker = dialog.worker
        assert worker is not None
        assert worker.wait(5000)
        QApplication.processEvents()

        assert readers and readers[0] is not threading.main_thread()
        assert dialog.position == 1
        assert dialog.progress_bar.value() == 1
        assert len(scheduled) == 1
    finally:
        dialog.finish()  # Stops the controller's preloader thread.


def test_forced_face_with_matching_region_name_is_not_relearned(
        window, monkeypatch):
    dialog = batchregions.BatchRegionsDialog(window)
    writes, _tags = prepare_save(dialog, monkeypatch, [])
    dialog.region_type = "Face"
    dialog.forced_tag = "People/Alice"
    dialog.recognition_enabled = True
    stored = []
    db = SimpleNamespace(
        identify_person=lambda _encoding: ("Family/Alice", "face-1"),
        add_faces=lambda faces: stored.extend(faces))
    monkeypatch.setattr(batchregions.PersonRecognitionDB, "get_instance",
                        lambda: db)

    dialog.save_detections("/a.jpg", [face()], [[1]])

    assert writes[0][1][0]["name"] == "Alice"
    assert stored == []


def test_face_recognition_and_unknown_setting(window, monkeypatch):
    dialog = batchregions.BatchRegionsDialog(window)
    writes, tags = prepare_save(dialog, monkeypatch, [])
    dialog.region_type = "Face"
    dialog.forced_tag = ""
    dialog.recognition_enabled = True
    monkeypatch.setattr(batchregions, "APP_CONFIG",
                        {"unrecognized_person_action": "assign_tag",
                         "unrecognized_person_tag": "People/Unknown"})
    db = SimpleNamespace(identify_person=lambda encoding: (
        ("People/Alice", 0.1) if encoding == [1] else (None, None)))
    monkeypatch.setattr(batchregions.PersonRecognitionDB, "get_instance", lambda: db)
    dialog.save_detections("/a.jpg", [face(), face(0.8)], [[1], [2]])
    assert [region["name"] for region in writes[0][1]] == ["Alice", "Unknown"]
    assert set(tags) == {("People/Alice", True), ("People/Unknown", True)}


def test_save_failure_does_not_apply_tags(window, monkeypatch):
    dialog = batchregions.BatchRegionsDialog(window)
    _, tags = prepare_save(dialog, monkeypatch, [])
    monkeypatch.setattr(batchregions.XmpManager, "save_regions", lambda *_args: False)
    dialog.region_type = "Pet"
    dialog.forced_tag = "Pets/Cat"
    dialog.recognition_enabled = False
    with pytest.raises(IOError):
        dialog.save_detections("/a.jpg", [face()], [])
    assert not tags


def test_batch_runs_detection_and_completes(window, monkeypatch):
    MainWindow.show_batch_regions(window)
    dialog = window.batch_regions_dialog
    dialog.tag_edit.setText("People/Forced")
    monkeypatch.setitem(batchregions.APP_CONFIG, "person_recognition_enabled", True)
    monkeypatch.setattr(batchregions, "AVAILABLE_FACE_ENGINES", ["face_recognition"])
    monkeypatch.setattr(batchregions.xmpmanager, "exiv2", object())
    monkeypatch.setattr(batchregions.XmpManager, "load_regions",
                        lambda _path, strict=False: [])
    monkeypatch.setattr(batchregions.ImageController, "detect_faces",
                        lambda self, strict=False, should_stop=None: [face()])
    monkeypatch.setattr(batchregions, "extract_face_encodings",
                        lambda _path, regions, should_stop=None: [[42] for _ in regions])
    saved = []
    monkeypatch.setattr(dialog, "save_detections",
                        lambda path, regions, encodings: saved.append(
                            (path, encodings)))
    dialog.start()
    for _ in range(200):
        if not dialog.running:
            break
        QTest.qWait(10)
    assert not dialog.running
    assert saved == [("/a.jpg", [[42]]), ("/b.jpg", [[42]])]
    assert dialog.progress_bar.value() == 2
    assert dialog.result() == QDialog.Accepted

    MainWindow.show_batch_regions(window)
    assert window.batch_regions_dialog is dialog
    assert dialog.tag_button.isEnabled()
    monkeypatch.setattr(
        widgets.TagSelectorWidget, "load_available_tags",
        lambda self: setattr(self, "available_tags", ["People/Alice"]))
    selected = []

    def select_tag():
        selector = QApplication.activeModalWidget()
        if not isinstance(selector, widgets.TagSelectorDialog):
            return
        selector.selector_widget.line_edit.setText("People/Alice")
        selected.append(selector.selector_widget.is_existing_tag())
        selector.selector_widget.action_button.click()

    QTimer.singleShot(0, select_tag)
    dialog.tag_button.click()
    assert selected == [True]
    assert dialog.tag_edit.text() == "People/Alice"
    dialog.close()


def test_batch_snapshots_current_view_until_processing_finishes(window, monkeypatch):
    rows = [("thumbnail", "/old.jpg")]
    window.proxy_model = SimpleNamespace(
        rowCount=lambda: len(rows), index=lambda row, _: row,
        data=lambda row, role: rows[row][0] if role == ITEM_TYPE_ROLE
        else rows[row][1] if role == PATH_ROLE else None,
    )
    dialog = batchregions.BatchRegionsDialog(window)
    rows[:] = [("thumbnail", "/first.jpg"), ("thumbnail", "/second.jpg")]
    dialog.tag_edit.setText("People/Forced")
    monkeypatch.setitem(batchregions.APP_CONFIG, "person_recognition_enabled", False)
    monkeypatch.setattr(batchregions, "AVAILABLE_FACE_ENGINES", ["face_recognition"])
    monkeypatch.setattr(batchregions.xmpmanager, "exiv2", object())
    monkeypatch.setattr(batchregions.XmpManager, "load_regions",
                        lambda _path, strict=False: [])
    started, release = Event(), Event()

    def detect(_self, strict=False, should_stop=None):
        started.set()
        release.wait(5)
        return [face()]

    monkeypatch.setattr(batchregions.ImageController, "detect_faces", detect)
    saved = []
    monkeypatch.setattr(dialog, "save_detections",
                        lambda path, *_args: saved.append(path))
    dialog.start()
    try:
        assert started.wait(2)
        assert dialog.paths == ["/first.jpg", "/second.jpg"]
        rows[:] = [("thumbnail", "/new.jpg")]
        dialog.update_paths()
        dialog.start()
        assert dialog.paths == ["/first.jpg", "/second.jpg"]
        assert dialog.progress_bar.maximum() == 2
    finally:
        release.set()
        for _ in range(200):
            if not dialog.running:
                break
            QTest.qWait(10)
    assert not dialog.running
    assert saved == ["/first.jpg", "/second.jpg"]


def test_manual_face_name_is_recorded_for_recognition(window, monkeypatch):
    dialog = batchregions.BatchRegionsDialog(window)
    writes, tags = prepare_save(dialog, monkeypatch, [])
    dialog.region_type = "Face"
    dialog.forced_tag = ""
    dialog.recognition_enabled = True
    monkeypatch.setattr(batchregions, "APP_CONFIG",
                        {"unrecognized_person_action": "ask"})
    stored = []
    db = SimpleNamespace(identify_person=lambda _encoding: (None, None),
                         add_faces=lambda faces: stored.extend(faces))
    monkeypatch.setattr(batchregions.PersonRecognitionDB, "get_instance", lambda: db)
    monkeypatch.setattr(dialog, "ask_face_name",
                        lambda *_args: ("People/Bob", ["People/Bob"], True))
    dialog.save_detections("/a.jpg", [face()], [[1]])
    assert writes[0][1][0]["name"] == "Bob"
    assert tags == [("People/Bob", True)]
    assert stored[0][2] == "People/Bob"
    assert stored[0][3]["path"] == "/a.jpg"


def test_cancel_waits_for_current_detection_without_saving(window, monkeypatch):
    dialog = batchregions.BatchRegionsDialog(window)
    dialog.tag_edit.setText("People/Forced")
    monkeypatch.setitem(batchregions.APP_CONFIG, "person_recognition_enabled", True)
    monkeypatch.setattr(batchregions, "AVAILABLE_FACE_ENGINES", ["face_recognition"])
    monkeypatch.setattr(batchregions.xmpmanager, "exiv2", object())
    monkeypatch.setattr(batchregions.XmpManager, "load_regions",
                        lambda _path, strict=False: [])
    started, release = Event(), Event()

    def detect(_self, strict=False, should_stop=None):
        started.set()
        release.wait(5)
        return [face()]

    monkeypatch.setattr(batchregions.ImageController, "detect_faces", detect)
    encoded = []
    monkeypatch.setattr(batchregions, "extract_face_encodings",
                        lambda *_args: encoded.append(True))
    saved = []
    monkeypatch.setattr(dialog, "save_detections",
                        lambda *args: saved.append(args))
    dialog.start()
    try:
        assert started.wait(2)
        dialog.reject()
        assert dialog.running
    finally:
        release.set()
        for _ in range(200):
            if not dialog.running:
                break
            QTest.qWait(10)
    assert not dialog.running
    assert dialog.result() == QDialog.Rejected
    assert saved == []
    assert encoded == []
    assert dialog.tag_button.isEnabled()


@pytest.mark.parametrize("action", ["reject", "close", "shutdown"])
def test_cancel_does_not_wait_for_blocked_xmp_read(window, monkeypatch, action):
    dialog = batchregions.BatchRegionsDialog(window)
    dialog.show()
    monkeypatch.setattr(batchregions, "AVAILABLE_FACE_ENGINES", ["face_recognition"])
    monkeypatch.setattr(batchregions.xmpmanager, "exiv2", object())
    started, release, read_finished = Event(), Event(), Event()
    detected, saved = [], []

    def load_regions(_path, strict=False):
        started.set()
        release.wait(5)
        read_finished.set()
        return []

    monkeypatch.setattr(batchregions.XmpManager, "load_regions", load_regions)
    monkeypatch.setattr(batchregions.ImageController, "detect_faces",
                        lambda *_args, **_kwargs: detected.append(True) or [face()])
    monkeypatch.setattr(dialog, "save_detections",
                        lambda *_args: saved.append(True))
    dialog.start()
    try:
        assert started.wait(2)
        before = time.monotonic()
        if action == "shutdown":
            dialog.stop()
        else:
            getattr(dialog, action)()
        while dialog.running and time.monotonic() - before < 1:
            QTest.qWait(10)
        assert time.monotonic() - before < 1
        assert not dialog.running
        assert dialog.controller is None
        assert not read_finished.is_set()
        assert dialog.result() == QDialog.Rejected

        release.set()
        assert read_finished.wait(2)
        QTest.qWait(20)
        assert detected == []
        assert saved == []
    finally:
        release.set()
        if dialog.worker is not None and dialog.worker.isRunning():
            dialog.worker.wait(6000)
        QApplication.processEvents()
        if dialog.controller is not None:
            dialog.finish()


def test_shutdown_does_not_wait_for_blocked_encoding_image_read(window, monkeypatch):
    from PIL import Image

    dialog = batchregions.BatchRegionsDialog(window)
    monkeypatch.setitem(batchregions.APP_CONFIG, "person_recognition_enabled", True)
    monkeypatch.setattr(batchregions, "AVAILABLE_FACE_ENGINES", ["face_recognition"])
    monkeypatch.setattr(batchregions.xmpmanager, "exiv2", object())
    monkeypatch.setattr(batchregions.XmpManager, "load_regions",
                        lambda _path, strict=False: [])
    monkeypatch.setattr(batchregions.ImageController, "detect_faces",
                        lambda *_args, **_kwargs: [face()])
    started, release, read_finished = Event(), Event(), Event()
    encoded, saved = [], []

    def read_image(_path):
        started.set()
        release.wait(5)
        read_finished.set()
        return Image.new("RGB", (10, 10))

    monkeypatch.setattr(personrecognition, "_read_encoding_image", read_image)
    monkeypatch.setattr(personrecognition, "_encode_face_region",
                        lambda *_args: encoded.append(True))
    monkeypatch.setattr(dialog, "save_detections",
                        lambda *_args: saved.append(True))
    dialog.start()
    try:
        assert started.wait(2)
        before = time.monotonic()
        dialog.stop()
        while dialog.running and time.monotonic() - before < 1:
            QTest.qWait(10)
        assert time.monotonic() - before < 1
        assert not dialog.running
        assert dialog.controller is None
        assert not read_finished.is_set()
        release.set()
        assert read_finished.wait(2)
        QTest.qWait(20)
        assert encoded == []
        assert saved == []
    finally:
        release.set()
        if dialog.worker is not None and dialog.worker.isRunning():
            dialog.worker.wait(6000)
        QApplication.processEvents()
        if dialog.controller is not None:
            dialog.finish()


@pytest.mark.parametrize("engine", ["face_recognition", "mediapipe_face", "mediapipe_pet"])
def test_shutdown_does_not_wait_for_blocked_detector_image_read(window, monkeypatch, engine):
    dialog = batchregions.BatchRegionsDialog(window)
    monkeypatch.setitem(batchregions.APP_CONFIG, "person_recognition_enabled", False)
    monkeypatch.setattr(batchregions.xmpmanager, "exiv2", object())
    monkeypatch.setattr(batchregions.XmpManager, "load_regions",
                        lambda _path, strict=False: [])
    monkeypatch.setattr(modeldownload, "model_is_valid", lambda *_args: True)
    started, release, read_finished = Event(), Event(), Event()
    inferred, saved = [], []

    def read_image(_path):
        started.set()
        release.wait(5)
        read_finished.set()
        return np.zeros((200, 200, 3)) if engine == "face_recognition" else object()

    if engine == "face_recognition":
        monkeypatch.setattr(batchregions, "AVAILABLE_FACE_ENGINES", [engine])
        monkeypatch.setattr(imagecontroller, "AVAILABLE_FACE_ENGINES", [engine])
        monkeypatch.setattr(imagecontroller, "_get_face_recognition",
                            lambda: SimpleNamespace(
                                face_locations=lambda *_args, **_kwargs: inferred.append(True) or []))
        monkeypatch.setattr(imagecontroller, "load_oriented_rgb", read_image)
    else:
        region_type = "Pet" if engine == "mediapipe_pet" else "Face"
        if region_type == "Pet":
            dialog.region_combo.setCurrentIndex(dialog.region_combo.findData("Pet"))
            dialog.tag_edit.setText("Pets/Cat")
            monkeypatch.setattr(batchregions, "AVAILABLE_PET_ENGINES", ["mediapipe"])
            monkeypatch.setattr(imagecontroller, "AVAILABLE_PET_ENGINES", ["mediapipe"])
        else:
            monkeypatch.setattr(batchregions, "AVAILABLE_FACE_ENGINES", ["mediapipe"])
            monkeypatch.setattr(imagecontroller, "AVAILABLE_FACE_ENGINES", ["mediapipe"])
        monkeypatch.setitem(batchregions.APP_CONFIG,
                            "pet_detection_engine" if region_type == "Pet"
                            else "face_detection_engine", "mediapipe")
        factory = SimpleNamespace(
            BaseOptions=lambda **_kwargs: object())
        vision = SimpleNamespace(
            FaceDetectorOptions=lambda **_kwargs: object(),
            ObjectDetectorOptions=lambda **_kwargs: object(),
            FaceDetector=object(), ObjectDetector=object())
        monkeypatch.setattr(imagecontroller, "_get_mediapipe",
                            lambda: (object(), factory, vision))
        detector = SimpleNamespace(detect=lambda _image: inferred.append(True))
        monkeypatch.setattr(imagecontroller, "_cached_detector",
                            lambda *_args: detector)
        monkeypatch.setattr(imagecontroller, "_load_mp_image", read_image)
    monkeypatch.setattr(dialog, "save_detections",
                        lambda *_args: saved.append(True))
    dialog.start()
    try:
        assert wait_for_event(started)
        before = time.monotonic()
        dialog.stop()
        while dialog.running and time.monotonic() - before < 1:
            QTest.qWait(10)
        assert time.monotonic() - before < 1
        assert not dialog.running
        assert dialog.controller is None
        assert not read_finished.is_set()
        release.set()
        assert read_finished.wait(2)
        QTest.qWait(20)
        assert inferred == []
        assert saved == []
    finally:
        release.set()
        if dialog.worker is not None and dialog.worker.isRunning():
            dialog.worker.wait(6000)
        QApplication.processEvents()
        if dialog.controller is not None:
            dialog.finish()


@pytest.mark.parametrize("region_type", ["Face", "Pet"])
def test_shutdown_does_not_wait_for_blocked_detector_model_validation(
        window, monkeypatch, region_type):
    dialog = batchregions.BatchRegionsDialog(window)
    monkeypatch.setitem(batchregions.APP_CONFIG, "person_recognition_enabled", False)
    monkeypatch.setattr(batchregions.xmpmanager, "exiv2", object())
    monkeypatch.setattr(batchregions.XmpManager, "load_regions",
                        lambda _path, strict=False: [])
    if region_type == "Pet":
        dialog.region_combo.setCurrentIndex(dialog.region_combo.findData("Pet"))
        dialog.tag_edit.setText("Pets/Cat")
        monkeypatch.setattr(batchregions, "AVAILABLE_PET_ENGINES", ["mediapipe"])
        monkeypatch.setattr(imagecontroller, "AVAILABLE_PET_ENGINES", ["mediapipe"])
    else:
        monkeypatch.setattr(batchregions, "AVAILABLE_FACE_ENGINES", ["mediapipe"])
        monkeypatch.setattr(imagecontroller, "AVAILABLE_FACE_ENGINES", ["mediapipe"])
    monkeypatch.setitem(batchregions.APP_CONFIG,
                        "pet_detection_engine" if region_type == "Pet"
                        else "face_detection_engine", "mediapipe")
    monkeypatch.setattr(imagecontroller, "_get_mediapipe",
                        lambda: (object(), object(), object()))
    started, release, validation_finished = Event(), Event(), Event()
    created, saved, errors = [], [], []
    calls = []

    def validate(*_args):
        calls.append(True)
        if len(calls) == 1:
            return True
        started.set()
        release.wait(5)
        validation_finished.set()
        return True

    monkeypatch.setattr(modeldownload, "model_is_valid", validate)
    monkeypatch.setattr(imagecontroller, "_cached_detector",
                        lambda *_args: created.append(True))
    monkeypatch.setattr(dialog, "save_detections",
                        lambda *_args: saved.append(True))
    monkeypatch.setattr(QMessageBox, "critical",
                        lambda *_args: errors.append(_args))
    dialog.start()
    try:
        assert wait_for_event(started)
        before = time.monotonic()
        dialog.stop()
        while dialog.running and time.monotonic() - before < 1:
            QTest.qWait(10)
        assert time.monotonic() - before < 1
        assert not dialog.running
        assert dialog.controller is None
        assert not validation_finished.is_set()
        release.set()
        assert validation_finished.wait(2)
        QTest.qWait(20)
        assert created == []
        assert saved == []
        assert errors == []
    finally:
        release.set()
        if dialog.worker is not None and dialog.worker.isRunning():
            dialog.worker.wait(6000)
        QApplication.processEvents()
        if dialog.controller is not None:
            dialog.finish()


@pytest.mark.parametrize("region_type", ["Face", "Pet"])
@pytest.mark.parametrize("action", ["reject", "close", "shutdown"])
def test_initial_model_validation_can_be_cancelled(
        window, monkeypatch, region_type, action):
    dialog = batchregions.BatchRegionsDialog(window)
    dialog.show()
    if region_type == "Pet":
        dialog.region_combo.setCurrentIndex(dialog.region_combo.findData("Pet"))
        dialog.tag_edit.setText("Pets/Cat")
        monkeypatch.setattr(batchregions, "AVAILABLE_PET_ENGINES", ["mediapipe"])
    else:
        monkeypatch.setattr(batchregions, "AVAILABLE_FACE_ENGINES", ["mediapipe"])
    monkeypatch.setattr(batchregions.xmpmanager, "exiv2", object())
    started, release, validation_finished, responsive = Event(), Event(), Event(), Event()
    calls, detected, warnings = [], [], []

    def validate(*_args):
        calls.append(True)
        started.set()
        release.wait(5)
        validation_finished.set()
        return True

    monkeypatch.setattr(modeldownload, "model_is_valid", validate)
    monkeypatch.setattr(batchregions.ImageController, "detect_faces",
                        lambda *_args, **_kwargs: detected.append(True))
    monkeypatch.setattr(batchregions.ImageController, "detect_pets",
                        lambda *_args, **_kwargs: detected.append(True))
    monkeypatch.setattr(QMessageBox, "warning",
                        lambda *_args: warnings.append(_args))
    monkeypatch.setattr(QMessageBox, "critical",
                        lambda *_args: warnings.append(_args))
    before = time.monotonic()
    dialog.start()
    try:
        assert time.monotonic() - before < 1
        assert started.wait(2)
        assert dialog.running
        assert dialog.controller is None
        assert not dialog.accept_button.isEnabled()
        assert not dialog.region_combo.isEnabled()
        dialog.start()
        assert len(calls) == 1
        QTimer.singleShot(0, responsive.set)
        assert wait_for_event(responsive)

        before = time.monotonic()
        if action == "shutdown":
            dialog.stop()
        else:
            getattr(dialog, action)()
        while dialog.running and time.monotonic() - before < 1:
            QTest.qWait(10)
        assert time.monotonic() - before < 1
        assert not dialog.running
        assert dialog.controller is None
        assert dialog.result() == QDialog.Rejected
        assert not validation_finished.is_set()
        release.set()
        assert validation_finished.wait(2)
        QTest.qWait(20)
        assert detected == []
        assert warnings == []
    finally:
        release.set()
        if dialog.worker is not None and dialog.worker.isRunning():
            dialog.worker.wait(6000)
        QApplication.processEvents()
        if dialog.controller is not None:
            dialog.finish()


@pytest.mark.parametrize("region_type", ["Face", "Pet"])
@pytest.mark.parametrize("result", [False, OSError("model read failed")])
def test_initial_model_validation_reports_failure_and_reenables_dialog(
        window, monkeypatch, region_type, result):
    dialog = batchregions.BatchRegionsDialog(window)
    dialog.show()
    if region_type == "Pet":
        dialog.region_combo.setCurrentIndex(dialog.region_combo.findData("Pet"))
        dialog.tag_edit.setText("Pets/Cat")
        monkeypatch.setattr(batchregions, "AVAILABLE_PET_ENGINES", ["mediapipe"])
    else:
        monkeypatch.setattr(batchregions, "AVAILABLE_FACE_ENGINES", ["mediapipe"])

    def validate(*_args):
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(modeldownload, "model_is_valid", validate)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning",
                        lambda *_args: warnings.append(_args[-1]))
    dialog.start()
    for _ in range(200):
        if not dialog.running:
            break
        QTest.qWait(10)
    assert not dialog.running
    assert dialog.controller is None
    assert dialog.isVisible()
    assert dialog.accept_button.isEnabled()
    assert dialog.region_combo.isEnabled()
    assert dialog.progress_bar.maximum() == 2
    assert len(warnings) == 1
    if isinstance(result, Exception):
        assert "model read failed" in warnings[0]
    dialog.close()


@pytest.mark.parametrize("region_type", ["Face", "Pet"])
def test_initial_model_validation_preserves_batch_snapshot(
        window, monkeypatch, region_type):
    rows = [("thumbnail", "/first.jpg"), ("thumbnail", "/second.jpg")]
    window.proxy_model = SimpleNamespace(
        rowCount=lambda: len(rows), index=lambda row, _: row,
        data=lambda row, role: rows[row][0] if role == ITEM_TYPE_ROLE
        else rows[row][1] if role == PATH_ROLE else None,
    )
    dialog = batchregions.BatchRegionsDialog(window)
    if region_type == "Pet":
        dialog.region_combo.setCurrentIndex(dialog.region_combo.findData("Pet"))
        dialog.tag_edit.setText("Pets/Cat")
        monkeypatch.setattr(batchregions, "AVAILABLE_PET_ENGINES", ["mediapipe"])
    else:
        monkeypatch.setattr(batchregions, "AVAILABLE_FACE_ENGINES", ["mediapipe"])
    monkeypatch.setattr(batchregions.xmpmanager, "exiv2", object())
    monkeypatch.setattr(batchregions.XmpManager, "load_regions",
                        lambda _path, strict=False: [])
    monkeypatch.setitem(batchregions.APP_CONFIG, "person_recognition_enabled", False)
    started, release = Event(), Event()

    def validate(*_args):
        started.set()
        release.wait(5)
        return True

    monkeypatch.setattr(modeldownload, "model_is_valid", validate)
    monkeypatch.setattr(batchregions.ImageController, "detect_faces",
                        lambda *_args, **_kwargs: [face()])
    monkeypatch.setattr(batchregions.ImageController, "detect_pets",
                        lambda *_args, **_kwargs: [dict(face(), type="Pet")])
    saved = []
    monkeypatch.setattr(dialog, "save_detections",
                        lambda path, *_args: saved.append(path))
    dialog.start()
    try:
        assert started.wait(2)
        rows[:] = [("thumbnail", "/later.jpg")]
        dialog.update_paths()
        assert dialog.paths == ["/first.jpg", "/second.jpg"]
        release.set()
        for _ in range(200):
            if not dialog.running:
                break
            QTest.qWait(10)
        assert not dialog.running
        assert saved == ["/first.jpg", "/second.jpg"]
        assert dialog.result() == QDialog.Accepted
    finally:
        release.set()
        if dialog.worker is not None and dialog.worker.isRunning():
            dialog.worker.wait(6000)
        QApplication.processEvents()
        if dialog.controller is not None:
            dialog.finish()


def test_cancelled_initial_validation_does_not_affect_restarted_batch(window, monkeypatch):
    dialog = batchregions.BatchRegionsDialog(window)
    dialog.show()
    monkeypatch.setattr(batchregions, "AVAILABLE_FACE_ENGINES", ["mediapipe"])
    monkeypatch.setattr(batchregions.xmpmanager, "exiv2", object())
    monkeypatch.setitem(batchregions.APP_CONFIG, "person_recognition_enabled", False)
    monkeypatch.setattr(batchregions.XmpManager, "load_regions",
                        lambda _path, strict=False: [])
    monkeypatch.setattr(batchregions.ImageController, "detect_faces",
                        lambda *_args, **_kwargs: [face()])
    started, release, old_finished = Event(), Event(), Event()
    calls, saved, warnings = [], [], []

    def validate(*_args):
        calls.append(True)
        if len(calls) == 1:
            started.set()
            release.wait(5)
            old_finished.set()
            return False
        return True

    monkeypatch.setattr(modeldownload, "model_is_valid", validate)
    monkeypatch.setattr(dialog, "save_detections",
                        lambda path, *_args: saved.append(path))
    monkeypatch.setattr(QMessageBox, "warning",
                        lambda *_args: warnings.append(_args))
    dialog.start()
    try:
        assert started.wait(2)
        dialog.reject()
        for _ in range(200):
            if not dialog.running:
                break
            QTest.qWait(10)
        assert not dialog.running
        assert not old_finished.is_set()

        dialog.show()
        dialog.start()
        for _ in range(200):
            if not dialog.running:
                break
            QTest.qWait(10)
        assert not dialog.running
        assert saved == ["/a.jpg", "/b.jpg"]
        assert dialog.result() == QDialog.Accepted
        release.set()
        assert old_finished.wait(2)
        QTest.qWait(20)
        assert saved == ["/a.jpg", "/b.jpg"]
        assert warnings == []
    finally:
        release.set()
        if dialog.worker is not None and dialog.worker.isRunning():
            dialog.worker.wait(6000)
        QApplication.processEvents()
        if dialog.controller is not None:
            dialog.finish()


def test_batch_xmp_read_error_is_reported(window, monkeypatch):
    dialog = batchregions.BatchRegionsDialog(window)
    monkeypatch.setattr(batchregions, "AVAILABLE_FACE_ENGINES", ["face_recognition"])
    monkeypatch.setattr(batchregions.xmpmanager, "exiv2", object())

    def fail(_path, strict=False):
        raise OSError("unreadable image")

    monkeypatch.setattr(batchregions.XmpManager, "load_regions", fail)
    errors = []
    monkeypatch.setattr(QMessageBox, "critical",
                        lambda *_args: errors.append(_args[-1]))
    dialog.start()
    try:
        for _ in range(200):
            if not dialog.running:
                break
            QTest.qWait(10)
        assert not dialog.running
        assert len(errors) == 1
        assert "unreadable image" in errors[0]
    finally:
        if dialog.controller is not None:
            dialog.finish()


def test_strict_detection_surfaces_engine_error(qapp, monkeypatch):
    controller = imagecontroller.ImageController(["/a.jpg"], 0)
    monkeypatch.setattr(imagecontroller, "AVAILABLE_FACE_ENGINES", ["face_recognition"])
    monkeypatch.setattr(controller, "_detect_faces_face_recognition",
                        lambda path, strict=False: (_ for _ in ()).throw(IOError("bad image")))
    try:
        with pytest.raises(RuntimeError, match="bad image"):
            controller.detect_faces(strict=True)
    finally:
        controller.cleanup()


def test_strict_xmp_read_rejects_incomplete_regions(tmp_path, monkeypatch):
    path = tmp_path / "image.jpg"
    path.touch()
    datum = SimpleNamespace(
        key=lambda: "Xmp.mwg-rs.Regions/mwg-rs:RegionList[1]/mwg-rs:Name",
        typeName=lambda: "XmpText", toString=lambda: "Existing")
    image = SimpleNamespace(
        readMetadata=lambda: None, xmpData=lambda: [datum],
        pixelWidth=lambda: 32, pixelHeight=lambda: 32,
        mimeType=lambda: "image/jpeg", exifData=lambda: [])
    monkeypatch.setattr(xmpmanager, "exiv2", SimpleNamespace(
        ImageFactory=SimpleNamespace(open=lambda _path: image)))
    assert xmpmanager.XmpManager.load_regions(str(path)) == []
    with pytest.raises(ValueError, match="Incomplete XMP region"):
        xmpmanager.XmpManager.load_regions(str(path), strict=True)


def test_pet_detection_assigns_forced_tag(window, monkeypatch):
    dialog = batchregions.BatchRegionsDialog(window)
    writes, tags = prepare_save(dialog, monkeypatch, [])
    dialog.region_type = "Pet"
    dialog.forced_tag = "Pets/Cat"
    dialog.recognition_enabled = True
    pet = dict(face(), type="Pet")
    dialog.save_detections("/a.jpg", [pet], [])
    assert writes[0][1] == [dict(pet, name="Cat")]
    assert tags == [("Pets/Cat", True)]


def test_updates_every_open_pane_for_changed_image(window, monkeypatch):
    dialog = batchregions.BatchRegionsDialog(window)
    prepare_save(dialog, monkeypatch, [])
    dialog.region_type = "Pet"
    dialog.forced_tag = "Pets/Cat"
    dialog.recognition_enabled = False
    refreshed = []

    def pane(path):
        return SimpleNamespace(
            controller=SimpleNamespace(
                get_current_path=lambda: path,
                load_regions=lambda: refreshed.append(path)),
            canvas=SimpleNamespace(update=lambda: None))

    first, second, other = pane("/a.jpg"), pane("/a.jpg"), pane("/b.jpg")
    window.viewers = [SimpleNamespace(
        panes=[first, second, other], active_pane=first,
        update_status_bar=lambda: refreshed.append("status"))]
    dialog.save_detections("/a.jpg", [dict(face(), type="Pet")], [])
    assert refreshed == ["/a.jpg", "status", "/a.jpg"]


def test_face_preview_applies_the_exif_orientation(qapp, tmp_path):
    """The preview shown to name a face crops the oriented image.

    Region coordinates are relative to the image as the viewer shows it;
    cropping the stored pixels of a rotated photo showed another area.
    """
    from PIL import Image

    # Displayed (oriented) image: 200x400 red with a green 40x40 face whose
    # center is at (50, 100), i.e. x=0.25, y=0.25, w=0.2, h=0.1.
    displayed = Image.new("RGB", (200, 400), (255, 0, 0))
    displayed.paste((0, 255, 0), (30, 80, 70, 120))
    # Orientation 6 displays the stored pixels rotated 90 degrees clockwise,
    # so they are the displayed image rotated counterclockwise.
    stored = displayed.rotate(90, expand=True)
    exif = stored.getexif()
    exif[0x0112] = 6
    path = tmp_path / "portrait.jpg"
    stored.save(path, exif=exif, quality=95)

    preview = batchregions.face_preview_image(
        str(path), {"x": 0.25, "y": 0.25, "w": 0.2, "h": 0.1})

    assert (preview.width(), preview.height()) == (60, 60)
    center = preview.pixelColor(30, 30)
    assert center.green() > 200 and center.red() < 80
