"""Batch detection of face and pet regions."""
import logging
import os
import threading

from PySide6.QtCore import QThread, QTimer, Qt, Slot
from PySide6.QtGui import QImageReader, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QProgressBar, QPushButton, QVBoxLayout,
)

from .constants import (
    APP_CONFIG, AVAILABLE_FACE_ENGINES, AVAILABLE_PET_ENGINES, ITEM_TYPE_ROLE,
    MEDIAPIPE_FACE_MODEL_PATH, MEDIAPIPE_OBJECT_MODEL_PATH, PATH_ROLE,
    MEDIAPIPE_FACE_MODEL_SHA256, MEDIAPIPE_OBJECT_MODEL_SHA256,
)
from .i18n import i18nc
from .imagecontroller import DetectionCancelled, ImageController
from .imagelibrary import library_settings
from .imageviewer import FaceNameDialog
from .metadatamanager import load_common_metadata
from .modeldownload import ModelOperationCancelled, model_is_valid_cancellable
from .personrecognition import (
    FACE_REGION_IOU_THRESHOLD, PersonRecognitionDB, _regions_iou,
    extract_face_encodings,
)
from .regionindex import RegionLibraryScanner
from .utils import call_abandonable, stop_thread
from .widgets import TagSelectorDialog
from .xmpmanager import XmpManager
from . import xmpmanager

logger = logging.getLogger(__name__)


def face_preview_image(path, region):
    """Return the area of an image around a detected face, for naming it.

    The image is decoded with its EXIF orientation applied: region
    coordinates are relative to the image as the viewer shows it, so the
    stored pixels of a rotated photo would show another area.

    Args:
        path (str): Image path.
        region (dict): The face (normalized center ``x``, ``y`` and size
            ``w``, ``h``).

    Returns:
        QImage: The face with a margin of a quarter of its size per side.

    Raises:
        IOError: The image cannot be read.
    """
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull():
        raise IOError(reader.errorString())
    width, height = image.width(), image.height()
    x = max(0, int((region["x"] - region["w"] * 0.75) * width))
    y = max(0, int((region["y"] - region["h"] * 0.75) * height))
    w = min(width - x, int(region["w"] * 1.5 * width))
    h = min(height - y, int(region["h"] * 1.5 * height))
    return image.copy(x, y, w, h)


class ModelValidationThread(QThread):
    def __init__(self, path, digest, parent=None):
        super().__init__(parent)
        self.path = path
        self.digest = digest
        self.valid = False
        self.error = None
        self._stop_requested = threading.Event()

    def request_stop(self):
        self._stop_requested.set()

    def run(self):
        try:
            self.valid = model_is_valid_cancellable(
                self.path, self.digest, self._stop_requested.is_set)
        except ModelOperationCancelled:
            return
        except Exception as error:
            logger.exception("Could not validate detection model")
            self.error = error


class RegionDetectionThread(QThread):
    def __init__(self, controller, region_type, recognition_enabled, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.region_type = region_type
        self.recognition_enabled = recognition_enabled
        self.regions = []
        self.encodings = []
        self.error = None
        self._stop_requested = threading.Event()
        # True when the image already had regions of the type and was not
        # searched.
        self.skipped = False

    def request_stop(self):
        self._stop_requested.set()

    def run(self):
        try:
            path = self.controller.get_current_path()
            # Images with regions of this type are skipped. The check reads
            # the file, so it is made here rather than in the interface
            # thread: a library has many thousands of images, possibly on a
            # slow mount.
            completed, existing = call_abandonable(
                lambda _stopped, _progress: XmpManager.load_regions(path, strict=True),
                self._stop_requested.is_set, name="BatchRegionsXmpRead",
                wait_for_slot=True)
            if not completed or self._stop_requested.is_set():
                return
            if any(region.get("type", "Face") == self.region_type
                   for region in existing):
                self.skipped = True
                return
            if self.region_type == "Face":
                self.regions = self.controller.detect_faces(
                    strict=True, should_stop=self._stop_requested.is_set)
                if self.recognition_enabled and not self._stop_requested.is_set():
                    # One image decode for all the faces of this image
                    encodings = extract_face_encodings(
                        path, self.regions, should_stop=self._stop_requested.is_set)
                    if encodings is None:
                        return
                    self.encodings = encodings
            else:
                self.regions = self.controller.detect_pets(
                    strict=True, should_stop=self._stop_requested.is_set)
        except DetectionCancelled:
            return
        except Exception as error:
            logger.exception("Region detection failed")
            self.error = error


class BatchRegionsDialog(QDialog):
    def __init__(self, main_win, parent=None):
        super().__init__(parent or main_win)
        self.setModal(False)
        self.main_win = main_win
        self.paths = []
        self.controller = None
        self.worker = None
        self.running = False
        self.cancelled = False
        self.position = 0
        # Background listing of the library images (see update_paths).
        self._library_scanner = None
        self._library_generation = 0
        self._library_paths = []

        self.setWindowTitle(i18nc("@title:window", "Regions"))
        self.setMinimumWidth(500)
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel(i18nc("@label", "Region:")))
        self.region_combo = QComboBox()
        self.region_combo.addItem(i18nc("@item:inlistbox", "Faces"), "Face")
        self.region_combo.addItem(i18nc("@item:inlistbox", "Pets"), "Pet")
        row.addWidget(self.region_combo)
        self.displayed_check = QCheckBox(i18nc("@option:check", "Search only in displayed images"))
        self.displayed_check.setChecked(True)
        row.addWidget(self.displayed_check)
        layout.addLayout(row)
        self.count_label = QLabel()
        layout.addWidget(self.count_label)
        self.progress_bar = QProgressBar()
        layout.addWidget(self.progress_bar)

        tag_row = QHBoxLayout()
        tag_row.addWidget(QLabel(i18nc("@label", "Forced tag:")))
        self.tag_edit = QLineEdit()
        self.tag_edit.setClearButtonEnabled(True)
        tag_row.addWidget(self.tag_edit)
        self.tag_button = QPushButton("...")
        self.tag_button.clicked.connect(self.select_tag)
        tag_row.addWidget(self.tag_button)
        layout.addLayout(tag_row)

        buttons = QHBoxLayout()
        buttons.addStretch()
        self.accept_button = QPushButton(i18nc("@action:button", "Accept"))
        self.cancel_button = QPushButton(i18nc("@action:button", "Cancel"))
        buttons.addWidget(self.accept_button)
        buttons.addWidget(self.cancel_button)
        layout.addLayout(buttons)
        self.displayed_check.toggled.connect(self.update_paths)
        self.accept_button.clicked.connect(self.start)
        self.cancel_button.clicked.connect(self.reject)
        self.update_paths()

    def select_tag(self):
        dialog = TagSelectorDialog(self)
        if dialog.exec() == QDialog.Accepted:
            self.tag_edit.setText(dialog.get_selected_tag())

    def update_paths(self):
        """Collect the images to search: the displayed ones or the library.

        The library images are listed in the background, since walking the
        library folders can take minutes on slow mounts; Accept is disabled
        until they are all known.
        """
        if self.running:
            return
        self.stop_listing()
        if self.displayed_check.isChecked():
            model = self.main_win.proxy_model
            paths = []
            for row in range(model.rowCount()):
                index = model.index(row, 0)
                if model.data(index, ITEM_TYPE_ROLE) == "thumbnail":
                    path = model.data(index, PATH_ROLE)
                    if path:
                        paths.append(path)
            self._set_paths(paths)
            return
        settings = library_settings()
        if not settings[0]:
            self._set_paths(None)  # The whitelist is empty.
            return
        self.paths = []
        self._library_paths = []
        self._library_generation += 1
        scanner = RegionLibraryScanner(settings, self._library_generation,
                                       self)
        scanner.paths_found.connect(self._on_library_paths)
        scanner.scan_finished.connect(self._on_library_scanned)
        scanner.scan_failed.connect(self._on_library_failed)
        self._library_scanner = scanner
        self._show_count(0)
        self.progress_bar.setRange(0, 0)  # Busy while listing.
        self.accept_button.setEnabled(False)
        scanner.start()

    def is_listing(self):
        """Return whether the library images are still being listed."""
        return self._library_scanner is not None

    def stop_listing(self):
        """Stop listing the library images (ends at once, see the scanner)."""
        scanner, self._library_scanner = self._library_scanner, None
        if scanner is None:
            return
        self._library_generation += 1
        scanner.cancel()
        scanner.deleteLater()
        self.accept_button.setEnabled(not self.running)

    @Slot(list, int)
    def _on_library_paths(self, paths, generation):
        if generation != self._library_generation:
            return
        self._library_paths.extend(paths)
        self._show_count(len(self._library_paths))

    @Slot(int, int)
    def _on_library_scanned(self, generation, _total):
        if generation != self._library_generation:
            return
        scanner, self._library_scanner = self._library_scanner, None
        if scanner is not None:
            scanner.deleteLater()
        self.accept_button.setEnabled(True)
        self._set_paths(self._library_paths)
        self._library_paths = []

    @Slot(int, str)
    def _on_library_failed(self, generation, error):
        if generation != self._library_generation:
            return
        scanner, self._library_scanner = self._library_scanner, None
        if scanner is not None:
            scanner.deleteLater()
        self.paths = []
        self._library_paths = []
        self.progress_bar.setRange(0, 1)
        self.accept_button.setEnabled(False)
        self.count_label.setText(i18nc("@info:status", "Library scan failed: %1", error))

    def _set_paths(self, paths):
        self.paths = list(dict.fromkeys(paths)) if paths is not None else None
        count = len(self.paths) if self.paths is not None else 0
        self._show_count(count)
        self.progress_bar.setRange(0, max(count, 1))
        self.progress_bar.setValue(0)

    def _show_count(self, count):
        self.count_label.setText(i18nc("@label", "Number of images to search: %1", count))

    def start(self):
        if self.running or self.is_listing():
            return
        # The displayed images may have changed; the library is listed again
        # only when it was not configured (it is listed when shown).
        if self.displayed_check.isChecked() or self.paths is None:
            self.update_paths()
            if self.is_listing():
                return
        if self.paths is None:
            QMessageBox.warning(
                self, i18nc("@title:window", "Warning"),
                i18nc("@info", "The library has no folders. Add them in Settings > Library."))
            return
        if not self.paths:
            QMessageBox.information(self, i18nc("@title:window", "Regions"), i18nc("@info", "There are no images to search."))
            return
        region_type = self.region_combo.currentData()
        forced_tag = self.tag_edit.text().strip()
        if region_type == "Pet" and not forced_tag:
            QMessageBox.warning(self, i18nc("@title:window", "Warning"), i18nc("@info", "A forced tag is required for pets."))
            return
        model = None
        if region_type == "Pet" and AVAILABLE_PET_ENGINES:
            model = (MEDIAPIPE_OBJECT_MODEL_PATH, MEDIAPIPE_OBJECT_MODEL_SHA256)
        elif region_type == "Face" and "face_recognition" in AVAILABLE_FACE_ENGINES:
            pass
        elif region_type == "Face" and "mediapipe" in AVAILABLE_FACE_ENGINES:
            model = (MEDIAPIPE_FACE_MODEL_PATH, MEDIAPIPE_FACE_MODEL_SHA256)
        else:
            QMessageBox.warning(self, i18nc("@title:window", "Warning"), i18nc(
                "@info",
                "No usable detection engine or model is available for this region type."))
            return

        self.region_type = region_type
        self.forced_tag = forced_tag
        self.recognition_enabled = APP_CONFIG.get("person_recognition_enabled", False)
        self.position = 0
        self.cancelled = False
        self.running = True
        for widget in (self.region_combo, self.displayed_check, self.tag_edit,
                       self.tag_button, self.accept_button):
            widget.setEnabled(False)
        if model is not None:
            self.progress_bar.setRange(0, 0)
            self.worker = ModelValidationThread(*model, self)
            self.worker.finished.connect(self.validation_finished)
            self.worker.finished.connect(self.worker.deleteLater)
            self.worker.start()
        else:
            self.begin_detection()

    def validation_finished(self):
        worker, self.worker = self.worker, None
        self.progress_bar.setRange(0, max(len(self.paths), 1))
        self.progress_bar.setValue(0)
        if self.cancelled:
            self.finish()
        elif worker.error:
            QMessageBox.warning(
                self, i18nc("@title:window", "Warning"),
                i18nc("@info", "Could not read detection model: %1", str(worker.error)))
            self.finish()
        elif not worker.valid:
            QMessageBox.warning(self, i18nc("@title:window", "Warning"), i18nc(
                "@info",
                "No usable detection engine or model is available for this region type."))
            self.finish()
        else:
            self.begin_detection()

    def begin_detection(self):
        if not xmpmanager.exiv2:
            QMessageBox.critical(
                self, i18nc("@title:window", "Error"),
                i18nc("@info", "The exiv2 library is required to save regions."))
            self.finish()
            return
        self.controller = ImageController([], 0)
        self.controller.metadata_changed.connect(self.main_win.update_metadata_for_path)
        self.next_image()

    def next_image(self):
        if self.cancelled or self.position >= len(self.paths):
            self.finish()
            return
        self.controller.image_list = [self.paths[self.position]]
        self.controller.index = 0
        self.worker = RegionDetectionThread(
            self.controller, self.region_type,
            self.recognition_enabled, self)
        self.worker.finished.connect(self.detection_finished)
        self.worker.finished.connect(self.worker.deleteLater)
        self.worker.start()

    def detection_finished(self):
        worker = self.worker
        self.worker = None
        if self.cancelled:
            self.finish()
            return
        path = self.paths[self.position]
        try:
            if worker.error:
                raise worker.error
            if not worker.skipped:
                self.save_detections(path, worker.regions, worker.encodings)
        except Exception as error:
            logger.exception("Batch region processing failed for %s", path)
            QMessageBox.critical(self, i18nc("@title:window", "Error"), f"{path}\n{error}")
            self.finish()
            return
        self.position += 1
        self.progress_bar.setValue(self.position)
        QTimer.singleShot(0, self.next_image)

    def save_detections(self, path, detected, encodings):
        if not detected:
            return
        existing = XmpManager.load_regions(path, strict=True)
        if any(region.get("type", "Face") == self.region_type
               for region in existing):
            return
        metadata = load_common_metadata(path)
        self.controller._current_tags = metadata.tags
        self.controller._current_rating = metadata.rating
        additions = []
        manual_faces = []
        rec_db = None
        for index, region in enumerate(detected):
            if any(_regions_iou(region, other) > FACE_REGION_IOU_THRESHOLD
                   for other in additions):
                continue
            encoding = encodings[index] if index < len(encodings) else None
            tag = self.forced_tag
            if (self.region_type == "Face" and self.recognition_enabled
                    and encoding):
                if rec_db is None:
                    rec_db = PersonRecognitionDB.get_instance()
                matched_tag, _ = rec_db.identify_person(encoding)
                if self.forced_tag:
                    matched_name = matched_tag.rsplit("/", 1)[-1] if matched_tag else ""
                    forced_name = self.forced_tag.rsplit("/", 1)[-1]
                    if matched_name != forced_name:
                        manual_faces.append((region, encoding, self.forced_tag))
                else:
                    tag = matched_tag
            if not tag and self.recognition_enabled and APP_CONFIG.get(
                    "unrecognized_person_action", "ask") == "assign_tag":
                tag = APP_CONFIG.get("unrecognized_person_tag", "Unrecognized")
            if not tag:
                history = self.main_win.face_names_history
                suggested = history[0] if history and APP_CONFIG.get(
                    "face_use_last_name", False) else ""
                tag, history, ok = self.ask_face_name(path, region, history, suggested)
                if not ok or not tag:
                    continue
                self.main_win.face_names_history = history
                if self.recognition_enabled and encoding:
                    manual_faces.append((region, encoding, tag))
            region = dict(region, name=tag)
            additions.append(region)
            if tag not in self.main_win.face_names_history and self.region_type == "Face":
                self.main_win.face_names_history.insert(0, tag)

        if not additions:
            return
        saved = [
            dict(region, name=region.get("name", "").split("/")[-1])
            for region in existing + additions
        ]
        if not XmpManager.save_regions(path, saved):
            raise IOError(i18nc("@info", "Could not save regions for %1.", path))
        for tag in {region["name"] for region in additions}:
            self.controller.toggle_tag(tag, True)
        unrecognized = APP_CONFIG.get("unrecognized_person_tag", "Unrecognized")
        new_faces = [
            (None, encoding, tag,
             {"path": path, **{key: region[key] for key in ("x", "y", "w", "h")}})
            for region, encoding, tag in manual_faces if tag != unrecognized]
        if new_faces:
            if rec_db is None:
                rec_db = PersonRecognitionDB.get_instance()
            # One transaction, and so one disk sync, for the faces of the image.
            rec_db.add_faces(new_faces)
        for viewer in self.main_win.viewers:
            for pane in viewer.panes:
                if pane.controller.get_current_path() == path:
                    pane.controller._current_tags = self.controller._current_tags
                    pane.controller.load_regions()
                    pane.canvas.update()
                    if pane is viewer.active_pane:
                        viewer.update_status_bar()

    def ask_face_name(self, path, region, history, suggested):
        dialog = FaceNameDialog(self, history, suggested, self.main_win)
        dialog.setWindowTitle(f"{i18nc("@title:window", "Add Face")} - {os.path.basename(path)}")
        preview = QLabel()
        preview.setPixmap(QPixmap.fromImage(face_preview_image(path, region)).scaled(
            250, 250, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        dialog.layout().insertWidget(0, preview)
        if dialog.exec() == QDialog.Accepted:
            return dialog.final_tag, dialog.final_history, True
        return suggested, history, False

    def finish(self):
        self.running = False
        if self.controller:
            self.controller.cleanup()
            self.controller = None
        for widget in (self.region_combo, self.displayed_check, self.tag_edit,
                       self.tag_button, self.accept_button):
            widget.setEnabled(True)
        if self.cancelled:
            super().reject()
        elif self.position >= len(self.paths):
            super().accept()

    def reject(self):
        if self.running:
            self.cancelled = True
            if self.worker is not None:
                self.worker.request_stop()
        else:
            super().reject()

    def done(self, result):
        """Close the dialog, stopping the library listing."""
        self.stop_listing()
        super().done(result)

    def stop(self):
        """Stop the background work (application shutdown)."""
        self.stop_listing()
        self.cancelled = True
        worker = self.worker
        if worker is not None and worker.isRunning():
            # One image is being searched with the dialog's controller. A
            # search still running afterwards makes the application exit
            # without destroying the dialog or closing the databases (see
            # MainWindow.perform_shutdown and utils.application_exit).
            stop_thread(worker)

    def closeEvent(self, event):
        if self.running:
            self.cancelled = True
            if self.worker is not None:
                self.worker.request_stop()
            event.ignore()
        else:
            super().closeEvent(event)
