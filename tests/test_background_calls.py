"""Network calls of the dialogs: no one waits for them, nor for a wrong one."""
import subprocess
import sys
import threading
import time

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bagheerainfo.gui import background, wikipedia_summary
from bagheerainfo.gui.wikipedia_summary import (
    WikipediaNetworkError, WikipediaSummary)
from bagheeramanager.gui.workers import CallWorker


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def _wait(condition, seconds=5):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        QTest.qWait(5)


def test_the_result_arrives_in_the_gui_thread(qapp):
    calls, threads = [], []
    for function in (lambda: threads.append(threading.current_thread()) or 7,
                     lambda: 1 / 0):
        call = background.BackgroundCall(function, "token")
        call.done.connect(lambda *values: calls.append(
            (*values, threading.current_thread())))
        call.start()
        _wait(lambda: not background._running)
    main = threading.main_thread()
    assert calls[0] == ("token", 7, None, main)
    assert calls[1][:2] == ("token", None)
    assert isinstance(calls[1][2], ZeroDivisionError)
    assert threads[0] is not main


def test_the_manager_worker_tells_success_from_failure(qapp):
    results = []
    for function in (lambda: 7, lambda: 1 / 0):
        worker = CallWorker(function)
        worker.succeeded.connect(lambda value: results.append(value))
        worker.failed.connect(lambda text: results.append(text))
        worker.start()
        _wait(lambda: not background._running)
    assert results == [7, "division by zero"]


def test_leaving_does_not_wait_for_a_call():
    """A running QThread aborted the application when it was left."""
    code = (
        "import time\n"
        "from PySide6.QtCore import QCoreApplication, QTimer\n"
        "from bagheerainfo.gui.background import BackgroundCall\n"
        "app = QCoreApplication([])\n"
        "BackgroundCall(lambda: time.sleep(60)).start()\n"
        "QTimer.singleShot(50, app.quit)\n"
        "app.exec()\n")
    subprocess.run([sys.executable, "-c", code], check=True, timeout=30)


@pytest.fixture
def dialog(qapp, monkeypatch):
    """A dialog with the articles A and B, whose answers are given by hand."""
    waiting = {name: threading.Event() for name in "AB"}
    errors = {}

    def preview(title, lang):
        waiting[title].wait(5)
        if title in errors:
            raise errors[title]
        return WikipediaSummary(title=title, extract="x", lang=lang), None

    monkeypatch.setattr(wikipedia_summary, "search_with_lang",
                        lambda *_args, **_kwargs: [("en", "A"), ("en", "B")])
    monkeypatch.setattr(wikipedia_summary, "_load_preview", preview)
    dialog = wikipedia_summary.WikipediaSelectorDialog(initial_query="x")
    dialog._preview_timer.setInterval(0)
    _wait(lambda: dialog.table.rowCount() == 2 and dialog._preview_token == 1)
    dialog.waiting, dialog.errors = waiting, errors
    yield dialog
    for event in waiting.values():
        event.set()
    _wait(lambda: not background._running)
    dialog.deleteLater()


def test_the_chosen_article_is_accepted(dialog):
    """The answer of the one selected before used to close the dialog."""
    finished = []
    dialog.finished.connect(finished.append)
    dialog.table.selectRow(1)
    dialog._on_accept()
    dialog.waiting["A"].set()
    _wait(lambda: ("en", "A") in dialog._summaries)
    QTest.qWait(20)
    assert finished == []

    dialog.waiting["B"].set()
    _wait(lambda: finished)
    assert finished == [1]
    assert dialog.get_selected_markdown().startswith("# B")


def test_an_article_that_cannot_be_read_keeps_the_dialog_open(dialog):
    finished = []
    dialog.finished.connect(finished.append)
    dialog.errors["A"] = WikipediaNetworkError("no network")
    dialog._on_accept()
    assert not dialog.accept_button.isEnabled()
    dialog.waiting["A"].set()
    _wait(dialog.accept_button.isEnabled)
    assert finished == []
    assert "no network" in dialog.viewer.toPlainText()


def test_choosing_another_article_stops_accepting(dialog):
    finished = []
    dialog.finished.connect(finished.append)
    dialog._on_accept()
    dialog.table.selectRow(1)
    assert dialog.accept_button.isEnabled()
    dialog.waiting["A"].set()
    _wait(lambda: ("en", "A") in dialog._summaries)
    QTest.qWait(20)
    assert finished == []
