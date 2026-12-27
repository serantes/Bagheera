"""
Utility Module for Bagheera.

This module contains general-purpose utility functions and context managers
used throughout the application, such as file system helpers.

The maintenance tasks that remove the entries of deleted files share two of
them: check_paths, which tells a deleted file from one that is only out of
reach (an unmounted drive), and call_abandonable, which runs file system
checks so that the thread waiting for them can always stop at once.
"""
import ctypes
import importlib
import logging
import os
import queue
import stat
import struct
import threading
import time
from contextlib import contextmanager
from PySide6.QtDBus import (
    QDBusConnection, QDBusInterface, QDBusMessage
)
from PySide6.QtCore import QObject, QProcess, Qt, QThread, Slot

from .mounts import MountTable


logger = logging.getLogger(__name__)

SS_SERVICE = "org.freedesktop.ScreenSaver"
SS_PATH = "/org/freedesktop/ScreenSaver"
SS_IFACE = "org.freedesktop.ScreenSaver"

# Number of paths checked between two progress reports of check_paths.
_CHECK_PROGRESS_EVERY = 25

# How often call_abandonable looks for results and stop requests, in seconds.
_ABANDONABLE_POLL_SECONDS = 0.1
_MAX_ABANDONABLE_CALLS = 16
_abandonable_slots = threading.BoundedSemaphore(_MAX_ABANDONABLE_CALLS)
_SLOTS_FULL = "Too many background operations are waiting for storage"
# Idle daemon threads kept for later abandonable calls, and for how long.
_MAX_IDLE_THREADS = 8
_IDLE_THREAD_SECONDS = 30.0
_idle_threads = []
_idle_lock = threading.Lock()


class LazyModule:
    """A module imported when it is first used.

    For those slow to import that most sessions never need, at the top of a
    module that does::

        np = LazyModule("numpy")
    """

    def __init__(self, name):
        self.__name__ = name
        self._module = None

    def __getattr__(self, attribute):
        if self._module is None:
            self._module = importlib.import_module(self.__name__)
        return getattr(self._module, attribute)


def filter_hidden_entries(dirs, files, scan_hidden_dirs, scan_hidden_files):
    """Filter entries below a scan root, leaving the root itself explicit."""
    if not scan_hidden_dirs:
        dirs[:] = [name for name in dirs if not name.startswith(".")]
    if not scan_hidden_files:
        files[:] = [name for name in files if not name.startswith(".")]


def birth_time(path):
    """Return when a file was created in its file system.

    Args:
        path (str): File path.

    Returns:
        float | None: Seconds since the epoch, or ``None`` when the file is
        not found or its file system does not record it.
    """
    buffer = ctypes.create_string_buffer(256)  # struct statx
    try:
        # AT_FDCWD, no flags, STATX_BTIME
        if ctypes.CDLL(None).statx(-100, os.fsencode(path), 0, 0x800, buffer):
            return None
    except (AttributeError, OSError, ValueError, ctypes.ArgumentError):
        return None
    if not struct.unpack_from("=I", buffer, 0)[0] & 0x800:
        return None
    seconds, nanoseconds = struct.unpack_from("=qI", buffer, 80)
    return seconds + nanoseconds / 1e9 if seconds > 0 else None


def folder_is_available(folder):
    """Return whether a folder exists and has at least one entry.

    A missing file only proves that it was deleted when its folder is
    available: an unmounted drive or network share usually leaves an empty
    mount point, or no folder at all, and every file in it looks deleted.
    Cleanups of entries whose file no longer exists check the folder first.

    Args:
        folder (str | bytes): Folder path.

    Returns:
        bool: ``True`` when the folder can be listed and is not empty.
    """
    try:
        with os.scandir(folder) as entries:
            return next(entries, None) is not None
    except OSError:
        return False


class PathCheck:
    """The state of a set of paths, checked in advance (see check_paths).

    A path is "gone" only when it does not exist and its folder is
    available, or was deleted too. A path that cannot be reached (its folder is missing or
    empty, or the check failed with another error, e.g. a disconnected
    network mount) is "unavailable": nothing is known about it. A path that
    was not checked is neither.

    Attributes:
        gone (set): Paths known to no longer exist.
        unavailable (set): Paths that could not be checked.
    """

    def __init__(self):
        """Initialize an empty check."""
        # path -> (st_dev, st_ino, is_dir) of the existing paths.
        self._found = {}
        self.gone = set()
        self.unavailable = set()

    def exists(self, path):
        """Return whether a path was found."""
        return path in self._found

    def identity(self, path):
        """Return the ``(st_dev, st_ino)`` of an existing path, or ``None``."""
        found = self._found.get(path)
        return found[:2] if found else None

    def is_dir(self, path):
        """Return whether a path was found and is a folder."""
        found = self._found.get(path)
        return bool(found and found[2])

    def is_gone(self, path):
        """Return whether a path is known to no longer exist."""
        return path in self.gone


def check_paths(paths, should_stop=None, progress=None, follow_symlinks=True,
                devices=None):
    """Check which paths exist, telling deleted paths from unreachable ones.

    A path that does not exist is only "gone" when its folder is available
    (see folder_is_available), or when it is known that the folder was deleted
    or emptied, not left without its drive (see MountTable); each folder is
    checked once. Errors other than
    "not found" (permissions, a disconnected network mount...) make the path
    "unavailable".

    This can block for a long time on a slow or disconnected mount: run it
    with call_abandonable from a thread that must stay stoppable.

    Args:
        paths (Iterable[str]): Paths to check.
        should_stop (Callable[[], bool] | None): Polled between paths; the
            check ends early when it returns True.
        progress (Callable[[int, int], None] | None): Called with the number
            of paths checked and the total, every few paths and at the end.
        follow_symlinks (bool): Check the target of symbolic links. When
            False a symbolic link exists even if its target does not.
        devices (Mapping[str, Collection[int]] | None): The ``st_dev`` that
            the files had. Without it, the files of a folder that is missing
            or empty are always "unavailable".

    Returns:
        PathCheck | None: The result, or ``None`` when stopped.
    """
    # Sorted, so the paths of a folder are checked together.
    paths = sorted(set(paths))
    total = len(paths)
    result = PathCheck()
    folders = {}
    deleted_folders = {}
    mounts = None
    for done, path in enumerate(paths, start=1):
        if should_stop is not None and should_stop():
            return None
        try:
            st = os.stat(path, follow_symlinks=follow_symlinks)
            result._found[path] = (st.st_dev, st.st_ino,
                                   stat.S_ISDIR(st.st_mode))
        except (FileNotFoundError, NotADirectoryError):
            folder = os.path.dirname(path)
            available = folders.get(folder)
            if available is None:
                available = folders[folder] = folder_is_available(folder)
            path_devices = devices.get(path) if devices else None
            if not available and path_devices:
                key = (folder, frozenset(path_devices))
                available = deleted_folders.get(key)
                if available is None:
                    if mounts is None:
                        mounts = MountTable()
                    available = deleted_folders[key] = \
                        mounts.folder_was_deleted(*key)
            (result.gone if available else result.unavailable).add(path)
        except (OSError, ValueError):
            result.unavailable.add(path)
        if progress is not None and (done % _CHECK_PROGRESS_EVERY == 0
                                     or done == total):
            progress(done, total)
    return result


def acquire_slot(slots, should_stop, message, wait=None,
                 poll_seconds=_ABANDONABLE_POLL_SECONDS):
    """Take one of a limited number of background slots.

    Abandoned calls keep their slot until the blocked call returns, so the
    limit can be reached while storage is unavailable. A background thread
    then waits for a slot until ``should_stop`` returns True; the main thread
    never waits, so the interface cannot freeze.

    Args:
        slots (threading.Semaphore): The slots.
        should_stop (Callable[[], bool]): Polled while waiting.
        message (str): The error raised when not waiting.
        wait (bool | None): Whether to wait for a slot; ``None`` waits
            only outside the main thread.
        poll_seconds (float): How often should_stop is polled.

    Returns:
        bool: True when a slot was taken, False when stopped first.

    Raises:
        RuntimeError: No slot is free and the caller does not wait.
    """
    if wait is None:
        wait = threading.current_thread() is not threading.main_thread()
    if should_stop():
        return False
    if slots.acquire(blocking=False):
        pass
    elif not wait:
        raise RuntimeError(message)
    else:
        while not slots.acquire(timeout=poll_seconds):
            if should_stop():
                return False
    if should_stop():
        slots.release()
        return False
    return True


class _ReusableThread:
    """A daemon thread that runs abandonable calls one after another.

    Starting a thread for every call is slow when calls are many and short
    (one per image of a scan) and spreads the allocations of those calls
    over many malloc arenas. Idle threads wait for another call for a while
    and then end; they hold no slot while idle.
    """

    def __init__(self):
        self.jobs = queue.SimpleQueue()
        self.thread = threading.Thread(target=self._run, name="AbandonableIdle",
                                       daemon=True)
        self.thread.start()

    def _run(self):
        while True:
            try:
                job = self.jobs.get(timeout=_IDLE_THREAD_SECONDS)
            except queue.Empty:
                with _idle_lock:
                    if self in _idle_threads:
                        _idle_threads.remove(self)
                        return
                continue  # A call was given to this thread meanwhile.
            name, job = job
            threading.current_thread().name = name
            job()
            threading.current_thread().name = "AbandonableIdle"
            with _idle_lock:
                if len(_idle_threads) >= _MAX_IDLE_THREADS:
                    return
                _idle_threads.append(self)


def _run_in_daemon_thread(name, job):
    """Run ``job()`` in an idle reusable thread, or in a new one."""
    with _idle_lock:
        worker = _idle_threads.pop() if _idle_threads else None
    if worker is None:
        worker = _ReusableThread()
    worker.jobs.put((name, job))


def start_abandonable(job, name="AbandonableJob"):
    """Start ``job()`` in a daemon thread if an abandonable slot is free.

    Unlike call_abandonable, nobody waits for the job: it must publish its
    results and release what it holds by itself, and may outlive its owner
    when the file system blocks.

    Args:
        job (Callable[[], None]): The work to run.
        name (str): Name of the daemon thread while it runs the job.

    Returns:
        bool: True when started; False when every slot is taken.
    """
    slots = _abandonable_slots
    if not slots.acquire(blocking=False):
        return False

    def run():
        try:
            job()
        finally:
            slots.release()

    try:
        _run_in_daemon_thread(name, run)
    except BaseException:
        slots.release()
        raise
    return True


def call_abandonable(function, should_stop, on_progress=None,
                     name="AbandonableCall", wait_for_slot=None, discard=None):
    """Run a function in a daemon thread, waiting for it only until stopped.

    A file system call on a slow or disconnected mount can block for minutes
    and cannot be interrupted. The function runs in a daemon thread, so the
    calling thread (usually a QThread that must stop at shutdown) returns
    within a fraction of a second of ``should_stop`` returning True; the
    abandoned call ends on its own. The function must not hold locks or
    database transactions that other threads need. Concurrent calls are
    bounded; when the limit is reached, a background thread waits for a free
    slot until stopped, and the main thread gets an error instead. Daemon
    threads are reused once their call returns.

    Args:
        function (Callable): Called as ``function(stopped, progress)`` in
            the daemon thread. ``stopped()`` returns True once the caller
            stopped waiting; ``progress(*args)`` is relayed to on_progress.
        should_stop (Callable[[], bool]): Polled by the calling thread.
        on_progress (Callable | None): Called in the calling thread with
            the arguments given to ``progress``.
        name (str): Name of the daemon thread while it runs the function.
        wait_for_slot (bool | None): Wait cooperatively for capacity
            instead of raising when the limit is reached. ``None`` waits
            only outside the main thread.
        discard (Callable | None): Called with the result when the function
            returns after the caller stopped waiting, to release what the
            result holds (an open file, for example). It runs in the daemon
            thread or, when the result arrives as the caller stops, in the
            calling thread.

    Returns:
        tuple[bool, object]: ``(True, result)`` when the function returned,
        or ``(False, None)`` when stopped first.

    Raises:
        Exception: The exception raised by the function.
    """
    messages = queue.SimpleQueue()
    slots = _abandonable_slots
    # Set once the caller stopped waiting, even if the function still runs.
    abandoned = threading.Event()
    # Orders the delivery of a result with the caller giving up, so that a
    # result is either received or discarded, never lost.
    handover = threading.Lock()

    def stopped():
        return abandoned.is_set()

    def job():
        try:
            try:
                result = function(stopped,
                                  lambda *args: messages.put(("progress", args)))
            except Exception as exc:  # noqa: BLE001 - re-raised by the caller
                messages.put(("error", exc))
            else:
                with handover:
                    delivered = not abandoned.is_set()
                    if delivered:
                        messages.put(("done", result))
                if not delivered and discard is not None:
                    _discard_result(discard, result, name)
        finally:
            slots.release()

    if not acquire_slot(slots, should_stop, _SLOTS_FULL, wait_for_slot):
        return False, None
    try:
        _run_in_daemon_thread(name, job)
    except BaseException:
        slots.release()
        raise
    received = False
    try:
        while not should_stop():
            try:
                kind, payload = messages.get(timeout=_ABANDONABLE_POLL_SECONDS)
            except queue.Empty:
                continue
            if kind == "progress":
                if on_progress is not None:
                    on_progress(*payload)
            elif kind == "done":
                received = True
                return True, payload
            else:
                raise payload
        return False, None
    finally:
        with handover:
            abandoned.set()
        if not received and discard is not None:
            # A result delivered just before the caller gave up.
            while True:
                try:
                    kind, payload = messages.get_nowait()
                except queue.Empty:
                    break
                if kind == "done":
                    _discard_result(discard, payload, name)


def _discard_result(discard, result, name):
    try:
        discard(result)
    except Exception:  # noqa: BLE001 - nobody is left to receive it
        logger.exception("Could not release the abandoned result of %s", name)


class AbandonableWorker:
    """Run sequential filesystem calls without holding Qt or database resources.

    The worker reuses one daemon thread until closed. Calls must not use Qt
    objects, database handles or locks needed by other threads, since a
    blocked call can outlive its caller.
    """

    def __init__(self, name):
        self._name = name
        self._requests = queue.SimpleQueue()
        self._results = queue.SimpleQueue()
        self._closed = threading.Event()
        self._started = False

    def _start(self, should_stop):
        """Start the thread once a slot is free; False when stopped first."""
        requests, results, closed = self._requests, self._results, self._closed
        slots = _abandonable_slots

        def run():
            try:
                while not closed.is_set():
                    request = requests.get()
                    if request is None or closed.is_set():
                        return
                    function, args = request
                    try:
                        result = (True, function(*args))
                    except Exception as error:  # noqa: BLE001 - re-raised by caller
                        result = (False, error)
                    if not closed.is_set():
                        results.put(result)
            finally:
                slots.release()

        if not acquire_slot(slots, lambda: should_stop() or closed.is_set(),
                            _SLOTS_FULL):
            return False
        try:
            threading.Thread(target=run, name=self._name, daemon=True).start()
        except BaseException:
            slots.release()
            raise
        self._started = True
        return True

    def call(self, function, args, should_stop):
        """Return ``(False, None)`` on cancellation or ``(True, result)``.

        The worker thread starts on the first call, waiting for a free
        background slot as described in :func:`acquire_slot`.
        """
        if self._closed.is_set():
            raise RuntimeError("Background worker is closed")
        if should_stop():
            return False, None
        if not self._started and not self._start(should_stop):
            return False, None
        self._requests.put((function, args))
        while not should_stop() and not self._closed.is_set():
            try:
                success, result = self._results.get(timeout=_ABANDONABLE_POLL_SECONDS)
            except queue.Empty:
                continue
            if should_stop() or self._closed.is_set():
                self.close()
                return False, None
            if not success:
                raise result
            return True, result
        self.close()
        return False, None

    def close(self):
        """Stop after the current call without waiting for blocked I/O."""
        if not self._closed.is_set():
            self._closed.set()
            self._requests.put(None)


# How long closing a window or cancelling a task waits for a background
# thread asked to stop before letting it finish on its own (see stop_thread).
THREAD_STOP_WAIT_MS = 2000
# How long the application waits in total at exit for the threads still
# running before ending the process without them (see application_exit).
SHUTDOWN_WAIT_MS = 10000

_forced_exit = False


def _thread_running(thread):
    try:
        return thread.isRunning()
    except RuntimeError:  # C++ object already deleted
        return False


def wait_for_thread(thread, timeout_ms, process_events=True):
    """Wait for a QThread to finish, for at most ``timeout_ms``.

    Events are processed meanwhile, so the interface stays responsive.

    Returns:
        bool: Whether the thread finished.
    """
    deadline = time.monotonic() + max(0, timeout_ms) / 1000
    while _thread_running(thread):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        if process_events:
            from PySide6.QtWidgets import QApplication
            if QApplication.instance() is not None:
                QApplication.processEvents()
        try:
            thread.wait(max(1, min(50, int(remaining * 1000))))
        except RuntimeError:
            return True
    return True


class _LingeringThreads(QObject):
    """Keeps running QThreads alive once their owners stopped waiting.

    Destroying a running QThread aborts the process, and its owner (a
    window, a dialog) may be destroyed while the thread is still blocked in
    a file system or library call that cannot be interrupted.
    """

    def __init__(self):
        super().__init__()
        self.threads = set()
        # key -> (kind, limit, callback), see run_when_few_lingering.
        self.deferred = {}

    def add(self, thread):
        if thread in self.threads:
            return
        self.threads.add(thread)
        # Queued: finished is emitted from the thread itself, and dropping
        # the last reference there would destroy a running QThread.
        thread.finished.connect(self._release, Qt.QueuedConnection)

    @Slot()
    def _release(self):
        finished = self.sender()
        if finished in self.threads:
            # finished is emitted just before the thread ends.
            try:
                finished.wait(1000)
            except RuntimeError:
                pass
        for thread in [t for t in self.threads if not _thread_running(t)]:
            self.threads.discard(thread)
        for key, (kind, limit, callback) in list(self.deferred.items()):
            if self.deferred.get(key) is None or lingering_count(kind) >= limit:
                continue
            del self.deferred[key]
            try:
                callback()
            except RuntimeError:  # its owner was destroyed meanwhile
                logger.debug("Deferred start of %s dropped", kind.__name__)


_lingering = None


def _lingering_threads():
    global _lingering
    if _lingering is None:
        _lingering = _LingeringThreads()
    return _lingering


def linger(thread):
    """Let a QThread asked to stop finish on its own.

    The thread loses its parent, so destroying its former owner does not
    destroy it, and a reference is kept until it finishes. Its signals to
    destroyed receivers are dropped by Qt. The application waits for it at
    exit (see application_exit).
    """
    if not _thread_running(thread):
        return
    if QThread.currentThread() is not thread.thread():
        # setParent must run in the thread owning the object.
        logger.warning("Cannot detach %s from another thread", thread)
    elif thread.parent() is not None:
        thread.setParent(None)
    _lingering_threads().add(thread)


def lingering_threads():
    """Return the threads left to finish on their own and still running."""
    if _lingering is None:
        return []
    return [thread for thread in _lingering.threads if _thread_running(thread)]


# Threads of one class left to finish on their own before starting another
# of that class is deferred (see run_when_few_lingering).
MAX_LINGERING_PER_KIND = 4


def lingering_count(kind):
    """Return how many lingering threads are instances of ``kind``."""
    return sum(isinstance(thread, kind) for thread in lingering_threads())


def run_when_few_lingering(kind, callback, key, limit=MAX_LINGERING_PER_KIND):
    """Start background work unless too many threads of its kind linger.

    A thread that did not stop in time keeps running (see linger); work
    restarted repeatedly while storage is blocked would add one thread each
    time. When ``limit`` threads of ``kind`` linger, ``callback`` runs once
    one of them finishes instead. Only the latest callback of each ``key``
    is kept, and running one now drops the deferred one.

    Must be called from the main thread, where deferred callbacks also run.

    Args:
        kind (type): The QThread subclass the callback starts.
        callback (Callable[[], None]): Starts the work.
        key (Hashable): Identifies the work, e.g. its owner and purpose.
        limit (int): Lingering threads of ``kind`` allowed.

    Returns:
        bool: Whether the callback ran now.
    """
    registry = _lingering_threads()
    if lingering_count(kind) < limit:
        registry.deferred.pop(key, None)
        callback()
        return True
    logger.warning("%d %s threads are still blocked; deferring another",
                   limit, kind.__name__)
    registry.deferred[key] = (kind, limit, callback)
    return False


def cancel_deferred_starts():
    """Drop the work deferred by run_when_few_lingering (used at exit)."""
    if _lingering is not None:
        _lingering.deferred.clear()


def stop_thread(thread, request_stop=None, timeout_ms=THREAD_STOP_WAIT_MS,
                process_events=False):
    """Ask a QThread to stop and wait for it, for a bounded time.

    Args:
        thread (QThread | None): The thread.
        request_stop (Callable | None): Asks the thread to stop without
            waiting for it. Defaults to the thread's own request_stop.
        timeout_ms (int): How long to wait; 0 does not wait.
        process_events (bool): Process events while waiting. Off by
            default: callers are often closing a window or restarting a
            task, where handling other events could re-enter them.

    Returns:
        bool: Whether the thread finished. When it did not, it was left to
        finish on its own (see linger) and must not be waited for.
    """
    if thread is None:
        return True
    if request_stop is None:
        request_stop = getattr(thread, "request_stop", None)
    if request_stop is not None:
        request_stop()
    if wait_for_thread(thread, timeout_ms, process_events):
        return True
    if timeout_ms > 0:
        logger.warning(
            "%s did not stop within %d ms; it will finish on its own",
            thread.objectName() or type(thread).__name__, timeout_ms)
    linger(thread)
    return False


def request_forced_exit():
    """Ask application_exit to end the process without the usual cleanup.

    Used at shutdown when a background thread is still running: closing the
    databases it may be using, or destroying it, could crash the
    application. LMDB and SQLite keep their committed data when the
    process ends.
    """
    global _forced_exit
    _forced_exit = True


def forced_exit_requested():
    return _forced_exit


def application_exit(status):
    """End the application with ``status`` after its event loop returned."""
    if not _forced_exit:
        raise SystemExit(status)
    logger.warning("Exiting without waiting for the background threads")
    logging.shutdown()
    try:
        import sys
        sys.stdout.flush()
        sys.stderr.flush()
    finally:
        os._exit(status)


class PowerManager:
    """Keep the screen saver away while image viewers are open.

    Requests are counted, one per open viewer: the session stays inhibited
    while any request is active. Every request counts even when its D-Bus
    call fails (a later request retries the call), so a viewer whose request
    failed never releases the inhibition another viewer obtained.
    """
    _inhibit_counter = 0
    _inhibit_cookie = None

    @classmethod
    def inhibit(cls, application_name="Bagheera", reason="Running background tasks"):
        """Add a request; the first one (or a retry) asks the session."""
        cls._inhibit_counter += 1
        if cls._inhibit_cookie is not None:
            return

        try:
            iface = QDBusInterface(SS_SERVICE, SS_PATH, SS_IFACE,
                                   QDBusConnection.sessionBus())
            if not iface.isValid():
                logger.warning("Cannot inhibit the screen saver: invalid "
                               "D-Bus interface")
                return

            reply = iface.call("Inhibit", application_name, reason)
            if reply.type() == QDBusMessage.MessageType.ReplyMessage:
                args = reply.arguments()
                if args:
                    cls._inhibit_cookie = int(args[0]) & 0xFFFFFFFF
            else:
                logger.warning("Cannot inhibit the screen saver: %s",
                               reply.errorMessage())
        except Exception:
            logger.warning("Cannot inhibit the screen saver", exc_info=True)

    @classmethod
    def uninhibit(cls):
        """Drop a request; the last one releases the session."""
        if cls._inhibit_counter > 0:
            cls._inhibit_counter -= 1

        if cls._inhibit_counter != 0 or cls._inhibit_cookie is None:
            return

        cookie = int(cls._inhibit_cookie) & 0xFFFFFFFF

        # Does not work at all, so we use dbus-send instead. Leaving this here for reference.
        # try:
        #     msg = QDBusMessage.createMethodCall(
        #         SS_SERVICE, SS_PATH, SS_IFACE, "UnInhibit"
        #     )
        #     msg.setArguments([QDBusArgument(cookie, QMetaType.Type.UInt)])
        #     reply = QDBusConnection.sessionBus().call(msg)

        #     if reply.type() != QDBusMessage.MessageType.ErrorMessage:
        #         cls._inhibit_cookie = None
        #         return
        #     print(f"{i18nc("@info", "Error")} uninhibiting: {reply.errorName()} - {reply.errorMessage()}")
        # except Exception as e:
        #     print(f"{i18nc("@info", "Error")} uninhibiting (QDBusArgument): {e}")

        code = QProcess.execute("dbus-send", [
            "--session", "--type=method_call",
            f"--dest={SS_SERVICE}", SS_PATH,
            f"{SS_IFACE}.UnInhibit",
            f"uint32:{cookie}",
        ])
        if code == 0:
            cls._inhibit_cookie = None
        else:
            logger.warning("Cannot release the screen saver inhibition: "
                           "dbus-send exit code %s", code)


@contextmanager
def preserve_mtime(path_or_fd):
    """
    Context manager to preserve a file's access and modification times.

    This is useful when performing operations that might inadvertently update
    filesystem timestamps (such as metadata writes), but where the original
    timestamps should be retained. Supports paths and file descriptors.
    The filesystem change time (ctime) is managed by the operating system and
    cannot be restored by this context manager.

    Args:
        path_or_fd (str | int): The file path or file descriptor.

    Yields:
        None: Control is yielded back to the caller context.
    """
    if path_or_fd is None or (isinstance(path_or_fd, str) and not path_or_fd):
        raise ValueError("A file path or descriptor is required")
    stat_result = os.stat(path_or_fd)
    atime_ns = stat_result.st_atime_ns
    mtime_ns = stat_result.st_mtime_ns

    try:
        yield
    finally:
        os.utime(path_or_fd, ns=(atime_ns, mtime_ns))
