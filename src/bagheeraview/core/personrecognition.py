"""
Person Recognition and DB Persistence Module for Bagheera.

This module provides two main pieces of functionality:

* :func:`extract_face_encoding`: builds a compact feature vector from a
  single face region of an image.
* :class:`PersonRecognitionDB`: an LMDB-backed persistence layer that maps
  face encodings to person tags and performs nearest-neighbour matching.
* :func:`relocate_face_sources` and :func:`remove_face_sources`: keep the
  image each reference face comes from in step with the images the
  application renames, moves or deletes.

The primary encoding path uses the optional ``face_recognition`` library
(dlib 128-D vectors) when it is installed.  When the library is unavailable,
or fails to produce an encoding for a particular crop, a self-contained
mean-centred 32x32 grayscale descriptor is used as a fallback so that the
feature extraction never depends on optional dependencies.

Coordinates in ``face_region`` are normalized to the dimensions of the image
as the viewer shows it, with its EXIF orientation applied (the same
convention used by MediaPipe / face_recognition face detection in
:mod:`bagheeraview.core.imagecontroller`), so ``x`` and ``y`` represent the
center of the region and ``w`` / ``h`` its width and height.
"""
import json
import logging
import math
import os
import threading
import time
import uuid
from pathlib import Path

import lmdb
from PIL import Image

from .constants import (
    PERSON_RECOGNITION_PATH, PERSON_RECOGNITION_DB_NAME, HAVE_FACE_RECOGNITION,
    _load_face_recognition as _import_face_recognition
)
from .regionutils import oriented_pil_image
from .utils import LazyModule, call_abandonable

np = LazyModule("numpy")

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Module level constants
# ---------------------------------------------------------------------------

#: Default LMDB map size (1 GiB).
DEFAULT_MAP_SIZE = 1024 * 1024 * 1024

#: Maximum number of named LMDB databases.
DEFAULT_MAX_DBS = 512

#: Dimension of dlib / ``face_recognition`` feature vectors.
FACE_ENCODING_DIM = 128

#: Default matching tolerance for 128-D ``face_recognition`` vectors.
DEFAULT_FACE_TOLERANCE = 0.6

#: Matching tolerance used for fallback feature vectors of any other
#: dimensionality (e.g. the 1024-D grayscale descriptor).
DEFAULT_FALLBACK_TOLERANCE = 0.45

#: Side length (in pixels) of the square grayscale fallback descriptor.
FALLBACK_FEATURE_SIZE = 32

#: Minimum Intersection over Union for two face regions to be considered the
#: same face (matches the duplicate-detection threshold used by
#: :class:`~bagheeraview.core.imageviewer.ImageViewer`).
FACE_REGION_IOU_THRESHOLD = 0.7

#: Guard so the singleton factory is safe to call from several threads.
_instance_lock = threading.Lock()

#: Largest number of image paths matched against the raw stored records.
#: Renaming, moving or deleting a few images then never decodes every stored
#: encoding; more paths load the whole cache, which is decoded only once.
_RAW_MATCH_MAX_PATHS = 32


def _default_tolerance(encoding_dim):
    """Return the default matching tolerance for an encoding dimension.

    Args:
        encoding_dim (int): Dimensionality of the feature vector.

    Returns:
        float: Default Euclidean distance threshold for that dimensionality.
    """
    if encoding_dim == FACE_ENCODING_DIM:
        return DEFAULT_FACE_TOLERANCE
    return DEFAULT_FALLBACK_TOLERANCE


def _normalize_vector(values):
    """Coerce ``values`` into a validated 1-D float32 array.

    Args:
        values (iterable): Flat sequence of numbers.

    Returns:
        numpy.ndarray or None: A 1-D ``float32`` array, or ``None`` when the
        input is empty, is not flat, or contains non-finite entries.
    """
    if values is None:
        return None
    try:
        arr = np.asarray(values, dtype=np.float32)
    except (TypeError, ValueError):
        logger.debug("Rejecting encoding with non-numeric values")
        return None
    if arr.ndim != 1 or arr.size == 0:
        logger.debug("Rejecting encoding that is not a flat non-empty vector")
        return None
    if not np.all(np.isfinite(arr)):
        logger.debug("Rejecting encoding with NaN or infinite values")
        return None
    return arr


def _regions_iou(region_a, region_b):
    """Return the Intersection over Union of two centered normalized regions.

    Both regions use the ``x`` / ``y`` center plus ``w`` / ``h`` size
    convention, with coordinates normalized to the image dimensions.

    Args:
        region_a (dict): Region with keys ``x``, ``y``, ``w``, ``h``.
        region_b (dict): Region with keys ``x``, ``y``, ``w``, ``h``.

    Returns:
        float: IoU in the [0, 1] range (``0.0`` when the regions do not
        overlap).
    """
    a_x1 = region_a["x"] - region_a["w"] / 2
    a_y1 = region_a["y"] - region_a["h"] / 2
    a_x2 = region_a["x"] + region_a["w"] / 2
    a_y2 = region_a["y"] + region_a["h"] / 2

    b_x1 = region_b["x"] - region_b["w"] / 2
    b_y1 = region_b["y"] - region_b["h"] / 2
    b_x2 = region_b["x"] + region_b["w"] / 2
    b_y2 = region_b["y"] + region_b["h"] / 2

    inter_width = max(0.0, min(a_x2, b_x2) - max(a_x1, b_x1))
    inter_height = max(0.0, min(a_y2, b_y2) - max(a_y1, b_y1))
    intersection = inter_width * inter_height
    area_a = max(0.0, a_x2 - a_x1) * max(0.0, a_y2 - a_y1)
    area_b = max(0.0, b_x2 - b_x1) * max(0.0, b_y2 - b_y1)
    union = area_a + area_b - intersection
    if union <= 0:
        return 0.0
    return intersection / union


# Lazy, process-wide import of the optional face_recognition dependency.
_face_recognition_module = None
_face_recognition_checked = False


def _source_path(record):
    """Return the normalized path of the image a stored record comes from.

    Args:
        record (dict or None): A stored face record.

    Returns:
        str or None: The absolute image path, or ``None`` when the record
        does not store its origin.
    """
    source = record.get("source") if isinstance(record, dict) else None
    path = source.get("path") if isinstance(source, dict) else None
    return os.path.abspath(path) if path else None


def _load_face_recognition():
    """Import and cache the optional ``face_recognition`` module.

    The import is attempted only once per process; a missing dependency is
    not treated as an error.

    Returns:
        module or None: The ``face_recognition`` module, or ``None`` when it
        is not installed.
    """
    global _face_recognition_module, _face_recognition_checked
    if HAVE_FACE_RECOGNITION and not _face_recognition_checked:
        _face_recognition_module = _import_face_recognition()
        _face_recognition_checked = True
    return _face_recognition_module


def extract_face_encoding(image_path, face_region):
    """Extract a feature encoding vector for a face region in an image.

    Args:
        image_path (str): Path to the image file.
        face_region (dict): Normalized region with keys ``x``, ``y`` (center),
            ``w`` and ``h`` (width/height), all in the [0, 1] range.

    Returns:
        list[float] or None: The feature vector, or ``None`` when the region
        is invalid, the image cannot be read, or encoding fails.

    Notes:
        The face is cropped from the image with its EXIF orientation
        applied, as the viewer shows it and the detection engines in
        :mod:`bagheeraview.core.imagecontroller` see it, so rotated images
        (portrait photos) give an upright face at the stored coordinates.
    """
    if not image_path or not face_region or not isinstance(face_region, dict):
        return None
    if not os.path.isfile(image_path):
        return None
    try:
        with Image.open(image_path) as img:
            return _encode_face_region(oriented_pil_image(img), face_region)
    except (OSError, ValueError) as exc:
        logger.error("Error extracting face encoding for %s: %s", image_path, exc)
        return None


def _read_encoding_image(image_path):
    if not image_path or not os.path.isfile(image_path):
        return None
    with Image.open(image_path) as img:
        oriented = oriented_pil_image(img)
        oriented.load()
        return oriented


def extract_face_encodings(image_path, face_regions, should_stop=None):
    """Like :func:`extract_face_encoding` for several regions of one image.

    The image is opened, decoded and oriented once for all regions.
    When ``should_stop`` is provided, the image read can be abandoned and
    cancellation is checked between encodings.

    Returns:
        list | None: One encoding (or ``None``) per region, in the same
        order, or ``None`` if cancelled.
    """
    if should_stop is not None and should_stop():
        return None
    regions = list(face_regions or [])
    if not regions:
        return []
    try:
        if should_stop is None:
            oriented = _read_encoding_image(image_path)
        else:
            completed, oriented = call_abandonable(
                lambda _stopped, _progress: _read_encoding_image(image_path),
                should_stop, name="FaceEncodingImageRead", wait_for_slot=True)
            if not completed:
                return None
        if oriented is None:
            if should_stop is not None and should_stop():
                return None
            return [None] * len(regions)
        with oriented:
            encodings = []
            for region in regions:
                if should_stop is not None and should_stop():
                    return None
                encodings.append(_encode_face_region(oriented, region)
                                 if isinstance(region, dict) else None)
            if should_stop is not None and should_stop():
                return None
            return encodings
    except (OSError, ValueError) as exc:
        logger.error("Error extracting face encodings for %s: %s", image_path, exc)
        return [None] * len(regions)


def _encode_face_region(img, face_region):
    """Encodes one normalized face region of an open PIL image."""
    try:
        x = float(face_region.get("x"))
        y = float(face_region.get("y"))
        w = float(face_region.get("w"))
        h = float(face_region.get("h"))
    except (TypeError, ValueError):
        logger.debug("Invalid face_region values in %s", face_region)
        return None

    if w <= 0 or h <= 0 or not all(
            math.isfinite(v) for v in (x, y, w, h)):
        logger.debug("Non-positive or non-finite face_region in %s", face_region)
        return None

    try:
        img_w, img_h = img.size
        if img_w <= 0 or img_h <= 0:
            return None

        cx = x * img_w
        cy = y * img_h
        bw = w * img_w
        bh = h * img_h

        left = int(max(0, min(img_w - 1, cx - bw / 2)))
        top = int(max(0, min(img_h - 1, cy - bh / 2)))
        right = int(max(left + 1, min(img_w, cx + bw / 2)))
        bottom = int(max(top + 1, min(img_h, cy + bh / 2)))

        # Try face_recognition (dlib 128-D vectors) when available.
        if _load_face_recognition() is not None:
            try:
                # Cropping to the region is equivalent to passing the full
                # image with the same box: face_recognition only reads the
                # box crop for landmark alignment, so encodings match.
                crop = img.crop((left, top, right, bottom)).convert("RGB")
                rgb_img = np.array(crop)
                box = (0, right - left, bottom - top, 0)  # top,right,bottom,left
                encodings = _face_recognition_module.face_encodings(
                    rgb_img, [box])
                if encodings:
                    return encodings[0].tolist()
            except Exception as exc:
                logger.debug("face_recognition encoding failed: %s", exc)

        # Fallback: mean-centred, unit-norm 32x32 grayscale descriptor.
        crop = img.crop((left, top, right, bottom))
        crop = crop.convert("L").resize(
            (FALLBACK_FEATURE_SIZE, FALLBACK_FEATURE_SIZE))
        arr = np.asarray(crop, dtype=np.float32).flatten()
        arr -= arr.mean()
        norm = float(np.linalg.norm(arr))
        if norm > 0:
            arr /= norm
        return arr.tolist()

    except (OSError, ValueError) as exc:
        logger.error("Error encoding face region: %s", exc)
        return None


class PersonRecognitionDB:
    """Store face encodings and person tags in an LMDB database.

    The class provides nearest-neighbour matching between feature vectors and
    source-based deletion of records: a record is only deleted when it was
    created from the same face (same image path and overlapping region).
    Reads and writes are protected by an internal lock, so a single instance
    is safe to share across threads.

    Args:
        db_path (str or Path, optional): Directory holding the LMDB
            environment.  Defaults to :data:`PERSON_RECOGNITION_PATH`.
    """

    _instance = None

    def __init__(self, db_path=None):
        self.db_path = db_path or PERSON_RECOGNITION_PATH

        self._lmdb_env = None
        self._db = None
        self._lock = threading.RLock()
        # In-memory cache of decoded records, kept in sync with the database.
        self._records = {}
        # Face identifiers by the image path of their source, kept with
        # _records (see _index_record_locked): finding the faces of one
        # image must not scan every record (batch detection adds thousands).
        self._faces_by_path = {}
        # Nested maps: dimension -> {face_id: numpy.ndarray}.
        self._encodings = {}
        # Cached stacked matrices per dimension, aligned with ``_encodings``:
        # {dimension: (face_ids list, numpy.ndarray matrix)}.
        self._stacked_encodings = {}
        self._cache_loaded = False
        self.open_db()

    # ------------------------------------------------------------------
    # Singleton / lifecycle
    # ------------------------------------------------------------------

    @classmethod
    def get_instance(cls):
        """Return the process-wide singleton instance.

        The factory is thread-safe and lazily creates the instance on first
        use.

        Returns:
            PersonRecognitionDB: The shared instance.
        """
        if cls._instance is None:
            with _instance_lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    def open_db(self):
        """Open (or re-open) the LMDB environment and named database.

        A call while the environment is already open is a no-op.
        """
        with self._lock:
            self._open_db_locked()

    def _open_db_locked(self):
        """Open LMDB; the caller must hold ``self._lock``."""
        if self._lmdb_env is not None and self._db is not None:
            return
        try:
            cache_dir = Path(self.db_path)
            cache_dir.mkdir(parents=True, exist_ok=True)

            env = lmdb.open(
                str(cache_dir),
                map_size=DEFAULT_MAP_SIZE,
                max_dbs=DEFAULT_MAX_DBS,
                readonly=False,
                create=True,
            )
            db = env.open_db(PERSON_RECOGNITION_DB_NAME, create=True)
            self._lmdb_env = env
            self._db = db
            logger.info("Person recognition LMDB opened at %s", self.db_path)
        except lmdb.Error as exc:
            logger.error("Failed to open Person Recognition DB: %s", exc)
            self._lmdb_env = None
            self._db = None

    def close(self):
        """Close the LMDB environment and release all cached state.

        After closing, the instance may be reopened transparently by any of
        the public methods, or a fresh singleton can be obtained from
        :meth:`get_instance`.
        """
        with self._lock:
            self._cache_loaded = False
            self._records.clear()
            self._faces_by_path.clear()
            self._encodings.clear()
            self._stacked_encodings.clear()
            env = self._lmdb_env
            self._lmdb_env = None
            self._db = None
            if env is not None:
                try:
                    env.close()
                    logger.info("Person recognition LMDB closed")
                except lmdb.Error as exc:
                    logger.error("Error closing Person Recognition DB: %s", exc)

    def __enter__(self):
        """Context-manager support: return ``self`` for use in ``with``."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context-manager support: close the database on block exit."""
        self.close()
        return False

    # ------------------------------------------------------------------
    # Internal cache management
    # ------------------------------------------------------------------
    def _ensure_cache_locked(self):
        """Load the in-memory cache once; caller must hold ``self._lock``."""
        if not self._cache_loaded:
            self._load_cache_locked()

    def _load_cache_locked(self):
        """Rebuild the in-memory cache from LMDB; caller holds ``self._lock``."""
        self._records.clear()
        self._faces_by_path.clear()
        self._encodings.clear()
        self._stacked_encodings.clear()
        self._cache_loaded = False
        if not self._lmdb_env or not self._db:
            self._open_db_locked()
        if not self._lmdb_env or not self._db:
            return

        with self._lmdb_env.begin(db=self._db, write=False) as txn:
            for key, value in txn.cursor():
                try:
                    record = json.loads(value.decode("utf-8"))
                    arr = _normalize_vector(record.get("encoding"))
                    if arr is None:
                        logger.warning("Skipping invalid face record %r", key)
                        continue
                    face_id = str(record.get("face_id") or key.decode(
                        "utf-8", "replace"))
                    record["face_id"] = face_id
                    self._index_record_locked(face_id, record)
                    self._encodings.setdefault(arr.size, {})[face_id] = arr
                except (UnicodeDecodeError, json.JSONDecodeError):
                    logger.warning("Skipping corrupt face record %r", key)
        self._cache_loaded = True

    def _index_record_locked(self, face_id, record):
        """Store a record in the cache and the path index; lock held."""
        self._unindex_record_locked(face_id)
        self._records[face_id] = record
        path = _source_path(record)
        if path:
            self._faces_by_path.setdefault(path, set()).add(face_id)

    def _unindex_record_locked(self, face_id):
        """Remove a record from the cache and the path index; lock held.

        Returns:
            dict or None: The removed record.
        """
        record = self._records.pop(face_id, None)
        if record is not None:
            path = _source_path(record)
            face_ids = self._faces_by_path.get(path)
            if face_ids is not None:
                face_ids.discard(face_id)
                if not face_ids:
                    del self._faces_by_path[path]
        return record

    def _faces_with_source_locked(self, source):
        """Return the identifiers of the records of the same face; lock held.

        Args:
            source (dict): Sanitized origin (see _normalize_source).

        Returns:
            list[str]: The records created from the same image whose region
            overlaps ``source`` (see _same_face_source).
        """
        path = source.get("path")
        candidates = self._faces_by_path.get(os.path.abspath(path), ()) \
            if path else ()
        return [face_id for face_id in list(candidates)
                if self._same_face_source(
                    self._records[face_id].get("source"), source)]

    def _invalidate_stack_locked(self):
        """Drop every cached stacked matrix; caller must hold ``self._lock``."""
        self._stacked_encodings.clear()

    def _stacked_for_dim_locked(self, dim):
        """Return ``(face_ids, matrix)`` for ``dim``, building and caching it.

        The rows of ``matrix`` are aligned with ``face_ids``.  Returns
        ``([], None)`` when no encoding of that dimensionality is stored.

        Args:
            dim (int): Encoding dimensionality.

        Returns:
            tuple: ``(list[str], numpy.ndarray or None)``.
        """
        cached = self._stacked_encodings.get(dim)
        if cached is not None:
            face_ids, buffer = cached
            return face_ids, buffer[:len(face_ids)]

        stored = self._encodings.get(dim)
        if not stored:
            return [], None

        face_ids = list(stored.keys())
        matrix = np.vstack([stored[fid] for fid in face_ids])
        self._stacked_encodings[dim] = (face_ids, matrix)
        return face_ids, matrix

    def _append_to_stack_locked(self, face_id, arr):
        """Appends one encoding to the cached matrix in amortized O(1).

        Only used when the face_id is new, so rows stay aligned with ids.
        The buffer grows geometrically; rows past len(face_ids) are unused.
        """
        cached = self._stacked_encodings.get(arr.size)
        if cached is None:
            return  # built lazily on the next query
        face_ids, buffer = cached
        n = len(face_ids)
        if n >= buffer.shape[0]:
            grown = np.empty((max(16, buffer.shape[0] * 2), buffer.shape[1]),
                             dtype=buffer.dtype)
            grown[:n] = buffer[:n]
            buffer = grown
        buffer[n] = arr
        face_ids.append(face_id)
        self._stacked_encodings[arr.size] = (face_ids, buffer)

    # ------------------------------------------------------------------
    # Public query API
    # ------------------------------------------------------------------

    def get_all_faces(self):
        """Return a list of all stored face record dictionaries.

        Returns:
            list[dict]: One dict per record, with keys ``face_id``, ``tag``,
            ``encoding`` and ``created_at``, plus ``source`` (optional) with
            the image path and normalized region the face was created from.
        """
        with self._lock:
            if not self._lmdb_env or not self._db:
                self._open_db_locked()
            self._ensure_cache_locked()
            return [dict(record) for record in self._records.values()]

    def rename_tag(self, old_tag, new_tag):
        """Rename a tag and its descendants in every stored face record.

        Returns:
            int: Number of records updated.
        """
        if not old_tag or not new_tag or old_tag == new_tag:
            return 0

        with self._lock:
            if not self._lmdb_env or not self._db:
                self._open_db_locked()
            if not self._lmdb_env or not self._db:
                raise RuntimeError("Person recognition database is unavailable.")
            self._ensure_cache_locked()

            updates = {}
            for face_id, record in self._records.items():
                tag = record.get("tag") or ""
                if tag == old_tag or tag.startswith(old_tag + "/"):
                    updates[face_id] = {
                        **record,
                        "tag": new_tag + tag[len(old_tag):],
                    }
            if not updates:
                return 0

            try:
                with self._lmdb_env.begin(db=self._db, write=True) as txn:
                    for face_id, record in updates.items():
                        txn.put(
                            face_id.encode("utf-8"),
                            json.dumps(record).encode("utf-8"))
            except lmdb.Error as exc:
                logger.error("Error renaming person recognition tags: %s", exc)
                raise RuntimeError(
                    "Could not update person recognition records.") from exc

            self._records.update(updates)
            logger.info("Renamed tag in %d person recognition record(s)",
                        len(updates))
            return len(updates)

    def find_matches(self, encoding, tolerance=0.6):
        """Return every stored record within ``tolerance`` of ``encoding``.

        Args:
            encoding (list[float] or numpy.ndarray): Query feature vector.
            tolerance (float): Maximum Euclidean distance.  The effective
                threshold is ``min(tolerance, default_for_dimension)`` so
                callers can tighten (e.g. ``0`` for exact matching) but never
                accidentally widen the per-dimension default.

        Returns:
            list[dict]: Matching records sorted by ascending distance, each
            augmented with a ``distance`` key.
        """
        arr = _normalize_vector(encoding)
        if arr is None:
            return []

        with self._lock:
            if not self._lmdb_env or not self._db:
                self._open_db_locked()
            self._ensure_cache_locked()

            face_ids, matrix = self._stacked_for_dim_locked(arr.size)
            if matrix is None:
                return []

            dists = np.linalg.norm(matrix - arr, axis=1)

            effective = min(tolerance, _default_tolerance(arr.size))
            matches = []
            for fid, dist in zip(face_ids, dists):
                if dist <= effective:
                    record = dict(self._records[fid])
                    record["distance"] = float(dist)
                    matches.append(record)
            matches.sort(key=lambda record: record["distance"])
            return matches

    def identify_person(self, target_encoding, tolerance=0.6):
        """Identify a person from a feature vector.

        Args:
            target_encoding (list[float] or numpy.ndarray): Vector to check.
            tolerance (float): Distance threshold (default ``0.6`` is tuned
                for 128-D ``face_recognition`` vectors).

        Returns:
            tuple: ``(matched_tag, face_id)`` for the nearest matching record,
            or ``(None, None)`` when no record is close enough.
        """
        matches = self.find_matches(target_encoding, tolerance)
        if not matches:
            return None, None
        best = matches[0]
        logger.info(
            "Person identified: %r (distance: %.4f)",
            best.get("tag"), best.get("distance", 0.0))
        return best.get("tag"), best.get("face_id")

    def count(self):
        """Return the number of stored face records.

        Returns:
            int: Record count.
        """
        with self._lock:
            if not self._lmdb_env or not self._db:
                self._open_db_locked()
            self._ensure_cache_locked()
            return len(self._records)

    def __len__(self):
        """Support ``len(instance)`` as an alias for :meth:`count`."""
        return self.count()

    # ------------------------------------------------------------------
    # Public write API
    # ------------------------------------------------------------------
    def add_face(self, face_id=None, encoding=None, tag=None, source=None):
        """Store a face identifier, encoding vector and person tag.

        A record is tied to the face instance it was created from: ``source``
        identifies the exact image path and region.  Before inserting, only
        records created from the same face (same path and overlapping region)
        are removed, regardless of their tag, so editing a face's name
        replaces that face's own record while never deleting the reference of
        a different person whose encoding happens to be similar.  The delete +
        insert runs in a single LMDB write transaction (atomic).

        Args:
            face_id (str, optional): Unique identifier for this face.  When
                ``None`` a new identifier is generated.
            encoding (list[float] or numpy.ndarray): Feature vector.
            tag (str): Person tag string.
            source (dict, optional): Origin of the face, with keys ``path``
                (image path) and ``x``, ``y``, ``w``, ``h`` (normalized
                region).  When ``None`` the record is stored without origin
                and is never auto-replaced by another ``add_face`` call.

        Returns:
            bool: ``True`` when the record was persisted, ``False`` otherwise.
        """
        return self.add_faces([(face_id, encoding, tag, source)])[0]

    def add_faces(self, faces):
        """Store several faces in a single LMDB write transaction.

        Each face is stored as :meth:`add_face` would store it, in order: a
        face replaces the records of the same face, those of earlier faces
        of the same call included. One commit means one disk sync for all
        of them instead of one per face.

        Args:
            faces (iterable): ``(face_id, encoding, tag, source)`` tuples,
                with the meaning of the arguments of :meth:`add_face`.

        Returns:
            list[bool]: For each face, whether it was persisted. A face
            without tag or valid encoding is skipped; when the transaction
            fails, none is persisted.
        """
        faces = list(faces)
        results = [False] * len(faces)
        prepared = []
        for position, (face_id, encoding, tag, source) in enumerate(faces):
            arr = _normalize_vector(encoding)
            if not tag or arr is None:
                continue
            if not face_id:
                face_id = (f"face_{int(time.time() * 1000)}_"
                           f"{uuid.uuid4().hex[:8]}")
            source = self._normalize_source(source)
            record = {
                "face_id": face_id,
                "tag": tag,
                "encoding": arr.tolist(),
                "created_at": time.time(),
            }
            if source is not None:
                record["source"] = source
            prepared.append((position, face_id, record, arr, source))
        if not prepared:
            return results

        with self._lock:
            if not self._lmdb_env or not self._db:
                self._open_db_locked()
            if not self._lmdb_env or not self._db:
                return results
            self._ensure_cache_locked()

            writes = []
            try:
                with self._lmdb_env.begin(db=self._db, write=True) as txn:
                    # Records stored or deleted by earlier faces of this
                    # call, which the cache does not show until the commit.
                    added = {}
                    deleted = set()
                    for position, face_id, record, arr, source in prepared:
                        deleted_ids = []
                        if source is not None:
                            same_face = [
                                fid for fid in
                                self._faces_with_source_locked(source)
                                if fid not in deleted and fid not in added]
                            same_face += [
                                fid for fid, other in added.items()
                                if self._same_face_source(
                                    other.get("source"), source)]
                            for fid in same_face:
                                if fid == face_id:
                                    continue
                                txn.delete(fid.encode("utf-8"))
                                deleted_ids.append(fid)
                                deleted.add(fid)
                                added.pop(fid, None)
                        txn.put(
                            face_id.encode("utf-8"),
                            json.dumps(record).encode("utf-8"))
                        added[face_id] = record
                        deleted.discard(face_id)
                        writes.append(
                            (position, face_id, record, arr, deleted_ids))
            except lmdb.Error as exc:
                logger.error("Error writing face record to DB: %s", exc)
                return results

            # Only touch the in-memory cache after a successful commit so it
            # can never diverge from LMDB (even if the transaction rolled
            # back). The faces are applied in the order they were written.
            for position, face_id, record, arr, deleted_ids in writes:
                self._apply_added_face_locked(
                    face_id, record, arr, deleted_ids)
                results[position] = True
            return results

    def _apply_added_face_locked(self, face_id, record, arr, deleted_ids):
        """Update the cache for a committed face record; lock held.

        Keeps the cache consistent when the same face_id is re-added with a
        different encoding dimensionality.
        """
        for fid in deleted_ids:
            self._unindex_record_locked(fid)
            for dim_map in self._encodings.values():
                dim_map.pop(fid, None)
        replaced = bool(deleted_ids) or face_id in self._records
        for dim_map in self._encodings.values():
            dim_map.pop(face_id, None)
        self._index_record_locked(face_id, record)
        self._encodings.setdefault(arr.size, {})[face_id] = arr
        if replaced:
            self._invalidate_stack_locked()
        else:
            # Common case (batch region processing): a brand new face.
            # Append instead of re-stacking every encoding on next query.
            self._append_to_stack_locked(face_id, arr)
        logger.info("Stored person face record %s -> %r", face_id, record["tag"])

    def _normalize_source(self, source):
        """Coerce a face origin dict into a validated JSON-serializable form.

        Args:
            source (dict or None): Face origin with ``path`` and normalized
                ``x``, ``y``, ``w``, ``h``.

        Returns:
            dict or None: The sanitized origin, or ``None`` when the input is
            missing or malformed.
        """
        if source is None:
            return None
        if not isinstance(source, dict):
            logger.debug("Ignoring non-dict face source %r", source)
            return None
        try:
            return {
                "path": str(source.get("path")),
                "x": float(source.get("x")),
                "y": float(source.get("y")),
                "w": float(source.get("w")),
                "h": float(source.get("h")),
            }
        except (TypeError, ValueError):
            logger.warning("Ignoring invalid face source %r", source)
            return None

    def _same_face_source(self, stored_source, source):
        """Return ``True`` when a stored record belongs to the same face.

        Two faces are the same when they were created from the same image path
        and their regions overlap with at least
        :data:`FACE_REGION_IOU_THRESHOLD`.

        Args:
            stored_source (dict or None): Origin stored on the record.
            source (dict): Sanitized origin to compare against.

        Returns:
            bool: ``True`` for the same face.
        """
        if not stored_source or not isinstance(stored_source, dict):
            return False
        if stored_source.get("path") != source.get("path"):
            return False
        return _regions_iou(stored_source, source) >= FACE_REGION_IOU_THRESHOLD

    def remove_face(self, face_id):
        """Delete a single stored record by its face identifier.

        Args:
            face_id (str): Identifier of the record to delete.

        Returns:
            bool: ``True`` when a record was deleted.
        """
        if not face_id:
            return False

        with self._lock:
            if not self._lmdb_env or not self._db:
                self._open_db_locked()
            if not self._lmdb_env or not self._db:
                return False
            self._ensure_cache_locked()

            try:
                with self._lmdb_env.begin(db=self._db, write=True) as txn:
                    deleted = txn.delete(face_id.encode("utf-8"))
                if deleted:
                    self._unindex_record_locked(face_id)
                    for dim_map in self._encodings.values():
                        dim_map.pop(face_id, None)
                    self._invalidate_stack_locked()
                    logger.info("Removed face record %s", face_id)
                return bool(deleted)
            except lmdb.Error as exc:
                logger.error("Error removing face record from DB: %s", exc)
                return False

    def remove_face_by_source(self, path, region):
        """Remove every stored record created from a specific face region.

        Only records whose origin matches ``path`` and overlaps ``region``
        (at least :data:`FACE_REGION_IOU_THRESHOLD`) are deleted.  Records of
        other people are left untouched even when their encoding is similar.

        Args:
            path (str): Image path the face was tagged on.
            region (dict): Normalized face region with keys ``x``, ``y``
                (center), ``w`` and ``h`` (width/height).

        Returns:
            int: Number of deleted records.
        """
        if not path or not isinstance(region, dict):
            return 0
        source = self._normalize_source({**region, "path": path})
        if source is None:
            return 0

        with self._lock:
            if not self._lmdb_env or not self._db:
                self._open_db_locked()
            if not self._lmdb_env or not self._db:
                return 0
            self._ensure_cache_locked()

            deleted_ids = []
            try:
                with self._lmdb_env.begin(db=self._db, write=True) as txn:
                    for fid in self._faces_with_source_locked(source):
                        txn.delete(fid.encode("utf-8"))
                        deleted_ids.append(fid)
            except lmdb.Error as exc:
                logger.error("Error removing face records by source: %s", exc)
                return 0

            for fid in deleted_ids:
                self._unindex_record_locked(fid)
                for dim_map in self._encodings.values():
                    dim_map.pop(fid, None)
            self._invalidate_stack_locked()
            if deleted_ids:
                logger.info("Removed %d person recognition record(s) from %s",
                            len(deleted_ids), path)
            return len(deleted_ids)

    def remove_face_for_region(self, path, region):
        """Remove recognition data associated with a Face region.

        Prefer the record stored for this exact image and region. If none is
        found, identify the region again and remove the matched record only
        when its person name matches the region's assigned name.
        """
        if (not path or not isinstance(region, dict)
                or region.get("type", "Face") != "Face"):
            return False

        if self.remove_face_by_source(path, region):
            return True

        encoding = extract_face_encoding(path, region)
        if not encoding:
            return False

        assigned_name = region.get("name")
        matched_name, face_id = self.identify_person(encoding)
        if not assigned_name or not matched_name or not face_id:
            return False
        assigned_name = str(assigned_name)
        if (matched_name != assigned_name
                and ("/" in assigned_name
                     or matched_name.rsplit("/", 1)[-1] != assigned_name)):
            return False

        return self.remove_face(face_id)

    # ------------------------------------------------------------------
    # Source maintenance
    # ------------------------------------------------------------------

    def _ready_locked(self):
        """Open the database if needed; caller must hold ``self._lock``.

        Returns:
            bool: ``True`` when the database can be used.
        """
        if not self._lmdb_env or not self._db:
            self._open_db_locked()
        return bool(self._lmdb_env and self._db)

    def _records_from_paths_locked(self, paths):
        """Return the records created from any of ``paths``.

        The caller must hold ``self._lock``. While the in-memory cache is
        not loaded and there are few paths, only the stored records whose
        raw JSON contains one of the paths are decoded, so renaming or
        deleting one image does not decode every stored encoding.

        Args:
            paths (set[str]): Normalized absolute image paths.

        Returns:
            dict[str, dict]: Face identifier (the record key) to record.
        """
        if self._cache_loaded or len(paths) > _RAW_MATCH_MAX_PATHS:
            self._ensure_cache_locked()
            return {face_id: self._records[face_id] for path in paths
                    for face_id in self._faces_by_path.get(path, ())}

        # The records are written by json.dumps, which escapes non-ASCII
        # characters; the unescaped form is matched too for safety.
        needles = set()
        for path in paths:
            needles.add(json.dumps(path).encode("ascii"))
            needles.add(json.dumps(path, ensure_ascii=False).encode("utf-8"))
        found = {}
        with self._lmdb_env.begin(db=self._db, write=False) as txn:
            for key, value in txn.cursor():
                if not any(needle in value for needle in needles):
                    continue
                try:
                    record = json.loads(value.decode("utf-8"))
                    face_id = key.decode("utf-8")
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
                if _source_path(record) in paths:
                    found[face_id] = record
        return found

    def _delete_records_locked(self, face_ids):
        """Delete records by identifier; caller must hold ``self._lock``.

        Args:
            face_ids (Iterable[str]): Identifiers of the records to delete.

        Returns:
            int: Number of deleted records.
        """
        face_ids = list(face_ids)
        if not face_ids:
            return 0
        deleted = []
        try:
            with self._lmdb_env.begin(db=self._db, write=True) as txn:
                for face_id in face_ids:
                    if txn.delete(face_id.encode("utf-8")):
                        deleted.append(face_id)
        except lmdb.Error as exc:
            logger.error("Error deleting person recognition records: %s", exc)
            return 0

        for face_id in deleted:
            self._unindex_record_locked(face_id)
            for dim_map in self._encodings.values():
                dim_map.pop(face_id, None)
        if deleted:
            self._invalidate_stack_locked()
        return len(deleted)

    def source_paths(self):
        """Return the image each stored face was created from.

        Returns:
            dict[str, str]: Face identifier to absolute image path, for the
            records that store their origin.
        """
        with self._lock:
            if not self._ready_locked():
                return {}
            self._ensure_cache_locked()
            result = {}
            for face_id, record in self._records.items():
                path = _source_path(record)
                if path:
                    result[face_id] = path
            return result

    def relocate_sources(self, moves):
        """Make the faces of renamed or moved images follow them.

        A face whose image was replaced by one of the moved images (its path
        is the destination of a move, and it is not moved itself) is deleted:
        the image it was created from no longer exists.

        Args:
            moves (Mapping[str, str]): Old image path to new image path.

        Returns:
            int: Number of faces that now point to their new image path.
        """
        moves = {os.path.abspath(old): os.path.abspath(new)
                 for old, new in moves.items() if old and new}
        moves = {old: new for old, new in moves.items() if old != new}
        if not moves:
            return 0

        with self._lock:
            if not self._ready_locked():
                return 0
            affected = self._records_from_paths_locked(
                set(moves) | set(moves.values()))
            updates = {}
            replaced = []
            for face_id, record in affected.items():
                new_path = moves.get(_source_path(record))
                if new_path is None:
                    replaced.append(face_id)
                    continue
                updates[face_id] = {
                    **record,
                    "source": {**record["source"], "path": new_path},
                }
            if not updates and not replaced:
                return 0

            try:
                with self._lmdb_env.begin(db=self._db, write=True) as txn:
                    for face_id in replaced:
                        txn.delete(face_id.encode("utf-8"))
                    for face_id, record in updates.items():
                        txn.put(face_id.encode("utf-8"),
                                json.dumps(record).encode("utf-8"))
            except lmdb.Error as exc:
                logger.error("Error relocating person recognition records: %s",
                             exc)
                return 0

            if self._cache_loaded:
                for face_id in replaced:
                    self._unindex_record_locked(face_id)
                    for dim_map in self._encodings.values():
                        dim_map.pop(face_id, None)
                if replaced:
                    self._invalidate_stack_locked()
                # Only the origin changed: the encodings stay as they are.
                for face_id, record in updates.items():
                    if face_id in self._records:
                        self._index_record_locked(face_id, record)
            if updates:
                logger.info("Moved %d person recognition record(s) to their "
                            "new image path", len(updates))
            if replaced:
                logger.info("Removed %d person recognition record(s) of "
                            "replaced images", len(replaced))
            return len(updates)

    def remove_sources(self, paths):
        """Delete the faces created from any of the given images.

        Args:
            paths (Iterable[str]): Image paths.

        Returns:
            int: Number of deleted records.
        """
        paths = {os.path.abspath(path) for path in paths if path}
        if not paths:
            return 0
        with self._lock:
            if not self._ready_locked():
                return 0
            deleted = self._delete_records_locked(
                self._records_from_paths_locked(paths))
            if deleted:
                logger.info("Removed %d person recognition record(s) of "
                            "deleted images", deleted)
            return deleted

    def remove_faces(self, faces):
        """Delete faces that still come from the image they were found with.

        Used after checking the images in the background: a face whose image
        path changed since then (the image was renamed or moved meanwhile)
        is kept.

        Args:
            faces (Mapping[str, str]): Face identifier to image path.

        Returns:
            int: Number of deleted records.
        """
        expected = {face_id: os.path.abspath(path)
                    for face_id, path in faces.items() if face_id and path}
        if not expected:
            return 0
        with self._lock:
            if not self._ready_locked():
                return 0
            self._ensure_cache_locked()
            doomed = [face_id for face_id, path in expected.items()
                      if _source_path(self._records.get(face_id)) == path]
            deleted = self._delete_records_locked(doomed)
            if deleted:
                logger.info("Removed %d person recognition record(s) of "
                            "missing images", deleted)
            return deleted


def update_person_recognition_for_region(path, region, new_tag, config=None):
    """Update the person recognition record of a face region after a rename.

    - When ``new_tag`` is the configured unrecognized person tag, the record
      created from this exact region (same image and region) is removed.
    - Otherwise the face encoding is stored or updated with ``new_tag``,
      linked to this exact region, without touching other faces.

    Nothing is done when person recognition is disabled or the region is
    not a face.

    Args:
        path (str): Image path.
        region (dict): The region (normalized ``x``, ``y``, ``w``, ``h``
            and ``type``).
        new_tag (str): The new full tag of the region.
        config (dict | None): Configuration to read (APP_CONFIG by default).
    """
    if config is None:
        from .constants import APP_CONFIG
        config = APP_CONFIG
    if not config.get("person_recognition_enabled", False):
        return
    if not path or not isinstance(region, dict) or \
            region.get('type', 'Face') != 'Face':
        return

    face_encoding = extract_face_encoding(path, region)
    if not face_encoding:
        return

    rec_db = PersonRecognitionDB.get_instance()
    unrecognized_tag = config.get("unrecognized_person_tag",
                                  "Persona desconocida")
    source = {
        "path": path,
        "x": region.get("x"),
        "y": region.get("y"),
        "w": region.get("w"),
        "h": region.get("h"),
    }
    if new_tag == unrecognized_tag:
        rec_db.remove_face_by_source(path, source)
    else:
        rec_db.add_face(None, face_encoding, new_tag, source=source)


def person_recognition_db_exists():
    """Return whether the person recognition database exists on disk.

    Returns:
        bool: ``True`` when the LMDB data file has been created.
    """
    return os.path.isfile(os.path.join(PERSON_RECOGNITION_PATH, "data.mdb"))


def stored_person_recognition_db():
    """Return the shared database only when it already exists.

    Unlike :meth:`PersonRecognitionDB.get_instance`, this never creates an
    empty database for users who have never used person recognition.

    Returns:
        PersonRecognitionDB or None: The shared instance, or ``None``.
    """
    if PersonRecognitionDB._instance is None and \
            not person_recognition_db_exists():
        return None
    return PersonRecognitionDB.get_instance()


def relocate_face_sources(moves):
    """Make the reference faces of renamed or moved images follow them.

    Called by the application after it renames or moves images. Errors are
    logged and never interrupt the file operation that triggered the call.

    Args:
        moves (Mapping[str, str]): Old image path to new image path.

    Returns:
        int: Number of faces that now point to their new image path.
    """
    try:
        rec_db = stored_person_recognition_db()
        return rec_db.relocate_sources(moves) if rec_db is not None else 0
    except Exception:
        logger.exception("Could not move the person recognition records")
        return 0


def remove_face_sources(paths):
    """Delete the reference faces of images deleted by the application.

    Errors are logged and never interrupt the deletion that triggered the
    call.

    Args:
        paths (Iterable[str]): Paths of the deleted images.

    Returns:
        int: Number of deleted records.
    """
    try:
        rec_db = stored_person_recognition_db()
        return rec_db.remove_sources(paths) if rec_db is not None else 0
    except Exception:
        logger.exception("Could not delete the person recognition records")
        return 0
