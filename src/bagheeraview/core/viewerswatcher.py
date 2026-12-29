"""
Follow the images that only the viewers show.

The main window shows what other programs do to the images of its view, but a
viewer may have another one: it keeps its image when the main window opens
another folder, and the folders of the images of a search are not watched.

Classes:
    ViewersWatcher: Shows in the viewers the changes of those images.
"""
import os

from PySide6.QtCore import QObject, QTimer, Slot

from . import trash
from .constants import IMAGE_EXTENSIONS
from .filesystemwatcher import FileSystemWatcher


class ViewersWatcher(QObject):
    """Shows in the viewers what other programs do to their images.

    It watches the folders of the images shown by the viewers that the main
    window does not watch. The images of its view are left to the window, also
    those of a search.
    """

    def __init__(self, window):
        """Initialize the watcher.

        Args:
            window (MainWindow): The window with the ``viewers`` and the
                ``fs_watcher`` of its view, not connected yet.
        """
        super().__init__(window)
        self._window = window
        self._stopped = False
        self._watcher = None  # Only created if it is needed.
        self._folders = set()  # Those of the images shown.
        self._watched = set()  # Those of them that the window does not watch.
        self._listed = None  # See _listed_images.
        self._deleted = set()
        self._written = set()  # The image may be another one.
        self._changed = set()
        self._folders_timer = self._create_timer(300, self.update_folders)
        # Many files may be deleted at once, with an event for each.
        self._events_timer = self._create_timer(150, self._apply_changes)
        self._connect(window.fs_watcher, self)

    def _create_timer(self, interval, slot):
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(interval)
        timer.timeout.connect(slot)
        return timer

    @staticmethod
    def _connect(watcher, receiver):
        """Send the events of the files of a watcher to an object."""
        watcher.file_created.connect(receiver.on_fs_file_created)
        watcher.file_deleted.connect(receiver.on_fs_file_deleted)
        watcher.file_moved.connect(receiver.on_fs_file_moved)
        watcher.file_modified.connect(receiver.on_fs_file_modified)
        watcher.file_attributes_changed.connect(
            receiver.on_fs_file_attributes_changed)

    def add_viewer(self, viewer):
        """Follow the images of a viewer until it is closed.

        Args:
            viewer (ImageViewer): The viewer.
        """
        viewer.image_shown.connect(self.schedule_update)
        viewer.destroyed.connect(self.schedule_update)
        self.schedule_update()

    @Slot()
    def schedule_update(self):
        """Look soon at the images shown, once for many changes of image."""
        # The viewers are destroyed after closing the application.
        if not self._stopped:
            self._folders_timer.start()

    @Slot()
    def update_folders(self):
        """Watch the folders of the images that the viewers show now."""
        images = {
            pane.controller.get_current_path(): pane.controller.loaded_mtime
            for pane in self._panes()}
        images.pop(None, None)
        self._folders = set(map(os.path.dirname, images))
        folders = {folder for folder in self._folders
                   if not self._window.fs_watcher.is_watching(folder)}
        if self._watcher is None:
            if not folders:
                return
            self._watcher = FileSystemWatcher(self, quiet=True)
            self._connect(self._watcher, self)
            # The window knows the images of a search.
            self._connect(self._watcher, self._window)
        for folder in self._watched - folders:
            self._watcher.remove_path(folder)
        new_folders = folders - self._watched
        for folder in new_folders:
            self._watcher.add_path(folder, recursive=False)
        # Something may have happened since they were loaded.
        self._watcher.check_files({
            path: mtime for path, mtime in images.items()
            if os.path.dirname(path) in new_folders})
        self._watched = folders

    def stop(self):
        """Stop watching, when the application is closed."""
        self._stopped = True
        self._folders_timer.stop()
        self._events_timer.stop()
        if self._watcher is not None:
            self._watcher.stop()

    def _panes(self):
        """Return the panes of the open viewers."""
        panes = []
        for viewer in list(self._window.viewers):
            try:
                if viewer.isVisible():
                    panes += viewer.panes
            except RuntimeError:  # Its window was deleted.
                continue
        return panes

    def _listed_images(self):
        """Return the images of all the viewers.

        They are looked for once for all the events that are waiting: another
        program may change many files.
        """
        if self._listed is None:
            self._listed = {path for pane in self._panes()
                            for path in pane.controller.image_list}
            QTimer.singleShot(0, self, self._forget_listed_images)
        return self._listed

    @Slot()
    def _forget_listed_images(self):
        self._listed = None

    def _is_followed(self, path):
        """Return whether a file is an image that only the viewers have."""
        return os.path.dirname(path) in self._folders \
            and path not in self._window._known_paths \
            and path in self._listed_images()

    @Slot(str)
    def on_fs_file_created(self, path):
        """Handle a new file, which may replace the image of a viewer."""
        if self._is_followed(path):
            self._deleted.discard(path)
            self.on_fs_file_modified(path)

    @Slot(str)
    def on_fs_file_deleted(self, path):
        """Handle a deleted file."""
        if self._is_followed(path):
            self._deleted.add(path)
            self._events_timer.start()

    @Slot(str)
    def on_fs_file_modified(self, path):
        """Handle a file with new contents."""
        # The viewers already show what the application writes.
        self._add_change(
            path, self._changed
            if path in self._window._paths_being_modified_by_app
            else self._written)

    @Slot(str)
    def on_fs_file_attributes_changed(self, path):
        """Handle a file with new tags, rating or date."""
        self._add_change(path, self._changed)

    def _add_change(self, path, changes):
        # The events of the changes arrive later than the others.
        if self._is_followed(path) and path not in self._deleted:
            changes.add(path)
            self._events_timer.start()

    @Slot(str, str)
    def on_fs_file_moved(self, old_path, new_path):
        """Handle a renamed file, which the viewers go on showing."""
        if self._is_followed(old_path) and \
                os.path.splitext(new_path)[1].lower() in IMAGE_EXTENSIONS and \
                not trash.is_trashed(new_path):
            self._apply_changes()
            images = self._listed_images()
            if new_path not in images:
                self._window.propagate_rename(old_path, new_path, defer=True)
                images.discard(old_path)
                images.add(new_path)
                self.schedule_update()  # It may be in another folder.
                return
        self.on_fs_file_deleted(old_path)
        self.on_fs_file_created(new_path)

    @Slot()
    def _apply_changes(self):
        """Show in the viewers what happened to their images."""
        self._events_timer.stop()
        deleted, self._deleted = self._deleted, set()
        written, self._written = self._written - deleted, set()
        changed, self._changed = self._changed - deleted, set()
        if not (deleted or written or changed):
            return
        self._forget_listed_images()
        listed = set()
        for viewer in {pane.viewer for pane in self._panes()}:
            listed.update(written.intersection(viewer.controller.image_list))
            viewer.forget_images(deleted)
            viewer.refresh_changed_images(written | changed, written)
        for path in listed:
            self._window.cache.invalidate_path(path)
        if listed:
            # The filmstrips show the new ones when they are ready.
            self._window._queue_thumbnail_refresh(listed)
