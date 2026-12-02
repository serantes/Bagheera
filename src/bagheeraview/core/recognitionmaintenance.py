"""
Person recognition maintenance for Bagheera.

The person recognition database keeps, for every reference face, the image
and the region it was created from (see personrecognition.PersonRecognitionDB).
The application keeps that image path up to date when it renames, moves or
deletes an image, but images deleted or moved with other programs leave
reference faces behind. This module finds them so they can be deleted.

A missing file only proves that the image was deleted when its folder is
available: an unmounted drive or network share usually leaves an empty
mount point, or no folder at all, and its images look deleted. Reference
faces in such folders are reported apart and kept unless the user asks
(see utils.check_paths).

Checking a file can block for minutes on a slow or disconnected network or
cloud mount, so the checks run in a daemon thread that the worker can
abandon (see utils.call_abandonable).

Classes:
    SourceCheck: The result of checking the images of the reference faces.
    ReferenceFaceChecker: Background thread running the check.

Functions:
    check_reference_faces: Check the images of a set of reference faces.
    confirm_reference_faces_deletion: Ask which reference faces to delete.
"""
import logging
import threading
from dataclasses import dataclass, field

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QCheckBox, QMessageBox

from .i18n import i18nc, i18ncp
from .utils import call_abandonable, check_paths, stop_thread

logger = logging.getLogger(__name__)


@dataclass
class SourceCheck:
    """Result of checking the images the reference faces come from.

    Attributes:
        missing (dict[str, str]): Face identifier to image path, for the
            faces whose image no longer exists in a folder that does.
        unavailable (dict[str, str]): Face identifier to image path, for the
            faces whose image is not found in a folder that is missing or
            empty (for example an unmounted drive): a deleted image cannot
            be told apart from one that is not reachable.
        images (int): Number of distinct images checked.
    """
    missing: dict = field(default_factory=dict)
    unavailable: dict = field(default_factory=dict)
    images: int = 0


def check_reference_faces(sources, should_stop=None, progress=None):
    """Check whether the images of some reference faces still exist.

    Args:
        sources (Mapping[str, str]): Face identifier to image path, as
            returned by PersonRecognitionDB.source_paths.
        should_stop (Callable[[], bool] | None): See utils.check_paths.
        progress (Callable[[int, int], None] | None): See utils.check_paths.

    Returns:
        SourceCheck | None: The faces whose image is missing or unavailable,
        or ``None`` when stopped.
    """
    # A symbolic link to an image counts as long as the link exists.
    checked = check_paths(sources.values(), should_stop, progress,
                          follow_symlinks=False)
    if checked is None:
        return None
    return SourceCheck(
        missing={face_id: path for face_id, path in sources.items()
                 if checked.is_gone(path)},
        unavailable={face_id: path for face_id, path in sources.items()
                     if path in checked.unavailable},
        images=len(set(sources.values())))


class ReferenceFaceChecker(QThread):
    """Background thread finding the reference faces whose image is gone.

    The files are checked by a daemon thread, so stop() returns within a
    fraction of a second even while a slow mount is answering; the
    abandoned check ends on its own.

    Signals:
        progress (int, int): Images checked so far and total.
        check_finished (object): The SourceCheck. Not emitted when stopped.
        check_failed (str): Error message when the check could not run.
    """
    progress = Signal(int, int)
    check_finished = Signal(object)
    check_failed = Signal(str)

    def __init__(self, database, parent=None):
        """Initialize the thread.

        Args:
            database (PersonRecognitionDB): Database whose reference faces
                are checked.
            parent (QObject | None): Parent object.
        """
        super().__init__(parent)
        self.setObjectName("ReferenceFaceCheckerThread")
        self._database = database
        self._stop_event = threading.Event()

    def request_stop(self):
        """Ask the thread to stop, without waiting for it."""
        self._stop_event.set()

    def stop(self):
        """Stop the thread and wait for it, for a bounded time."""
        stop_thread(self)

    def run(self):
        """Check the images of every reference face."""
        try:
            sources = self._database.source_paths()
        except Exception as exc:  # noqa: BLE001 - reported to the user
            logger.exception("Could not read the person recognition records")
            self.check_failed.emit(str(exc))
            return

        try:
            done, result = call_abandonable(
                lambda stopped, progress: check_reference_faces(
                    sources, stopped, progress),
                self._stop_event.is_set, self.progress.emit,
                name="ReferenceFaceCheck")
        except Exception as exc:  # noqa: BLE001 - reported to the user
            logger.exception("Could not check the reference faces")
            self.check_failed.emit(str(exc))
            return
        if done and result is not None and not self._stop_event.is_set():
            self.check_finished.emit(result)


def confirm_reference_faces_deletion(parent, result):
    """Ask which reference faces whose image is gone should be deleted.

    The faces of missing images are deleted when the user accepts. The faces
    in unavailable folders are only deleted when the user also checks the
    option for them.

    Args:
        parent (QWidget): Parent of the dialog.
        result (SourceCheck): The check with at least one missing or
            unavailable face.

    Returns:
        dict[str, str]: Face identifier to image path of the faces to
        delete; empty when the user cancels.
    """
    missing = len(result.missing)
    unavailable = len(result.unavailable)

    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Question)
    box.setWindowTitle(
        i18nc("@title:window", "Person Recognition Maintenance"))
    lines = []
    if missing:
        lines.append(i18ncp(
            "@info",
            "%1 reference face belongs to an image that no longer exists.",
            "%1 reference faces belong to images that no longer exist.",
            missing))
    else:
        lines.append(i18nc(
            "@info", "No reference face belongs to a deleted image."))
    if unavailable:
        lines.append(i18ncp(
            "@info",
            "%1 reference face is in a folder that is not available, for "
            "example on a disconnected drive.",
            "%1 reference faces are in folders that are not available, for "
            "example on a disconnected drive.",
            unavailable))
    box.setText("\n\n".join(lines))
    box.setInformativeText(i18nc(
        "@info",
        "Deleted reference faces are no longer used to recognize people. "
        "This cannot be undone."))

    checkbox = None
    if unavailable:
        checkbox = QCheckBox(i18nc(
            "@option:check",
            "Also delete the reference faces in unavailable folders"), box)
        box.setCheckBox(checkbox)
    delete_button = box.addButton(i18nc("@action:button", "Delete"),
                                  QMessageBox.DestructiveRole)
    cancel_button = box.addButton(QMessageBox.Cancel)
    box.setDefaultButton(cancel_button)
    if not missing and checkbox is not None:
        # Only the unavailable faces could be deleted: the user has to ask.
        delete_button.setEnabled(False)
        checkbox.toggled.connect(delete_button.setEnabled)

    box.exec()
    if box.clickedButton() is not delete_button:
        return {}
    faces = dict(result.missing)
    if checkbox is not None and checkbox.isChecked():
        faces.update(result.unavailable)
    return faces
