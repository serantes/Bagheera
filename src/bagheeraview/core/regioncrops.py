"""
Region thumbnails for Bagheera.

Crops the regions of an image into thumbnails of at most
REGION_THUMBNAIL_SIZE pixels (aspect ratio kept, never enlarged) and caches
them in memory and in the thumbnail LMDB environment.

A region thumbnail is keyed by the file identity, the region geometry and
the crop margin, never by the region name, and it is validated with the
image's ``st_mtime``. Renaming a region therefore never regenerates its
thumbnail, and writing regions (which keeps ``st_mtime``) does not
invalidate the thumbnails of the other regions of the image.

Images are decoded as the viewer does (EXIF orientation applied), so the
thumbnails match the boxes the viewer draws.

Classes:
    RegionCropJob: QRunnable producing the thumbnails of one image.
    RegionCropCache: Memory cache, persistence and job scheduling.

Functions:
    region_crop_key: Cache key of a region thumbnail.
    crop_box_pixels: Pixel rectangle of a region in an image.
    decode_scale: Scale an image can be decoded at for its regions.
    generate_region_crops: Crop the regions of an image file.
"""
import collections
import logging
import os

from PySide6.QtCore import (
    QObject, QRect, QRunnable, QSize, QThreadPool, QTimer, Qt, Signal, Slot)
from PySide6.QtGui import QImageIOHandler, QImageReader

from .constants import (
    APP_CONFIG, RAW_IMAGE_EXTENSIONS, REGION_CROP_MEMORY_BYTES,
    REGION_THUMBNAIL_MARGIN_DEFAULT, REGION_THUMBNAIL_MARGIN_MAX,
    REGION_THUMBNAIL_SIZE)

logger = logging.getLogger(__name__)

# Most files waiting for their thumbnails. Older requests are dropped when
# scrolling fast; they are requested again if they are painted again.
_MAX_QUEUED_FILES = 400


def region_thumbnail_margin(config=None):
    """Return the configured crop margin, as a percentage per side."""
    config = APP_CONFIG if config is None else config
    try:
        margin = int(config.get("region_thumbnail_margin",
                                REGION_THUMBNAIL_MARGIN_DEFAULT))
    except (TypeError, ValueError):
        margin = REGION_THUMBNAIL_MARGIN_DEFAULT
    return min(max(margin, 0), REGION_THUMBNAIL_MARGIN_MAX)


def region_crop_key(file_key, geom, margin):
    """Return the cache key of a region thumbnail.

    Args:
        file_key (str): File identity key (``"<dev>-<inode hex>"``).
        geom (str): Region geometry key.
        margin (int): Crop margin percentage.

    Returns:
        str: ``"<dev>-<inode hex>-<geometry>-m<margin>"``.
    """
    return f"{file_key}-{geom}-m{int(margin)}"


def _expanded_size(region, margin):
    factor = 1.0 + 2.0 * max(margin, 0) / 100.0
    return min(region.w * factor, 1.0), min(region.h * factor, 1.0)


def crop_box_pixels(region, image_width, image_height, margin=0):
    """Return the pixel rectangle of a region in an image.

    Args:
        region (Region): The region (normalized center and size).
        image_width (int): Image width in pixels.
        image_height (int): Image height in pixels.
        margin (int): Percentage of the region size added on each side.

    Returns:
        tuple[int, int, int, int] | None: ``(left, top, width, height)``
        clamped to the image, or ``None`` when it would be empty.
    """
    if image_width <= 0 or image_height <= 0:
        return None
    rel_w, rel_h = _expanded_size(region, margin)
    width = rel_w * image_width
    height = rel_h * image_height
    center_x = region.x * image_width
    center_y = region.y * image_height
    # Round the edges to the nearest pixel: floor/ceil would grow boxes by
    # a pixel on floating point noise (0.4 * 1.5 * 500 = 300.00000000000006).
    left = max(0, round(center_x - width / 2.0))
    top = max(0, round(center_y - height / 2.0))
    right = min(image_width, round(center_x + width / 2.0))
    bottom = min(image_height, round(center_y + height / 2.0))
    if right - left < 1 or bottom - top < 1:
        return None
    return left, top, right - left, bottom - top


def decode_scale(regions, image_width, image_height, margin=0,
                 size=REGION_THUMBNAIL_SIZE):
    """Return the scale an image can be decoded at for its regions.

    The scale is the smallest one that still gives every region ``size``
    pixels on its longest side (or its full resolution when it is smaller),
    so large images are not decoded at full size for small thumbnails.

    Args:
        regions (Iterable[Region]): Regions to crop.
        image_width (int): Width of the (oriented) image.
        image_height (int): Height of the (oriented) image.
        margin (int): Crop margin percentage.
        size (int): Thumbnail size.

    Returns:
        float: A scale in (0, 1].
    """
    scale = 0.0
    for region in regions:
        rel_w, rel_h = _expanded_size(region, margin)
        longest = max(rel_w * image_width, rel_h * image_height)
        if longest <= 0:
            continue
        scale = max(scale, min(1.0, size / longest))
        if scale >= 1.0:
            break
    return scale if scale > 0 else 1.0


def _read_oriented_image(path, regions, margin, size):
    """Decode an image with its orientation applied, scaled for its regions."""
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    stored_size = reader.size()
    if stored_size.isValid() and \
            reader.supportsOption(QImageIOHandler.ImageOption.ScaledSize):
        rotated = bool(reader.transformation() &
                       QImageIOHandler.Transformation.TransformationRotate90)
        oriented_w, oriented_h = (
            (stored_size.height(), stored_size.width()) if rotated
            else (stored_size.width(), stored_size.height()))
        scale = decode_scale(regions, oriented_w, oriented_h, margin, size)
        if scale < 0.999:
            # The scaled size applies to the stored image, before the
            # orientation transform.
            reader.setScaledSize(QSize(
                max(1, round(stored_size.width() * scale)),
                max(1, round(stored_size.height() * scale))))
    image = reader.read()
    if image.isNull() and reader.error() != \
            QImageReader.ImageReaderError.FileNotFoundError:
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        image = reader.read()
    if image.isNull() and \
            os.path.splitext(path)[1].lower() in RAW_IMAGE_EXTENSIONS:
        from .imagescanner import _read_embedded_jpeg_thumbnail
        preview = _read_embedded_jpeg_thumbnail(path, 4096)
        if preview is not None:
            image = preview
    return image


def generate_region_crops(path, regions, margin=0, size=REGION_THUMBNAIL_SIZE):
    """Crop the regions of an image file into thumbnails.

    The image is decoded once for all the regions.

    Args:
        path (str): Image path.
        regions (Iterable[Region]): Regions to crop.
        margin (int): Percentage of the region size added on each side.
        size (int): Largest side of the thumbnails. Smaller regions keep
            their size.

    Returns:
        dict[str, QImage]: Thumbnails by region geometry key. Regions that
        cannot be cropped are missing.
    """
    regions = list(regions)
    if not regions:
        return {}
    image = _read_oriented_image(path, regions, margin, size)
    if image is None or image.isNull():
        return {}
    crops = {}
    for region in regions:
        box = crop_box_pixels(region, image.width(), image.height(), margin)
        if box is None:
            continue
        crop = image.copy(QRect(*box))
        if crop.width() > size or crop.height() > size:
            crop = crop.scaled(size, size, Qt.KeepAspectRatio,
                               Qt.SmoothTransformation)
        crops[region.geom] = crop
    return crops


def _encode_png(image):
    """Encode a thumbnail as the thumbnail cache does."""
    from .imagescanner import ThumbnailCache
    return ThumbnailCache._image_to_bytes(image)


def _decode_png(data):
    """Decode a stored thumbnail as the thumbnail cache does."""
    from .imagescanner import decode_thumbnail_png
    return decode_thumbnail_png(data)


class _CancelToken:
    """Shared flag telling queued jobs to stop early."""
    __slots__ = ("cancelled",)

    def __init__(self):
        self.cancelled = False


class _JobSignals(QObject):
    """Signals of RegionCropJob (QRunnable cannot hold signals)."""
    finished = Signal(str, object, int)


class RegionCropJob(QRunnable):
    """Produce the thumbnails requested for one image.

    Stored thumbnails still valid for the image ``st_mtime`` are decoded;
    the others are cropped from the image (decoded once) and stored.
    """

    def __init__(self, signals, store, path, mtime, entries, margin,
                 generation, token):
        """Initialize the job.

        Args:
            signals (_JobSignals): Receives ``finished(path, results,
                generation)`` where results maps keys to a QImage, or to
                ``None`` when the region could not be cropped.
            store (ThumbnailCache | None): Thumbnail store.
            path (str): Image path.
            mtime (float): ``st_mtime`` of the image.
            entries (dict[str, Region]): Regions by thumbnail key.
            margin (int): Crop margin percentage.
            generation (int): Cache generation the job belongs to.
            token (_CancelToken): Cancellation flag.
        """
        super().__init__()
        self._signals = signals
        self._store = store
        self._path = path
        self._mtime = mtime
        self._entries = dict(entries)
        self._margin = margin
        self._generation = generation
        self._token = token

    def run(self):
        """Load or generate the thumbnails and report them."""
        results = {}
        try:
            if self._token.cancelled:
                return
            missing = {}
            for key, region in self._entries.items():
                record = self._store.get_region_crop(key) \
                    if self._store is not None else None
                if record is not None and abs(record[0] - self._mtime) < 0.001:
                    image = _decode_png(record[2])
                    if not image.isNull():
                        results[key] = image
                        continue
                missing[key] = region
            if missing and not self._token.cancelled:
                crops = generate_region_crops(
                    self._path, missing.values(), self._margin)
                for key, region in missing.items():
                    image = crops.get(region.geom)
                    results[key] = image
                    if image is not None and self._store is not None:
                        data = _encode_png(image)
                        if data:
                            self._store.set_region_crop(
                                key, self._mtime, self._path, data)
        except Exception:
            logger.exception("Error creating region thumbnails for %s",
                             self._path)
        finally:
            try:
                self._signals.finished.emit(
                    self._path, results, self._generation)
            except RuntimeError:
                pass  # The cache was destroyed meanwhile.


class RegionCropCache(QObject):
    """Region thumbnails in memory, backed by LMDB and generated on demand.

    ``get`` never blocks: when a thumbnail is not in memory it is requested
    and ``crop_ready`` is emitted once available. The newest requests (the
    thumbnails being painted) are served first.

    Signals:
        crop_ready(str): Key of a thumbnail now in memory (or that failed).
    """
    crop_ready = Signal(str)

    def __init__(self, store, thread_pool=None, parent=None):
        """Initialize the cache.

        Args:
            store (ThumbnailCache | None): Thumbnail store.
            thread_pool (QThreadPool | None): Pool running the jobs.
            parent (QObject | None): Parent object.
        """
        super().__init__(parent)
        self._store = store
        self._pool = thread_pool or QThreadPool.globalInstance()
        self._memory = collections.OrderedDict()  # key -> (mtime, image)
        self._memory_bytes = 0
        self._pending = {}  # key -> path, requested and not finished
        self._jobs = collections.OrderedDict()  # path -> queued job data
        self._running = {}  # path -> (mtime, keys)
        self._generation = 0
        self._token = _CancelToken()
        self._stopped = False
        self._signals = _JobSignals(self)
        self._signals.finished.connect(self._on_job_finished)
        self._dispatch_timer = QTimer(self)
        self._dispatch_timer.setSingleShot(True)
        self._dispatch_timer.setInterval(0)
        self._dispatch_timer.timeout.connect(self._dispatch)

    @staticmethod
    def margin():
        """Return the crop margin in use."""
        return region_thumbnail_margin()

    def key_for(self, file_regions, region):
        """Return the thumbnail key of a region of a file."""
        return region_crop_key(file_regions.file_key, region.geom,
                               self.margin())

    def get(self, key, path, mtime, region):
        """Return a thumbnail, requesting it when it is not in memory.

        Args:
            key (str): Thumbnail key.
            path (str): Image path.
            mtime (float): ``st_mtime`` of the image.
            region (Region): The region.

        Returns:
            QImage | None: The thumbnail, or ``None`` while it is being
            produced or when it could not be produced.
        """
        entry = self._memory.get(key)
        if entry is not None and abs(entry[0] - (mtime or 0)) < 0.001:
            self._memory.move_to_end(key)
            return entry[1]
        self.request(key, path, mtime, region)
        return None

    def has(self, key, mtime):
        """Return whether a thumbnail (or its failure) is in memory."""
        entry = self._memory.get(key)
        return entry is not None and abs(entry[0] - (mtime or 0)) < 0.001

    def is_pending(self, key):
        """Return whether a thumbnail is being produced."""
        return key in self._pending

    def request(self, key, path, mtime, region):
        """Ask for a thumbnail to be produced (newest requests go first)."""
        if self._stopped:
            return
        if key in self._pending:
            if path in self._jobs:
                self._jobs.move_to_end(path)
            return
        mtime = mtime or 0.0
        job = self._jobs.get(path)
        if job is None or abs(job["mtime"] - mtime) >= 0.001:
            if job is not None:
                for old_key in job["entries"]:
                    self._pending.pop(old_key, None)
            job = {"mtime": mtime, "entries": {}}
            self._jobs[path] = job
        job["entries"][key] = region
        self._pending[key] = path
        self._jobs.move_to_end(path)
        while len(self._jobs) > _MAX_QUEUED_FILES:
            _old_path, old_job = self._jobs.popitem(last=False)
            for old_key in old_job["entries"]:
                self._pending.pop(old_key, None)
        self._dispatch_timer.start()

    def _max_running(self):
        return max(1, self._pool.maxThreadCount() // 2)

    @Slot()
    def _dispatch(self):
        if self._stopped:
            return
        for path in reversed(list(self._jobs)):
            if len(self._running) >= self._max_running():
                break
            if path in self._running:
                continue
            job = self._jobs.pop(path)
            self._running[path] = (job["mtime"], set(job["entries"]))
            self._pool.start(RegionCropJob(
                self._signals, self._store, path, job["mtime"],
                job["entries"], self.margin(), self._generation, self._token))

    @Slot(str, object, int)
    def _on_job_finished(self, path, results, generation):
        mtime, keys = self._running.pop(path, (0.0, set()))
        if self._stopped:
            return
        if generation == self._generation:
            for key in keys:
                if self._pending.get(key) == path:
                    self._pending.pop(key, None)
                if key in results:
                    self._remember(key, mtime, results[key])
                    self.crop_ready.emit(key)
        self._dispatch_timer.start()

    def _remember(self, key, mtime, image):
        old = self._memory.pop(key, None)
        if old is not None and old[1] is not None:
            self._memory_bytes -= old[1].sizeInBytes()
        self._memory[key] = (mtime, image)
        if image is not None:
            self._memory_bytes += image.sizeInBytes()
        while self._memory_bytes > REGION_CROP_MEMORY_BYTES and \
                len(self._memory) > 1:
            _key, (_mtime, evicted) = self._memory.popitem(last=False)
            if evicted is not None:
                self._memory_bytes -= evicted.sizeInBytes()

    def clear(self):
        """Forget every thumbnail in memory and every pending request.

        Jobs already running finish, but their results are discarded.
        """
        self._generation += 1
        self._memory.clear()
        self._memory_bytes = 0
        self._jobs.clear()
        self._pending.clear()

    def stop(self):
        """Stop producing thumbnails (queued jobs return early)."""
        self._stopped = True
        self._token.cancelled = True
        self._dispatch_timer.stop()
        self.clear()
