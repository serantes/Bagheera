"""
File System Watcher Module for Bagheera Image Viewer.

This module provides functionality to monitor file system changes in real-time
using the watchdog library. It notifies the application about new, deleted, or
modified image files within watched directories, handling debouncing to ensure
stability during rapid file operations.

Classes:
    FileSystemWatcher: Coordinates file system monitoring and emits Qt signals.
"""
import os
import logging
import queue
import threading
try:
    from watchdog.observers import Observer
    from watchdog.events import (
        DirCreatedEvent, DirDeletedEvent, DirMovedEvent, FileClosedEvent,
        FileCreatedEvent, FileDeletedEvent, FileModifiedEvent, FileMovedEvent,
        FileSystemEventHandler)
    HAVE_WATCHDOG = True
    # Without the events of the files opened and read, the kernel does not
    # even send them: a scan of 10,000 images sent 20,000 of them to Python.
    # The changes of a folder are not asked for either, as each file created
    # or deleted in it has its own event.
    _WATCHED_EVENTS = [
        DirCreatedEvent, DirDeletedEvent, DirMovedEvent, FileClosedEvent,
        FileCreatedEvent, FileDeletedEvent, FileModifiedEvent, FileMovedEvent]
except ImportError:
    HAVE_WATCHDOG = False
from PySide6.QtCore import QObject, Signal, Slot, QTimer
from .constants import IMAGE_EXTENSIONS
from .embeddingcache import is_encodable
from .utils import THREAD_STOP_WAIT_MS

logger = logging.getLogger(__name__)


class FileSystemWatcher(QObject):
    """
    Monitors file system events (created, deleted, modified) for specified directories.
    Emits signals to notify the main application thread of changes.
    """

    # Signals emitted to the rest of the application
    # ---------------------------------------------

    file_created = Signal(str)
    file_deleted = Signal(str)
    file_modified = Signal(str)
    # Nothing was written in the file: its tags, rating, permissions or dates
    # changed.
    file_attributes_changed = Signal(str)
    # Internal, from the handler thread: path, whether the file was written.
    _file_modified_from_handler = Signal(str, bool)
    file_moved = Signal(str, str)
    monitoring_status_changed = Signal(bool)  # New: Signal for monitoring status
    monitoring_error = Signal(str)
    directory_moved = Signal(str, str)
    directory_modified = Signal(str)  # For changes that might not be specific files
    _directory_modified_from_handler = Signal(str)  # Internal, from handler thread
    # Internal, from the jobs thread: undo the bookkeeping of a failed job.
    _undo_requested = Signal(object)

    def __init__(self, parent=None, quiet=False):
        """
        Initializes the FileSystemWatcher.

        Args:
            parent (QObject, optional): The parent object. Defaults to None.
            quiet (bool): Do not print the folders being watched.
        """
        super().__init__(parent)
        self._quiet = quiet
        # Debounce queues {path: QTimer}; per instance, not shared by class.
        self._modified_events_queue = {}
        self._written_files = set()  # Those of the queue with new content.
        self._directory_events_queue = {}
        self._watched_directories = set()
        # path -> ObservedWatch, so single watches can be unscheduled without
        # re-walking (and re-adding inotify watches for) every other tree.
        self._watch_handles = {}
        self._recursive_watches = {}
        self._debounce_interval = 500  # milliseconds

        # The observer's schedule() walks the whole tree of a recursive
        # watch in the thread that calls it (inotify adds a watch for every
        # folder), holding the observer's lock: seconds on a slow mount.
        # Every call to the observer runs in this thread instead, in order.
        # The bookkeeping above stays in the watcher's thread and is updated
        # at once; a job that fails undoes its part (see _submit).
        # _watch_handles is only used in the jobs thread.
        self._jobs = queue.Queue()
        self._jobs_thread = None
        self._stopping = False
        # path -> token of the last job that scheduled it, so the undo of an
        # older failed job does not remove a watch requested again later.
        self._pending = {}
        self._undo_requested.connect(self._undo)

        if HAVE_WATCHDOG:
            self._observer = Observer()
            self._event_handler = self._Handler(self)
            self._observer.start()
            # Connect the internal signal to the debouncing slot
            self._file_modified_from_handler.connect(self._on_file_modified_debounced)
            self._directory_modified_from_handler.connect(
                self._on_directory_modified_debounced)
        else:
            self._observer = None  # Keep observer as None if watchdog is not available

    def _on_file_modified_debounced(self, path, written=True):
        """
        Slot to handle modified events from the watchdog thread.

        Implements a debouncing mechanism: if multiple modification events
        arrive for the same path within the interval, previous timers are
        reset to avoid redundant UI updates or heavy disk operations.

        Args:
            path (str): The path of the modified file.
            written (bool): Whether a program finished writing it. The event
                of a change is the same for the content and the attributes.
        """
        if written:
            self._written_files.add(path)
        # Debounce timer for modified events to avoid multiple signals for a single save
        if path in self._modified_events_queue:
            self._modified_events_queue[path].stop()
        else:
            # Ensure timer lives in the main thread (parent is self)
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(self._debounce_interval)
            timer.timeout.connect(lambda p=path: self._emit_modified_after_debounce(p))
            self._modified_events_queue[path] = timer
        self._modified_events_queue[path].start()

    def _on_directory_modified_debounced(self, path):
        """Coalesces directory events (a bulk copy sends hundreds of them)."""
        timer = self._directory_events_queue.get(path)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(self._debounce_interval)
            timer.timeout.connect(
                lambda p=path: self._emit_directory_after_debounce(p))
            self._directory_events_queue[path] = timer
        timer.start()

    def _emit_directory_after_debounce(self, path):
        timer = self._directory_events_queue.pop(path, None)
        if timer is not None:
            timer.deleteLater()
        self.directory_modified.emit(path)

    def _emit_modified_after_debounce(self, path):
        """
        Emits the signal of a modified file after the debounce period.

        Args:
            path (str): The path of the modified file.
        """
        # A file still being written looks like one whose attributes changed:
        # its content is announced when it is closed.
        written = path in self._written_files
        self._written_files.discard(path)
        (self.file_modified if written
         else self.file_attributes_changed).emit(path)
        if path in self._modified_events_queue:
            # Safely delete the QTimer object when done
            self._modified_events_queue[path].deleteLater()
            del self._modified_events_queue[path]

    def _print(self, message):
        if not self._quiet:
            print(message)

    def is_watching(self, path):
        """
        Returns whether the changes of the files of a directory are watched.

        Args:
            path (str): The directory path.
        """
        path = os.path.normpath(os.path.abspath(path))
        return any(
            path == watched or self._recursive_watches.get(watched, True)
            and path.startswith(watched.rstrip(os.sep) + os.sep)
            for watched in self._watched_directories)

    def add_path(self, path, recursive=True):
        """
        Adds a directory to be monitored.

        This method ensures that redundant watches are avoided by checking if
        the path is already covered by an existing watch or if it should
        consolidate multiple sub-watches into a single parent watch. The
        observer applies the watch later, in the jobs thread; a failure is
        reported with monitoring_error.

        Args:
            path (str): The directory path to monitor.
            recursive (bool): Whether to monitor the directory's descendants.
        """
        if not HAVE_WATCHDOG or self._observer is None:
            return

        # Normalize and expand path to ensure consistent comparison
        abs_path = os.path.normpath(os.path.abspath(os.path.expanduser(path)))

        # 1. Check if path is already covered by an existing watch (exact or parent)
        for watched in self._watched_directories:
            if abs_path == watched:
                previous = self._recursive_watches.get(watched, True)
                if previous == recursive:
                    return
                self._recursive_watches[watched] = recursive
                self._replace_mode(watched, recursive, previous)
                return
            parent_prefix = watched if watched.endswith(os.sep) else watched + os.sep
            if abs_path.startswith(parent_prefix) and \
               self._recursive_watches.get(watched, True):
                return  # Path is a subdirectory of an already watched directory

        old_monitoring_state = bool(self._watched_directories)

        # 2. Check if this new path covers existing watches (is a parent of them)
        # If so, consolidate them into this single parent watch
        child_prefix = abs_path if abs_path.endswith(os.sep) else abs_path + os.sep
        covered_children = [w for w in self._watched_directories
                            if w.startswith(child_prefix)] if recursive else []

        self._watched_directories.add(abs_path)
        if covered_children:
            self._recursive_watches[abs_path] = True
            children = {child: self._recursive_watches.pop(child, True)
                        for child in covered_children}
            self._watched_directories.difference_update(children)
            self._consolidate(abs_path, children)
            self._print(f"Consolidated monitoring at parent: {abs_path}")
        else:
            self._recursive_watches[abs_path] = recursive
            token = self._pending[abs_path] = object()
            self._submit(
                lambda: self._schedule(abs_path, recursive),
                lambda: self._forget(abs_path, token),
                f"Error scheduling watchdog for {abs_path}")
            self._print(f"Monitoring: {abs_path}")

        if not old_monitoring_state and self._watched_directories:
            self.monitoring_status_changed.emit(True)

    def check_files(self, files):
        """
        Tells what happened to some files before they were watched.

        They are looked at in the jobs thread, once the watches requested
        until now are applied.

        Args:
            files (dict[str, int | None]): The modification times that the
                files had, in nanoseconds, by their paths. None if they are
                not known.
        """
        def check():
            for path, mtime in files.items():
                try:
                    changed = os.stat(path).st_mtime_ns != mtime
                    if changed and mtime is not None:
                        self.file_modified.emit(path)
                except FileNotFoundError:
                    self.file_deleted.emit(path)

        if files:
            self._submit(check, None, "Error checking the files")

    def _replace_mode(self, path, recursive, previous):
        """Change the recursion of a watch; the old one stays if that fails."""
        # The undo of an earlier job that scheduled the path no longer
        # applies: this one watches it.
        self._pending[path] = object()

        def replace():
            new_watch = self._observe(path, recursive)
            try:
                self._unschedule(path)
            except Exception:
                self._observer.unschedule(new_watch)
                raise
            self._watch_handles[path] = new_watch

        def undo():
            if self._recursive_watches.get(path) == recursive:
                self._recursive_watches[path] = previous

        self._submit(replace, undo, f"Error updating watchdog for {path}")

    def _consolidate(self, path, children):
        """Watch a folder recursively instead of the watches inside it.

        Args:
            path (str): The folder.
            children (dict[str, bool]): The watches it replaces, with their
                recursion; they stay if the folder cannot be watched.
        """
        token = self._pending[path] = object()

        def consolidate():
            self._schedule(path, True)
            for child in children:
                try:
                    self._unschedule(child)
                except Exception:
                    logger.exception("Error unscheduling watchdog for %s", child)

        def undo():
            if self._forget(path, token):
                for child, child_recursive in children.items():
                    self._watched_directories.add(child)
                    self._recursive_watches[child] = child_recursive

        self._submit(consolidate, undo, f"Error scheduling watchdog for {path}")

    def _forget(self, path, token):
        """Undo the bookkeeping of a watch the observer could not apply.

        Args:
            path (str): The watched folder.
            token (object): The token of the failed job.

        Returns:
            bool: False when the folder was requested again meanwhile.
        """
        if self._pending.get(path) is not token:
            return False
        del self._pending[path]
        was_monitoring = bool(self._watched_directories)
        self._watched_directories.discard(path)
        self._recursive_watches.pop(path, None)
        if was_monitoring and not self._watched_directories:
            self.monitoring_status_changed.emit(False)
        return True

    def _submit(self, job, undo, error):
        """Run a call to the observer in the jobs thread.

        Args:
            job (callable): Calls the observer; runs in the jobs thread.
            undo (callable | None): Undoes the bookkeeping of the job when
                it fails; runs in the watcher's thread.
            error (str): Start of the error message.
        """
        if self._stopping:
            return
        if self._jobs_thread is None:
            self._jobs_thread = threading.Thread(
                target=self._run_jobs, name="FileSystemWatcherJobs",
                daemon=True)
            self._jobs_thread.start()
        self._jobs.put((job, undo, error))

    def _run_jobs(self):
        while True:
            item = self._jobs.get()
            try:
                if item is None:
                    return
                job, undo, error = item
                if self._stopping:
                    continue
                try:
                    job()
                except Exception as e:
                    message = f"{error}: {e}"
                    logger.exception(message)
                    self.monitoring_error.emit(message)
                    if undo is not None:
                        self._undo_requested.emit(undo)
            finally:
                self._jobs.task_done()

    @Slot(object)
    def _undo(self, undo):
        undo()

    def wait_for_jobs(self):
        """Wait until the observer has applied the requested watches.

        The undo of a failed job still needs the watcher's event loop.
        """
        if self._jobs_thread is not None:
            self._jobs.join()

    def _observe(self, path, recursive):
        """Ask the observer to watch a folder and return the watch."""
        try:
            return self._observer.schedule(
                self._event_handler, path, recursive=recursive,
                event_filter=_WATCHED_EVENTS)
        except TypeError:  # A watchdog older than the event filters.
            return self._observer.schedule(
                self._event_handler, path, recursive=recursive)

    def _schedule(self, path, recursive):
        """Watch a folder. Runs in the jobs thread."""
        self._watch_handles[path] = self._observe(path, recursive)

    def _unschedule(self, path):
        """Stop watching a folder. Runs in the jobs thread."""
        watch = self._watch_handles.get(path)
        if watch is not None:
            try:
                self._observer.unschedule(watch)
            except KeyError:  # already gone (e.g. directory deleted)
                pass
            self._watch_handles.pop(path, None)

    def remove_path(self, path):
        """
        Removes a directory from monitoring.

        Args:
            path (str): The directory path to stop monitoring.
        """
        if not HAVE_WATCHDOG or self._observer is None:
            return
        abs_path = os.path.normpath(os.path.abspath(os.path.expanduser(path)))
        if abs_path in self._watched_directories:
            old_monitoring_state = bool(self._watched_directories)
            self._pending.pop(abs_path, None)
            self._submit(lambda: self._unschedule(abs_path), None,
                         f"Error unscheduling watchdog for {abs_path}")
            self._watched_directories.remove(abs_path)
            self._recursive_watches.pop(abs_path, None)
            self._print(f"Stopped monitoring: {abs_path}")
            if HAVE_WATCHDOG and old_monitoring_state and not self._watched_directories:
                self.monitoring_status_changed.emit(False)

    def clear_paths(self):
        """Clears all monitored paths."""
        if not HAVE_WATCHDOG or not self._observer:
            return

        def clear():
            self._observer.unschedule_all()
            self._watch_handles.clear()

        old_monitoring_state = bool(self._watched_directories)
        self._submit(clear, None, "Error clearing the watchdog watches")
        self._pending.clear()
        self._watched_directories.clear()
        self._recursive_watches.clear()
        self._print("Cleared all monitored paths.")
        if old_monitoring_state:
            self.monitoring_status_changed.emit(False)

    def stop(self):
        """
        Stops the file system observer and cleans up active timers.
        """
        # The pending jobs are dropped. A job still walking a lost mount
        # holds the observer's lock, which stopping the observer needs too:
        # both are left behind then. watchdog's threads and the jobs thread
        # are daemon threads that do not use the application's databases.
        self._stopping = True
        jobs_done = True
        if self._jobs_thread is not None:
            self._jobs.put(None)
            self._jobs_thread.join(THREAD_STOP_WAIT_MS / 1000)
            jobs_done = not self._jobs_thread.is_alive()
            if not jobs_done:
                logger.warning("The file system watches were still being "
                               "applied; the observer is left running")
        if HAVE_WATCHDOG and self._observer and jobs_done:
            self._observer.stop()
            # Do not wait long for an emitter blocked on a lost mount either.
            self._observer.join(THREAD_STOP_WAIT_MS / 1000)
            if self._observer.is_alive():
                logger.warning("The file system observer did not stop in time")
        for timer in self._modified_events_queue.values():
            timer.stop()
        for timer in self._directory_events_queue.values():
            timer.stop()

        if HAVE_WATCHDOG:
            self._print("FileSystemWatcher stopped.")

    if HAVE_WATCHDOG:
        class _Handler(FileSystemEventHandler):
            """
            Custom event handler for watchdog events.

            Translates low-level file system events into high-level application
            signals, filtering for supported image types.
            """
            def __init__(self, watcher):
                """
                Initializes the handler with a reference to the main watcher.
                """
                super().__init__()
                self.watcher = watcher

            def on_created(self, event):
                """Called when a file or directory is created."""
                if event.is_directory:
                    self.watcher._directory_modified_from_handler.emit(event.src_path)
                    return
                if self._is_image_file(event.src_path):
                    self.watcher.file_created.emit(event.src_path)

            def on_deleted(self, event):
                """Called when a file or directory is deleted."""
                if event.is_directory:
                    self.watcher._directory_modified_from_handler.emit(event.src_path)
                    return
                if self._is_image_file(event.src_path):
                    self.watcher.file_deleted.emit(event.src_path)

            def on_moved(self, event):
                """Called when a file or directory is moved or renamed."""
                if event.is_directory:
                    self.watcher.directory_moved.emit(event.src_path, event.dest_path)
                    self.watcher._directory_modified_from_handler.emit(event.src_path)
                    self.watcher._directory_modified_from_handler.emit(event.dest_path)
                    return
                # A name that is not UTF-8 would arrive changed.
                if not is_encodable(event.dest_path):
                    self.on_deleted(event)
                elif not is_encodable(event.src_path):
                    if self._is_image_file(event.dest_path):
                        self.watcher.file_created.emit(event.dest_path)
                elif self._is_image_file(event.src_path) or \
                        self._is_image_file(event.dest_path):
                    self.watcher.file_moved.emit(event.src_path, event.dest_path)

            def on_closed(self, event):
                """Called when a file that was being written is closed."""
                if not event.is_directory and self._is_image_file(event.src_path):
                    # Same debounce as on_modified: one save sends both
                    # events and must produce a single signal.
                    self.watcher._file_modified_from_handler.emit(
                        event.src_path, True)

            def on_modified(self, event):
                """Called when the content or the attributes of a file change."""
                if not event.is_directory and self._is_image_file(event.src_path):
                    self.watcher._file_modified_from_handler.emit(
                        event.src_path, False)

            def _is_image_file(self, path):
                """
                Checks if a given path is an image that the window can show.

                Args:
                    path (str): The file path to check.
                """
                return os.path.splitext(path)[1].lower() in IMAGE_EXTENSIONS \
                    and is_encodable(path)
