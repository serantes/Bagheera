"""Bounded waits for background threads (utils.stop_thread and friends)."""
import threading
import time

import pytest
from PySide6.QtCore import QObject, QThread
from PySide6.QtWidgets import QApplication

from bagheeraview.core import utils


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _no_forced_exit(monkeypatch):
    monkeypatch.setattr(utils, "_forced_exit", False)


class _Blocked(QThread):
    """A thread blocked in a call that ignores stop requests."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.release = threading.Event()
        self.started_event = threading.Event()
        self.stop_requested = False

    def request_stop(self):
        self.stop_requested = True

    def run(self):
        self.started_event.set()
        self.release.wait(10)


class _Cooperative(_Blocked):
    def request_stop(self):
        super().request_stop()
        self.release.set()


def _wait_until(condition, timeout=5):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        QApplication.processEvents()
        time.sleep(0.01)


def test_cooperative_thread_is_waited_for(qapp):
    thread = _Cooperative()
    thread.start()
    assert thread.started_event.wait(5)
    assert utils.stop_thread(thread)
    assert thread.stop_requested and not thread.isRunning()
    assert thread not in utils.lingering_threads()


def test_blocked_thread_is_left_to_finish_without_its_owner(qapp):
    owner = QObject()
    thread = _Blocked(owner)
    thread.start()
    assert thread.started_event.wait(5)

    started = time.monotonic()
    assert not utils.stop_thread(thread, timeout_ms=200)
    assert time.monotonic() - started < 2
    assert thread.stop_requested
    assert thread.parent() is None
    assert thread in utils.lingering_threads()

    # Destroying the former owner does not destroy the running thread.
    owner.deleteLater()
    QApplication.processEvents()
    assert thread.isRunning()

    thread.release.set()
    _wait_until(lambda: thread not in utils._lingering_threads().threads)
    assert not thread.isRunning()


def test_zero_timeout_does_not_wait(qapp):
    thread = _Blocked()
    thread.start()
    assert thread.started_event.wait(5)
    started = time.monotonic()
    assert not utils.stop_thread(thread, timeout_ms=0)
    assert time.monotonic() - started < 0.5
    thread.release.set()
    _wait_until(lambda: thread not in utils._lingering_threads().threads)


def test_wait_for_thread_is_bounded(qapp):
    thread = _Blocked()
    thread.start()
    assert thread.started_event.wait(5)
    started = time.monotonic()
    assert not utils.wait_for_thread(thread, 150)
    assert 0.1 < time.monotonic() - started < 2
    thread.release.set()
    assert utils.wait_for_thread(thread, 5000)


def test_application_exit_raises_system_exit_normally():
    with pytest.raises(SystemExit) as raised:
        utils.application_exit(3)
    assert raised.value.code == 3


def test_application_exit_ends_the_process_when_forced(monkeypatch):
    exits = []
    monkeypatch.setattr(utils.os, "_exit", exits.append)
    monkeypatch.setattr(utils.logging, "shutdown", lambda: None)
    utils.request_forced_exit()
    assert utils.forced_exit_requested()
    utils.application_exit(0)
    assert exits == [0]


class _OtherBlocked(_Blocked):
    pass


def _linger_blocked(kind=_Blocked):
    thread = kind()
    thread.start()
    assert thread.started_event.wait(5)
    assert not utils.stop_thread(thread, timeout_ms=0)
    return thread


def _finish(thread):
    thread.release.set()
    _wait_until(lambda: thread not in utils._lingering_threads().threads)


def test_start_is_deferred_while_too_many_threads_of_its_kind_linger(qapp):
    first, second = _linger_blocked(), _linger_blocked()
    other = _linger_blocked(_OtherBlocked)
    runs = []
    try:
        assert utils.lingering_count(_Blocked) == 3  # subclasses count too
        assert utils.lingering_count(_OtherBlocked) == 1
        assert utils.run_when_few_lingering(
            _OtherBlocked, lambda: runs.append("other"), key="other", limit=2)
        assert not utils.run_when_few_lingering(
            _Blocked, lambda: runs.append("old"), key="work", limit=2)
        # Only the latest deferred start of a key runs.
        assert not utils.run_when_few_lingering(
            _Blocked, lambda: runs.append("new"), key="work", limit=2)
        assert runs == ["other"]
        _finish(other)
        assert runs == ["other"]
        _finish(first)
        assert runs == ["other", "new"]
    finally:
        for thread in (first, second, other):
            _finish(thread)


def test_running_now_or_exiting_drops_deferred_starts(qapp):
    blocked = _linger_blocked()
    runs = []
    try:
        assert not utils.run_when_few_lingering(
            _Blocked, lambda: runs.append("deferred"), key="work", limit=1)
        assert utils.run_when_few_lingering(
            _Blocked, lambda: runs.append("now"), key="work", limit=2)
        assert not utils.run_when_few_lingering(
            _Blocked, lambda: runs.append("other"), key="other", limit=1)
        utils.cancel_deferred_starts()
        _finish(blocked)
        assert runs == ["now"]
    finally:
        _finish(blocked)


def test_deferred_start_of_a_destroyed_owner_is_dropped(qapp):
    blocked = _linger_blocked()

    def destroyed():
        raise RuntimeError("Internal C++ object already deleted.")

    try:
        assert not utils.run_when_few_lingering(
            _Blocked, destroyed, key="gone", limit=1)
        _finish(blocked)
        assert not utils._lingering_threads().deferred
    finally:
        _finish(blocked)
