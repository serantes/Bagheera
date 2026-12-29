"""
Main application module for the Bagheera Search GUI.
Provides the primary window and search logic integration.
"""
import calendar
import csv
import json
import logging
import os
import shutil
import sys
from datetime import datetime

from PySide6.QtCore import (
    QDeadlineTimer, QDir, QEvent, QMimeDatabase, QObject, QProcess, QRunnable, QSize,
    QThread, QThreadPool, QTimer, Qt, QUrl, Signal, Slot
)
from PySide6.QtGui import (
    QDesktopServices, QIcon, QImage, QKeySequence, QPixmap, QShortcut
)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QCompleter, QFileDialog,
    QFileSystemModel, QFormLayout, QFrame, QGroupBox, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QTableWidget, QTableWidgetItem,
    QStyledItemDelegate, QStyle, QStyleOptionViewItem, QToolButton,
    QVBoxLayout, QWidget, QCheckBox
)

from bagheerainfo.core.files import replace_file
from bagheerainfo.core.paths import config_dir
from bagheerainfo.core.tagrenames import note_tag_rename, unknown_tag_renames
from bagheerainfo.gui.help import (
    SEARCH, help_shortcut, menu_button, show_about, show_manual)
from bagheerainfo.gui.querycompleter import QueryCompleter
from bagheerainfo.gui.querycompletion import HAVING

from .i18n import current_language, i18nc
from .thumbnails import load_thumbnail

try:
    from bagheerasearch.core.app import (
        Subquery, condition_warnings, date_problem, nothing_found_warnings,
        parse_query_clauses)
    from bagheerasearch.core.savedsearches import (
        SearchRenamer, rename_tag_in_settings)
    from bagheerasearch.core.search_lib.search import BagheeraSearcher
    from bagheerasearch.tools.alias_tools import load_alias_index
    from bagheerasearch.tools.entity_tools import entity_loaders
    HAVE_SEARCH_LIB = True
except ImportError:
    HAVE_SEARCH_LIB = False

try:
    from bagheerasearch.tools.baloo_tools.baloo_tools import BalooTools
    from .fileinfo import BalooInfoDialog
    HAVE_BALOO_TOOLS = True
except ImportError:
    HAVE_BALOO_TOOLS = False

logger = logging.getLogger(__name__)

# --- CONFIGURATION ---
PROG_NAME = "Bagheera Search"
PROG_ID = "bagheeragui"
PROG_VERSION = "2.2.0-beta1"
PROG_BY = "Ignacio Serantes"
PROG_DATE = "2026-12-30"
CONFIG_FILE = f"{PROG_ID}rc"
CONFIG_DIR = config_dir()
CONFIG_PATH = os.path.join(CONFIG_DIR, CONFIG_FILE)


# Searches that did not stop in time when the window was closed: destroying a
# running QThread aborts the process (see leave_application).
_unfinished_workers = set()


def leave_application(status):
    """End the process, without waiting for a search stuck in slow storage."""
    if any(worker.isRunning() for worker in _unfinished_workers):
        logger.warning("A search was still running: leaving without it")
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(status)
    sys.exit(status)


_HISTORIES = ("query_history", "directory_history", "having_history",
              "subquery_history", "subquery_having_history")
# The type of the values of the last state (see _save_current_state).
_STATE_TYPES = {
    "query": str, "directory": str, "type": str, "sort": str, "limit": int,
    "offset": int, "year": str, "month_index": int, "day_index": int,
    "having": str, "subquery": str, "subquery_having": str,
    "subquery_active": bool, "subquery_operator": str,
    "extra_subqueries": list, "hide_icons": bool,
}


def _is_valid_value(value, kind):
    """Whether a setting has a type; the numbers go to Qt, which only takes
    those of 32 bits."""
    if type(value) is not kind:
        return False
    return kind is not int or 0 <= value < 2**31


def _valid_config(config):
    """Return the settings without the values that would keep the window from
    opening: the file may be damaged or edited by hand."""
    if not isinstance(config, dict):
        return {}
    config = dict(config)
    for key in _HISTORIES:
        if key in config:
            entries = config[key] if isinstance(config[key], list) else []
            config[key] = [entry for entry in entries if isinstance(entry, str)]
    if "last_state" in config:
        state = config["last_state"]
        state = {key: value for key, value in state.items()
                 if _is_valid_value(value, _STATE_TYPES.get(key, type(value)))
                 } if isinstance(state, dict) else {}
        if "extra_subqueries" in state:
            state["extra_subqueries"] = [
                row for row in state["extra_subqueries"]
                if isinstance(row, dict)
                and all(isinstance(value, str) for value in row.values())]
        config["last_state"] = state
    return config


def load_app_config():
    """Return the settings of the application, read from the JSON file.

    What is not valid is left out. The next save would lose it, so the file is
    copied first, with ".damaged" after its name.
    """
    try:
        with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
            stored = json.load(f)
    except FileNotFoundError:
        return {}
    except OSError:
        logger.warning("Could not read %s", CONFIG_PATH, exc_info=True)
        return {}
    except ValueError:  # Not JSON, or not UTF-8.
        stored = None
    config = _valid_config(stored)
    if config != stored:
        copy = f"{CONFIG_PATH}.damaged"
        logger.warning("Some settings of %s are not valid; it is kept as %s",
                       CONFIG_PATH, copy)
        try:
            shutil.copyfile(CONFIG_PATH, copy)
        except OSError:
            logger.warning("Could not write %s", copy, exc_info=True)
    return config


def save_app_config(config):
    """Saves the main application configuration to the JSON file."""
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with replace_file(CONFIG_PATH) as f:
            json.dump(config, f, indent=4)
    except Exception as e:
        print(f"CRITICAL: Failed to save configuration to {CONFIG_PATH}: {e}")


def file_type_label(file_type):
    """Return the translated name of a Baloo file type such as "Image"."""
    labels = {
        "Image": i18nc("@item file type", "Image"),
        "Audio": i18nc("@item file type", "Audio"),
        "Video": i18nc("@item file type", "Video"),
        "Document": i18nc("@item file type", "Document"),
        "Folder": i18nc("@item file type", "Folder"),
        "Text": i18nc("@item file type", "Text"),
        "Archive": i18nc("@item file type", "Archive"),
        "Spreadsheet": i18nc("@item file type", "Spreadsheet"),
        "Presentation": i18nc("@item file type", "Presentation"),
        "Unknown": i18nc("@item file type", "Unknown"),
    }
    return labels.get(file_type, file_type)


# The options of the command line (see bagheerasearch.core.app.run_command),
# with those removed from it. Not "-0", which may be a number.
_COMMAND_OPTIONS = frozenset((
    "-d", "--directory", "-h", "--help", "--help-query", "-i", "--id",
    "-k", "--konsole", "-l", "--limit", "--no-aliases", "--null",
    "-o", "--offset", "-s", "--sort", "-t", "--type", "-v", "--verbose",
    "--version", "--year", "--month", "--day",
    "--having", "--subquery", "--subquery-having"))


def type_icon_name(mime_db, path, known):
    """Return the name of the icon of the type of a file, by its name only.

    Looking for the type took most of the time of showing the results. The
    extension is enough for the images, the sounds and the videos, which are
    the long lists; that of other files may not be ("CMakeLists.txt",
    "photos.tar.gz").

    Args:
        mime_db (QMimeDatabase): The file types.
        path (str): The file.
        known (dict): The icons by extension, where the new ones are added.
    """
    extension = path.rpartition("/")[2].rpartition(".")
    extension = extension[2] if extension[1] else None
    icon_name = known.get(extension)
    if icon_name is None:
        mime_type = mime_db.mimeTypeForFile(
            path, QMimeDatabase.MatchMode.MatchExtension)
        icon_name = mime_type.iconName()
        if extension and mime_type.name().startswith(("image/", "audio/", "video/")):
            known[extension] = icon_name
    return icon_name


def find_query_option(query):
    """Find an option of the command line outside quoted query text.

    Other words that start with a hyphen are left alone: the negative numbers
    ("photoGpsLongitude < -8") and texts such as "Simon - Garfunkel".
    """
    quote = None
    i = 0
    while i < len(query):
        char = query[i]
        if char == "\\" and i + 1 < len(query):
            i += 2
            continue
        if quote:
            if char == quote:
                quote = None
        elif char == '"' or (char == "'" and
                             (i == 0 or query[i - 1].isspace() or query[i - 1] in "=!:<>")):
            quote = char
        elif char == "-" and (i == 0 or query[i - 1].isspace()):
            word = query[i:].split(maxsplit=1)[0]
            if word.split("=", 1)[0] in _COMMAND_OPTIONS:
                return word
        i += 1
    return None


def clear_value_icon():
    return QIcon.fromTheme(
        "edit-clear", QApplication.style().standardIcon(QStyle.SP_DialogResetButton))


def clear_value_button(action):
    button = QToolButton()
    button.setIcon(clear_value_icon())
    button.setToolTip(i18nc("@info:tooltip", "Clear value"))
    button.setAccessibleName(i18nc("@label", "Clear value"))
    button.clicked.connect(action)
    return button


def add_inline_clear_button(line_edit):
    action = line_edit.addAction(clear_value_icon(), QLineEdit.TrailingPosition)
    action.setText(i18nc("@label", "Clear value"))
    action.setToolTip(i18nc("@info:tooltip", "Clear value"))
    action.triggered.connect(line_edit.clear)


def history_clear_icon():
    fallback = QIcon.fromTheme(
        "edit-clear", QApplication.style().standardIcon(QStyle.SP_DialogResetButton))
    return QIcon.fromTheme("edit-clear-history", fallback)


def clearable_list(combo):
    layout = QHBoxLayout()
    layout.addWidget(combo, 1)
    button = clear_value_button(lambda: combo.setCurrentIndex(0))
    button.setEnabled(combo.isEnabled())
    layout.addWidget(button)
    combo.clear_value_button = button
    return layout


class PathItemDelegate(QStyledItemDelegate):
    @staticmethod
    def displayed_path(path, metrics, width):
        if metrics.horizontalAdvance(path) <= width:
            return path
        separator = path.rstrip(os.sep).rfind(os.sep)
        if separator > 0:
            suffix = path[separator:]
            if metrics.horizontalAdvance(path[:1] + "…" + suffix) <= width:
                low, high = 1, separator
                while low < high:
                    mid = (low + high + 1) // 2
                    if metrics.horizontalAdvance(path[:mid] + "…" + suffix) <= width:
                        low = mid
                    else:
                        high = mid - 1
                return path[:low] + "…" + suffix
            if metrics.horizontalAdvance("…" + suffix) <= width:
                return "…" + suffix
        return metrics.elidedText(path, Qt.ElideMiddle, max(0, width))

    def paint(self, painter, option, index):
        styled_option = QStyleOptionViewItem(option)
        self.initStyleOption(styled_option, index)
        widget = styled_option.widget
        style = widget.style() if widget else QApplication.style()
        text_rect = style.subElementRect(QStyle.SE_ItemViewItemText, styled_option, widget)
        styled_option.text = self.displayed_path(
            styled_option.text, styled_option.fontMetrics, text_rect.width())
        styled_option.textElideMode = Qt.ElideNone
        style.drawControl(QStyle.CE_ItemViewItem, styled_option, painter, widget)


class SearchWorker(QThread):
    """
    Worker thread to handle the search process without blocking the GUI.
    """
    results_found = Signal(list)
    # Texts that explain the results; after results_found.
    warnings_found = Signal(list)
    search_failed = Signal(str)
    # Not named `finished`, which would shadow QThread.finished.
    search_done = Signal()

    def __init__(self, query, main_opts, other_opts):
        super().__init__()
        self._cancelled = False
        self.query = query
        self.main_opts = main_opts
        self.other_opts = other_opts

    def run(self):
        """
        Executes the search using the BagheeraSearcher library and
        emits the results.
        """
        if not HAVE_SEARCH_LIB:
            return
        try:
            # Tags and people are found by any of their names (see
            # alias_tools and entity_tools).
            warnings = condition_warnings(self.query, self.other_opts)
            alias_index = load_alias_index()
            entity_index, entity_catalog = entity_loaders(alias_index)
            searcher = BagheeraSearcher(
                alias_index=alias_index, entity_index=entity_index,
                entity_catalog=entity_catalog)
            results = []
            # The search stops at its next query or file once cancelled: a
            # search with HAVING or SUBQUERY reads many before the first
            # result. A copy: the window keeps other_opts for the pages.
            options = dict(self.other_opts, cancelled=lambda: self._cancelled)
            for result in searcher.search(self.query, self.main_opts, options):
                if self._cancelled:
                    return
                results.append(result)

            # The type of each result, when the search did not give it.
            # The thumbnails are not decoded here: the window loads those
            # of the rows on screen once the results are shown.
            bt = BalooTools() if HAVE_BALOO_TOOLS else None
            for item in results if bt else ():
                if self._cancelled:
                    return
                item_type = item.get("type")
                if "id" in item and (not item_type or item_type == "Unknown"):
                    try:
                        doc_id = int(item["id"], 16)
                        info = bt.get_mime_type(doc_id)
                        item["type"] = info.get("type", "Unknown")
                    except (ValueError, TypeError):
                        pass

            if not results:
                warnings += nothing_found_warnings(self.main_opts)
            if not self._cancelled:
                self.results_found.emit(results)
                if warnings:
                    self.warnings_found.emit(warnings)
        except Exception as e:
            if not self._cancelled:
                self.search_failed.emit(str(e))
        finally:
            self.search_done.emit()

    def cancel(self):
        """Requests a cooperative stop; results are then discarded."""
        self._cancelled = True

    @property
    def cancelled(self):
        """Whether the search was cancelled."""
        return self._cancelled


class ThumbnailSignals(QObject):
    """Signals of ThumbnailLoader.

    Signals:
        loaded(int, str, QImage): Search the result belongs to, its path,
            and its thumbnail: a null image when it has none.
    """
    loaded = Signal(int, str, QImage)


class ThumbnailLoader(QRunnable):
    """Read the thumbnail of a result, at the size of the table icons, or
    make it if it is an image (see thumbnails.py)."""

    def __init__(self, generation, path, size, running):
        """Prepare the decoding.

        Args:
            generation: Number of the search the result belongs to.
            path: File of the result.
            size: Size of the icons of the table.
            running: Set shared with the window, where the decoding adds
                (generation, path) when it starts.
        """
        super().__init__()
        self.generation = generation
        self.path = path
        self.size = size
        self.running = running
        self.signals = ThumbnailSignals()

    def run(self):
        self.running.add((self.generation, self.path))
        image = QImage()
        try:
            image = load_thumbnail(self.path, self.size)
        except Exception:
            logger.exception("Could not read the thumbnail of %s", self.path)
        self.signals.loaded.emit(self.generation, self.path, image)


class SubqueryRow(QWidget):
    def __init__(self, window, removable):
        super().__init__()
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        if removable:
            separator = QFrame()
            separator.setFrameShape(QFrame.HLine)
            form.addRow(separator)

        self.operator_combo = QComboBox()
        for operator in ("AND", "AND NOT", "OR", "OR NOT", "OR EXCLUSIVE"):
            self.operator_combo.addItem(operator, operator)
        self.operator_combo.setToolTip(i18nc(
            "@info:tooltip",
            "Combines this subquery with the preceding subqueries. For the first subquery, AND and OR are ignored, but NOT "
            "is applied."))
        operator_layout = QHBoxLayout()
        operator_layout.addLayout(clearable_list(self.operator_combo))
        if removable:
            self.remove_button = QPushButton("-")
            self.remove_button.setFixedWidth(30)
            self.remove_button.setToolTip(i18nc("@info:tooltip", "Remove subquery"))
            self.remove_button.setAccessibleName(i18nc("@label", "Remove subquery"))
            self.remove_button.clicked.connect(lambda: window._remove_subquery_row(self))
            operator_layout.addWidget(self.remove_button)
        form.addRow(i18nc("@label", "Operator:"), operator_layout)

        self.query_input = QComboBox()
        self.query_input.setEditable(True)
        self.query_input.lineEdit().setClearButtonEnabled(True)
        self.query_input.setInsertPolicy(QComboBox.NoInsert)
        self.query_input.addItems(window.config.get("subquery_history", []))
        self.query_input.lineEdit().setPlaceholderText(
            i18nc("@info:placeholder", "Internal query for files in folders"))
        query_layout = QHBoxLayout()
        query_layout.addWidget(self.query_input, 1)
        clear_query = QPushButton()
        clear_query.setIcon(history_clear_icon())
        clear_query.setFixedWidth(30)
        clear_query.setToolTip(i18nc("@info:tooltip", "Clear History"))
        clear_query.clicked.connect(
            lambda: window._clear_combo_history(self.query_input, "subquery_history"))
        query_layout.addWidget(clear_query)
        form.addRow(i18nc("@label", "Subquery:"), query_layout)

        self.having_input = QComboBox()
        self.having_input.setEditable(True)
        add_inline_clear_button(self.having_input.lineEdit())
        self.having_input.setInsertPolicy(QComboBox.NoInsert)
        self.having_input.addItems(window.config.get("subquery_having_history", []))
        self.having_input.lineEdit().setPlaceholderText(i18nc("@info:placeholder", "e.g.: width > height"))
        having_layout = QHBoxLayout()
        help_button = QPushButton()
        help_icon = QIcon.fromTheme("help-about")
        if help_icon.isNull():
            help_button.setText("?")
        else:
            help_button.setIcon(help_icon)
        help_button.setFixedWidth(30)
        help_button.setToolTip(i18nc("@info:tooltip", "Syntax Help"))
        help_button.setFocusPolicy(Qt.NoFocus)
        help_button.clicked.connect(window._show_syntax_help)
        having_layout.addWidget(help_button)
        having_layout.addWidget(self.having_input, 1)
        clear_having = QPushButton()
        clear_having.setIcon(history_clear_icon())
        clear_having.setFixedWidth(30)
        clear_having.setToolTip(i18nc("@info:tooltip", "Clear History"))
        clear_having.clicked.connect(
            lambda: window._clear_combo_history(self.having_input, "subquery_having_history"))
        having_layout.addWidget(clear_having)
        form.addRow(i18nc("@label", "Having:"), having_layout)

        self.query_completer = QueryCompleter(self.query_input)
        self.having_completer = QueryCompleter(self.having_input, HAVING)

        self.operator_combo.currentIndexChanged.connect(window._reset_offset_on_query_change)
        for combo in (self.query_input, self.having_input):
            combo.lineEdit().textChanged.connect(window._reset_offset_on_query_change)
            combo.lineEdit().returnPressed.connect(window._enter_timer.start)


class BagheeraSearchWindow(QMainWindow):
    """
    Main window class for the Bagheera Search application.
    Manages widgets, layouts, and search orchestration.´
    """
    def __init__(self):
        super().__init__()
        self.worker = None
        self._cancelled_workers = set()
        # Thumbnails of the results, decoded for the rows on screen.
        self._thumb_pool = QThreadPool(self)
        self._thumb_pool.setMaxThreadCount(
            max(1, min(4, QThread.idealThreadCount())))
        self._thumb_generation = 0
        self._thumb_items = {}  # Path -> item of the icon column.
        self._thumb_loaded = set()
        self._thumb_running = set()  # (generation, path), see ThumbnailLoader.
        self._thumb_timer = QTimer(self)
        self._thumb_timer.setSingleShot(True)
        self._thumb_timer.setInterval(30)
        self._thumb_timer.timeout.connect(self._load_visible_thumbnails)
        # Enter in the filters searches once the key has been attended: the
        # combo box gives it twice to its field, and the completer of the
        # folders writes the one chosen afterwards.
        self._enter_timer = QTimer(self)
        self._enter_timer.setSingleShot(True)
        self._enter_timer.setInterval(0)
        self._enter_timer.timeout.connect(self.perform_search)
        # Whether the fields are still those of the last search, which is the
        # one whose pages the arrows show.
        self._fields_searched = False
        self._page_shown = False  # Whether its results are on the table.
        # Its offset: the field may change before the results arrive.
        self._searched_offset = 0
        self.config = load_app_config()
        self.setWindowTitle(f"{PROG_NAME} v{PROG_VERSION}")
        self.resize(1000, 700)
        self._setup_ui()
        table = self.results_table
        table.verticalScrollBar().valueChanged.connect(self._schedule_thumbnails)
        table.verticalScrollBar().rangeChanged.connect(self._schedule_thumbnails)
        table.horizontalHeader().sortIndicatorChanged.connect(
            self._schedule_thumbnails)
        table.viewport().installEventFilter(self)
        self._restore_state()
        QApplication.instance().applicationStateChanged.connect(
            self._on_application_state_changed)

    def _setup_ui(self):
        """Initializes and arranges the UI components."""
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        help_icon = QIcon.fromTheme("help-about")

        # --- TOP SEARCH BAR ---
        search_bar_layout = QHBoxLayout()
        self.query_input = QComboBox()
        self.query_input.setEditable(True)
        self.query_input.lineEdit().setClearButtonEnabled(True)
        self.query_input.setInsertPolicy(QComboBox.NoInsert)
        self.query_input.addItems(self.config.get("query_history", []))
        self.query_input.lineEdit().setPlaceholderText(i18nc(
            "@info:placeholder",
            "Search... e.g. album HAVING rating=5 SUBQUERY cat"))
        self.query_input.lineEdit().returnPressed.connect(
            self.perform_search
        )
        # self.query_input.lineEdit().textChanged.connect(
        #     self.perform_search
        # )

        self.query_completer = QueryCompleter(self.query_input, clauses=True)

        self.btn_clear_query_history = QPushButton()
        self.btn_clear_query_history.setIcon(history_clear_icon())
        self.btn_clear_query_history.setToolTip(i18nc("@info:tooltip", "Clear History"))
        self.btn_clear_query_history.setFixedWidth(30)
        self.btn_clear_query_history.clicked.connect(
            lambda: self._clear_combo_history(
                self.query_input, "query_history")
        )

        self.btn_help_query = QPushButton()
        if help_icon.isNull():
            self.btn_help_query.setText("?")
        else:
            self.btn_help_query.setIcon(help_icon)
        self.btn_help_query.setFixedWidth(30)
        self.btn_help_query.setToolTip(i18nc("@info:tooltip", "Syntax Help"))
        self.btn_help_query.setFocusPolicy(Qt.NoFocus)
        self.btn_help_query.clicked.connect(self._show_query_help)

        self.btn_search = QPushButton(i18nc("@action:button", "Search"))
        self.btn_search.setIcon(QIcon.fromTheme("system-search"))
        self.btn_search.clicked.connect(self.perform_search)

        self.btn_cancel = QPushButton(i18nc("@action:button", "Cancel"))
        self.btn_cancel.setIcon(QIcon.fromTheme("process-stop"))
        self.btn_cancel.clicked.connect(self.cancel_search)
        self.btn_cancel.setVisible(False)

        self.btn_clear = QPushButton(i18nc("@action:button", "Clear"))
        self.btn_clear.setIcon(QIcon.fromTheme("edit-clear"))
        self.btn_clear.clicked.connect(self._clear_filters)

        self.btn_menu = self._create_main_menu_button()

        search_bar_layout.addWidget(self.btn_help_query)
        search_bar_layout.addWidget(self.query_input, 1)
        search_bar_layout.addWidget(self.btn_clear_query_history)
        search_bar_layout.addWidget(self.btn_search)
        search_bar_layout.addWidget(self.btn_cancel)
        search_bar_layout.addWidget(self.btn_clear)
        search_bar_layout.addWidget(self.btn_menu)
        main_layout.addLayout(search_bar_layout)

        # --- FILTERS PANEL ---
        filters_container = QHBoxLayout()

        # Group 1: Location and Type
        basic_group = QGroupBox(i18nc("@title:group", "Basic Filters"))
        basic_form = QFormLayout(basic_group)

        self.dir_input = QComboBox()
        self.dir_input.setEditable(True)
        self.dir_input.lineEdit().setClearButtonEnabled(True)
        self.dir_input.setInsertPolicy(QComboBox.NoInsert)
        self.dir_input.addItems(self.config.get("directory_history", []))
        self.dir_input.setMinimumWidth(180)

        # Local path autocompletion
        dir_completer = QCompleter(self)
        dir_fs_model = QFileSystemModel(dir_completer)
        dir_fs_model.setRootPath(QDir.rootPath())
        dir_fs_model.setFilter(QDir.Dirs | QDir.Drives | QDir.NoDotAndDotDot)
        dir_completer.setModel(dir_fs_model)
        self.dir_input.setCompleter(dir_completer)

        self.btn_clear_dir_history = QPushButton()
        self.btn_clear_dir_history.setIcon(history_clear_icon())
        self.btn_clear_dir_history.setToolTip(i18nc("@info:tooltip", "Clear History"))
        self.btn_clear_dir_history.setFixedWidth(30)
        self.btn_clear_dir_history.clicked.connect(
            lambda: self._clear_combo_history(self.dir_input, "directory_history")
        )

        self.btn_browse = QPushButton("...")
        self.btn_browse.setFixedWidth(30)
        self.btn_browse.clicked.connect(self._browse_directory)
        dir_layout = QHBoxLayout()
        dir_layout.addWidget(QLabel(i18nc("@label", "Directory:")))
        dir_layout.addWidget(self.dir_input, 1)
        dir_layout.addWidget(self.btn_clear_dir_history)
        dir_layout.addWidget(self.btn_browse)
        main_layout.addLayout(dir_layout)

        self.type_combo = QComboBox()
        types = [
            (i18nc("@item:inlistbox", "Any"), "any"),
            (i18nc("@item:inlistbox", "Image"), "image"),
            (i18nc("@item:inlistbox", "Folder"), "folder"),
            (i18nc("@item:inlistbox", "Audio"), "audio"),
            (i18nc("@item:inlistbox", "Video"), "video"),
            (i18nc("@item:inlistbox", "Document"), "document"),
            (i18nc("@item:inlistbox", "Text"), "text"),
        ]
        for text, data in types:
            self.type_combo.addItem(text, data)

        self.sort_combo = QComboBox()
        sort_options = [
            (i18nc("@item:inlistbox", "Auto"), "auto"),
            (i18nc("@item:inlistbox", "None"), "none"),
            (i18nc("@item:inlistbox", "Modified"), "modified"),
            (i18nc("@item:inlistbox", "Filename"), "filename"),
            (i18nc("@item:inlistbox", "Size"), "size"),
        ]
        for text, data in sort_options:
            self.sort_combo.addItem(text, data)

        basic_form.addRow(i18nc("@label", "Type:"), clearable_list(self.type_combo))
        basic_form.addRow(i18nc("@label", "Order:"), clearable_list(self.sort_combo))
        filters_container.addWidget(basic_group)

        self.hide_icons_check = QCheckBox(i18nc("@option:check", "Hide Icons"))
        self.hide_icons_check.setToolTip(i18nc(
            "@info:tooltip",
            "Hiding icons skips thumbnail generation: the thumbnails of the rows on screen are read after "
            "the results are shown, and those missing are made."))
        self.hide_icons_check.setChecked(False)
        self.hide_icons_check.toggled.connect(self._toggle_icon_column_visibility)
        basic_form.addRow(self.hide_icons_check)

        # Group 2: Limits and Dates
        limit_group = QGroupBox(i18nc("@title:group", "Limits and Dates"))
        limit_form = QFormLayout(limit_group)

        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(0, 100000)
        self.limit_spin.setValue(100)
        self.limit_spin.valueChanged.connect(self._update_pagination_state)

        self.offset_spin = QSpinBox()
        self.offset_spin.setRange(0, 1000000)
        self.offset_spin.setValue(0)

        self.btn_prev_page = QPushButton()
        self.btn_prev_page.setIcon(QIcon.fromTheme(
            "go-previous", self.style().standardIcon(QStyle.SP_ArrowLeft)))
        self.btn_prev_page.setToolTip(i18nc("@info:tooltip", "Previous"))
        self.btn_prev_page.setAccessibleName(i18nc("@label", "Previous"))
        self.btn_prev_page.setFixedWidth(30)
        self.btn_prev_page.clicked.connect(self._go_to_previous_page)
        self.btn_prev_page.setEnabled(False)

        self.btn_next_page = QPushButton()
        self.btn_next_page.setIcon(QIcon.fromTheme(
            "go-next", self.style().standardIcon(QStyle.SP_ArrowRight)))
        self.btn_next_page.setToolTip(i18nc("@info:tooltip", "Next"))
        self.btn_next_page.setAccessibleName(i18nc("@label", "Next"))
        self.btn_next_page.setFixedWidth(30)
        self.btn_next_page.clicked.connect(self._go_to_next_page)
        self.btn_next_page.setEnabled(False)

        offset_layout = QHBoxLayout()
        offset_layout.addWidget(self.offset_spin)
        offset_layout.addWidget(self.btn_prev_page)
        offset_layout.addWidget(self.btn_next_page)

        self.year_combo = QComboBox()
        self.year_combo.setEditable(True)
        current_year = datetime.now().year
        years = [i18nc("@item:inlistbox", "Any")] + [str(y) for y in range(current_year, 1999, -1)]
        self.year_combo.addItems(years)
        self.year_combo.currentTextChanged.connect(self._update_date_visibility)
        # Habilitar autocompletado para el año
        self.year_combo.setCompleter(QCompleter(years, self.year_combo))

        self.month_combo = QComboBox()
        self.month_combo.addItems([i18nc("@item:inlistbox", "Any")] + [str(i) for i in range(1, 13)])
        self.month_combo.setEnabled(False)
        self.month_combo.currentIndexChanged.connect(self._update_date_visibility)

        self.day_combo = QComboBox()
        self.day_combo.addItems([i18nc("@item:inlistbox", "Any")] + [str(i) for i in range(1, 32)])
        self.day_combo.setEnabled(False)

        limit_form.addRow(i18nc("@label", "Max Results:"), self.limit_spin)
        limit_form.addRow(i18nc("@label", "Offset:"), offset_layout)
        limit_form.addRow(i18nc("@label", "Year:"), clearable_list(self.year_combo))
        limit_form.addRow(i18nc("@label", "Month:"), clearable_list(self.month_combo))
        limit_form.addRow(i18nc("@label", "Day:"), clearable_list(self.day_combo))

        # Group 3: Advanced (HAVING / SUBQUERY)
        adv_group = QGroupBox(i18nc("@title:group", "Advanced"))
        adv_form = QFormLayout(adv_group)

        h_layout = QHBoxLayout()
        self.having_input = QComboBox()
        self.having_input.setEditable(True)
        add_inline_clear_button(self.having_input.lineEdit())
        self.having_input.setInsertPolicy(QComboBox.NoInsert)
        self.having_input.addItems(self.config.get("having_history", []))
        self.having_input.lineEdit().setPlaceholderText(i18nc("@info:placeholder", "e.g.: width > height"))
        self.having_completer = QueryCompleter(self.having_input, HAVING)
        btn_clear_h = QPushButton()
        btn_clear_h.setIcon(history_clear_icon())
        btn_clear_h.setFixedWidth(30)
        btn_clear_h.setToolTip(i18nc("@info:tooltip", "Clear History"))
        btn_clear_h.clicked.connect(
            lambda: self._clear_combo_history(
                self.having_input, "having_history")
        )

        btn_help_h = QPushButton()
        if help_icon.isNull():
            btn_help_h.setText("?")
        else:
            btn_help_h.setIcon(help_icon)
        btn_help_h.setFixedWidth(30)
        btn_help_h.setToolTip(i18nc("@info:tooltip", "Syntax Help"))
        btn_help_h.setFocusPolicy(Qt.NoFocus)
        btn_help_h.clicked.connect(self._show_syntax_help)

        h_layout.addWidget(btn_help_h)
        h_layout.addWidget(self.having_input, 1)
        h_layout.addWidget(btn_clear_h)

        adv_form.addRow(i18nc("@label", "Having:"), h_layout)

        self.subquery_active_check = QCheckBox(i18nc("@option:check", "Activate Subquery"))

        # Visual Separator
        separator = QFrame()
        separator.setFrameShape(QFrame.HLine)
        separator.setFrameShadow(QFrame.Sunken)
        adv_form.addRow(separator)

        subquery_header = QHBoxLayout()
        subquery_header.addWidget(self.subquery_active_check)
        self.btn_add_subquery = QPushButton(i18nc("@action:button", "+ Add subquery"))
        self.btn_add_subquery.clicked.connect(lambda: self._add_subquery_row())
        subquery_header.addWidget(self.btn_add_subquery)
        adv_form.addRow(subquery_header)

        self.subquery_scroll = QScrollArea()
        self.subquery_scroll.setWidgetResizable(True)
        self.subquery_scroll.setFrameShape(QFrame.NoFrame)
        self.subquery_scroll.setMinimumHeight(115)
        self.subquery_scroll.setMaximumHeight(155)
        subquery_container = QWidget()
        self.subquery_rows_layout = QVBoxLayout(subquery_container)
        self.subquery_rows_layout.setContentsMargins(0, 0, 0, 0)
        self.subquery_rows_layout.setSpacing(12)
        self.subquery_scroll.setWidget(subquery_container)
        self.subquery_rows = []
        first_row = self._add_subquery_row(refresh=False)
        self.subquery_input = first_row.query_input
        self.subquery_having_input = first_row.having_input
        self.subquery_operator_combo = first_row.operator_combo
        self.subquery_active_check.toggled.connect(self._toggle_subquery_fields)
        self._toggle_subquery_fields(False)
        adv_form.addRow(self.subquery_scroll)
        filters_container.addWidget(adv_group)
        filters_container.addWidget(limit_group)
        filters_container.setStretch(1, 1)
        # Only the results grow with the window: the row of filters keeps
        # its height, which the subquery area made grow up to its maximum.
        self.subquery_scroll.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)

        main_layout.addLayout(filters_container)

        # --- RESULTS TABLE ---
        self.results_table = QTableWidget(0, 3)
        self.results_table.setHorizontalHeaderLabels(
            [i18nc("@title:column", "Icon"), i18nc("@title:column", "Path"), i18nc("@title:column", "Type")]
        )
        self.results_table.setIconSize(QSize(24, 24))
        self.results_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeToContents
        )
        self.results_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.Stretch
        )
        self.results_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeToContents
        )
        self.results_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.results_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.results_table.setSortingEnabled(True)
        self.results_table.setWordWrap(False)
        self.results_table.setTextElideMode(Qt.ElideMiddle)
        self.results_table.setItemDelegateForColumn(1, PathItemDelegate(self.results_table))
        self.results_table.setContextMenuPolicy(
            Qt.CustomContextMenu
        )
        self.results_table.customContextMenuRequested.connect(
            self._show_context_menu
        )
        self.results_table.doubleClicked.connect(self._open_result)
        main_layout.addWidget(self.results_table, 1)

        # --- PROGRESS BAR ---
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setVisible(False)
        main_layout.addWidget(self.progress_bar)

        # --- STATUS ---
        self.status_label = QLabel(i18nc("@info:status", "Ready"))
        self.status_label.setFrameStyle(QFrame.StyledPanel | QFrame.Sunken)
        # A long warning does not make the window wider.
        self.status_label.setWordWrap(True)
        main_layout.addWidget(self.status_label)

        if not HAVE_SEARCH_LIB:
            self.status_label.setText(i18nc("@info:status", "Library Error"))
            self.btn_search.setEnabled(False)

        # --- SHORTCUTS ---
        self.search_shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        self.search_shortcut.activated.connect(self.query_input.setFocus)

        self.first_page_shortcut = QShortcut(QKeySequence("Ctrl+Home"), self)
        self.first_page_shortcut.activated.connect(self._go_to_first_page)
        self.query_input.lineEdit().textChanged.connect(self._reset_offset_on_query_change)
        self.having_input.lineEdit().textChanged.connect(self._reset_offset_on_query_change)
        self.dir_input.lineEdit().textChanged.connect(self._reset_offset_on_query_change)
        self.year_combo.currentTextChanged.connect(self._reset_offset_on_query_change)
        for combo in (self.having_input, self.dir_input, self.year_combo):
            combo.lineEdit().returnPressed.connect(self._enter_timer.start)
        for combo in (self.type_combo, self.month_combo, self.day_combo):
            combo.currentIndexChanged.connect(self._reset_offset_on_query_change)
        self.sort_combo.currentIndexChanged.connect(self._on_order_changed)
        self.subquery_active_check.toggled.connect(self._reset_offset_on_query_change)

    def _update_combo_items(self, combo, key, placeholder=None):
        """Helper to populate comboboxes with history and set up basic props."""
        combo.setEditable(True)
        combo.setInsertPolicy(QComboBox.NoInsert)
        combo.addItems(self.config.get(key, []))
        if placeholder:
            combo.lineEdit().setPlaceholderText(placeholder)

    def closeEvent(self, event):
        """Save current field values to configuration before closing."""
        self._enter_timer.stop()
        self._save_current_state()
        # Those of the searches canceled before may be running too.
        workers = [worker for worker in (self.worker, *self._cancelled_workers)
                   if worker is not None and worker.isRunning()]
        for worker in workers:
            worker.cancel()
        deadline = QDeadlineTimer(5000)
        for worker in workers:
            if not worker.wait(deadline):
                _unfinished_workers.add(worker)
        self._reset_thumbnails()
        self._thumb_pool.waitForDone(2000)
        super().closeEvent(event)

    def eventFilter(self, watched, event):
        """Load the thumbnails of the rows a larger table shows."""
        # Only the viewport of the results table is watched.
        if event.type() == QEvent.Resize:
            self._schedule_thumbnails()
        return super().eventFilter(watched, event)

    def _browse_directory(self):
        """Opens a file dialog to select the search directory."""
        path = QFileDialog.getExistingDirectory(self, i18nc("@title:window", "Select Directory"))
        if path:
            self.dir_input.setEditText(path)

    def _open_result(self):
        """Opens the selected search result using the default system application."""
        row = self.results_table.currentRow()
        if row >= 0:
            path = self.results_table.item(row, 1).text()
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _create_main_menu_button(self):
        """Return the "…" button with the export, the help and the about."""
        menu = QMenu(self)
        self.export_action = menu.addAction(
            QIcon.fromTheme("document-export"), i18nc("@action:inmenu", "Export to CSV…"))
        self.export_action.triggered.connect(self._export_to_csv)
        self.export_action.setEnabled(False)
        menu.addSeparator()
        self.handbook_action = menu.addAction(
            QIcon.fromTheme("help-contents"), i18nc("@action:inmenu", "%1 Handbook", PROG_NAME))
        self.handbook_action.setShortcut(help_shortcut())
        self.handbook_action.triggered.connect(self.show_handbook)
        # The shortcut works with the menu closed too.
        self.addAction(self.handbook_action)
        about_action = menu.addAction(
            QIcon.fromTheme("help-about"), i18nc("@action:inmenu", "About %1", PROG_NAME))
        about_action.triggered.connect(self.show_about)

        return menu_button(menu)

    def show_handbook(self):
        """Show the manual of Bagheera Search in the current language."""
        show_manual(self, SEARCH, current_language(),
                    i18nc("@title:window", "%1 Handbook", PROG_NAME))

    def show_about(self):
        """Show the version and the purpose of Bagheera Search."""
        show_about(self, PROG_NAME, PROG_VERSION, i18nc(
            "@info", "A search tool for files indexed by Baloo with Bagheera names, aliases, "
            "and subqueries, part of the Bagheera Suite."))

    def _show_query_help(self):
        """Displays a message box with search query syntax examples."""
        QMessageBox.information(
            self, i18nc("@title:window", "Syntax Help"), i18nc(
                "@info",
                "Search and natural language examples:\n"
                "\n"
                "· vacations beach (search for both words)\n"
                "· \"my document.pdf\" (exact search)\n"
                "· type:Audio (filter by type)\n"
                "· filename:report (filename)\n"
                "\n"
                "Natural language patterns (in CAPS):\n"
                "· MODIFIED TODAY / YESTERDAY\n"
                "· MODIFIED THIS WEEK / MONTH / YEAR\n"
                "· MODIFIED LAST 5 DAYS / 2 MONTHS\n"
                "· MODIFIED 10 DAYS AGO\n"
                "\n"
                "Clauses (in CAPS):\n"
                "· album HAVING rating=5 SUBQUERY cat OR SUBQUERY dog\n"
                "· album SUBQUERY (all items in matching folders)\n"
                "Use the controls for directory, type, limit and other options. The advanced HAVING applies to the main "
                "query; activated subqueries follow the clauses in the search bar in displayed order.\n"
                "AND / AND NOT take precedence over OR EXCLUSIVE (XOR), then OR / OR NOT. The first subquery starts the "
                "result set; its NOT is respected.")
        )

    def _show_syntax_help(self):
        """Displays a message box with HAVING syntax examples."""
        QMessageBox.information(
            self,
            i18nc("@title:window", "Syntax Help"),
            i18nc(
                "@info",
                "Syntax examples for 'Having':\n"
                "\n"
                "· width > height\n"
                "· tags=\"\" (no tags)\n"
                "· tags!=\"\" (with tags)\n"
                "· NOT (tags=work)\n"
                "· changed >= \"2024-01-01\"\n"
                "· userComment:vacations\n"
                "\n"
                "Operators: =, ==, !=, :, !:, >, >=, <, <=")
        )

    def _populate_open_menu(self, menu, path):
        """Populates the Open menu with associated applications."""
        # Acción por defecto
        file_url = QUrl.fromLocalFile(path)

        # Opción para abrir con la aplicación predeterminada del sistema
        default_app_action = menu.addAction(i18nc("@action:inmenu", "Default Application"))
        default_app_action.triggered.connect(lambda: QDesktopServices.openUrl(file_url))

        # Submenú para "Abrir con..."
        open_with_menu = menu.addMenu(i18nc("@title:menu", "Open with..."))
        mime_db = QMimeDatabase()
        mime_type = mime_db.mimeTypeForFile(path)

        # Manual application selection
        choose_app_action = open_with_menu.addAction(i18nc("@action:inmenu", "Open with..."))
        choose_app_action.triggered.connect(
            lambda: self._open_with_dialog(path, mime_type)
        )

    def _open_with_dialog(self, path, mime_type):
        """Opens a file dialog to let the user choose an application."""
        app_path, unused_filter = QFileDialog.getOpenFileName(
            self, i18nc("@title:window", "Open with..."), "/usr/bin", "Applications (*)"
        )
        if app_path:
            started, _pid = QProcess.startDetached(app_path, [path])
            if not started:
                self._show_failure(i18nc(
                    "@info", "'%1' could not be started.", app_path))

    def _show_failure(self, text):
        """Tell the user that something asked for was not done."""
        QMessageBox.warning(self, PROG_NAME, text)

    def _populate_file_menu(self, menu, path):
        """Add to a menu what can be done with a file that exists."""
        # Open Submenu
        open_menu = menu.addMenu(i18nc("@title:menu", "Open"))
        self._populate_open_menu(open_menu, path)

        # 2. Open location
        open_loc_action = menu.addAction(i18nc("@action:inmenu", "Open location"))
        open_loc_action.triggered.connect(lambda: self._open_location(path))

        if HAVE_BALOO_TOOLS:
            info_action = menu.addAction(
                QIcon.fromTheme("documentinfo", QIcon.fromTheme("dialog-information")),
                i18nc("@action:inmenu", "Baloo Information…"))
            info_action.triggered.connect(lambda: self._show_baloo_info(path))

    def _show_context_menu(self, pos):
        """Displays a context menu for the selected result."""
        item = self.results_table.itemAt(pos)
        if not item:
            return

        row = item.row()
        path = self.results_table.item(row, 1).text()

        menu = QMenu(self)
        if os.path.exists(path):
            self._populate_file_menu(menu, path)
        else:
            # Deleted after the search, or in a drive that is not mounted.
            menu.addAction(i18nc("@info", "File not found")).setEnabled(False)
        menu.addSeparator()

        # Clipboard Submenu
        clipboard_menu = menu.addMenu(i18nc("@title:menu", "Clipboard"))
        cb = QApplication.clipboard()

        copy_path_action = clipboard_menu.addAction(i18nc("@action:inmenu", "Copy File Path"))
        copy_path_action.triggered.connect(lambda: cb.setText(path))

        copy_dir_action = clipboard_menu.addAction(i18nc("@action:inmenu", "Copy Directory Path"))
        copy_dir_action.triggered.connect(
            lambda: cb.setText(os.path.dirname(path)))

        copy_url_action = clipboard_menu.addAction(i18nc("@action:inmenu", "Copy File URL"))
        copy_url_action.triggered.connect(
            lambda: cb.setText(QUrl.fromLocalFile(path).toString()))

        menu.exec(self.results_table.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def _show_baloo_info(self, path):
        """Show what the Baloo index knows about a file, as balooshow -x."""
        dialog = BalooInfoDialog(path, self)
        dialog.show()
        return dialog

    def _open_location(self, path):
        """Open the location of the file or directory.

        If the path points to a file, open its parent directory in Dolphin
        with the '--select' flag to highlight it. Otherwise, open the folder
        using the default system file manager.
        """
        if os.path.isfile(path):
            # Use Dolphin directly to select the specified file
            started, _pid = QProcess.startDetached(
                'dolphin', ['--select', path])
            if started:
                return
        # Fallback for directories, general paths or other file managers
        folder = path if os.path.isdir(path) else os.path.dirname(path)
        if os.path.isdir(folder):
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def perform_search(self):
        """
        Validates inputs, constructs search options, and starts the SearchWorker.
        """
        if self.worker and self.worker.isRunning():
            return

        query_input = self.query_input.currentText()
        having_input = self.having_input.currentText().strip()
        active_subquery = self.subquery_active_check.isChecked()
        row_inputs = [
            (row, row.query_input.currentText().strip(), row.having_input.currentText().strip())
            for row in self.subquery_rows
        ] if active_subquery else []
        expressions = [query_input, having_input]
        for row, row_query, row_having in row_inputs:
            expressions.extend((row_query, row_having))
        for expression in expressions:
            option = find_query_option(expression)
            if option:
                QMessageBox.warning(
                    self, i18nc("@title:window", "Search"),
                    i18nc("@info", "Options must be selected using the controls: %1", option)
                )
                return

        try:
            query_text, having, subqueries = parse_query_clauses(query_input)
        except ValueError as error:
            QMessageBox.warning(self, i18nc("@title:window", "Search"), str(error))
            return
        if having_input:
            # Each one as a whole: "a OR b" and "c" is "(a OR b) AND (c)".
            having = f"({having}) AND ({having_input})" if having else having_input
        for row, row_query, row_having in row_inputs:
            subqueries.append(Subquery(
                row.operator_combo.currentData(), row_query, row_having or None))

        # main_opts: only include present values
        main_opts = {}
        dir_text = self.dir_input.currentText()
        if dir_text:
            main_opts["directory"] = dir_text

        if self.type_combo.currentData() != "any":
            main_opts["type"] = self.type_combo.currentData()

        if self.limit_spin.value() > 0:
            main_opts["limit"] = self.limit_spin.value()
        else:
            main_opts["limit"] = 9999999

        if self.offset_spin.value() > 0:
            main_opts["offset"] = self.offset_spin.value()
        else:
            main_opts["offset"] = 0

        if self.sort_combo.currentData() != "auto":
            main_opts["sort"] = self.sort_combo.currentData()

        year_str = self.year_combo.currentText()
        if year_str != i18nc("@item:inlistbox", "Any") and year_str.strip():
            # The first item of the lists is "Any".
            parts = [year_str.strip()]
            if self.month_combo.currentIndex() > 0:
                parts.append(self.month_combo.currentText())
                if self.day_combo.currentIndex() > 0:
                    parts.append(self.day_combo.currentText())
            problem = date_problem(*parts)
            if problem:
                QMessageBox.warning(self, i18nc("@title:window", "Search"), problem)
                return
            main_opts.update(zip(("year", "month", "day"), map(int, parts)))

        # With HAVING (or subqueries) results are filtered in Python, so
        # limit/offset are applied after the filter instead of by Baloo.
        paginate_after_filter = bool(subqueries or having)
        other_opts = {
            "having": having,
            "limit": main_opts.get("limit") if paginate_after_filter
            else 99999999999,
            "offset": main_opts.get("offset", 0) if paginate_after_filter else 0,
        }
        if subqueries:
            other_opts["subqueries"] = subqueries
        if paginate_after_filter:
            main_opts.pop("limit")
            main_opts.pop("offset")

        # Update history
        self._update_combo_history(self.query_input, "query_history", query_input)
        self._update_combo_history(self.dir_input, "directory_history", dir_text)
        self._update_combo_history(self.having_input, "having_history", having_input)
        for row, row_query, row_having in row_inputs:
            self._update_combo_history(row.query_input, "subquery_history", row_query)
            self._update_combo_history(row.having_input, "subquery_having_history", row_having)
        self._save_current_state()

        self.status_label.setText(i18nc("@info:status", "Searching..."))
        self._reset_thumbnails()
        self.results_table.setRowCount(0)
        self.progress_bar.setRange(0, 0)  # Indeterminate mode
        self.progress_bar.setVisible(True)
        self.export_action.setEnabled(False)
        self.btn_search.setVisible(False)
        self.btn_prev_page.setEnabled(False)
        self.btn_next_page.setEnabled(False)
        self.btn_cancel.setVisible(True)
        self._fields_searched = True
        self._page_shown = False
        self._searched_offset = self.offset_spin.value()

        worker = SearchWorker(query_text, main_opts, other_opts)
        worker.results_found.connect(self._display_results)
        worker.warnings_found.connect(self._on_search_warnings)
        worker.search_failed.connect(self._on_search_error)
        worker.search_done.connect(self._on_search_finished)
        worker.finished.connect(lambda w=worker: self._release_worker(w))
        self.worker = worker
        worker.start()

    def _release_worker(self, worker):
        """
        Forgets a finished worker before deleting it, so later searches do
        not call methods on an already deleted C++ object.
        """
        if self.worker is worker:
            self.worker = None
        worker.deleteLater()

    def _update_date_visibility(self):
        """Updates the enabled state of month and day combos based on selection."""
        year_str = self.year_combo.currentText()
        has_year = year_str != i18nc("@item:inlistbox", "Any") and year_str.strip() != ""
        self.month_combo.setEnabled(has_year)
        self.month_combo.clear_value_button.setEnabled(has_year)

        if not has_year:
            self.month_combo.setCurrentIndex(0)

        month_str = self.month_combo.currentText()
        has_month = self.month_combo.isEnabled() and month_str != i18nc("@item:inlistbox", "Any")
        self.day_combo.setEnabled(has_month)
        self.day_combo.clear_value_button.setEnabled(has_month)

        if not has_month:
            self.day_combo.setCurrentIndex(0)

        # Calculate max days for month/year
        max_days = 31
        if has_year and has_month:
            try:
                # monthrange returns (weekday_start, days_in_month)
                max_days = calendar.monthrange(int(year_str), int(month_str))[1]
            except ValueError:
                pass

        # Update day combo items if limit changed
        if self.day_combo.count() - 1 != max_days:
            current_day_idx = self.day_combo.currentIndex()
            self.day_combo.blockSignals(True)
            self.day_combo.clear()
            self.day_combo.addItems(
                [i18nc("@item:inlistbox", "Any")] + [str(i) for i in range(1, max_days + 1)]
            )
            self.day_combo.setCurrentIndex(min(current_day_idx, self.day_combo.count() - 1))
            self.day_combo.blockSignals(False)

    def _toggle_icon_column_visibility(self, checked):
        """Hides or shows the icon column in the results table."""
        self.results_table.setColumnHidden(0, checked)
        if not checked:
            self._schedule_thumbnails()

    def _reset_thumbnails(self):
        """Forget the thumbnails of the results shown until now.

        The decodings already running end, but their thumbnails are
        discarded: they belong to an older generation.
        """
        self._thumb_generation += 1
        self._thumb_pool.clear()
        self._thumb_timer.stop()
        self._thumb_items = {}
        self._thumb_loaded = set()

    def _schedule_thumbnails(self, *_args):
        """Load the thumbnails of the rows on screen once scrolling stops."""
        self._thumb_timer.start()

    def _load_visible_thumbnails(self):
        """Decode the thumbnails of the rows on screen and of one screen
        more below, in the background."""
        table = self.results_table
        if self.hide_icons_check.isChecked() or not self._thumb_items:
            return
        first = table.rowAt(0)
        if first < 0:
            return
        last = table.rowAt(table.viewport().height() - 1)
        if last < 0:
            last = table.rowCount() - 1
        last = min(table.rowCount() - 1, 2 * last - first + 1)
        # The rows scrolled past are no longer wanted: their decodings that
        # did not start are dropped, and requested again if they come back.
        self._thumb_pool.clear()
        generation = self._thumb_generation
        size = table.iconSize()
        for row in range(first, last + 1):
            path_item = table.item(row, 1)
            path = path_item.text() if path_item else ""
            if not path or path in self._thumb_loaded or \
                    (generation, path) in self._thumb_running:
                continue
            loader = ThumbnailLoader(generation, path, size, self._thumb_running)
            loader.signals.loaded.connect(self._on_thumbnail_loaded)
            self._thumb_pool.start(loader)

    @Slot(int, str, QImage)
    def _on_thumbnail_loaded(self, generation, path, image):
        """Show a thumbnail, if it belongs to the results on screen."""
        self._thumb_running.discard((generation, path))
        if generation != self._thumb_generation:
            return
        self._thumb_loaded.add(path)
        item = self._thumb_items.get(path)
        if item is not None and not image.isNull():
            item.setIcon(QIcon(QPixmap.fromImage(image)))

    def _add_subquery_row(self, refresh=True):
        row = SubqueryRow(self, removable=bool(self.subquery_rows))
        self.subquery_rows.append(row)
        self.subquery_rows_layout.addWidget(row)
        if refresh:
            self._reset_offset_on_query_change()
            QTimer.singleShot(0, lambda: self._show_subquery_row(row))
        return row

    def _show_subquery_row(self, row):
        if row in self.subquery_rows:
            self.subquery_rows_layout.activate()
            self.subquery_scroll.widget().adjustSize()
            self.subquery_scroll.ensureWidgetVisible(row)

    def _remove_subquery_row(self, row):
        if row not in self.subquery_rows[1:]:
            return
        self.subquery_rows.remove(row)
        self.subquery_rows_layout.removeWidget(row)
        row.hide()
        row.deleteLater()
        self._reset_offset_on_query_change()

    def _toggle_subquery_fields(self, checked):
        """Enable or disable the subquery editor without discarding its contents."""
        self.subquery_scroll.setEnabled(checked)
        self.btn_add_subquery.setEnabled(checked)

    def _reset_offset_on_query_change(self):
        """
        Resets the offset spinbox to 0 when the query or a filter changes.
        This prevents unexpected pagination when the search criteria changes:
        the arrows would skip the first page of a search not made yet.
        """
        self._fields_searched = False
        if self.offset_spin.value() != 0:
            self.offset_spin.setValue(0)
        self._update_pagination_state()

    def _on_order_changed(self):
        """Show the next results in the order chosen, from the first page.

        The table sorts the results by the column whose title was clicked,
        which would hide that order. The icon column has no text: sorting by
        it keeps the order of the search.
        """
        self.results_table.sortByColumn(0, Qt.DescendingOrder)
        self._reset_offset_on_query_change()

    def _go_to_first_page(self):
        """Resets the offset to 0 and performs a new search."""
        if self.offset_spin.value() != 0:
            self.offset_spin.setValue(0)
            self.perform_search()

    def _update_pagination_state(self):
        """Updates the enabled state of pagination buttons based on current results and limit."""
        limit = self.limit_spin.value()
        # Requirements: Enable only when there is a limit value > 0
        has_pages = limit > 0 and self._fields_searched and self._page_shown
        current_offset = self.offset_spin.value()
        results_count = self.results_table.rowCount()
        self.btn_prev_page.setEnabled(has_pages and current_offset > 0)
        self.btn_next_page.setEnabled(has_pages and results_count > 0 and results_count == limit)

    def _go_to_previous_page(self):
        """Decrements the offset and performs a new search."""
        current_offset = self.offset_spin.value()
        limit = self.limit_spin.value()
        new_offset = max(0, current_offset - limit)
        if new_offset != current_offset:
            self.offset_spin.setValue(new_offset)
            self.perform_search()

    def _go_to_next_page(self):
        """Increments the offset and performs a new search."""
        current_offset = self.offset_spin.value()
        limit = self.limit_spin.value()
        # Only go to next page if the last search returned a full page of results
        # This is an heuristic as we don't have the total count from the worker
        if self.results_table.rowCount() == limit:
            new_offset = current_offset + limit
            self.offset_spin.setValue(new_offset)
            self.perform_search()

    @Slot(Qt.ApplicationState)
    def _on_application_state_changed(self, state):
        """Show the new names of the tags renamed in another application."""
        if state == Qt.ApplicationActive:
            self._follow_tag_renames()

    def _follow_tag_renames(self):
        """Apply the tags renamed meanwhile in other applications.

        Their old names are still in the fields and in the settings in
        memory, which would be saved again.
        """
        if not HAVE_SEARCH_LIB:
            return
        for number, old_tag, new_tag in unknown_tag_renames(CONFIG_PATH, self.config):
            rename_tag_in_settings(self.config, old_tag, new_tag)
            note_tag_rename(self.config, old_tag, new_tag, number)
            searches = SearchRenamer(old_tag, new_tag)
            for combo, key in (
                    (self.query_input, "query_history"),
                    (self.having_input, "having_history"),
                    *((row.query_input, "subquery_history")
                      for row in self.subquery_rows),
                    *((row.having_input, "subquery_having_history")
                      for row in self.subquery_rows)):
                history = self.config.get(key, [])
                text = searches.rename(combo.currentText())
                shown = [combo.itemText(index) for index in range(combo.count())]
                if history != shown or text != combo.currentText():
                    self._set_history_items(combo, history, text)

    def _save_current_state(self):
        """Collects the current values of all fields and saves them to the config file."""
        self._follow_tag_renames()
        self.config["last_state"] = {
            "query": self.query_input.currentText(),
            "directory": self.dir_input.currentText(),
            "type": self.type_combo.currentData(),
            "sort": self.sort_combo.currentData(),
            "limit": self.limit_spin.value(),
            "offset": self.offset_spin.value(),
            "year": self.year_combo.currentText(),
            "month_index": self.month_combo.currentIndex(),
            "day_index": self.day_combo.currentIndex(),
            "having": self.having_input.currentText(),
            "subquery": self.subquery_input.currentText(),
            "subquery_having": self.subquery_having_input.currentText(),
            "subquery_active": self.subquery_active_check.isChecked(),
            "subquery_operator": self.subquery_operator_combo.currentData(),
            "extra_subqueries": [
                {"operator": row.operator_combo.currentData(),
                 "query": row.query_input.currentText(),
                 "having": row.having_input.currentText()}
                for row in self.subquery_rows[1:]
            ],
            "hide_icons": self.hide_icons_check.isChecked(),
        }
        save_app_config(self.config)

    def _restore_state(self):
        """Restores all field values from the saved configuration."""
        state = self.config.get("last_state", {})
        if not state:
            return

        self.query_input.setEditText(state.get("query", ""))
        self.dir_input.setEditText(state.get("directory", ""))
        self.having_input.setEditText(state.get("having", ""))
        self.subquery_input.setEditText(state.get("subquery", ""))
        self.subquery_having_input.setEditText(state.get("subquery_having", ""))
        self.subquery_active_check.setChecked(state.get("subquery_active", False))
        idx = self.subquery_operator_combo.findData(state.get("subquery_operator", "AND"))
        if idx >= 0:
            self.subquery_operator_combo.setCurrentIndex(idx)
        for row in self.subquery_rows[1:]:
            self._remove_subquery_row(row)
        for values in state.get("extra_subqueries", []):
            row = self._add_subquery_row(refresh=False)
            idx = row.operator_combo.findData(values.get("operator", "AND"))
            if idx >= 0:
                row.operator_combo.setCurrentIndex(idx)
            row.query_input.setEditText(values.get("query", ""))
            row.having_input.setEditText(values.get("having", ""))
        self.hide_icons_check.setChecked(state.get("hide_icons", False))
        self.limit_spin.setValue(state.get("limit", 100))
        # self.offset_spin.setValue(state.get("offset", 0))

        # Restoring dropdowns by data/index
        idx = self.type_combo.findData(state.get("type", "any"))
        if idx >= 0:
            self.type_combo.setCurrentIndex(idx)
        idx = self.sort_combo.findData(state.get("sort", "auto"))
        if idx >= 0:
            self.sort_combo.setCurrentIndex(idx)
        self._toggle_subquery_fields(self.subquery_active_check.isChecked())
        self._toggle_icon_column_visibility(self.hide_icons_check.isChecked())

        # Cascading date restore
        # "Any" is stored in the language of that session.
        year = state.get("year", "").strip()
        self.year_combo.setEditText(year if year.isdecimal() else i18nc("@item:inlistbox", "Any"))
        self._update_date_visibility()  # Enables month if year is valid
        self.month_combo.setCurrentIndex(state.get("month_index", 0))
        self._update_date_visibility()  # Enables day and sets range if month is valid
        self.day_combo.setCurrentIndex(state.get("day_index", 0))

    def _update_combo_history(self, combo, key, value):
        """Updates the history for a given combo and saves it to config."""
        if not value or not value.strip():
            return
        history = self.config.get(key, [])
        if value in history:
            history.remove(value)
        history.insert(0, value)
        history = history[:25]
        self.config[key] = history

        for target in self._history_combos(combo, key):
            self._set_history_items(target, history, target.currentText())

    def _history_combos(self, combo, key):
        if key == "subquery_history":
            return [row.query_input for row in self.subquery_rows]
        if key == "subquery_having_history":
            return [row.having_input for row in self.subquery_rows]
        return [combo]

    def _set_history_items(self, combo, history, text):
        """Replace the previous values of a field, and write a text in it.

        Only a different text is told to the others: the list may be updated
        while the field keeps its own.
        """
        current = combo.currentText()
        combo.blockSignals(True)
        if combo.lineEdit():
            combo.lineEdit().blockSignals(True)
        combo.clear()
        combo.addItems(history)
        combo.setEditText(current)
        if combo.lineEdit():
            combo.lineEdit().blockSignals(False)
        combo.blockSignals(False)
        if text != current:
            combo.setEditText(text)

    def _clear_combo_history(self, combo, key):
        """Clears the history for a given combo and updates config."""
        confirm = QMessageBox.question(
            self,
            i18nc("@title:window", "Clear History"),
            i18nc("@info", "Are you sure you want to clear the history for this field?"),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )
        if confirm != QMessageBox.Yes:
            return

        if key in self.config:
            self._follow_tag_renames()
            self.config[key] = []
            save_app_config(self.config)

        for target in self._history_combos(combo, key):
            self._set_history_items(target, [], "" if target is combo else target.currentText())

    def _is_from_cancelled_search(self):
        """Whether the signal being attended is of a cancelled search: it
        may have been sent just before."""
        return getattr(self.sender(), "cancelled", False)

    @Slot(list)
    def _display_results(self, results):
        """
        Populates the results table with the data returned by the worker.

        Args:
            results: A list of result dictionaries from the search engine.
        """
        if self._is_from_cancelled_search():
            return
        self._reset_thumbnails()
        self._toggle_icon_column_visibility(self.hide_icons_check.isChecked())
        self.results_table.setSortingEnabled(False)
        self.results_table.setRowCount(len(results))
        mime_db = QMimeDatabase()
        icon_names = {}  # See type_icon_name.
        icons = {}
        labels = {}

        for i, item in enumerate(results):
            path = item.get("path", "")
            item_type = item.get("type", "Unknown")
            label = labels.get(item_type)
            if label is None:
                label = labels[item_type] = file_type_label(item_type)

            # The icon of the type until the thumbnail is loaded (see
            # _load_visible_thumbnails). By the name only: reading every
            # file here would block the window.
            icon_name = type_icon_name(mime_db, path, icon_names)
            icon = icons.get(icon_name)
            if icon is None:
                icon = icons[icon_name] = QIcon.fromTheme(
                    icon_name, QIcon.fromTheme("text-x-generic"))

            icon_item = QTableWidgetItem()
            icon_item.setIcon(icon)
            if path:
                self._thumb_items[path] = icon_item

            self.results_table.setItem(i, 0, icon_item)
            path_item = QTableWidgetItem(path)
            path_item.setToolTip(path)
            self.results_table.setItem(i, 1, path_item)
            self.results_table.setItem(i, 2, QTableWidgetItem(label))
        self.results_table.setSortingEnabled(True)

        self._update_status_label(len(results))
        self.export_action.setEnabled(len(results) > 0)
        self._page_shown = True
        self._update_pagination_state()
        self._schedule_thumbnails()

    def _update_status_label(self, count):
        """Updates the status label with current range info."""
        if count > 0:
            start_range = self._searched_offset + 1
            end_range = self._searched_offset + count
            self.status_label.setText(
                i18nc("@info:status", "Showing %1-%2 results", start_range, end_range)
            )
        else:
            self.status_label.setText(i18nc("@info:status", "No results found."))

    def cancel_search(self):
        """Stops the current search worker."""
        worker = self.worker
        if worker is None:
            return
        # Cooperative cancel: terminate() could leave Baloo/LMDB in a
        # broken state. The worker stops at the next result and its
        # results are discarded, also those already on their way when it has
        # ended (see _is_from_cancelled_search).
        worker.cancel()
        if worker.isRunning():
            worker.search_done.disconnect(self._on_search_finished)
            # Keep a reference until the thread really ends: destroying a
            # running QThread aborts the process.
            self._cancelled_workers.add(worker)
            worker.finished.connect(
                lambda w=worker: self._cancelled_workers.discard(w))
            self.worker = None
            self._on_search_finished()
            self.status_label.setText(i18nc("@info:status", "Search Canceled"))
            self.btn_prev_page.setEnabled(False)
            self.btn_next_page.setEnabled(False)
            # UI reset is handled by the 'finished' signal already connected to _on_search_finished

    def _export_to_csv(self):
        """Exports the current table results to a CSV file."""
        if self.results_table.rowCount() == 0:
            return

        # Renamed '_' to 'unused_filter' to prevent shadowing the global translation function
        file_path, unused_filter = QFileDialog.getSaveFileName(
            self, i18nc("@title:window", "Save CSV"), "", i18nc("@item:inlistbox", "CSV Files (*.csv)")
        )
        if not file_path:
            return

        try:
            with replace_file(file_path) as f:
                writer = csv.writer(f)
                # Header row
                headers = []
                # Omitir la columna 0 (Icono) en la exportación
                for col in range(1, self.results_table.columnCount()):
                    header_item = self.results_table.horizontalHeaderItem(col)
                    headers.append(header_item.text() if header_item else f"Column {col}")
                writer.writerow(headers)

                # Data rows
                for row in range(self.results_table.rowCount()):
                    row_data = [
                        self.results_table.item(row, col).text()
                        for col in range(1, self.results_table.columnCount())
                    ]
                    writer.writerow(row_data)
        except Exception as e:
            logger.warning("Could not export to %s", file_path, exc_info=True)
            self._show_failure(i18nc(
                "@info", "The results could not be exported: %1", e))

    def _on_search_finished(self):
        """Cleanup or notification logic after search completion."""
        self.progress_bar.setVisible(False)
        self.btn_cancel.setVisible(False)
        self.btn_search.setVisible(True)
        if HAVE_SEARCH_LIB:
            self.btn_search.setEnabled(True)

    @Slot(str)
    def _on_search_error(self, message):
        if self._is_from_cancelled_search():
            return
        self.status_label.setText(i18nc("@info:status", "Search error: %1", message))

    @Slot(list)
    def _on_search_warnings(self, warnings):
        """Add to the status what may explain the results."""
        if self._is_from_cancelled_search():
            return
        self.status_label.setText("\n".join([self.status_label.text(), *warnings]))

    def open_search(self, query=None, directory=None):
        """Search what another application asks for (see main).

        The filters of the last session would leave out some of its files.
        The limit, the order and the icons, which do not, are kept.

        Args:
            query: The query; without one nothing is searched.
            directory: The folder to search in, or None for all of them.
        """
        self._clear_conditions()
        self.dir_input.setEditText(directory or "")
        if query:
            self.query_input.setEditText(query)
            self.perform_search()

    def _clear_conditions(self):
        """Empty the fields that choose which files are found."""
        self.query_input.setEditText("")
        self.dir_input.setEditText("")
        self.type_combo.setCurrentIndex(0)  # "Any"
        self.offset_spin.setValue(0)
        self.year_combo.setCurrentIndex(0)
        self.month_combo.setCurrentIndex(0)  # "Any"
        self.day_combo.setCurrentIndex(0)  # "Any"
        self.having_input.setEditText("")
        self.subquery_input.setEditText("")
        self.subquery_having_input.setEditText("")
        self.subquery_active_check.setChecked(False)
        self.subquery_operator_combo.setCurrentIndex(0)
        for row in self.subquery_rows[1:]:
            self._remove_subquery_row(row)

    def _clear_filters(self):
        """
        Resets all search input fields and filters to their default states.
        """
        self.cancel_search()  # Its results would appear afterwards.
        self._clear_conditions()
        self.sort_combo.setCurrentIndex(0)  # "auto"
        self.limit_spin.setValue(100)
        self.hide_icons_check.setChecked(False)

        self._reset_thumbnails()
        self.results_table.setRowCount(0)
        self.progress_bar.setVisible(False)
        self.btn_cancel.setVisible(False)
        self.btn_prev_page.setEnabled(False)
        self.btn_next_page.setEnabled(False)
        self.btn_search.setVisible(True)
        self.export_action.setEnabled(False)
        self.status_label.setText(i18nc("@info:status", "Ready"))
