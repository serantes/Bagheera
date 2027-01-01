"""
Dialog to write the tags, people, comment and rating of some images in them.

Classes:
    ExportThread: Writes the images in the background.
    ExportMetadataDialog: Asks what to write, and shows how it goes.

See also:
    exportmetadata: What is written in each image.
"""
import logging
import threading

from PySide6.QtCore import QThread, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QGroupBox, QLabel, QPlainTextEdit,
    QProgressBar, QPushButton, QVBoxLayout,
)

from bagheerainfo.core.store import get_tag_information_store
from .constants import APP_CONFIG, save_app_config
from .exportmetadata import (
    COMMENT, PEOPLE, RATING, TAGS, UNCHANGED, UNSUPPORTED, WRITTEN,
    ExportOptions, export_metadata, people_by_tag)
from .filerewrites import keep_calculated_data
from .i18n import i18nc, i18ncp
from .utils import stop_thread
from .xattrmanager import mark_app_modified, warn_without_baloo

logger = logging.getLogger(__name__)

# The configuration key with the fields of ExportOptions last chosen.
CONFIG_KEY = "export_metadata"
_DEFAULT_CHOICE = ["tags", "people", "comment", "rating"]

# After how many written images what is known of them is brought up to date.
# One transaction for each one would be slow, and a crash loses the last ones.
_BATCH_SIZE = 100


class ExportThread(QThread):
    """Writes the chosen metadata in some images.

    Attributes:
        counts (dict[str, int]): How many images had each result (see
            exportmetadata.ExportResult).
        kept (list[tuple[str, tuple]]): The images where something of another
            program was kept, and what.
        failures (list[tuple[str, str]]): Those that could not be written,
            with the error.
        error (str | None): Why nothing could be written.

    Signals:
        progress(int): How many images are done.
        writing(str): The image that is going to be changed.
    """
    progress = Signal(int)
    writing = Signal(str)

    def __init__(self, paths, options, parent=None):
        super().__init__(parent)
        self._paths = list(paths)
        self._options = options
        self._stop_requested = threading.Event()
        self.counts = {WRITTEN: 0, UNCHANGED: 0, UNSUPPORTED: 0}
        self.kept = []
        self.failures = []
        self.error = None

    def request_stop(self):
        """Ask it to end after the image that is being written."""
        self._stop_requested.set()

    def run(self):
        """Write the images."""
        rewrites = []
        try:
            linked = {}
            if self._options.people:
                linked = people_by_tag(
                    get_tag_information_store().entity_records()[0])
            for done, path in enumerate(self._paths, 1):
                if self._stop_requested.is_set():
                    return
                self._export(path, linked, rewrites)
                self.progress.emit(done)
                if len(rewrites) >= _BATCH_SIZE:
                    keep_calculated_data(rewrites)
                    rewrites = []
        except Exception as error:
            logger.exception("Could not export the metadata")
            self.error = str(error)
        finally:
            if rewrites:
                keep_calculated_data(rewrites)

    def _export(self, path, linked, rewrites):
        try:
            result = export_metadata(
                path, self._options, linked, rewrites, self.writing.emit)
        except Exception as error:
            logger.warning("Could not export the metadata of %s: %s", path, error)
            self.failures.append((path, str(error)))
            return
        self.counts[result.status] += 1
        if result.kept:
            self.kept.append((path, result.kept))


class ExportMetadataDialog(QDialog):
    """Asks what to write in some images, and shows how it goes."""

    def __init__(self, paths, parent=None):
        """Create the dialog.

        Args:
            paths (Iterable[str]): The images.
            parent (QWidget | None): The parent widget.
        """
        super().__init__(parent)
        self.setModal(False)
        self.setWindowTitle(i18nc("@title:window", "Export Metadata to the Images"))
        self.setMinimumWidth(520)
        self._paths = []
        self._thread = None

        layout = QVBoxLayout(self)
        self.count_label = QLabel()
        layout.addWidget(self.count_label)

        self.choices = QGroupBox(i18nc("@title:group", "Write in the files"))
        choices_layout = QVBoxLayout(self.choices)
        chosen = APP_CONFIG.get(CONFIG_KEY)
        if not isinstance(chosen, list):
            chosen = _DEFAULT_CHOICE
        self.checks = {}
        for field, text, tool_tip in (
                ("tags", i18nc("@option:check", "Tags"),
                 i18nc("@info:tooltip",
                       "All the tags of the image, also those of people, as digiKam and Lightroom write them")),
                ("people", i18nc("@option:check", "Names of the people"),
                 i18nc("@info:tooltip",
                       "The people of the tags and of the faces, with their Wikidata identifier when it is known")),
                ("comment", i18nc("@option:check", "Comment, as the description"), ""),
                ("rating", i18nc("@option:check", "Rating"),
                 i18nc("@info:tooltip", "In whole stars: half a star counts as one")),
                ("replace", i18nc(
                    "@option:check", "Replace what other programs wrote"),
                 i18nc("@info:tooltip",
                       "Only what is marked above, and only where Bagheera has something. "
                       "Otherwise it is kept, and the images that have it are listed at the end"))):
            check = QCheckBox(text)
            check.setToolTip(tool_tip)
            check.setChecked(field in chosen)
            check.toggled.connect(self._update_widgets)
            choices_layout.addWidget(check)
            self.checks[field] = check
        layout.addWidget(self.choices)

        note = QLabel(i18nc(
            "@info",
            "The files are changed but keep their date. What was exported goes with "
            "every copy of the image that you share, the names of the people too."))
        note.setWordWrap(True)
        layout.addWidget(note)

        self.progress_bar = QProgressBar()
        layout.addWidget(self.progress_bar)
        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setLineWrapMode(QPlainTextEdit.NoWrap)
        layout.addWidget(self.details, 1)

        buttons = QDialogButtonBox()
        self.export_button = QPushButton(i18nc("@action:button", "Export"))
        buttons.addButton(self.export_button, QDialogButtonBox.ActionRole)
        self.close_button = buttons.addButton(QDialogButtonBox.Close)
        self.export_button.clicked.connect(self.start)
        self.close_button.clicked.connect(self.reject)
        layout.addWidget(buttons)
        self.set_paths(paths)

    def is_running(self):
        """Return whether the images are being written."""
        return self._thread is not None

    def set_paths(self, paths):
        """Change the images, unless some are being written."""
        if self.is_running():
            return
        self._paths = list(dict.fromkeys(paths))
        count = len(self._paths)
        self.count_label.setText(i18ncp("@info", "%1 image", "%1 images", count))
        self.progress_bar.setRange(0, max(count, 1))
        self.progress_bar.setValue(0)
        self.summary_label.clear()
        self.summary_label.hide()
        self.details.clear()
        self.details.hide()
        self._update_widgets()

    def options(self):
        """Return what the user chose.

        Returns:
            ExportOptions: The options.
        """
        return ExportOptions(**{field: check.isChecked()
                                for field, check in self.checks.items()})

    def _update_widgets(self):
        running = self.is_running()
        options = self.options()
        self.choices.setEnabled(not running)
        self.checks["replace"].setEnabled(any(options[:4]))
        self.export_button.setEnabled(
            not running and bool(self._paths) and any(options[:4]))
        self.close_button.setText(
            i18nc("@action:button", "Cancel") if running
            else i18nc("@action:button", "Close"))

    @Slot()
    def start(self):
        """Write the images in the background."""
        if self.is_running():
            return
        self.set_paths(self._paths)
        APP_CONFIG[CONFIG_KEY] = [field for field, check in self.checks.items()
                                  if check.isChecked()]
        save_app_config()
        self._thread = ExportThread(self._paths, self.options(), self)
        self._thread.progress.connect(self.progress_bar.setValue)
        self._thread.writing.connect(self._on_writing)
        self._thread.finished.connect(self._on_finished)
        self._update_widgets()
        self._thread.start()

    @Slot(str)
    def _on_writing(self, path):
        mark_app_modified(path)
        warn_without_baloo()

    @Slot()
    def _on_finished(self):
        thread, self._thread = self._thread, None
        if thread is None:
            return
        self._show_results(thread)
        thread.deleteLater()
        self._update_widgets()

    def _show_results(self, thread):
        """Show what was done with the images."""
        counts = thread.counts
        texts = [i18ncp("@info", "%1 image written.", "%1 images written.",
                        counts[WRITTEN])]
        left = len(self._paths) - sum(counts.values()) - len(thread.failures)
        for count, text in (
                (counts[UNCHANGED], i18ncp(
                    "@info", "%1 had nothing to change.",
                    "%1 had nothing to change.", counts[UNCHANGED])),
                (counts[UNSUPPORTED], i18ncp(
                    "@info", "%1 is of a format that is not written, such as GIF or RAW.",
                    "%1 are of a format that is not written, such as GIF or RAW.",
                    counts[UNSUPPORTED])),
                (len(thread.failures), i18ncp(
                    "@info", "%1 could not be written.",
                    "%1 could not be written.", len(thread.failures))),
                (left, i18ncp("@info", "%1 was left.", "%1 were left.", left))):
            if count:
                texts.append(text)
        if thread.error:
            texts.append(i18nc("@info", "The export stopped: %1", thread.error))
        self.summary_label.setText(" ".join(texts))
        self.summary_label.show()

        names = {TAGS: i18nc("@item:intext", "tags"),
                 PEOPLE: i18nc("@item:intext", "people"),
                 COMMENT: i18nc("@item:intext", "description"),
                 RATING: i18nc("@item:intext", "rating")}
        lines = [f"{path}: {error}" for path, error in thread.failures]
        lines += [i18nc("@info", "%1: it still has what another program wrote (%2)",
                        path, ", ".join(names[name] for name in kept))
                  for path, kept in thread.kept]
        if lines:
            self.details.setPlainText("\n".join(lines))
            self.details.show()

    def reject(self):
        """Close the dialog or, while it is writing, only stop."""
        if self.is_running():
            self._thread.request_stop()
        else:
            super().reject()

    def stop(self):
        """Stop writing, when the application is closed."""
        if self.is_running():
            stop_thread(self._thread)

    def closeEvent(self, event):
        """Stop the writing before closing."""
        if self.is_running():
            self._thread.request_stop()
            event.ignore()
        else:
            super().closeEvent(event)
