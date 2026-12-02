from pathlib import Path

import pytest

from bagheeraview.core import filesystemwatcher


class FakeObserver:
    """Tracks the active watches; `scheduled` lists them in order."""

    def __init__(self):
        self.scheduled = []
        self.unscheduled = 0

    def schedule(self, handler, path, recursive=True):
        watch = (path, recursive)
        self.scheduled.append(watch)
        return watch

    def unschedule(self, watch):
        self.unscheduled += 1
        self.scheduled.remove(watch)

    def unschedule_all(self):
        self.unscheduled += 1
        self.scheduled.clear()


@pytest.fixture
def watcher(monkeypatch):
    instance = filesystemwatcher.FileSystemWatcher()
    instance._observer = FakeObserver()
    instance._event_handler = object()
    monkeypatch.setattr(filesystemwatcher, "HAVE_WATCHDOG", True)
    return instance


def test_add_path_supports_nonrecursive_monitoring(watcher, tmp_path):
    watcher.add_path(str(tmp_path), recursive=False)

    assert watcher._observer.scheduled == [(str(tmp_path), False)]
    assert watcher._recursive_watches == {str(tmp_path): False}


def test_exact_watch_can_be_downgraded_from_recursive(watcher, tmp_path):
    watcher.add_path(str(tmp_path))

    watcher.add_path(str(tmp_path), recursive=False)

    assert watcher._observer.scheduled == [(str(tmp_path), False)]
    assert watcher._observer.unscheduled == 1


def test_nonrecursive_parent_does_not_cover_child_watch(watcher, tmp_path):
    child = tmp_path / "child"
    watcher.add_path(str(tmp_path), recursive=False)
    watcher.add_path(str(child))

    assert watcher._observer.scheduled == [
        (str(tmp_path), False),
        (str(child), True),
    ]


def test_readding_recursive_parent_consolidates_child_watch(watcher, tmp_path):
    child = tmp_path / "child"
    watcher.add_path(str(child))

    watcher.add_path(str(tmp_path), recursive=True)

    assert watcher._observer.scheduled == [(str(tmp_path), True)]
    assert watcher._recursive_watches == {str(tmp_path): True}


def test_remove_path_preserves_recursion_modes(watcher, tmp_path):
    parent = str(tmp_path)
    child = str(Path(parent) / "child")
    watcher.add_path(parent, recursive=False)
    watcher.add_path(child, recursive=True)

    watcher.remove_path(child)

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
    errors = []
    watcher.monitoring_error.connect(errors.append)
    monkeypatch.setattr(
        watcher._observer, "schedule",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("watch limit")))

    watcher.add_path(str(tmp_path), recursive=not change_mode)

    assert watcher._observer.scheduled == [(original, True)]
    assert watcher._watched_directories == {original}
    assert watcher._recursive_watches == {original: True}
    assert errors and "watch limit" in errors[0]
