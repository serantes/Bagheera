"""
The backups in Bagheera Manager: what to restore and what was done.

The backup itself is in bagheerainfo.core.backup (names, tags and cards)
and bagheeraview.core.userdata (what is added in the viewer). Here are the
texts, the jobs that the window runs in the background and the dialogs.

Classes:
    BusyDialog: Wait for a backup or a restoration.
    BackupSummary: What a backup written has.
    RestoreDialog: Choose what is restored from a backup.
    ReportDialog: The log of a restoration.

Functions:
    create_backup: Write a backup of everything (for a worker thread).
    run_restore: Restore a backup (for a worker thread).
    error_text: Why a backup cannot be read.
    report_summary: The numbers of a restoration.
    report_text: The whole log of a restoration.
"""
import os
import time
from dataclasses import dataclass, field

from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QFontDatabase, QIcon
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QGroupBox, QLabel,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QStyle,
    QVBoxLayout)

from bagheerainfo.core.backup import (
    ADDED, FAILED, REMOVED, REPLACED, UNCHANGED, Report, restore_backup,
    write_backup)
from bagheerainfo.core.files import replace_file
from bagheerainfo.core.paths import data_dir
from bagheeraview.core import userdata

from .. import __version__
from .i18n import i18nc, i18ncp

#: The part of the store; the others are those of userdata.PARTS.
NAMES_PART = "names"
#: The part with programs, which is only restored if the user asks for it.
PLUGINS_PART = "plugins"
# Most files of the plugins told one by one when they are not saved: the
# folder may have thousands of them.
_MAX_LEFT_OUT = 10


@dataclass
class BackupSummary:
    """What a backup written has.

    Attributes:
        path (str): The file.
        counts (dict[str, int]): The number of records of each part.
        problems (list[str]): What could not be saved.
    """

    path: str
    counts: dict = field(default_factory=dict)
    problems: list = field(default_factory=list)


def backups_dir():
    """Return the folder of the copies made before restoring, and the logs."""
    return os.path.join(data_dir(), "backups")


def part_title(part):
    """Return the name of a part of a backup."""
    return {
        NAMES_PART: i18nc("@option:check", "Names, tags and information cards"),
        "bookmarks": i18nc("@option:check", "Bookmarks"),
        "layouts": i18nc("@option:check", "Layouts"),
        "history": i18nc("@option:check", "History"),
        "settings": i18nc("@option:check", "Settings"),
        PLUGINS_PART: i18nc("@option:check", "Plugins of the cards"),
        "faces": i18nc("@option:check", "Reference faces"),
        "pairs": i18nc("@option:check", "Ignored pairs of duplicates"),
    }[part]


def section_title(section):
    """Return what a record of the log is."""
    return {
        "entity": i18nc("@item restored record", "Name"),
        "credit": i18nc("@item restored record", "Split value"),
        "tag": i18nc("@item restored record", "Tag"),
        "card": i18nc("@item restored record", "Card"),
        "template": i18nc("@item restored record", "Template"),
        "bookmark": i18nc("@item restored record", "Bookmark"),
        "layout": i18nc("@item restored record", "Layout"),
        "history": i18nc("@item restored record", "History"),
        "settings": i18nc("@item restored record", "Settings"),
        "plugin": i18nc("@item restored record", "Plugin"),
        "face": i18nc("@item restored record", "Reference face"),
        "pair": i18nc("@item restored record", "Ignored pair"),
    }[section]


def status_title(status):
    """Return what was done with a record."""
    return {
        ADDED: i18nc("@item what was done with a record", "added"),
        REPLACED: i18nc("@item what was done with a record", "replaced"),
        UNCHANGED: i18nc("@item what was done with a record", "already the same"),
        REMOVED: i18nc("@item what was done with a record", "removed"),
        FAILED: i18nc("@item what was done with a record", "not restored"),
    }[status]


def note_text(code, detail):
    """Return a problem of a restored record (see backup.LOST_NOTES)."""
    match code:
        case "not_record":
            return i18nc("@info", "it is not a valid record")
        case "missing_name":
            return i18nc("@info", "it does not say what it is about")
        case "repeated":
            return i18nc("@info", "it is repeated in the backup: %1", detail)
        case "invalid_field":
            return i18nc("@info", "the value of '%1' is not valid", detail)
        case "unknown_field":
            return i18nc("@info", "'%1' is not a known field", detail)
        case "missing_card":
            return i18nc("@info", "its text is not in the backup: %1", detail)
        case "unreadable_text":
            return i18nc("@info", "the file is not UTF-8 text")
        case "alias_separator":
            return i18nc("@info", "the alias has a character that is not allowed: %1", detail)
        case "real_not_name":
            return i18nc("@info", "the real name is not one of its names: %1", detail)
        case "store_error":
            return i18nc("@info", "it could not be written: %1", detail)
        case "bad_json":
            return i18nc("@info", "the file is not valid JSON: %1", detail)
        case "file_not_found":
            return i18nc("@info", "the file does not exist: %1", detail)
        case "file_changed":
            return i18nc("@info", "the file has changed: %1", detail)
        case "cancelled":
            return i18nc("@info", "cancelled")
        case "no_files":
            return i18nc("@info", "no file has its names")
        case "missing_tag":
            return i18nc("@info", "no file has the tag: %1", detail)
        case "missing_value":
            return i18nc("@info", "no file has the value")
    raise ValueError(f"Unknown note {code!r}")


def error_text(error):
    """Return why a backup cannot be read.

    Args:
        error (backup.BackupError): The error.
    """
    match error.code:
        case "not_archive":
            return i18nc("@info", "The file is damaged or is not a .tar.gz file: %1",
                         error.detail)
        case "not_backup":
            return i18nc("@info", "The file is not a backup of Bagheera.")
        case "newer":
            return i18nc("@info", "The backup was made with a later version of Bagheera.")
        case "too_big":
            return i18nc("@info", "The file is too big to be a backup of Bagheera.")
        case "missing_file":
            return i18nc("@info", "The backup does not have the file %1.", error.file)
        case "bad_file":
            return i18nc("@info", "The file %1 of the backup cannot be read: %2",
                         error.file, error.detail or i18nc("@info", "it is not a list"))
    raise ValueError(f"Unknown error {error.code!r}")


def _readme():
    """Return the text for whoever opens a backup."""
    return i18nc(
        "@info file inside a backup; keep the names of files and fields",
        "Backup of Bagheera\n"
        "==================\n\n"
        "These files can be read and changed with a text editor. To restore them,\n"
        "compress this folder again:\n\n"
        "    tar czf backup.tar.gz bagheera-backup\n\n"
        "and choose File > Restore Backup… in Bagheera Manager.\n\n"
        "entities.json            People, groups and albums: aliases, links, Wikidata\n"
        "credits.json             Values split by hand into several names\n"
        "tags.json                Aliases, real name and card of the tags\n"
        "cards/                   Information cards, in Markdown\n"
        "templates.json           Templates of the cards (their texts, in templates/)\n"
        "dismissed_problems.json  Dismissed problems of the names\n"
        "bookmarks.json           Bookmarks\n"
        "layouts/                 Layouts\n"
        "history.json             History\n"
        "settings/                Settings of each application\n"
        "plugins/                 Plugins of the information cards\n"
        "reference_faces.json     Faces that Bagheera learned to recognize\n"
        "ignored_pairs.json       Pairs of images that are not duplicates\n\n"
        "\"card\" is the file of the card: to add one, write its file in cards/ and\n"
        "its path there. Do not change the \"id\" fields nor manifest.json.\n")


def create_backup(store, path, dismissed):
    """Write a backup of everything that cannot be read again.

    Args:
        store (TagInformationStore): The store.
        path (str): The .tar.gz file.
        dismissed (Iterable[str]): Keys of the dismissed problems.

    Returns:
        BackupSummary: What was saved.

    Raises:
        OSError, lmdb.Error: Something could not be read or written.
    """
    data = store.read_all()
    extra = userdata.collect()
    write_backup(path, data, dismissed, extra.files, __version__, _readme(),
                 extra.executables)
    problems = [i18nc("@info %1 is a file", "%1 is damaged.", name)
                for name in extra.unreadable]
    problems += [i18nc("@info %1 is a file",
                       "%1 is not saved: it is too big, cannot be read or is a linked folder.",
                       name) for name in extra.left_out[:_MAX_LEFT_OUT]]
    if len(extra.left_out) > _MAX_LEFT_OUT:
        others = len(extra.left_out) - _MAX_LEFT_OUT
        problems.append(i18ncp(
            "@info", "%1 more file of the plugins is not saved either.",
            "%1 more files of the plugins are not saved either.", others))
    if data["unreadable"]:
        problems.append(i18ncp(
            "@info", "%1 damaged record of the names.",
            "%1 damaged records of the names.", len(data["unreadable"])))
    if extra.lost_pairs:
        problems.append(i18ncp(
            "@info", "%1 pair of images marked with an old version, without its files.",
            "%1 pairs of images marked with an old version, without their files.",
            extra.lost_pairs))
    names = (len(data["entities"]) + len(data["credits"])
             + len({*data["aliases"], *data["tag_cards"]}))
    return BackupSummary(path, {NAMES_PART: names, **extra.counts}, problems)


def names_count(backup):
    """Return how many names, split values and tags a backup has."""
    return len(backup.entities) + len(backup.credits) + len(backup.tags)


def run_restore(store, backup, parts, remove_others, harvest, known_tags,
                dismissed, should_stop):
    """Restore a backup, after making another one of what there is.

    The log is written next to that backup.

    Args:
        store (TagInformationStore): The store.
        backup (backup.Backup): What is restored.
        parts (Collection[str]): NAMES_PART and those of userdata.PARTS.
        remove_others (bool): Remove what the backup does not have.
        harvest (Harvest | None): The names of the files.
        known_tags (Iterable[str]): Every existing tag.
        dismissed (Iterable[str]): Keys of the problems dismissed now.
        should_stop (Callable[[], bool]): See userdata.restore.

    Returns:
        tuple[backup.Report, str, str]: What was done, the backup made
        before and the file of the log (empty if it was not written).

    Raises:
        OSError, lmdb.Error: The backup could not be made, so nothing was
            changed, or the names could not be stored.
    """
    os.makedirs(backups_dir(), exist_ok=True)
    stamp = time.strftime("%Y-%m-%d_%H%M%S")
    previous = os.path.join(backups_dir(), f"before-restore-{stamp}.tar.gz")
    create_backup(store, previous, dismissed)
    if NAMES_PART in parts:
        report = restore_backup(store, backup, harvest, known_tags,
                                remove_others)
    else:
        report = Report()
    report.results += userdata.restore(backup, parts, remove_others,
                                       should_stop)
    log = os.path.join(backups_dir(), f"restore-{stamp}.log")
    try:
        with replace_file(log) as file:
            file.write(report_text(report, backup, previous))
    except (OSError, ValueError):
        log = ""  # The dialog shows it anyway.
    return report, previous, log


def _result_line(result):
    notes = "; ".join(note_text(*note) for note in result.notes)
    line = i18nc("@info a line of a log: Tag “Places/Kyoto”: added",
                 "%1 “%2”: %3", section_title(result.section), result.name,
                 status_title(result.status))
    return f"{line} ({notes})" if notes else line


def report_summary(report):
    """Return the numbers of a restoration, a line for each."""
    counts = report.counts()
    unmatched = len(report.unmatched())
    restored = (counts[ADDED] + counts[REPLACED] + counts[UNCHANGED])
    lines = [
        i18nc("@info", "Restored: %1 (%2 added, %3 replaced, %4 already the same)",
              restored, counts[ADDED], counts[REPLACED], counts[UNCHANGED]),
        i18nc("@info", "Restored only in part: %1", len(report.partial())),
        i18nc("@info", "Not restored: %1", counts[FAILED]),
    ]
    if report.index_checked:
        lines.append(i18nc(
            "@info", "Restored, but the files indexed by Baloo do not have them: %1",
            unmatched))
    if counts[REMOVED]:
        lines.append(i18nc(
            "@info", "Removed, because the backup does not have them: %1",
            counts[REMOVED]))
    return lines


def report_text(report, backup, previous="", only_problems=False):
    """Return the log of a restoration.

    Args:
        report (backup.Report): What was done.
        backup (backup.Backup): What was restored.
        previous (str): The backup made before.
        only_problems (bool): Leave out what was restored without problems.

    Returns:
        str: The log, what was not restored first.
    """
    lines = [i18nc("@info %1 is a date", "Restoration of the backup of %1", backup.created)]
    if previous:
        lines.append(i18nc("@info %1 is a file", "What there was before: %1", previous))
    lines += ["", *report_summary(report)]
    groups = [
        (i18nc("@title:group", "Not restored"), report.failed()),
        (i18nc("@title:group", "Restored only in part"), report.partial()),
        (i18nc("@title:group", "Restored, but not in the files indexed by Baloo"),
         report.unmatched()),
    ]
    if not only_problems:
        shown = {id(result) for _title, results in groups for result in results}
        rest = [result for result in report.results if id(result) not in shown]
        groups += [
            (i18nc("@title:group", "Removed"),
             [result for result in rest if result.status == REMOVED]),
            (i18nc("@title:group", "Restored"),
             [result for result in rest if result.status != REMOVED])]
    for title, results in groups:
        if results:
            lines += ["", f"{title} ({len(results)})", ""]
            lines += [f"  {_result_line(result)}" for result in results]
    return "\n".join(lines) + "\n"


class BusyDialog(QDialog):
    """Wait for a job; the user cannot close it nor use the window below."""

    def __init__(self, title, text, stop=None, parent=None):
        """Build the dialog.

        Args:
            title (str): What is done.
            text (str): Shown meanwhile.
            stop (Callable[[], None] | None): Leaves out the pairs of images,
                whose files may be in a slow or disconnected drive; None
                does not offer it.
            parent (QWidget | None): The window that waits.
        """
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowModality(Qt.WindowModal)
        self._stop = stop
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(text))
        bar = QProgressBar()
        bar.setRange(0, 0)
        layout.addWidget(bar)
        self.skip_button = QPushButton(i18nc(
            "@action:button", "Do Not Wait for the Pairs of Images"))
        self.skip_button.setAutoDefault(False)
        self.skip_button.setVisible(stop is not None)
        self.skip_button.clicked.connect(self._skip)
        layout.addWidget(self.skip_button, 0, Qt.AlignRight)

    @Slot()
    def _skip(self):
        self.skip_button.setEnabled(False)
        self._stop()

    def reject(self):
        """Do nothing: Escape and the close button do not stop the job."""


class RestoreDialog(QDialog):
    """Choose what is restored from a backup."""

    def __init__(self, backup, parent=None):
        """Build the dialog.

        Args:
            backup (backup.Backup): The backup.
            parent (QWidget | None): The parent window.
        """
        super().__init__(parent)
        self.setWindowTitle(i18nc("@title:window", "Restore Backup"))
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(i18nc(
            "@info %1 is a date", "Backup of %1.", backup.created)))
        group = QGroupBox(i18nc("@title:group", "Restore"))
        group_layout = QVBoxLayout(group)
        self.part_checks = {}
        counts = {NAMES_PART: names_count(backup), **userdata.parts_of(backup)}
        for part in (NAMES_PART, *userdata.PARTS):
            if part not in counts:
                continue
            check = QCheckBox(i18nc(
                "@option:check %1 is a kind of data, %2 how many there are",
                "%1 (%2)", part_title(part), counts[part]))
            check.setChecked(part != PLUGINS_PART)
            check.toggled.connect(self._update_button)
            group_layout.addWidget(check)
            self.part_checks[part] = check
            if part == PLUGINS_PART:
                warning = QLabel(i18nc(
                    "@info", "They are programs: restore them only if you know where the "
                    "backup comes from."))
                warning.setWordWrap(True)
                # Below the text of the check box.
                warning.setIndent(self.style().pixelMetric(
                    QStyle.PM_IndicatorWidth) + self.style().pixelMetric(
                    QStyle.PM_CheckBoxLabelSpacing))
                group_layout.addWidget(warning)
        layout.addWidget(group)
        self.remove_check = QCheckBox(i18nc(
            "@option:check", "Remove what the backup does not have"))
        self.remove_check.setToolTip(i18nc(
            "@info:tooltip", "Leave everything as it was when the backup was made. Otherwise, "
            "what was added later is kept."))
        layout.addWidget(self.remove_check)
        note = QLabel(i18nc(
            "@info", "What the backup has replaces what there is now. Before that, another "
            "backup of what there is now is made. Close the other Bagheera applications "
            "first: when they close, they replace the settings and the history."))
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.restore_button = buttons.addButton(
            i18nc("@action:button", "Restore"), QDialogButtonBox.AcceptRole)
        self.restore_button.setIcon(QIcon.fromTheme("document-revert"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @Slot()
    def _update_button(self, *_args):
        self.restore_button.setEnabled(bool(self.parts()))

    def parts(self):
        """Return the parts chosen."""
        return {part for part, check in self.part_checks.items()
                if check.isChecked()}

    def remove_others(self):
        """Return whether to remove what the backup does not have."""
        return self.remove_check.isChecked()


class ReportDialog(QDialog):
    """The log of a restoration, which can be saved."""

    def __init__(self, report, backup, previous="", log="", parent=None):
        """Build the dialog.

        Args:
            report (backup.Report): What was done.
            backup (backup.Backup): What was restored.
            previous (str): The backup made before.
            log (str): The file where the log is already.
            parent (QWidget | None): The parent window.
        """
        super().__init__(parent)
        self.setWindowTitle(i18nc("@title:window", "Backup Restored"))
        self.resize(860, 560)
        self._report = report
        self._backup = backup
        self._previous = previous
        layout = QVBoxLayout(self)
        self.problems_check = QCheckBox(i18nc(
            "@option:check", "Only what was not restored or has some problem"))
        self.problems_check.setChecked(
            bool(report.incomplete() or report.unmatched()))
        self.text_edit = QPlainTextEdit()
        self.text_edit.setReadOnly(True)
        self.text_edit.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.text_edit.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        layout.addWidget(self.text_edit, 1)
        layout.addWidget(self.problems_check)
        if log:
            label = QLabel(i18nc("@info %1 is a file", "The whole log is in %1", log))
            label.setWordWrap(True)
            layout.addWidget(label)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        self.save_button = QPushButton(QIcon.fromTheme("document-save-as"), i18nc(
            "@action:button", "Save Log…"))
        self.save_button.setAutoDefault(False)
        buttons.addButton(self.save_button, QDialogButtonBox.ActionRole)
        buttons.rejected.connect(self.reject)
        self.save_button.clicked.connect(self.save_log)
        self.problems_check.toggled.connect(self._show_text)
        layout.addWidget(buttons)
        self._show_text()

    @Slot()
    def _show_text(self, *_args):
        self.text_edit.setPlainText(report_text(
            self._report, self._backup, self._previous,
            self.problems_check.isChecked()))

    @Slot()
    def save_log(self):
        """Write the whole log to a file chosen by the user."""
        path, _filter = QFileDialog.getSaveFileName(
            self, i18nc("@title:window", "Save Log"),
            os.path.expanduser("~/bagheera-restore.log"))
        if not path:
            return
        try:
            with replace_file(path) as file:
                file.write(report_text(self._report, self._backup, self._previous))
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, i18nc("@title:window", "Save Log"), str(error))
