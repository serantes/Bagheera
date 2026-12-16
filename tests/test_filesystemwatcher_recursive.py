import threading
import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from bagheeraview.core import filesystemwatcher


class FakeObserver:
    """Tracks the active watches; `scheduled` lists them in order."""

    def __init__(self):
        self.scheduled = []
        self.unscheduled = 0
        self.stopped = False

    def schedule(self, handler, path, recursive=True, event_filter=None):
        watch = (path, recursive)
        self.scheduled.append(watch)
        return watch

    def unschedule(self, watch):
        self.unscheduled += 1
        self.scheduled.remove(watch)

    def unschedule_all(self):
        self.unscheduled += 1
        self.scheduled.clear()

    def stop(self):
        self.stopped = True

    def join(self, timeout=None):
        pass

    def is_alive(self):
        return False


class BlockingObserver(FakeObserver):
    """Its schedule() waits for `release`, like a walk of a slow mount."""

    def __init__(self, fail_first=False):
        super().__init__()
        self.started = threading.Event()
        self.release = threading.Event()
        self.fail_first = fail_first

    def schedule(self, handler, path, recursive=True, event_filter=None):
        self.started.set()
        assert self.release.wait(5)
        if self.fail_first:
            self.fail_first = False
            raise OSError("watch limit")
        return super().schedule(handler, path, recursive)


@pytest.fixture
def watcher(monkeypatch):
    QApplication.instance() or QApplication([])
    instance = filesystemwatcher.FileSystemWatcher()
    real_observer = instance._observer
    instance._observer = FakeObserver()
    instance._event_handler = object()
    monkeypatch.setattr(filesystemwatcher, "HAVE_WATCHDOG", True)
    yield instance
    instance.stop()
    if real_observer is not None:
        real_observer.stop()
        real_observer.join(2)


def _settle(watcher):
    """Wait for the observer calls, and for the undo of failed ones."""
    watcher.wait_for_jobs()
    QApplication.processEvents()


def test_add_path_supports_nonrecursive_monitoring(watcher, tmp_path):
    watcher.add_path(str(tmp_path), recursive=False)
    _settle(watcher)

    assert watcher._observer.scheduled == [(str(tmp_path), False)]
    assert watcher._recursive_watches == {str(tmp_path): False}


def test_exact_watch_can_be_downgraded_from_recursive(watcher, tmp_path):
    watcher.add_path(str(tmp_path))

    watcher.add_path(str(tmp_path), recursive=False)
    _settle(watcher)

    assert watcher._observer.scheduled == [(str(tmp_path), False)]
    assert watcher._observer.unscheduled == 1


def test_nonrecursive_parent_does_not_cover_child_watch(watcher, tmp_path):
    child = tmp_path / "child"
    watcher.add_path(str(tmp_path), recursive=False)
    watcher.add_path(str(child))
    _settle(watcher)

    assert watcher._observer.scheduled == [
        (str(tmp_path), False),
        (str(child), True),
    ]


def test_readding_recursive_parent_consolidates_child_watch(watcher, tmp_path):
    child = tmp_path / "child"
    watcher.add_path(str(child))

    watcher.add_path(str(tmp_path), recursive=True)
    _settle(watcher)

    assert watcher._observer.scheduled == [(str(tmp_path), True)]
    assert watcher._recursive_watches == {str(tmp_path): True}


def test_remove_path_preserves_recursion_modes(watcher, tmp_path):
    parent = str(tmp_path)
    child = str(Path(parent) / "child")
    watcher.add_path(parent, recursive=False)
    watcher.add_path(child, recursive=True)

    watcher.remove_path(child)
    _settle(watcher)

    # Only the removed watch is unscheduled; the parent keeps its mode
    assert watcher._observer.scheduled == [(parent, False)]
    assert watcher._observer.unscheduled == 1
    assert watcher._recursive_watches == {parent: False}


@pytest.mark.parametrize("change_mode", [False, True])
def test_failed_schedule_preserves_existing_watches(
        watcher, tmp_path, monkeypatch, change_mode):
    child = tmp_path / "child"
    original = str(tmp_path if change_mode else child)
    watcher.add_path(original)
    _settle(watcher)
    errors = []
    watcher.monitoring_error.connect(errors.append)
    monkeypatch.setattr(
        watcher._observer, "schedule",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("watch limit")))

    watcher.add_path(str(tmp_path), recursive=not change_mode)
    _settle(watcher)

    assert watcher._observer.scheduled == [(original, True)]
    assert watcher._watched_directories == {original}
    assert watcher._recursive_watches == {original: True}
    assert errors and "watch limit" in errors[0]


def test_a_slow_schedule_does_not_block_the_caller(watcher, tmp_path):
    observer = watcher._observer = BlockingObserver()
    statuses = []
    watcher.monitoring_status_changed.connect(statuses.append)

    watcher.add_path(str(tmp_path))

    # add_path returned while the observer is still walking the tree.
    assert observer.started.wait(5)
    assert observer.scheduled == []
    assert watcher._watched_directories == {str(tmp_path)}
    assert statuses == [True]
    observer.release.set()
    _settle(watcher)
    assert observer.scheduled == [(str(tmp_path), True)]


def test_observer_calls_keep_their_order(watcher, tmp_path):
    watcher.add_path(str(tmp_path))
    watcher.remove_path(str(tmp_path))
    watcher.add_path(str(tmp_path), recursive=False)
    _settle(watcher)

    assert watcher._observer.scheduled == [(str(tmp_path), False)]
    assert watcher._observer.unscheduled == 1


def test_a_watch_that_cannot_be_scheduled_is_forgotten(watcher, tmp_path):
    observer = watcher._observer = BlockingObserver(fail_first=True)
    observer.release.set()
    errors, statuses = [], []
    watcher.monitoring_error.connect(errors.append)
    watcher.monitoring_status_changed.connect(statuses.append)

    watcher.add_path(str(tmp_path))
    _settle(watcher)

    assert watcher._watched_directories == set()
    assert watcher._recursive_watches == {}
    assert statuses == [True, False]
    assert errors and "watch limit" in errors[0]
    # It can be requested again.
    watcher.add_path(str(tmp_path))
    _settle(watcher)
    assert observer.scheduled == [(str(tmp_path), True)]
    assert watcher._watched_directories == {str(tmp_path)}


def test_an_older_failure_does_not_forget_a_newer_request(watcher, tmp_path):
    observer = watcher._observer = BlockingObserver(fail_first=True)

    watcher.add_path(str(tmp_path))
    watcher.remove_path(str(tmp_path))
    watcher.add_path(str(tmp_path))
    observer.release.set()
    _settle(watcher)

    assert observer.scheduled == [(str(tmp_path), True)]
    assert watcher._watched_directories == {str(tmp_path)}


def test_stop_does_not_wait_for_a_stuck_schedule(watcher, tmp_path, monkeypatch):
    monkeypatch.setattr(filesystemwatcher, "THREAD_STOP_WAIT_MS", 100)
    observer = watcher._observer = BlockingObserver()
    watcher.add_path(str(tmp_path))
    assert observer.started.wait(5)

    started = time.monotonic()
    watcher.stop()

    assert time.monotonic() - started < 2
    # Stopping the observer would wait for the lock the walk holds.
    assert not observer.stopped
    observer.release.set()
