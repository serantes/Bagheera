"""
Utility Module for Bagheera.

This module contains general-purpose utility functions and context managers
used throughout the application, such as file system helpers.

The maintenance tasks that remove the entries of deleted files share two of
them: check_paths, which tells a deleted file from one that is only out of
reach (an unmounted drive), and call_abandonable, which runs file system
checks so that the thread waiting for them can always stop at once.
"""
import logging
import os
import queue
import stat
import threading
from contextlib import contextmanager
from PySide6.QtDBus import (
    QDBusConnection, QDBusInterface, QDBusMessage
)
from PySide6.QtCore import QProcess


logger = logging.getLogger(__name__)

SS_SERVICE = "org.freedesktop.ScreenSaver"
SS_PATH = "/org/freedesktop/ScreenSaver"
SS_IFACE = "org.freedesktop.ScreenSaver"

# Number of paths checked between two progress reports of check_paths.
_CHECK_PROGRESS_EVERY = 25

# How often call_abandonable looks for results and stop requests, in seconds.
_ABANDONABLE_POLL_SECONDS = 0.1


def filter_hidden_entries(dirs, files, scan_hidden_dirs, scan_hidden_files):
    """Filter entries below a scan root, leaving the root itself explicit."""
    if not scan_hidden_dirs:
        dirs[:] = [name for name in dirs if not name.startswith(".")]
    if not scan_hidden_files:
        files[:] = [name for name in files if not name.startswith(".")]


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
    available. A path that cannot be reached (its folder is missing or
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


def check_paths(paths, should_stop=None, progress=None, follow_symlinks=True):
    """Check which paths exist, telling deleted paths from unreachable ones.

    A path that does not exist is only "gone" when its folder is available
    (see folder_is_available); each folder is checked once. Errors other than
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

    Returns:
        PathCheck | None: The result, or ``None`` when stopped.
    """
    # Sorted, so the paths of a folder are checked together.
    paths = sorted(set(paths))
    total = len(paths)
    result = PathCheck()
    folders = {}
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
            (result.gone if available else result.unavailable).add(path)
        except (OSError, ValueError):
            result.unavailable.add(path)
        if progress is not None and (done % _CHECK_PROGRESS_EVERY == 0
                                     or done == total):
            progress(done, total)
    return result


def call_abandonable(function, should_stop, on_progress=None,
                     name="AbandonableCall"):
    """Run a function in a daemon thread, waiting for it only until stopped.

    A file system call on a slow or disconnected mount can block for minutes
    and cannot be interrupted. The function runs in a daemon thread, so the
    calling thread (usually a QThread that must stop at shutdown) returns
    within a fraction of a second of ``should_stop`` returning True; the
    abandoned call ends on its own. The function must not hold locks or
    database transactions that other threads need.

    Args:
        function (Callable): Called as ``function(stopped, progress)`` in
            the daemon thread. ``stopped()`` returns True once the caller
            stopped waiting; ``progress(*args)`` is relayed to on_progress.
        should_stop (Callable[[], bool]): Polled by the calling thread.
        on_progress (Callable | None): Called in the calling thread with
            the arguments given to ``progress``.
        name (str): Name of the daemon thread.

    Returns:
        tuple[bool, object]: ``(True, result)`` when the function returned,
        or ``(False, None)`` when stopped first.

    Raises:
        Exception: The exception raised by the function.
    """
    messages = queue.SimpleQueue()
    # Set once the caller stopped waiting, even if the function still runs.
    abandoned = threading.Event()

    def stopped():
        return abandoned.is_set() or should_stop()

    def target():
        try:
            result = function(stopped,
                              lambda *args: messages.put(("progress", args)))
            messages.put(("done", result))
        except Exception as exc:  # noqa: BLE001 - re-raised by the caller
            messages.put(("error", exc))

    threading.Thread(target=target, name=name, daemon=True).start()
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
                return True, payload
            else:
                raise payload
        return False, None
    finally:
        abandoned.set()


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
