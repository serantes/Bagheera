"""Tests of the dialog that exports the metadata into the images."""
import os

import pytest
from PIL import Image
from PySide6.QtCore import QEventLoop, QThread, QTimer
from PySide6.QtWidgets import QApplication

from bagheerainfo.core.entities import Entity
from bagheeraview.core import exportdialog
from bagheeraview.core.constants import APP_CONFIG
from bagheeraview.core.exportdialog import CONFIG_KEY, ExportMetadataDialog
from bagheeraview.core.exportmetadata import (
    COMMENT, RATING, TAGS, UNCHANGED, UNSUPPORTED, WRITTEN, ExportOptions,
    ExportResult)


@pytest.fixture(autouse=True)
def config(monkeypatch):
    """Keep the choice in memory, and return how many times it was saved."""
    saved = []
    monkeypatch.setitem(APP_CONFIG, CONFIG_KEY, None)
    monkeypatch.setattr(exportdialog, "save_app_config", lambda: saved.append(1))
    return saved


@pytest.fixture
def results(monkeypatch):
    """Replace the writing of each image by a result, or an error, by path."""
    values = {}
    calls = []

    def export(path, options, linked, rewrites, before_writing):
        calls.append((path, options, linked))
        result = values.get(path, ExportResult(WRITTEN))
        if callable(result):
            result = result()
        if isinstance(result, Exception):
            raise result
        if result.status == WRITTEN:
            before_writing(path)
            rewrites.append(path)
        return result
    monkeypatch.setattr(exportdialog, "export_metadata", export)
    monkeypatch.setattr(exportdialog, "keep_calculated_data", lambda rewrites: None)
    values["calls"] = calls
    return values


def run(dialog):
    """Export, and wait until it ends."""
    loop = QEventLoop()
    dialog.start()
    dialog._thread.finished.connect(loop.quit)
    QTimer.singleShot(10_000, loop.quit)
    loop.exec()
    QApplication.processEvents()
    assert not dialog.is_running()


def test_everything_is_chosen_the_first_time_but_replacing():
    dialog = ExportMetadataDialog(["/a.jpg", "/a.jpg", "/b.jpg"])
    assert dialog.options() == ExportOptions(True, True, True, True, False)
    assert dialog.count_label.text() == "2 images"
    assert dialog.export_button.isEnabled()
    for field in ("tags", "people", "comment", "rating"):
        dialog.checks[field].setChecked(False)
    assert not dialog.export_button.isEnabled()
    assert not dialog.checks["replace"].isEnabled()


def test_the_choice_is_remembered(results, config):
    dialog = ExportMetadataDialog(["/a.jpg"])
    dialog.checks["people"].setChecked(False)
    dialog.checks["replace"].setChecked(True)
    run(dialog)
    assert APP_CONFIG[CONFIG_KEY] == ["tags", "comment", "rating", "replace"]
    assert config == [1]
    assert ExportMetadataDialog([]).options() == ExportOptions(
        True, False, True, True, True)
    [(_path, options, linked)] = results["calls"]
    assert options == ExportOptions(True, False, True, True, True)
    assert linked == {}


def test_the_results_are_shown(results):
    results.update({
        "/b.jpg": ExportResult(UNCHANGED, (RATING,)),
        "/c.gif": ExportResult(UNSUPPORTED),
        "/d.jpg": OSError("The disk is full"),
        "/e.jpg": ExportResult(WRITTEN, (TAGS, COMMENT))})
    dialog = ExportMetadataDialog(["/a.jpg", "/b.jpg", "/c.gif", "/d.jpg", "/e.jpg"])
    run(dialog)
    assert dialog.progress_bar.value() == 5
    assert dialog.summary_label.text() == (
        "2 images written. 1 had nothing to change. "
        "1 is of a format that is not written, such as GIF or RAW. "
        "1 could not be written.")
    assert dialog.details.toPlainText().splitlines() == [
        "/d.jpg: The disk is full",
        "/b.jpg: it still has what another program wrote (rating)",
        "/e.jpg: it still has what another program wrote (tags, description)"]
    assert dialog.close_button.text() == "Close"
    dialog.set_paths(["/z.jpg"])
    assert dialog.details.isHidden() and dialog.summary_label.isHidden()


def test_closing_while_it_writes_stops_it(results):
    dialog = ExportMetadataDialog(["/a.jpg", "/b.jpg", "/c.jpg"])
    dialog.show()

    def cancel():
        # In the thread, between two images.
        dialog._thread.request_stop()
        return ExportResult(WRITTEN)
    results["/b.jpg"] = cancel
    dialog.start()
    assert dialog.close_button.text() == "Cancel"
    assert not dialog.choices.isEnabled()
    dialog.set_paths([])
    assert dialog.count_label.text() == "3 images"
    loop = QEventLoop()
    dialog._thread.finished.connect(loop.quit)
    QTimer.singleShot(10_000, loop.quit)
    loop.exec()
    assert dialog.isVisible()
    assert dialog.summary_label.text() == "2 images written. 1 was left."
    dialog.reject()
    assert not dialog.isVisible()


def test_the_window_is_told_in_its_thread(results, monkeypatch):
    threads = []
    monkeypatch.setattr(exportdialog, "mark_app_modified",
                        lambda path: threads.append((path, QThread.currentThread())))
    monkeypatch.setattr(exportdialog, "warn_without_baloo", lambda: None)
    dialog = ExportMetadataDialog(["/a.jpg"])
    run(dialog)
    assert threads == [("/a.jpg", QApplication.instance().thread())]


def test_what_is_known_of_the_written_images_is_kept_in_batches(results, monkeypatch):
    batches = []
    monkeypatch.setattr(exportdialog, "keep_calculated_data",
                        lambda rewrites: batches.append(list(rewrites)))
    monkeypatch.setattr(exportdialog, "_BATCH_SIZE", 2)
    run(ExportMetadataDialog(["/a.jpg", "/b.jpg", "/c.jpg"]))
    assert batches == [["/a.jpg", "/b.jpg"], ["/c.jpg"]]


def test_the_people_cannot_be_read(results, monkeypatch):
    def fail():
        raise OSError("The database is damaged")
    monkeypatch.setattr(exportdialog, "get_tag_information_store", fail)
    dialog = ExportMetadataDialog(["/a.jpg"])
    run(dialog)
    assert results["calls"] == []
    assert "The export stopped: The database is damaged" in dialog.summary_label.text()


def test_an_image_is_written_with_the_linked_people(tmp_path, monkeypatch):
    path = str(tmp_path / "photo.jpg")
    Image.new("RGB", (20, 20)).save(path)
    from bagheeraview.core.xmpmanager import XmpManager
    assert XmpManager.save_regions(path, [
        {"name": "Ana", "type": "Face", "x": 0.5, "y": 0.5, "w": 0.2, "h": 0.2}])

    class Store:
        @staticmethod
        def entity_records():
            return [Entity("1", "Ana García", "person", tags=["Person/Ana"])], {}
    monkeypatch.setattr(exportdialog, "get_tag_information_store", Store)
    monkeypatch.setattr(
        "bagheeraview.core.exportmetadata.XattrManager.read_attribute",
        staticmethod(lambda path, name:
                     "Person/Ana" if name == "user.xdg.tags" else None))
    dialog = ExportMetadataDialog([path, str(tmp_path / "missing.jpg")])
    run(dialog)
    assert dialog.summary_label.text() == (
        "1 image written. 1 could not be written.")
    from bagheeraview.core.metadatamanager import MetadataManager
    values = MetadataManager.read_all_metadata(path)
    assert values["Xmp.iptcExt.PersonInImage"] == "Ana García"
    assert values["Xmp.dc.subject"] == "Ana"
    assert os.path.exists(path)
