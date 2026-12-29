"""Looking for a name with a plugin of the information cards.

See bagheerainfo.core.plugins for what a plugin is.

Classes:
    PluginProcess: A plugin that is running.
    PluginDialog: Run a plugin with a name and show what it finds.

Functions:
    select_plugin_text: Open the dialog and return the text accepted.
"""
import os
import signal

from PySide6.QtCore import QObject, QProcess, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from ..core import plugins
from .i18n import i18nc
from .md_editor import DualModeMarkdownWidget
from .wikipedia_summary import SearchLineEdit

#: Most megabytes of a result.
MAX_OUTPUT_MB = 5
_MAX_OUTPUT = MAX_OUTPUT_MB * 1024 * 1024
# Most bytes kept of the messages: the last ones, which tell why it failed.
_MAX_MESSAGES = 64 * 1024
# Milliseconds that a plugin has to end by itself once it is told to.
_STOP_TIME = 2000

# The plugins still running: whoever started one may be gone before it ends.
_running = set()


class PluginProcess(QObject):
    """A plugin that is looking for a name.

    There is no time limit: a plugin may open its own window and wait for the
    user. It deletes itself when the plugin ends.

    Signals:
        done(object): The plugins.Answer, when the plugin ends. It is not
            emitted after stop().
    """

    done = Signal(object)

    def __init__(self, plugin, name):
        """Prepare the plugin.

        Args:
            plugin (plugins.Plugin): What is run.
            name (str): Its argument. No shell reads it.
        """
        super().__init__()
        self._output = bytearray()
        self._messages = bytearray()
        self._stopped = False
        self._too_big = False
        self._kill_timer = QTimer(self)
        self._kill_timer.setSingleShot(True)
        self._kill_timer.setInterval(_STOP_TIME)
        self._kill_timer.timeout.connect(self._kill)

        self._process = QProcess(self)
        self._process.setProgram(plugin.path)
        self._process.setArguments([name])
        self._process.setWorkingDirectory(os.path.dirname(plugin.path))
        self._process.setStandardInputFile(QProcess.nullDevice())
        # In a session of its own, to end it with whatever it has started.
        self._process.setUnixProcessParameters(
            QProcess.UnixProcessFlag.CreateNewSession
            | QProcess.UnixProcessFlag.CloseFileDescriptors)
        self._process.readyReadStandardOutput.connect(self._read_output)
        self._process.readyReadStandardError.connect(self._read_messages)
        self._process.finished.connect(self._on_finished)
        self._process.errorOccurred.connect(self._on_error)

    def start(self):
        """Run the plugin."""
        _running.add(self)
        self._process.start()

    def stop(self):
        """End the plugin, and what it has started, without an answer."""
        self._stopped = True
        self._end()

    def _end(self):
        """Tell the plugin to end; it is killed if it does not."""
        self._signal(signal.SIGTERM)
        self._kill_timer.start()

    @Slot()
    def _kill(self):
        self._signal(signal.SIGKILL)

    def _signal(self, number):
        """Send a signal to the plugin and to the processes of its session."""
        process_id = self._process.processId()
        if process_id <= 0:
            return  # It has ended. The group 0 would be that of Bagheera.
        try:
            os.killpg(process_id, number)
        except OSError:  # It has not made its session yet.
            if number == signal.SIGKILL:
                self._process.kill()
            else:
                self._process.terminate()

    @Slot()
    def _read_output(self):
        data = self._process.readAllStandardOutput().data()
        if self._too_big:
            return
        self._output += data
        if len(self._output) > _MAX_OUTPUT:
            self._too_big = True
            self._output.clear()
            self._end()

    @Slot()
    def _read_messages(self):
        self._messages += self._process.readAllStandardError().data()
        del self._messages[:-_MAX_MESSAGES]

    @Slot(int, QProcess.ExitStatus)
    def _on_finished(self, code, status):
        self._read_output()
        self._read_messages()
        answer = plugins.read_answer(
            code, bytes(self._output), bytes(self._messages))
        if self._too_big:
            answer = plugins.Answer(plugins.TOO_BIG, messages=answer.messages)
        elif status == QProcess.ExitStatus.CrashExit:
            answer = plugins.Answer(plugins.CRASHED, messages=answer.messages,
                                    code=code)
        self._finish(answer)

    @Slot(QProcess.ProcessError)
    def _on_error(self, error):
        # After any other error it has started, and it will finish.
        if error == QProcess.ProcessError.FailedToStart:
            self._finish(plugins.Answer(
                plugins.NOT_STARTED, messages=self._process.errorString()))

    def _finish(self, answer):
        self._kill_timer.stop()
        _running.discard(self)
        if not self._stopped:
            self.done.emit(answer)
        self.deleteLater()


class PluginDialog(QDialog):
    """Run a plugin with a name, and show what it finds before using it.

    Attributes:
        text (str | None): The Markdown accepted by the user.
    """

    def __init__(self, plugin, name="", parent=None):
        """Build the dialog and run the plugin, if there is a name.

        Args:
            plugin (plugins.Plugin): The plugin.
            name (str): What it looks for; the user can change it.
            parent (QWidget | None): The parent widget.
        """
        super().__init__(parent)
        self.text = None
        self._plugin = plugin
        self._process = None
        self._searched = ""  # The name last looked for.
        self._found = ""  # The text shown.
        self.setWindowTitle(plugin.name)
        self.resize(800, 600)

        layout = QVBoxLayout(self)
        search_layout = QHBoxLayout()
        self.query_input = SearchLineEdit(parent=self, dialog=self)
        self.query_input.setText(name)
        self.query_input.setPlaceholderText(
            i18nc("@info:placeholder", "Enter search query..."))
        search_layout.addWidget(self.query_input)
        self.search_button = QPushButton()
        self.search_button.clicked.connect(self._on_search_clicked)
        search_layout.addWidget(self.search_button)
        layout.addLayout(search_layout)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setTextVisible(False)
        layout.addWidget(self.progress_bar)

        self.status_label = QLabel()
        # The names of the plugin and of what it looks for are shown as is.
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setWordWrap(True)
        # A long name or address must not make the window wider.
        policy = self.status_label.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
        self.status_label.setSizePolicy(policy)
        layout.addWidget(self.status_label)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)
        self.preview = DualModeMarkdownWidget()
        self.preview.image_load_failed.connect(self._on_image_failed)
        splitter.addWidget(self.preview)
        self.messages_panel = QWidget()
        messages_layout = QVBoxLayout(self.messages_panel)
        messages_layout.setContentsMargins(0, 0, 0, 0)
        messages_label = QLabel(i18nc(
            "@label %1 is a program", "Messages of %1:", plugin.name))
        messages_label.setTextFormat(Qt.TextFormat.PlainText)
        messages_layout.addWidget(messages_label)
        self.messages_text = QPlainTextEdit()
        self.messages_text.setReadOnly(True)
        self.messages_text.setFont(QFontDatabase.systemFont(
            QFontDatabase.SystemFont.FixedFont))
        messages_layout.addWidget(self.messages_text)
        splitter.addWidget(self.messages_panel)
        splitter.setSizes([450, 100])
        layout.addWidget(splitter, stretch=1)

        buttons_layout = QHBoxLayout()
        buttons_layout.addStretch()
        self.accept_button = QPushButton(i18nc("@action:button", "Accept"))
        self.accept_button.setDefault(True)
        self.accept_button.clicked.connect(self._on_accept)
        buttons_layout.addWidget(self.accept_button)
        self.cancel_button = QPushButton(i18nc("@action:button", "Cancel"))
        self.cancel_button.clicked.connect(self.reject)
        buttons_layout.addWidget(self.cancel_button)
        layout.addLayout(buttons_layout)

        self._show_state()
        self._search()

    def _query(self):
        return self.query_input.text().strip()

    def _on_return_pressed(self):
        """Look for the name typed, or accept what was found for it."""
        if self._query() == self._searched and self._found:
            self._on_accept()
        elif self._query() != self._searched or self._process is None:
            self._search()

    @Slot()
    def _on_search_clicked(self):
        if self._process is None:
            self._search()
            return
        self.stop()
        self._show_state(i18nc("@info:status", "Stopped."))

    def _search(self):
        """Run the plugin with the name typed, instead of the one before."""
        name = self._query()
        if not name:
            return
        self.stop()
        self._searched = name
        self._process = PluginProcess(self._plugin, name)
        self._process.done.connect(self._on_done)
        self._show_state(i18nc("@label", "Searching…"))
        self._process.start()

    def stop(self):
        """End the plugin if it is running."""
        process, self._process = self._process, None
        if process is not None:
            process.stop()

    @Slot(object)
    def _on_done(self, answer):
        self._process = None
        self._show_state(self._status_text(answer), answer.text,
                         answer.messages)

    def _status_text(self, answer):
        """Return what happened, or an empty text if there is a result."""
        name = self._plugin.name
        match answer.status:
            case plugins.NOTHING:
                return i18nc("@info:status", "No results for “%1”.",
                             self._searched)
            case plugins.FAILED:
                return i18nc("@info:status %1 is a program",
                             "%1 failed (exit code %2).", name, answer.code)
            case plugins.CRASHED:
                return i18nc("@info:status %1 is a program",
                             "%1 ended unexpectedly (signal %2).",
                             name, answer.code)
            case plugins.TOO_BIG:
                return i18nc("@info:status %1 is a program",
                             "The result of %1 is too big: it can have %2 MB at most.",
                             name, MAX_OUTPUT_MB)
            case plugins.NOT_STARTED:
                return self._not_started_text()
        return ""

    def _not_started_text(self):
        """Return why the plugin could not be run."""
        name = self._plugin.name
        command = plugins.interpreter(self._plugin.path)
        if command is None:
            return i18nc("@info:status %1 is a program",
                         "%1 could not be run.", name)
        if not command:
            return i18nc("@info:status %1 is a program, %2 the first line of a script",
                         "%1 could not be run. If it is a script, its first line must say "
                         "what runs it, as in “%2”.", name, "#!/usr/bin/env python3")
        # The one that Windows adds is not seen, and the program is not found.
        return i18nc("@info:status %1 is a program, %2 the command that runs it",
                     "%1 could not be run with “%2”, as its first line says.",
                     name, command.replace("\r", "\\r"))

    def _show_state(self, status="", text="", messages=""):
        """Show how the search is.

        Args:
            status (str): What is happening, or why there is no result.
            text (str): The Markdown found.
            messages (str): What the plugin says besides that.
        """
        running = self._process is not None
        self._found = text
        self.progress_bar.setVisible(running)
        self.search_button.setText(
            i18nc("@action:button", "Stop") if running
            else i18nc("@action:button", "Search"))
        self.status_label.setText(status)
        self.status_label.setVisible(bool(status))
        self.preview.set_markdown_text(text)
        self.preview.setVisible(bool(text))
        self.messages_text.setPlainText(messages)
        self.messages_panel.setVisible(bool(messages))
        self.accept_button.setEnabled(bool(text))

    @Slot(str)
    def _on_image_failed(self, error):
        self.status_label.setText(i18nc(
            "@info:status", "Could not load the image: %1", error))
        self.status_label.show()

    @Slot()
    def _on_accept(self):
        self.text = self._found
        self.accept()

    def done(self, result):
        """Close the dialog; the plugin does not go on running."""
        self.stop()
        super().done(result)


def select_plugin_text(plugin, name="", parent=None):
    """Run a plugin with a name and return the text that the user accepts.

    Args:
        plugin (plugins.Plugin): The plugin.
        name (str): What it looks for.
        parent (QWidget | None): The parent widget of the dialog.

    Returns:
        str | None: The Markdown, or None if the user accepted nothing.
    """
    dialog = PluginDialog(plugin, name, parent)
    dialog.exec()
    # Deleting the parent also deletes the dialog, without closing it.
    dialog.stop()
    if isValid(dialog):
        dialog.deleteLater()
    return dialog.text
