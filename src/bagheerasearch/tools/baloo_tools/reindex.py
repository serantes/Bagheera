"""Make Baloo index a file again.

balooctl is not run, nor is the index written here: the Baloo daemon does
the work. "balooctl index" skips a file that is already in the index, so
with it the file has to be cleared first, and it is missing from the index
until it is read again. The daemon does not need that: when a file of its
folders is modified, it replaces everything the index has of it (dates,
name, tags, rating, comment, properties and text).

So the daemon is told that the file was modified, without modifying it: its
own modification time is set again, alone, which the kernel notifies to
the programs that watch the folder as a modification. The content and the
modification and access times do not change; the change time (ctime) does.
"""

import ctypes
import errno
import os
import time
from dataclasses import dataclass
from enum import Enum

import lmdb

from .baloo_tools import BalooTools
from .file_show import file_path_to_id

# The databases of the index that tell how the indexing of a file goes.
_TIME_DB = b"documenttimedb"
_QUEUE_DB = b"indexingleveldb"
_FAILED_DB = b"failediddb"

# Arguments of utimensat (fcntl.h and sys/stat.h).
_AT_FDCWD = -100
_UTIME_OMIT = (1 << 30) - 2

# Seconds Baloo has to notice the file: it waits from 5 to 10 s when the
# file was already modified in the last 2 minutes.
ANSWER_TIMEOUT = 30.0
# Seconds Baloo has to read the file once it is in its queue.
INDEX_TIMEOUT = 60.0
_POLL_INTERVAL = 0.1


class ReindexResult(Enum):
    """How the indexing of a file ended.

    Attributes:
        DONE: The file was indexed again.
        FAILED: Baloo could not read the content of the file.
        QUEUED: The file is still in the queue of Baloo, which will read it
            later (many files to index, or a computer on battery).
        NO_ANSWER: Baloo has not noticed the file: it does not index its
            folder, it is suspended or not running, or it is busy.
        CANCELLED: The wait was cancelled; Baloo may index the file.
    """
    DONE = "done"
    FAILED = "failed"
    QUEUED = "queued"
    NO_ANSWER = "no answer"
    CANCELLED = "cancelled"


class _Timespec(ctypes.Structure):
    _fields_ = [("tv_sec", ctypes.c_long), ("tv_nsec", ctypes.c_long)]


@dataclass(frozen=True)
class _IndexState:
    """What the index says about the indexing of a file.

    Attributes:
        ctime: The change time of the file in the index, if it is there.
        queued: Whether its content is waiting to be read.
        failed: Whether its content could not be read.
    """
    ctime: int | None = None
    queued: bool = False
    failed: bool = False


def _report_modified(path: str) -> int:
    """Make the kernel report that a file was modified, not modifying it.

    os.utime always sets both times, which is reported as a change of
    attributes: Baloo would only read the tags, the rating and the comment.

    Returns:
        The new change time of the file, in seconds as Baloo keeps it.

    Raises:
        OSError: The file cannot be read, or it is not the user's.
    """
    seconds, nanoseconds = divmod(os.stat(path).st_mtime_ns, 10**9)
    times = (_Timespec * 2)(_Timespec(0, _UTIME_OMIT), _Timespec(seconds, nanoseconds))
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.utimensat(_AT_FDCWD, ctypes.c_char_p(os.fsencode(path)), times, 0) != 0:
        number = ctypes.get_errno()
        raise OSError(number, os.strerror(number), path)
    return (os.stat(path).st_ctime_ns // 10**9) & 0xFFFFFFFF


def _index_state(tools: BalooTools, file_id: int) -> _IndexState:
    """Read the state of a file, in one transaction.

    Raises:
        lmdb.Error: The index cannot be read.
    """
    # A transaction cannot read a database opened after it began.
    dbs = {}
    for name in (_TIME_DB, _QUEUE_DB, _FAILED_DB):
        try:
            dbs[name] = tools._open_db(name)
        except lmdb.NotFoundError:
            pass
    key = file_id.to_bytes(8, "little")
    with tools.env.begin() as txn:
        values = {name: txn.get(key, db=db) for name, db in dbs.items()}
    times = values.get(_TIME_DB)
    return _IndexState(
        ctime=int.from_bytes(times[4:8], "little") if times and len(times) >= 8 else None,
        queued=values.get(_QUEUE_DB) is not None,
        failed=values.get(_FAILED_DB) is not None)


def reindex_file(path: str, cancelled=None, tools: BalooTools | None = None,
                 answer_timeout: float = ANSWER_TIMEOUT,
                 index_timeout: float = INDEX_TIMEOUT) -> ReindexResult:
    """Make Baloo index a file again and wait until it does.

    It takes about a second when Baloo is idle: call it from a thread. The
    Baloo daemon has to be running, and the folder has to be one of those it
    indexes.

    Args:
        path: The absolute path of the file or folder.
        cancelled: Called often; the wait ends when it returns True.
        tools: The reader of the index; a new one by default.
        answer_timeout: Seconds Baloo has to notice the file.
        index_timeout: Seconds Baloo has to read it after that.

    Raises:
        OSError: The file cannot be read, or its times cannot be set
            because it is not the user's or the disk is read only.
        lmdb.Error: The index cannot be read.
    """
    cancelled = cancelled or (lambda: False)
    tools = tools or BalooTools()
    file_id = file_path_to_id(path)
    if not file_id:
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), path)
    before = _index_state(tools, file_id)
    if before.ctime is not None:
        # The index has the change time in seconds: with a new one in the
        # same second, Baloo before 6.33 ignores the file, and the end of the
        # indexing could not be seen.
        while 0 <= time.time() - before.ctime < 1.1:
            if cancelled():
                return ReindexResult.CANCELLED
            time.sleep(_POLL_INTERVAL)
    changed = _report_modified(path)

    answered = False
    deadline = time.monotonic() + answer_timeout
    while True:
        if cancelled():
            return ReindexResult.CANCELLED
        state = _index_state(tools, file_id)
        if not answered:
            # In file systems without a change time, only the queue tells.
            answered = (state.queued and not before.queued) or (
                state.ctime is not None and state.ctime != before.ctime
                and state.ctime >= changed)
            if answered:
                deadline = time.monotonic() + index_timeout
        if answered and not state.queued:
            return ReindexResult.FAILED if state.failed else ReindexResult.DONE
        if time.monotonic() >= deadline:
            return ReindexResult.QUEUED if state.queued else ReindexResult.NO_ANSWER
        time.sleep(_POLL_INTERVAL)
