"""
Image Controller Module for Bagheera.

This module provides the core logic for managing image state, including navigation,
loading, transformations (zoom, rotation), and look-ahead preloading for a smooth
user experience.

Classes:
    ImagePreloader: A QThread worker that loads the next image in the background.
    ImageController: A QObject that manages the image list, current state, and
                     interacts with the ImagePreloader.
"""
import os
import threading
import logging
import math
from PySide6.QtCore import QThread, Signal, QMutex, QWaitCondition, QObject, Qt, QSize
from .utils import call_abandonable, stop_thread
from PySide6.QtGui import QImage, QImageReader, QPixmap, QTransform
from .xmpmanager import XmpManager, add_regions_saved_listener
from .regionutils import (
    REGION_GEOMETRY_DECIMALS, oriented_pil_image, resolve_region_tag)
from .constants import (
    APP_CONFIG, AVAILABLE_FACE_ENGINES, AVAILABLE_PET_ENGINES, AVAILABLE_BODY_ENGINES,
    MEDIAPIPE_FACE_MODEL_PATH, MEDIAPIPE_FACE_MODEL_URL, MEDIAPIPE_OBJECT_MODEL_PATH,
    MEDIAPIPE_OBJECT_MODEL_URL, MEDIAPIPE_FACE_MODEL_SHA256,
    MEDIAPIPE_OBJECT_MODEL_SHA256, RATING_XATTR_NAME,
    _load_face_recognition
)
from .i18n import i18nc
from .metadatamanager import (
    XattrManager, change_file_tags, load_common_metadata)
from .modeldownload import ModelOperationCancelled, model_is_valid_cancellable

logger = logging.getLogger(__name__)

MIN_REGION_SIZE_PIXELS = 80

_face_recognition_module = None
_mediapipe_module = None
_mp_python = None
_mp_vision = None


class DetectionCancelled(Exception):
    """Region detection was cancelled before it could finish."""


def _check_detection_stop(should_stop):
    if should_stop is not None and should_stop():
        raise DetectionCancelled()


def _read_detection_image(loader, path, should_stop):
    if should_stop is None:
        return loader(path)
    completed, image = call_abandonable(
        lambda _stopped, _progress: loader(path), should_stop,
        name="DetectionImageRead", wait_for_slot=True)
    if not completed:
        raise DetectionCancelled()
    _check_detection_stop(should_stop)
    return image


def _validate_detection_model(path, digest, should_stop):
    try:
        return model_is_valid_cancellable(path, digest, should_stop)
    except ModelOperationCancelled as error:
        raise DetectionCancelled() from error


def read_image(path):
    """Decode an image with its orientation applied."""
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    return reader.read()


def _get_face_recognition():
    global _face_recognition_module
    if _face_recognition_module is None:
        _face_recognition_module = _load_face_recognition()
        if _face_recognition_module is None:
            raise ImportError("face_recognition is unavailable or unusable")
    return _face_recognition_module


def _get_mediapipe():
    global _mediapipe_module, _mp_python, _mp_vision
    if _mediapipe_module is None:
        import mediapipe as mp
        from mediapipe.tasks import python
        from mediapipe.tasks.python import vision
        _mediapipe_module, _mp_python, _mp_vision = mp, python, vision

    return _mediapipe_module, _mp_python, _mp_vision


def load_oriented_rgb(path):
    """Decode an image file for the region detectors.

    The EXIF orientation is applied, as the viewer does, so the regions
    found are relative to the image the viewer shows (rotated portrait
    photos included).

    Args:
        path (str): Image path.

    Returns:
        numpy.ndarray: RGB pixels with shape (height, width, 3).

    Raises:
        OSError: The file cannot be read by Pillow.
    """
    import PIL.Image
    import numpy as np
    with PIL.Image.open(path) as pil_img:
        return np.array(oriented_pil_image(pil_img).convert("RGB"))


def _load_mp_image(path):
    """
    Safely creates a mediapipe.Image from an image file path.
    Supports WebP and other formats by attempting PIL/Pillow loading first
    (with the EXIF orientation applied), falling back to
    mp.Image.create_from_file if needed.
    """
    mp, _, _ = _get_mediapipe()
    try:
        image_np = load_oriented_rgb(path)
        return mp.Image(image_format=mp.ImageFormat.SRGB, data=image_np)
    except Exception as e:
        logger.warning(f"PIL failed to load image '{path}' for MediaPipe, using fallback: {e}")
        return mp.Image.create_from_file(path)


def _ctime(path):
    """Return the ``st_ctime`` of a file, or -1.0 when it cannot be read.

    Writing tags, ratings or regions keeps ``st_mtime`` but always changes
    ``st_ctime``, so it tells whether preloaded metadata is still valid.
    """
    try:
        return os.stat(path).st_ctime
    except OSError:
        return -1.0


def _mtime_ns(path):
    """Returns the file's st_mtime_ns, or None if it cannot be read."""
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return None


def _region_key(region):
    """Return what identifies a stored region: its area, name and type.

    Only the last level of the name counts, the one written to the file. The
    area is rounded: in a photo with EXIF orientation it is converted when it
    is written and read, and the last decimals may change.
    """
    return (*(round(region.get(side) or 0.0, REGION_GEOMETRY_DECIMALS)
              for side in "xywh"),
            (region.get('name') or '').split('/')[-1],
            region.get('type', 'Face'))


def _read_file_regions(path):
    """Return the regions a file has now, or None if they cannot be read."""
    try:
        return XmpManager.load_regions(path, strict=True)
    except Exception as error:  # noqa: BLE001 - exiv2 raises its own errors
        logger.warning("Could not read the regions of %s: %s", path, error)
        return None


_detector_cache = threading.local()


def _cached_detector(key, create):
    """Returns a MediaPipe detector, creating it once per thread and config.

    Loading the .tflite model is expensive and batch region detection used
    to do it for every image. MediaPipe detectors are not thread-safe, so
    each thread keeps its own.
    """
    cache = getattr(_detector_cache, "detectors", None)
    if cache is None:
        cache = _detector_cache.detectors = {}
    detector = cache.get(key)
    if detector is None:
        # Silence MediaPipe warnings (stderr) during initialization
        stderr_fd = 2
        null_fd = os.open(os.devnull, os.O_WRONLY)
        save_fd = os.dup(stderr_fd)
        try:
            os.dup2(null_fd, stderr_fd)
            detector = create()
        finally:
            os.dup2(save_fd, stderr_fd)
            os.close(null_fd)
            os.close(save_fd)
        cache[key] = detector
    return detector


class ImagePreloader(QThread):
    """
    A worker thread to preload the next image in the sequence.

    This class runs in the background to load an image before it is needed,
    reducing perceived loading times during navigation.

    The tags, the rating and the regions stored in the XMP data are read
    too: reading the regions opens the file with exiv2, which the interface
    thread would otherwise do when the image is shown.

    Signals:
        image_ready(int, str, QImage, list, int, list, float): The index,
            path, image, tags, rating and regions (as read by
            XmpManager.load_regions) of a preloaded image, and the file's
            ``st_ctime`` before reading all of them (-1 when unknown).
    """
    image_ready = Signal(int, str, QImage, list, int, list, float)

    def __init__(self):
        """Initializes the preloader thread."""
        super().__init__()
        self.setObjectName("ImagePreloaderThread")
        self.path = None
        self.index = -1
        self.mutex = QMutex()
        self.condition = QWaitCondition()
        self._stop_flag = False
        self.current_processing_path = None

    def request_load(self, path, index):
        """
        Requests the thread to load a specific image.

        Args:
            path (str): The file path of the image to load.
            index (int): The index of the image in the main list.
        """
        self.mutex.lock()
        if self.current_processing_path == path:
            self.path = None
            self.mutex.unlock()
            return

        if self.path == path:
            self.index = index
            self.mutex.unlock()
            return

        self.path = path
        self.index = index
        self.condition.wakeOne()
        self.mutex.unlock()

    def request_stop(self):
        """Ask the worker thread to stop, without waiting for it."""
        self.mutex.lock()
        self._stop_flag = True
        self.condition.wakeOne()
        self.mutex.unlock()

    def stop(self):
        """Stops the worker thread, waiting for it for a bounded time."""
        stop_thread(self)

    def run(self):
        """
        The main execution loop for the thread.

        Waits for a load request, reads the image file, and emits the
        `image_ready` signal upon success.
        """
        while True:
            self.mutex.lock()
            self.current_processing_path = None
            while self.path is None and not self._stop_flag:
                self.condition.wait(self.mutex)

            if self._stop_flag:
                self.mutex.unlock()
                return

            path = self.path
            idx = self.index
            self.path = None
            self.current_processing_path = path
            self.mutex.unlock()

            if path:
                def load(stopped, _progress):
                    if stopped() or not os.path.exists(path):
                        return None
                    ctime = _ctime(path)
                    img = read_image(path)
                    if img.isNull() or stopped():
                        return None
                    res = load_common_metadata(path)
                    regions = XmpManager.load_regions(path)
                    return img, res.tags, res.rating, regions, ctime

                try:
                    completed, result = call_abandonable(
                        load, lambda: self._stop_flag, name="ImagePreload")
                    if completed and result is not None:
                        self.image_ready.emit(idx, path, *result)
                except Exception as e:
                    logger.warning(f"ImagePreloader failed to load {path}: {e}")


class ImageController(QObject):
    """
    Manages image list navigation, state, and loading logic.

    This controller is the central point for handling the currently displayed
    image. It manages the list of images, the current index, zoom/rotation/flip
    state, and uses an `ImagePreloader` to implement a look-ahead cache for
    the next image to provide a smoother user experience.

    Signals:
        metadata_changed (str, dict): The path, the tags and the rating of the
            image after changing them here.
        list_updated (int): The index after changing the list of images.
        regions_written (str): The path of the image, after another part of
            the application wrote its regions (from the thread that did it).
    """
    metadata_changed = Signal(str, dict)
    list_updated = Signal(int)
    regions_written = Signal(str)

    def __init__(self, image_list, current_index, initial_tags=None, initial_rating=0,
                 initial_image_future=None):
        """
        Initializes the ImageController.
        """
        super().__init__()
        self.image_list = image_list
        self.index = current_index
        self.zoom_factor = 1.0
        self.rotation = 0
        self.flip_h = False
        self.flip_v = False
        self.pixmap_original = QPixmap()
        self.regions = []
        # The regions the file had when they were read or saved (see
        # _merge_file_regions).
        self._file_regions = []
        self._current_tags = initial_tags if initial_tags is not None else []
        self._current_rating = initial_rating
        self._current_metadata_path = None
        self._loaded_path = None
        # Modification time of the file of the image shown, before reading it.
        self._loaded_mtime = None
        self.show_regions = False
        self._initial_image_future = initial_image_future
        self._initial_image_path = self.get_current_path()

        # Preloading
        self.preloader = ImagePreloader()
        self.preloader.image_ready.connect(self._handle_preloaded_image)
        self.preloader.start()
        self._cached_next_image = None
        self._cached_next_index = -1
        self._cached_next_regions = None
        self._cached_next_ctime = -1.0
        # The image shown before this one (see load_image).
        self._left_image = None
        self._saving_regions = False
        add_regions_saved_listener(self._on_regions_saved)

    def cleanup(self):
        """Stops the background preloader thread."""
        self.preloader.stop()
        self._current_metadata_path = None
        self._loaded_path = None
        self._current_tags = []
        self._current_rating = 0
        self._forget_preloaded_image()
        self._initial_image_future = None
        self._left_image = None

    @property
    def loaded_mtime(self):
        """The modification time of the file when the image was loaded.

        In nanoseconds, or None if the current image could not be loaded.
        """
        if self._loaded_path is None or \
                self._loaded_path != self.get_current_path():
            return None
        return self._loaded_mtime

    def is_outdated(self):
        """Return whether the file of the current image was written again.

        What the application writes in a file keeps its modification time,
        and the images it rotates are loaded again (see forget_image).
        """
        path = self.get_current_path()
        mtime = _mtime_ns(path) if path else None
        return mtime is not None and mtime != self.loaded_mtime

    def _forget_preloaded_image(self):
        """Free the image read ahead and its metadata."""
        self._cached_next_image = None
        self._cached_next_index = -1
        self._cached_next_tags = None
        self._cached_next_rating = None
        self._cached_next_regions = None
        self._cached_next_ctime = -1.0

    def forget_image(self, path):
        """Forget the image read from a file whose pixels changed on disk.

        The next load_image() reads it again. Rotating or flipping a file
        keeps its modification time, so it has to be told.

        Args:
            path (str): The file.

        Returns:
            bool: Whether it is the image shown.
        """
        left_image = getattr(self, "_left_image", None)
        if left_image is not None and left_image[0] == path:
            self._left_image = None
        if self._loaded_path != path:
            return False
        self._loaded_path = None
        # Its tags, rating and regions may have changed too.
        self._current_metadata_path = None
        return self.get_current_path() == path

    def rename_path(self, old_path, new_path):
        """Follow a renamed file, whose image and metadata are the same.

        Args:
            old_path (str): The path before the rename.
            new_path (str): The new path.

        Returns:
            bool: Whether it is the current image.
        """
        # A viewer navigating regions lists a path once per region.
        for position, path in enumerate(self.image_list):
            if path == old_path:
                self.image_list[position] = new_path
        if self._loaded_path == old_path:
            self._loaded_path = new_path
        if self._current_metadata_path == old_path:
            self._current_metadata_path = new_path
        left_image = getattr(self, "_left_image", None)
        if left_image is not None and left_image[0] == old_path:
            self._left_image = (new_path,) + left_image[1:]
        return self.get_current_path() == new_path

    def _preload_target_index(self):
        """Index to preload: the neighbour in the current browsing direction."""
        step = getattr(self, "_nav_step", 1)
        return (self.index + step) % len(self.image_list)

    def _trigger_preload(self):
        """Identifies the next image in the list and asks the preloader to load it."""
        if not self.image_list:
            return
        next_idx = self._preload_target_index()
        if next_idx == self.index:
            return

        if next_idx != self._cached_next_index:
            self.preloader.request_load(self.image_list[next_idx], next_idx)

    def _handle_preloaded_image(self, index, path, image, tags, rating,
                                regions=None, ctime=-1.0):
        """Slot to receive and cache the image and its metadata from the preloader.

        Args:
            index (int): The index of the preloaded image.
            path (str): The file path of the preloaded image.
            image (QImage): The preloaded image data.
            tags (list): Preloaded tags for the image.
            rating (int): Preloaded rating for the image.
            regions (list | None): Preloaded XMP regions of the image.
            ctime (float): ``st_ctime`` of the file before it was read (-1
                when unknown).
        """
        # The signal now emits (index, path, QImage, tags, rating)
        # Verify if the loaded path still corresponds to the next index
        if self.image_list:
            next_idx = self._preload_target_index()
            if self.image_list[next_idx] == path:
                self._cached_next_index = next_idx
                self._cached_next_image = image

                # Store preloaded metadata
                self._cached_next_tags = tags
                self._cached_next_rating = rating
                self._cached_next_regions = regions
                self._cached_next_ctime = ctime

    def get_current_path(self):
        """
        Gets the file path of the current image.

        Returns:
            str or None: The path of the current image, or None if the list is empty.
        """
        if 0 <= self.index < len(self.image_list):
            return self.image_list[self.index]
        return None

    def load_image(self):
        """
        Loads the current image into the controller's main pixmap.
        """
        path = self.get_current_path()

        # Optimization: Check if image is already loaded
        if path and self._loaded_path == path and not self.pixmap_original.isNull():
            # Ensure metadata is consistent with current path
            if self._current_metadata_path != path:
                res = load_common_metadata(path)
                self._current_tags, self._current_rating = res.tags, res.rating
                self._current_metadata_path = path

            self._trigger_preload()
            return True, False

        # Remember the image being left, so stepping back to it is instant,
        # and the browsing direction, so the preloader looks the right way.
        # The one left before is the image to load when stepping back.
        left_path = self._loaded_path
        previous = getattr(self, "_left_image", None)
        if left_path and not self.pixmap_original.isNull():
            self._left_image = (left_path, self.pixmap_original,
                                getattr(self, "_loaded_mtime", None))
        if self.image_list and left_path:
            n = len(self.image_list)
            prev_idx = getattr(self, "_last_loaded_index", -1)
            if 0 <= prev_idx < n and n > 2:
                self._nav_step = -1 if self.index == (prev_idx - 1) % n else 1
        self._last_loaded_index = self.index

        self.pixmap_original = QPixmap()
        self._loaded_path = None
        self.rotation = 0
        self.flip_h = False
        self.flip_v = False
        self.regions = []
        self._file_regions = []

        if not path:
            return False, False

        # Before reading the file: a change made meanwhile is noticed later.
        self._loaded_mtime = _mtime_ns(path)
        if previous is not None and previous[0] == path and path != left_path \
                and previous[2] is not None \
                and previous[2] == self._loaded_mtime:
            self.pixmap_original = previous[1]
            # Tags and ratings do not change the modification time.
            res = load_common_metadata(path)
            self._current_tags, self._current_rating = res.tags, res.rating
            self._current_metadata_path = path
            self._loaded_path = path
            self.load_regions()
            self._trigger_preload()
            return True, True

        # Check cache. What was preloaded is valid while the file's st_ctime is
        # the same: writing metadata and rotating the image always change it.
        preloaded_regions = None
        preloaded = None
        if self.index == self._cached_next_index and self._cached_next_image:
            stamp = getattr(self, "_cached_next_ctime", -1.0)
            if stamp >= 0 and _ctime(path) == stamp:
                preloaded = self._cached_next_image
                self._current_tags = self._cached_next_tags
                self._current_rating = self._cached_next_rating
                self._current_metadata_path = path
                preloaded_regions = getattr(self, "_cached_next_regions", None)
            # Clear cache to free memory as we have consumed the image
            self._forget_preloaded_image()
        if preloaded is not None:
            self.pixmap_original = QPixmap.fromImage(preloaded)
        else:
            future = self._initial_image_future
            self._initial_image_future = None
            image = (future.result() if future is not None
                     and path == self._initial_image_path
                     else read_image(path))
            if image.isNull():
                self._trigger_preload()
                return False, False
            self.pixmap_original = QPixmap.fromImage(image)

            # Load tags and rating if not already set for this path
            if self._current_metadata_path != path:
                res = load_common_metadata(path)
                self._current_tags, self._current_rating = res.tags, res.rating
                self._current_metadata_path = path

        self._loaded_path = path
        if preloaded_regions is None:
            self.load_regions()
        else:
            self.load_regions(preloaded_regions)
        self._trigger_preload()
        return True, True

    def load_regions(self, raw_regions=None):
        """
        Loads region definitions from XMP metadata and resolves short names to full
        tag paths.

        Args:
            raw_regions (list | None): The regions already read by the
                preloader (see ImagePreloader); read from the file when None.
        """
        path = self.get_current_path()
        if raw_regions is None:
            raw_regions = XmpManager.load_regions(path)
        self._file_regions = self._valid_regions(raw_regions)
        self.regions = [self._resolved_region(region)
                        for region in self._file_regions]

    def _valid_regions(self, raw_regions):
        """Return copies of the regions of a file, without the malformed and
        the repeated ones."""
        valid_regions = []
        seen_regions = set()
        for region in raw_regions or ():
            region = dict(region)
            # Validate geometry to discard malformed regions
            if not self._clamp_and_validate_region(region):
                continue

            # Check for exact duplicates based on geometry and name
            region_sig = (region.get('x'), region.get('y'), region.get('w'),
                          region.get('h'), region.get('name'))
            if region_sig in seen_regions:
                continue
            seen_regions.add(region_sig)
            valid_regions.append(region)
        return valid_regions

    def _resolved_region(self, region):
        """Return a copy of a region of the file with its full tag as name."""
        region = dict(region)
        self._resolve_region_name(region)
        return region

    def _resolve_region_name(self, region):
        """Replace the short name of a region with its tag, if known."""
        short_name = region.get('name', '')
        # If name is a short name (no slash) and we have tags on the image
        if short_name and '/' not in short_name and self._current_tags:
            # Use the image tag whose last level matches the short name.
            # When several match (e.g. 'Person/Joe' and 'Friends/Joe'),
            # the tags below the roots of the region type win.
            full_tag = resolve_region_tag(
                short_name, region.get('type'), self._current_tags)
            if full_tag:
                region['name'] = full_tag

    def _merge_file_regions(self, raw_regions):
        """Bring here what others changed in the regions of the file.

        The region browser, another viewer or another program can change the
        regions of the image while it is open. Saving the regions as they
        were read when it was loaded would undo those changes. The regions
        that the file had then (or the last time they were saved here) tell
        the changes made here, which are kept, from the ones made in the
        file, which are applied. The regions that did not change in the file
        stay the same objects.

        Args:
            raw_regions (list): The regions the file has now.

        Returns:
            bool: Whether the regions in memory changed.
        """
        file_regions = self._valid_regions(raw_regions)
        before = {_region_key(region) for region in self._file_regions}
        now = {_region_key(region) for region in file_regions}
        self._file_regions = file_regions
        removed = before - now
        added = [region for region in file_regions
                 if _region_key(region) not in before]
        if not removed and not added:
            return False
        here = {_region_key(region) for region in self.regions}
        # An area edited both here and in the file keeps what was done here.
        edited_here = {key[:4] for key in here - before}
        added = [region for region in added if _region_key(region) not in here
                 and _region_key(region)[:4] not in edited_here]
        merged = []
        for region in self.regions:
            key = _region_key(region)
            if key not in removed:
                merged.append(region)
                continue
            # A region renamed in the file takes its place.
            renamed = next((other for other in added
                            if _region_key(other)[:4] == key[:4]), None)
            if renamed is not None:
                added.remove(renamed)
                merged.append(self._resolved_region(renamed))
        merged.extend(self._resolved_region(region) for region in added)
        self.regions = merged
        return True

    def refresh_metadata(self, regions=False):
        """Read again the tags and the rating of the image from its file.

        Called when something else changed them: they are shown in the
        status bar and name the regions.

        Args:
            regions (bool): Read the regions again too. The changes made here
                and not saved yet are kept (see _merge_file_regions).

        Returns:
            bool: Whether something changed.
        """
        path = self._loaded_path
        if not path or path != self.get_current_path():
            return False
        res = load_common_metadata(path)
        changed = (list(self._current_tags), self._current_rating) != \
            (res.tags, res.rating)
        self._current_tags, self._current_rating = res.tags, res.rating
        self._current_metadata_path = path
        if regions:
            file_regions = _read_file_regions(path)
            if file_regions is not None:
                changed |= self._merge_file_regions(file_regions)
        if changed:
            # A tag that the file did not have before may name a region.
            for region in self.regions:
                self._resolve_region_name(region)
        return changed

    def save_regions(self):
        """
        Saves the current regions list to XMP metadata, storing only the short name.
        """
        path = self.get_current_path()
        if not path:
            return

        if path == getattr(self, "_loaded_path", None):
            file_regions = _read_file_regions(path)
            if file_regions is not None:
                self._merge_file_regions(file_regions)

        # Create a temporary list of regions with short names for saving to XMP
        regions_to_save = []
        seen_regions = set()

        for region in self.regions:
            region_copy = region.copy()
            # If the name is a hierarchical tag, save only the last part
            if 'name' in region_copy and region_copy['name']:
                region_copy['name'] = region_copy['name'].split('/')[-1]

            # Deduplicate to prevent file bloat
            region_sig = (
                region_copy.get('x'), region_copy.get('y'),
                region_copy.get('w'), region_copy.get('h'),
                region_copy.get('name')
            )
            if region_sig in seen_regions:
                continue
            seen_regions.add(region_sig)

            regions_to_save.append(region_copy)

        self._saving_regions = True
        try:
            saved = XmpManager.save_regions(path, regions_to_save)
        finally:
            self._saving_regions = False
        if saved:
            self._file_regions = self._valid_regions(regions_to_save)
        return saved

    def _on_regions_saved(self, path, _regions):
        """Tell that others wrote the regions of the image, from any thread."""
        if path == self._loaded_path and not self._saving_regions:
            self.regions_written.emit(path)

    def discard_region(self, region):
        """Take out a region that was not saved, e.g. a detected one that the
        user rejected."""
        self.regions = [other for other in self.regions if other is not region]

    def add_region(self, name, x, y, w, h, region_type="Face"):
        """Adds a new region. The full tag path should be passed as 'name'."""
        new_region = {
            'name': name,  # Expecting full tag path
            'x': x, 'y': y, 'w': w, 'h': h,
            'type': region_type
        }
        validated_region = self._clamp_and_validate_region(new_region)
        if validated_region:
            self.regions.append(validated_region)
            self.save_regions()

    def remove_region(self, region):
        """Removes a region and saves metadata."""
        if region in self.regions:
            self.regions.remove(region)
            self.save_regions()

    def toggle_tag(self, tag_name, add_tag):
        """Adds or removes a tag from the current image's xattrs.

        The other tags are the ones the file has now, not those read when the
        image was loaded: the tag editor, Bagheera Tags or any other program
        may have changed them since.

        Raises:
            OSError: The tags could not be read or written.
        """
        current_path = self.get_current_path()
        if not current_path:
            return

        known_tags = sorted(self._current_tags)
        tags = change_file_tags(
            current_path,
            lambda tags: tags | {tag_name} if add_tag else tags - {tag_name})
        self._current_tags = tags  # Update internal state
        if tags != known_tags:
            self._emit_metadata_changed(current_path)

    def _emit_metadata_changed(self, path):
        """Tell the tags and the rating of a file just changed here."""
        self.metadata_changed.emit(path, {'tags': self._current_tags,
                                          'rating': self._current_rating})

    def set_rating(self, new_rating):
        """Sets the rating of the current image, or removes it with None."""
        current_path = self.get_current_path()
        if not current_path:
            return
        try:
            value = str(new_rating) if new_rating is not None else None
            XattrManager.set_attribute(current_path, RATING_XATTR_NAME, value)
            self._current_rating = new_rating or 0
            self._emit_metadata_changed(current_path)
        except IOError as e:
            logger.error("Error setting rating for %s: %s", current_path, e)
            raise

    def _clamp_and_validate_region(self, region_data):
        """
        Clamps region coordinates to be within the [0, 1] range and ensures validity.
        Returns a validated region dictionary or None if invalid.
        """
        x = region_data.get('x', 0.5)
        y = region_data.get('y', 0.5)
        w = region_data.get('w', 0.0)
        h = region_data.get('h', 0.0)

        # Ensure all values are finite numbers to prevent propagation of NaN/Inf
        if not all(math.isfinite(val) for val in (x, y, w, h)):
            return None

        # Basic validation: width and height must be positive
        if w <= 0 or h <= 0:
            return None

        # Clamp width and height to be at most 1.0
        w = min(w, 1.0)
        h = min(h, 1.0)

        # Clamp center coordinates to ensure the box is fully within the image
        region_data['x'] = max(w / 2.0, min(x, 1.0 - w / 2.0))
        region_data['y'] = max(h / 2.0, min(y, 1.0 - h / 2.0))
        region_data['w'] = w
        region_data['h'] = h
        return region_data

    def _create_region_from_pixels(self, x, y, w, h, img_w, img_h, region_type):
        """
        Creates a normalized region dictionary from pixel coordinates.

        Args:
            x (float): Top-left x coordinate in pixels.
            y (float): Top-left y coordinate in pixels.
            w (float): Width in pixels.
            h (float): Height in pixels.
            img_w (int): Image width in pixels.
            img_h (int): Image height in pixels.
            region_type (str): The type of region (Face, Pet, Body).

        Returns:
            dict: Validated normalized region or None.
        """
        if w < MIN_REGION_SIZE_PIXELS or h < MIN_REGION_SIZE_PIXELS:
            return None

        if img_w <= 0 or img_h <= 0:
            return None

        if w <= 0 or h <= 0:
            return None

        new_region = {
            'name': '',
            'x': (x + w / 2) / img_w,
            'y': (y + h / 2) / img_h,
            'w': w / img_w,
            'h': h / img_h,
            'type': region_type
        }
        return self._clamp_and_validate_region(new_region)

    def _detect_faces_face_recognition(self, path, strict=False, should_stop=None):
        """Detects faces using the 'face_recognition' library."""
        try:
            face_recognition = _get_face_recognition()
        except Exception as e:
            logger.error(f"Failed to import face_recognition: {e}")
            if strict:
                raise
            return []

        new_faces = []
        try:
            image = _read_detection_image(load_oriented_rgb, path, should_stop)
            face_locations = face_recognition.face_locations(
                image, number_of_times_to_upsample=0)
            _check_detection_stop(should_stop)
            h, w, _ = image.shape
            for (top, right, bottom, left) in face_locations:
                box_w = right - left
                box_h = bottom - top
                validated_face = self._create_face_region_from_pixels(
                    left, top, box_w, box_h, w, h, 'Face'
                )
                if validated_face:
                    new_faces.append(validated_face)
        except DetectionCancelled:
            raise
        except Exception as e:
            if strict:
                raise
            print(f"Error during face_recognition detection: {e}")
        return new_faces

    def _detect_faces_mediapipe(self, path, strict=False, should_stop=None):
        """Detects faces using the 'mediapipe' library with the new Tasks API."""
        try:
            mp, python, vision = _get_mediapipe()
        except Exception as e:
            logger.error(f"Failed to import mediapipe: {e}")
            if strict:
                raise
            return []

        new_faces = []

        try:
            valid_model = _validate_detection_model(
                MEDIAPIPE_FACE_MODEL_PATH, MEDIAPIPE_FACE_MODEL_SHA256,
                should_stop)
        except OSError:
            if strict:
                raise
            logger.exception("Could not read MediaPipe face model")
            return new_faces
        if not valid_model:
            if strict:
                raise ValueError(f"MediaPipe model is missing or invalid: {MEDIAPIPE_FACE_MODEL_PATH}")
            logger.error("MediaPipe model is missing or invalid: %s (%s)",
                         MEDIAPIPE_FACE_MODEL_PATH, MEDIAPIPE_FACE_MODEL_URL)
            return new_faces

        try:
            base_options = python.BaseOptions(
                model_asset_path=MEDIAPIPE_FACE_MODEL_PATH)
            options = vision.FaceDetectorOptions(base_options=base_options,
                                                 min_detection_confidence=0.7)

            detector = _cached_detector(
                ("face", id(vision.FaceDetector), MEDIAPIPE_FACE_MODEL_PATH),
                lambda: vision.FaceDetector.create_from_options(options))

            mp_image = _read_detection_image(_load_mp_image, path, should_stop)
            detection_result = detector.detect(mp_image)
            _check_detection_stop(should_stop)

            if detection_result.detections:
                img_h, img_w = mp_image.height, mp_image.width
                for detection in detection_result.detections:
                    bbox = detection.bounding_box  # This is in pixels
                    validated_face = self._create_face_region_from_pixels(
                        bbox.origin_x, bbox.origin_y, bbox.width, bbox.height,
                        img_w, img_h, 'Face'
                    )
                    if validated_face:
                        new_faces.append(validated_face)

        except DetectionCancelled:
            raise
        except Exception as e:
            if strict:
                raise
            print(f"Error during MediaPipe detection: {e}")
        return new_faces

    def _create_face_region_from_pixels(self, x, y, w, h, img_w, img_h,
                                        region_type):
        return self._create_region_from_pixels(
            x, y, w, h, img_w, img_h, region_type)

    def _detect_objects_mediapipe(self, path, allowlist, max_results, region_type,
                                  strict=False, should_stop=None):
        """
        Generic method to detect objects using MediaPipe ObjectDetector.

        Args:
            path (str): Path to image file.
            allowlist (list): List of category names to detect.
            max_results (int): Maximum number of results to return.
            region_type (str): The 'type' label for the detected regions.
        """
        try:
            mp, python, vision = _get_mediapipe()
        except Exception as e:
            logger.error(f"Failed to import mediapipe: {e}")
            if strict:
                raise
            return []

        new_regions = []

        try:
            valid_model = _validate_detection_model(
                MEDIAPIPE_OBJECT_MODEL_PATH, MEDIAPIPE_OBJECT_MODEL_SHA256,
                should_stop)
        except OSError:
            if strict:
                raise
            logger.exception("Could not read MediaPipe object model")
            return new_regions
        if not valid_model:
            if strict:
                raise ValueError(f"MediaPipe model is missing or invalid: {MEDIAPIPE_OBJECT_MODEL_PATH}")
            logger.error("MediaPipe model is missing or invalid: %s (%s)",
                         MEDIAPIPE_OBJECT_MODEL_PATH, MEDIAPIPE_OBJECT_MODEL_URL)
            return new_regions

        try:
            base_options = python.BaseOptions(
                model_asset_path=MEDIAPIPE_OBJECT_MODEL_PATH)
            options = vision.ObjectDetectorOptions(
                base_options=base_options,
                score_threshold=0.5,
                max_results=max_results,
                category_allowlist=allowlist)

            detector = _cached_detector(
                ("object", id(vision.ObjectDetector), MEDIAPIPE_OBJECT_MODEL_PATH,
                 tuple(allowlist),
                 max_results),
                lambda: vision.ObjectDetector.create_from_options(options))

            mp_image = _read_detection_image(_load_mp_image, path, should_stop)
            detection_result = detector.detect(mp_image)
            _check_detection_stop(should_stop)

            if detection_result.detections:
                img_h, img_w = mp_image.height, mp_image.width
                for detection in detection_result.detections:
                    bbox = detection.bounding_box
                    validated_region = self._create_region_from_pixels(
                        bbox.origin_x, bbox.origin_y, bbox.width, bbox.height,
                        img_w, img_h, region_type
                    )
                    if validated_region:
                        new_regions.append(validated_region)

        except DetectionCancelled:
            raise
        except Exception as e:
            if strict:
                raise
            print(f"Error during MediaPipe {region_type} detection: {e}")
        return new_regions

    def _detect_pets_mediapipe(self, path, strict=False, should_stop=None):
        """Detects pets using the 'mediapipe' library object detection."""
        options = {}
        if strict:
            options["strict"] = True
        if should_stop is not None:
            options["should_stop"] = should_stop
        return self._detect_objects_mediapipe(
            path, ["cat", "dog"], 5, "Pet", **options)

    def _detect_bodies_mediapipe(self, path):
        """Detects bodies using the 'mediapipe' library object detection."""
        return self._detect_objects_mediapipe(path, ["person"], 10, "Body")

    def detect_faces(self, strict=False, should_stop=None):
        """
        Detects faces using a configured or available detection engine.

        The detection order is determined by the user's configuration and
        library availability, with a fallback mechanism.
        Raises DetectionCancelled when the optional stop callback returns True.
        """
        _check_detection_stop(should_stop)
        path = self.get_current_path()
        if not path:
            return []

        if not AVAILABLE_FACE_ENGINES:
            print(i18nc("@label", "No face detection libraries found. Install 'mediapipe' or 'face_recognition'."))
            return []

        preferred_engine = APP_CONFIG.get("face_detection_engine")

        # Create an ordered list of engines to try, starting with the preferred one.
        engines_to_try = []
        if preferred_engine in AVAILABLE_FACE_ENGINES:
            engines_to_try.append(preferred_engine)
        # Add other available engines as fallbacks.
        for engine in AVAILABLE_FACE_ENGINES:
            if engine not in engines_to_try:
                engines_to_try.append(engine)

        all_faces = []
        errors = []
        for engine in engines_to_try:
            _check_detection_stop(should_stop)
            if engine == "mediapipe":
                detector = self._detect_faces_mediapipe
            elif engine == "face_recognition":
                detector = self._detect_faces_face_recognition
            else:
                continue

            options = {}
            if strict:
                options["strict"] = True
            if should_stop is not None:
                options["should_stop"] = should_stop
            if strict:
                try:
                    all_faces = detector(path, **options)
                except DetectionCancelled:
                    raise
                except Exception as error:
                    logger.warning("Face detector %s failed: %s", engine, error)
                    errors.append(error)
                    continue
            else:
                all_faces = detector(path, **options)
            _check_detection_stop(should_stop)
            if all_faces:
                break  # Stop after the first successful detection.

        if strict and not all_faces and errors:
            raise RuntimeError(f"Face detection failed: {errors[-1]}") from errors[-1]
        return all_faces

    def detect_pets(self, strict=False, should_stop=None):
        """
        Detects pets using a configured or available detection engine.
        Raises DetectionCancelled when the optional stop callback returns True.
        """
        _check_detection_stop(should_stop)
        path = self.get_current_path()
        if not path:
            return []

        if not AVAILABLE_PET_ENGINES:
            print("No pet detection libraries found.")
            return []

        engine = APP_CONFIG.get("pet_detection_engine", "mediapipe")

        if engine == "mediapipe":
            options = {}
            if strict:
                options["strict"] = True
            if should_stop is not None:
                options["should_stop"] = should_stop
            return self._detect_pets_mediapipe(path, **options)

        if strict:
            raise ValueError(f"Unsupported pet detection engine: {engine}")
        return []

    def detect_bodies(self):
        """
        Detects bodies using a configured or available detection engine.
        """
        path = self.get_current_path()
        if not path:
            return []

        engine = APP_CONFIG.get("body_detection_engine", "mediapipe")

        if engine == "mediapipe" and "mediapipe" in AVAILABLE_BODY_ENGINES:
            return self._detect_bodies_mediapipe(path)

        return []

    def get_display_pixmap(self):
        """
        Applies current transformations (rotation, zoom, flip) to the original
        pixmap.

        Returns:
            QPixmap: The transformed pixmap ready for display.
        """
        if self.pixmap_original.isNull():
            return QPixmap()

        # Start with an identity transform
        transform = QTransform()

        # Apply rotation
        if self.rotation != 0:
            transform.rotate(float(self.rotation))

        # Apply flips
        if self.flip_h:
            transform.scale(-1, 1)
        if self.flip_v:
            transform.scale(1, -1)

        # Apply the cumulative transform to the original pixmap
        transformed_pixmap = self.pixmap_original.transformed(
            transform, Qt.TransformationMode.SmoothTransformation)

        # Apply scaling (zoom) separately after rotation and flips,
        # as scaling should be based on the *transformed* dimensions.
        # This is important: if you scale before rotation, the scaling
        # factors might be applied to the wrong axes.
        if self.zoom_factor != 1.0:
            new_size_f = transformed_pixmap.size() * self.zoom_factor
            new_size = QSize(int(new_size_f.width()), int(new_size_f.height()))
            scaled_pixmap = transformed_pixmap.scaled(
                new_size, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
            return scaled_pixmap
        else:
            return transformed_pixmap

    def rotate(self, angle):
        """
        Adds to the current rotation angle.

        Args:
            angle (int): The angle in degrees to add (e.g., 90 or -90).
        """
        self.rotation += angle

    def toggle_flip_h(self):
        """Toggles the horizontal flip state of the image."""
        self.flip_h = not self.flip_h

    def toggle_flip_v(self):
        """Toggles the vertical flip state of the image."""
        self.flip_v = not self.flip_v

    def first(self):
        """Navigates to the first image in the list."""
        if not self.image_list:
            return
        self.index = 0

    def last(self):
        """Navigates to the last image in the list."""
        if not self.image_list:
            return
        self.index = max(0, len(self.image_list) - 1)

    def next(self):
        """Navigates to the next image, wrapping around if at the end."""
        if not self.image_list:
            return
        self.index = (self.index + 1) % len(self.image_list)

    def prev(self):
        """Navigates to the previous image, wrapping around if at the beginning."""
        if not self.image_list:
            return
        self.index = (self.index - 1) % len(self.image_list)

    def update_list(self, new_list, new_index=None, current_image_tags=None,
                    current_image_rating=0):
        """
        Updates the internal image list and optionally the current index.

        This method is used to refresh the list of images the controller works
        with, for example, after a filter is applied in the main window.

        Args:
            new_list (list): The new list of image paths.
            new_index (int, optional): The new index to set. If None, the
                                       controller tries to maintain the current
                                       index, adjusting if it's out of bounds.
                                       Defaults to None.
        """
        self.image_list = new_list
        if new_index is not None:
            self.index = new_index

        if not self.image_list:
            self.index = -1
        elif self.index >= len(self.image_list):
            self.index = max(0, len(self.image_list) - 1)
        elif self.index < 0:
            self.index = 0

        # Update current image metadata
        if current_image_tags is not None:
            self._current_tags = current_image_tags
            self._current_rating = current_image_rating
            self._current_metadata_path = self.get_current_path()
        else:
            # Reload from disk if not provided to ensure consistency
            path = self.get_current_path()
            if path:
                res = load_common_metadata(path)
                self._current_tags, self._current_rating = res.tags, res.rating
                self._current_metadata_path = path
            else:
                self._current_tags = []
                self._current_rating = 0
                self._current_metadata_path = None

        self._cached_next_image = None
        self._cached_next_index = -1
        self._trigger_preload()
        self.list_updated.emit(self.index)

    def update_list_on_exists(self, new_list, new_index=None):
        """
        Updates the list only if the old list is a subset of the new one.

        This is a specialized update method used to prevent jarring navigation
        changes. For instance, when a single image is opened directly, the initial
        list contains only that image. When the rest of the directory is scanned
        in the background, this method ensures the list is only updated if the
        original image is still present, making the transition seamless.
        """
        if set(self.image_list) <= set(new_list):
            self.image_list = new_list
            if new_index is not None:
                self.index = new_index
            if self.index >= len(self.image_list):
                self.index = max(0, len(self.image_list) - 1)

        # Reload metadata for the current image to avoid stale/empty state
        path = self.get_current_path()
        if path:
            res = load_common_metadata(path)
            self._current_tags, self._current_rating = res.tags, res.rating
            self._current_metadata_path = path
        else:
            self._current_tags = []
            self._current_rating = 0
            self._current_metadata_path = None

        self._cached_next_image = None
        self._cached_next_index = -1
        self._trigger_preload()
        self.list_updated.emit(self.index)
