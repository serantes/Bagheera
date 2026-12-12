"""Asking Baloo to index a file again, from the window with its information.

The Baloo daemon is never asked: the tests write in an index of their own
what it would write in the user's.
"""

import ctypes
import os
import struct
import threading
import time

import lmdb
import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from bagheeragui.gui.fileinfo import BalooInfoDialog, reindex_message
from bagheerasearch.tools.baloo_tools import reindex
from bagheerasearch.tools.baloo_tools.baloo_tools import BalooTools
from bagheerasearch.tools.baloo_tools.file_show import FileShow, file_path_to_id
from bagheerasearch.tools.baloo_tools.reindex import ReindexResult, reindex_file

IN_MODIFY = 0x2
IN_ALL_EVENTS = 0xFFF


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def index(tmp_path, monkeypatch):
    """An empty Baloo-like index, instead of the user's."""
    env = lmdb.open(str(tmp_path / "index"), max_dbs=20)
    monkeypatch.setattr(BalooTools, "_shared_env", env)
    monkeypatch.setattr(BalooTools, "_shared_dbs", {})
    for name in (reindex._TIME_DB, reindex._QUEUE_DB, reindex._FAILED_DB):
        env.open_db(name, create=True)
    yield env
    BalooTools._drop_read_txn()
    env.close()


@pytest.fixture
def song(tmp_path):
    path = tmp_path / "song.mp3"
    path.write_bytes(b"content")
    return str(path)


def _write(env, path, **values):
    """Write the change time of a file, or put it in a list or take it out."""
    key = file_path_to_id(path).to_bytes(8, "little")
    names = {"ctime": reindex._TIME_DB, "queued": reindex._QUEUE_DB, "failed": reindex._FAILED_DB}
    dbs = {name: env.open_db(names[name]) for name in values}
    with env.begin(write=True) as txn:
        for name, value in values.items():
            if name == "ctime":
                txn.put(key, bytes(4) + value.to_bytes(4, "little"), db=dbs[name])
            elif value:
                txn.put(key, b"", db=dbs[name])
            else:
                txn.delete(key, db=dbs[name])


def test_the_file_is_reported_as_modified_and_is_not(song):
    """Baloo reads only the tags and the like after a change of attributes."""
    os.utime(song, ns=(1_500_000_000_123_456_789, 1_400_000_000_987_654_321))
    before = os.stat(song)
    libc = ctypes.CDLL(None)
    watch = libc.inotify_init1(os.O_NONBLOCK)
    try:
        assert libc.inotify_add_watch(watch, os.fsencode(song), IN_ALL_EVENTS) >= 0
        changed = reindex._report_modified(song)
        events = os.read(watch, 4096)
    finally:
        os.close(watch)
    assert [struct.unpack_from("iIII", events, start)[1]
            for start in range(0, len(events), 16)] == [IN_MODIFY]
    after = os.stat(song)
    assert (after.st_mtime_ns, after.st_atime_ns, after.st_size, after.st_mode) == (
        before.st_mtime_ns, before.st_atime_ns, before.st_size, before.st_mode)
    assert changed == int(after.st_ctime)
    with pytest.raises(FileNotFoundError):
        reindex._report_modified(song + ".missing")


def test_waits_until_baloo_has_read_the_content(index, song, monkeypatch):
    _write(index, song, ctime=1000)
    threads = []

    def daemon():
        time.sleep(0.2)
        _write(index, song, ctime=2000, queued=True)
        time.sleep(0.4)
        _write(index, song, queued=False)

    def report(path):
        assert path == song
        threads.append(threading.Thread(target=daemon))
        threads[0].start()
        return 2000

    monkeypatch.setattr(reindex, "_report_modified", report)
    start = time.monotonic()
    assert reindex_file(song) is ReindexResult.DONE
    assert time.monotonic() - start >= 0.5
    threads[0].join()


@pytest.mark.parametrize("values, expected", [
    # A folder, or an empty file: there is no content to read.
    ({"ctime": 2000}, ReindexResult.DONE),
    ({"ctime": 2000, "failed": True}, ReindexResult.FAILED),
    ({"ctime": 2000, "queued": True}, ReindexResult.QUEUED),
    # The index has another change time, older than the new one.
    ({"ctime": 1500}, ReindexResult.NO_ANSWER),
    ({}, ReindexResult.NO_ANSWER),
])
def test_results(index, song, monkeypatch, values, expected):
    _write(index, song, ctime=1000)
    monkeypatch.setattr(reindex, "_report_modified",
                        lambda path: _write(index, path, **values) or 2000)
    assert reindex_file(song, answer_timeout=0.3, index_timeout=0.3) is expected


def test_a_file_without_a_new_change_time_is_followed_in_the_queue(index, song, monkeypatch):
    """Some file systems do not keep the change time."""
    _write(index, song, ctime=1000)
    threads = []

    def report(path):
        _write(index, path, queued=True)
        threads.append(threading.Timer(0.3, _write, (index, path), {"queued": False}))
        threads[0].start()
        return 1000

    monkeypatch.setattr(reindex, "_report_modified", report)
    assert reindex_file(song, answer_timeout=2, index_timeout=2) is ReindexResult.DONE
    threads[0].join()


def test_a_file_indexed_in_this_second_waits_for_the_next_one(index, song, monkeypatch):
    now = int(time.time())
    _write(index, song, ctime=now)
    reported = []

    def report(path):
        reported.append(time.time())
        _write(index, path, ctime=int(reported[0]))
        return int(reported[0])

    monkeypatch.setattr(reindex, "_report_modified", report)
    assert reindex_file(song) is ReindexResult.DONE
    assert reported[0] >= now + 1


def test_errors_and_cancellation(index, song, monkeypatch):
    with pytest.raises(FileNotFoundError):
        reindex_file(song + ".missing")
    monkeypatch.setattr(reindex, "_report_modified", lambda path: 2000)
    assert reindex_file(song, cancelled=lambda: True) is ReindexResult.CANCELLED


def _show(title):
    return FileShow(path="/music/song.mp3", file_id=1, db_id=1, indexed=True,
                    properties=[(15, title)], property_words={15: [title.lower()]})


def _wait_worker(dialog):
    loop = QEventLoop()
    timer = QTimer()
    timer.timeout.connect(lambda: dialog._worker is None and loop.quit())
    timer.start(10)
    QTimer.singleShot(10_000, loop.quit)
    loop.exec()
    timer.stop()
    assert dialog._worker is None


def _texts(dialog):
    table = dialog.table
    return [table.item(row, 2).text() for row in range(table.rowCount()) if table.item(row, 2)]


def test_dialog_shows_the_new_information(qapp):
    shows = [_show("Old"), _show("New")]
    asked = []

    def index_again(path, cancelled):
        asked.append(path)
        return ReindexResult.DONE

    dialog = BalooInfoDialog("/music/song.mp3", reader=lambda path: shows.pop(0),
                             reindexer=index_again, problem=lambda: "")
    assert "Old" in _texts(dialog)
    dialog.table.setCurrentCell(dialog.table.rowCount() - 1, 0)
    dialog.reindex_button.click()
    assert not dialog.reindex_button.isEnabled()
    assert dialog.message_label.text() == "Baloo is indexing the file…"
    _wait_worker(dialog)
    assert asked == ["/music/song.mp3"]
    assert "New" in _texts(dialog) and "Old" not in _texts(dialog)
    assert dialog.value_text.toPlainText() == ""
    assert dialog.message_label.text() == "Baloo has indexed the file again."
    assert dialog.reindex_button.isEnabled()
    dialog.close()


def test_dialog_says_why_the_file_is_not_indexed(qapp):
    def denied(path, cancelled):
        raise PermissionError(1, "Operation not permitted", path)

    dialog = BalooInfoDialog("/music/song.mp3", reader=lambda path: _show("Old"),
                             reindexer=denied, problem=lambda: "It is suspended.")
    dialog.reindex()
    _wait_worker(dialog)
    assert dialog.message_label.text() == "It is suspended."
    dialog._problem = lambda: ""
    dialog.reindex()
    _wait_worker(dialog)
    assert dialog.message_label.text() == (
        "The file could not be indexed again: Operation not permitted")
    assert "Old" in _texts(dialog)
    for result in ReindexResult:
        assert bool(reindex_message(result)) == (result is not ReindexResult.CANCELLED)
    dialog.close()


def test_closing_the_dialog_stops_the_wait(qapp):
    started = threading.Event()
    ended = []

    def wait(path, cancelled):
        started.set()
        while not cancelled():
            time.sleep(0.01)
        ended.append(path)
        return ReindexResult.CANCELLED

    dialog = BalooInfoDialog("/music/song.mp3", reader=lambda path: _show("Old"),
                             reindexer=wait, problem=lambda: "")
    dialog.show()
    dialog.reindex()
    assert started.wait(5)
    dialog.close()
    assert ended == ["/music/song.mp3"]
    QApplication.processEvents()
