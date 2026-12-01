"""Duplicate detection of the whole library: the images are listed off the GUI."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from bagheeraview.core import app as app_module
from bagheeraview.core.app import MainWindow
from bagheeraview.core.duplicatecache import DuplicateDetector


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def _detector(settings):
    detector = DuplicateDetector([], None, None, library=settings)
    detector.events = []
    detector.duplicates_found.connect(
        lambda found: detector.events.append(("found", found)))
    detector.detection_finished.connect(
        lambda: detector.events.append(("finished",)))
    return detector


def test_detect_all_lets_the_detector_list_the_library(monkeypatch):
    settings = (("/photos",), (), False, False)
    monkeypatch.setattr(app_module, "library_settings", lambda: settings)
    started = []
    window = SimpleNamespace(
        start_duplicate_detection=lambda **kwargs: started.append(kwargs))

    MainWindow.detect_all_duplicates(window, force_full=True)

    assert started == [{"force_full": True, "library": settings}]


def test_detect_all_warns_when_the_whitelist_is_empty(monkeypatch):
    monkeypatch.setattr(app_module, "library_settings",
                        lambda: ((), (), False, False))
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning",
                        lambda *args: warnings.append(args[-1]))
    started = []
    window = SimpleNamespace(
        start_duplicate_detection=lambda **kwargs: started.append(kwargs))

    MainWindow.detect_all_duplicates(window)

    assert len(warnings) == 1
    assert started == []


def test_detector_lists_the_library_images(qapp, tmp_path):
    for name in ("b.jpg", "a.jpg", "notes.txt"):
        (tmp_path / name).write_bytes(b"x")
    detector = _detector(((str(tmp_path),), (), False, False))

    assert detector._list_library()
    assert detector.paths_to_scan == [str(tmp_path / "a.jpg"),
                                      str(tmp_path / "b.jpg")]
    assert detector.events == []


def test_detector_reports_an_empty_library(qapp, tmp_path):
    (tmp_path / "notes.txt").write_bytes(b"x")
    detector = _detector(((str(tmp_path),), (), False, False))

    assert not detector._list_library()
    # The GUI shows "No duplicates found." for an empty result.
    assert detector.events == [("found", []), ("finished",)]


def test_cancelled_listing_finishes_and_keeps_the_scan_record(qapp, tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"x")
    detector = _detector(((str(tmp_path),), (), False, False))
    detector._is_running = False

    assert not detector._list_library()
    assert detector.events == [("finished",)]
    # Nothing was processed, so stop() must not drop the scan record.
    assert detector._keep_scan_record
