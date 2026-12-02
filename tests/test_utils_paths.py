"""Checking files without mistaking an unmounted drive for deleted files."""
import os
import threading
import time

import pytest

from bagheeraview.core import utils
from bagheeraview.core.utils import (
    call_abandonable, check_paths, folder_is_available)


@pytest.fixture
def library(tmp_path):
    """A folder with one file left, a deleted file and unreachable ones."""
    folder = tmp_path / "photos"
    folder.mkdir()
    (folder / "kept.jpg").touch()
    # An unmounted drive usually leaves an empty mount point...
    (tmp_path / "unmounted").mkdir()
    return {
        "kept": str(folder / "kept.jpg"),
        "deleted": str(folder / "deleted.jpg"),
        "folder": str(folder),
        "empty_folder": str(tmp_path / "unmounted" / "a.jpg"),
        # ... or no folder at all.
        "no_folder": str(tmp_path / "gone" / "b.jpg"),
    }


def test_folder_is_available(tmp_path):
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "x").touch()
    (tmp_path / "empty").mkdir()

    assert folder_is_available(str(tmp_path / "full"))
    assert not folder_is_available(str(tmp_path / "empty"))
    assert not folder_is_available(str(tmp_path / "missing"))


def test_check_paths(library):
    progress = []

    checked = check_paths(library.values(),
                          progress=lambda done, total: progress.append((done, total)))

    assert checked.gone == {library["deleted"]}
    assert checked.unavailable == {library["empty_folder"], library["no_folder"]}
    assert checked.exists(library["kept"]) and not checked.is_dir(library["kept"])
    assert checked.is_dir(library["folder"])
    st = os.stat(library["kept"])
    assert checked.identity(library["kept"]) == (st.st_dev, st.st_ino)
    assert checked.identity(library["deleted"]) is None
    assert not checked.is_gone(library["empty_folder"])
    assert progress[-1] == (5, 5)


def test_check_paths_can_be_stopped(library):
    assert check_paths(library.values(), should_stop=lambda: True) is None


def test_check_paths_symbolic_links(tmp_path):
    (tmp_path / "other.jpg").touch()
    link = tmp_path / "link.jpg"
    link.symlink_to(tmp_path / "missing.jpg")

    assert check_paths([str(link)]).is_gone(str(link))
    assert check_paths([str(link)], follow_symlinks=False).exists(str(link))


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_check_paths_errors_are_not_deletions(tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir()
    (locked / "a.jpg").touch()
    (tmp_path / "other.jpg").touch()
    locked.chmod(0)
    try:
        checked = check_paths([str(locked / "a.jpg")])
    finally:
        locked.chmod(0o700)

    assert checked.unavailable == {str(locked / "a.jpg")}
    assert not checked.gone


def test_call_abandonable_returns_the_result_and_relays_progress():
    progress = []

    def function(_stopped, report):
        report(1, 2)
        report(2, 2)
        return "done"

    assert call_abandonable(function, lambda: False,
                            lambda *args: progress.append(args)) == (True, "done")
    assert progress == [(1, 2), (2, 2)]


def test_call_abandonable_raises_the_error():
    def function(_stopped, _report):
        raise RuntimeError("failed")

    with pytest.raises(RuntimeError, match="failed"):
        call_abandonable(function, lambda: False)


def test_call_abandonable_checks_cancellation_only_in_calling_thread():
    caller = threading.current_thread()

    def should_stop():
        assert threading.current_thread() is caller
        return False

    def function(stopped, _report):
        return stopped()

    assert call_abandonable(function, should_stop) == (True, False)


def test_call_abandonable_does_not_wait_for_a_blocked_call():
    release = threading.Event()
    started = threading.Event()
    stop = threading.Event()
    seen_stop = []

    def blocked(stopped, _report):
        # A status call on a disconnected mount that does not return.
        started.set()
        release.wait(10)
        seen_stop.append(stopped())
        return "late"

    def stop_soon():
        started.wait(5)
        stop.set()

    threading.Thread(target=stop_soon, daemon=True).start()
    begin = time.monotonic()
    try:
        assert call_abandonable(blocked, stop.is_set) == (False, None)
        assert time.monotonic() - begin < 2
    finally:
        release.set()
    deadline = time.monotonic() + 5
    while not seen_stop and time.monotonic() < deadline:
        time.sleep(0.01)
    # The abandoned call learns that nobody waits for it any more.
    assert seen_stop == [True]


def test_abandonable_calls_are_bounded_until_blocked_io_finishes(monkeypatch):
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(utils, "_abandonable_slots", slots)
    started, release, stop = threading.Event(), threading.Event(), threading.Event()

    def blocked(_stopped, _report):
        started.set()
        release.wait(5)

    result = []
    caller = threading.Thread(
        target=lambda: result.append(call_abandonable(blocked, stop.is_set)))
    caller.start()
    try:
        assert started.wait(5)
        stop.set()
        caller.join(2)
        assert result == [(False, None)]
        with pytest.raises(RuntimeError, match="Too many background operations"):
            call_abandonable(blocked, lambda: False)
    finally:
        release.set()
        caller.join(5)
    assert slots.acquire(timeout=5)
    slots.release()


def test_abandonable_worker_reuses_thread_and_propagates_errors():
    worker = utils.AbandonableWorker("TestFilesystemWorker")
    try:
        first = worker.call(threading.get_ident, (), lambda: False)
        second = worker.call(threading.get_ident, (), lambda: False)
        assert first == second

        def fail():
            raise ValueError("read failed")

        with pytest.raises(ValueError, match="read failed"):
            worker.call(fail, (), lambda: False)
        assert worker.call(lambda: "ok", (), lambda: False) == (True, "ok")
    finally:
        worker.close()


def test_abandonable_worker_cancels_without_waiting_for_io():
    started, release, stop, finished = (threading.Event() for _ in range(4))
    worker = utils.AbandonableWorker("BlockedFilesystemWorker")

    def blocked():
        started.set()
        release.wait(5)
        finished.set()

    result = []
    caller = threading.Thread(
        target=lambda: result.append(worker.call(blocked, (), stop.is_set)))
    caller.start()
    try:
        assert started.wait(5)
        stop.set()
        caller.join(2)
        assert result == [(False, None)]
        with pytest.raises(RuntimeError, match="closed"):
            worker.call(lambda: None, (), lambda: False)
    finally:
        release.set()
        assert finished.wait(5)
        caller.join(5)
        worker.close()


def test_closing_abandonable_worker_unblocks_its_caller():
    started, release = threading.Event(), threading.Event()
    worker = utils.AbandonableWorker("ClosedFilesystemWorker")

    def blocked():
        started.set()
        release.wait(5)

    result = []
    caller = threading.Thread(
        target=lambda: result.append(worker.call(blocked, (), lambda: False)))
    caller.start()
    try:
        assert started.wait(5)
        worker.close()
        caller.join(2)
        assert result == [(False, None)]
    finally:
        release.set()
        caller.join(5)


def _fill_slots(monkeypatch, attribute, module=utils):
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(module, attribute, slots)
    assert slots.acquire(blocking=False)
    return slots


def _in_thread(function):
    result = []
    thread = threading.Thread(target=lambda: result.append(function()),
                              daemon=True)
    thread.start()
    return thread, result


def test_background_call_waits_for_a_free_slot(monkeypatch):
    slots = _fill_slots(monkeypatch, "_abandonable_slots")
    thread, result = _in_thread(
        lambda: call_abandonable(lambda _s, _p: "done", lambda: False))
    thread.join(0.3)
    assert thread.is_alive() and result == []
    slots.release()
    thread.join(5)
    assert result == [(True, "done")]


def test_waiting_for_a_slot_can_be_cancelled(monkeypatch):
    _fill_slots(monkeypatch, "_abandonable_slots")
    stop = threading.Event()
    called = []
    thread, result = _in_thread(
        lambda: call_abandonable(lambda _s, _p: called.append(1), stop.is_set))
    thread.join(0.3)
    assert thread.is_alive()
    stop.set()
    thread.join(2)
    assert result == [(False, None)] and called == []


def test_main_thread_never_waits_for_a_slot(monkeypatch):
    _fill_slots(monkeypatch, "_abandonable_slots")
    begin = time.monotonic()
    with pytest.raises(RuntimeError, match="Too many background operations"):
        call_abandonable(lambda _s, _p: None, lambda: False)
    with pytest.raises(RuntimeError, match="Too many background operations"):
        utils.AbandonableWorker("MainThreadWorker").call(
            lambda: None, (), lambda: False)
    assert time.monotonic() - begin < 0.5


def test_abandonable_worker_waits_for_a_slot_on_first_call(monkeypatch):
    slots = _fill_slots(monkeypatch, "_abandonable_slots")
    # Creating a worker takes no slot.
    worker = utils.AbandonableWorker("WaitingWorker")
    try:
        thread, result = _in_thread(
            lambda: worker.call(lambda: "ok", (), lambda: False))
        thread.join(0.3)
        assert thread.is_alive()
        slots.release()
        thread.join(5)
        assert result == [(True, "ok")]
    finally:
        worker.close()


def test_closing_a_worker_cancels_its_wait_for_a_slot(monkeypatch):
    _fill_slots(monkeypatch, "_abandonable_slots")
    worker = utils.AbandonableWorker("ClosedWaitingWorker")
    thread, result = _in_thread(
        lambda: worker.call(lambda: "ok", (), lambda: False))
    thread.join(0.3)
    assert thread.is_alive()
    worker.close()
    thread.join(2)
    assert result == [(False, None)]


def test_late_result_is_discarded_after_the_caller_stopped():
    release, discarded = threading.Event(), []
    stop = threading.Event()
    threading.Timer(0.2, stop.set).start()

    def slow(_stopped, _progress):
        release.wait(5)
        return "resource"

    assert call_abandonable(slow, stop.is_set,
                            discard=discarded.append) == (False, None)
    release.set()
    deadline = time.monotonic() + 5
    while not discarded and time.monotonic() < deadline:
        time.sleep(0.01)
    assert discarded == ["resource"]


def test_result_delivered_as_the_caller_stops_is_discarded():
    discarded, checks = [], []

    def should_stop():
        checks.append(1)
        if len(checks) <= 2:  # Both checks made while taking the slot.
            return False
        time.sleep(0.3)  # The result arrives meanwhile.
        return True

    assert call_abandonable(lambda _s, _p: "resource", should_stop,
                            discard=discarded.append) == (False, None)
    assert discarded == ["resource"]


def test_received_result_is_not_discarded():
    discarded = []
    assert call_abandonable(lambda _s, _p: "kept", lambda: False,
                            discard=discarded.append) == (True, "kept")
    assert discarded == []


def worker_thread_is(thread, worker):
    return worker.thread is thread


def test_abandonable_calls_reuse_idle_threads():
    def thread_of_call(name):
        def function(_stopped, _progress):
            thread = threading.current_thread()
            return thread, thread.name
        return call_abandonable(function, lambda: False, name=name)[1]

    first, first_name = thread_of_call("FirstCall")
    deadline = time.monotonic() + 5
    while not any(worker_thread_is(first, w) for w in utils._idle_threads):
        assert time.monotonic() < deadline
        time.sleep(0.01)
    second, second_name = thread_of_call("SecondCall")
    assert second is first
    assert (first_name, second_name) == ("FirstCall", "SecondCall")


def test_idle_threads_end_after_a_while(monkeypatch):
    monkeypatch.setattr(utils, "_IDLE_THREAD_SECONDS", 0.1)
    monkeypatch.setattr(utils, "_idle_threads", [])
    thread = call_abandonable(
        lambda _s, _p: threading.current_thread(), lambda: False)[1]
    thread.join(5)
    assert not thread.is_alive() and utils._idle_threads == []
