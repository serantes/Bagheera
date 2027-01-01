"""
Duplicate Cache and Detection Module for Bagheera.

This module provides the core logic for detecting duplicate images using
perceptual hashing (dHash) and managing a persistent cache of these hashes
and their relationships using LMDB. Candidate pairs that pass the perceptual
hash threshold are additionally verified with an RGB color histogram
comparison and a pixel comparison, which lowers their similarity, before
being reported as duplicates.

Classes:
    DuplicateCache: Manages the LMDB database for hashes and exceptions.
    DuplicateDetector: Background thread that performs the duplicate analysis.
"""
import os
import threading
import logging
import hashlib
import json
import sqlite3
import stat as stat_module
import struct
import time as time_module
import collections
import fcntl
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import lmdb
from pathlib import Path
from typing import NamedTuple
import PIL.Image

from PySide6.QtCore import (
    QObject, QThread, Signal, QMutex, QSemaphore, QReadWriteLock,
    QMutexLocker, QReadLocker, QWriteLocker, QRunnable, Qt
)

from bagheerainfo.core.files import replace_file

from .constants import (
    DUPLICATE_CACHE_PATH, DUPLICATE_HASH_DB_NAME,
    DUPLICATE_EXCEPTIONS_DB_NAME, DUPLICATE_PENDING_DB_NAME,
    DUPLICATE_BKTREE_DB_NAME, DUPLICATE_HASH_TO_FILES_DB_NAME,
    MAX_DHASH_DISTANCE,
    DUPLICATE_METHOD_HASH, DUPLICATE_METHOD_AI, DUPLICATE_METHOD_BOTH,
    DUPLICATE_AI_THRESHOLD_DEFAULT, DUPLICATE_AI_TOPK_DEFAULT,
    HAVE_FAISS_LIBS, FAISS_EMBEDDINGS_DB_PATH
)
from .i18n import i18nc
from .embeddingcache import (
    ensure_generation_table, forget_embeddings, is_encodable,
    stored_embedding_paths, stored_pair_similarities)
from .filerewrites import FileState
from .imagelibrary import iter_library_images_background
from .pairrecords import (
    detached_key, have_same_files, join_pair, split_pair, store_ignored_pair)
from .utils import (
    LazyModule, birth_time, call_abandonable, check_paths, stop_thread)

np = LazyModule("numpy")
imagehash = LazyModule("imagehash")  # For perceptual hashing

logger = logging.getLogger(__name__)

# Earlier scans could be marked complete after cancellation.
_SCAN_VERSION = "3"
_PENDING_SCHEMA_KEY = b"__duplicate_pending_schema__"
_PENDING_SCHEMA_VERSION = b"2"
_LEGACY_PENDING_PREFIX = b"__legacy_pending__"
_SCAN_PATHS_KEY = b"__scan_completed_paths__"
_SCAN_STATES_KEY = b"__scan_completed_file_states__"
_SCAN_AI_NEIGHBORS_KEY = b"__scan_completed_ai_neighbors__"
# Paths compared only with some of the files of the retained scan:
# path digest -> id of the set of files they were compared with.
_SCAN_PARTIAL_KEY = b"__scan_partial_paths__"
# Those sets: the digest of the _SCAN_PATHS_KEY value they refer to, and then
# an id and a bitmap over those paths for each set.
_SCAN_COVERAGE_KEY = b"__scan_partial_coverage__"
# Sets kept at most; the files of the others are compared again.
_MAX_COVERAGES = 16
# Path digest -> digest of the content stamp (device, inode, mtime, size),
# i.e. the file state without ctime. When only ctime changed (tags, rating,
# chmod...), the cached hash and AI embedding are still valid.
_SCAN_CONTENT_STATES_KEY = b"__scan_completed_content_states__"
# Files that could not be hashed: path digest -> file-state digest.
_HASH_FAILURES_KEY = b"__hash_failures__"
# Pairs whose pixels HashesMaintenance found to be the same (100 %): JSON list
# of [path1, path2, stamp1, stamp2], with the content stamps of both files
# (see _content_stamp). They are not read again while the files do not change.
_PIXEL_VERIFIED_KEY = b"__pixel_verified_pairs__"
_KEEP_AI_NEIGHBORS = object()
# Free space that release_free_space leaves for later writes.
_MIN_FREE_BYTES = 64 * 1024 * 1024


def _state_digest(state):
    """Return the digest of a FileState that a scan stores for each file."""
    return hashlib.sha256("|".join(map(str, state)).encode('ascii')).digest()


def _content_state_digest(state):
    """Return the one without the change time (see _SCAN_CONTENT_STATES_KEY)."""
    return _state_digest((state.dev, state.inode, state.mtime_ns, state.size))


def _encode_partial_paths(partial_paths, paths_value):
    """Encode the files compared only with a part of the retained scan.

    Args:
        partial_paths (dict): Path digests mapped to the frozenset of path
            digests they were compared with. Files share the same objects.
        paths_value (bytes): Stored value of _SCAN_PATHS_KEY.

    Returns:
        tuple: Values of _SCAN_PARTIAL_KEY and _SCAN_COVERAGE_KEY.
    """
    digests = [paths_value[i:i + 32] for i in range(0, len(paths_value), 32)]
    counts = collections.Counter(partial_paths.values())
    ids = {}
    table = {}
    for covered, _count in counts.most_common():
        bitmap = np.packbits(np.fromiter(
            (digest in covered for digest in digests), dtype=bool,
            count=len(digests))).tobytes()
        ids[covered] = hashlib.sha256(bitmap).digest()
        if len(table) < _MAX_COVERAGES:
            table[ids[covered]] = bitmap
    partial = b"".join(key + ids[partial_paths[key]]
                       for key in sorted(partial_paths))
    coverage = hashlib.sha256(paths_value).digest() + b"".join(
        key + bitmap for key, bitmap in table.items())
    return partial, coverage


def _decode_partial_paths(partial, coverage, paths_value):
    """Inverse of :func:`_encode_partial_paths`.

    Files whose set is unknown (records of earlier versions, sets not kept)
    get an empty one, so they are compared again.
    """
    if not partial or len(partial) % 64:
        return {}
    sets = {}
    digests = [paths_value[i:i + 32] for i in range(0, len(paths_value), 32)]
    row = 32 + (len(digests) + 7) // 8
    # Earlier versions change the paths without updating the sets.
    if (coverage and (len(coverage) - 32) % row == 0
            and coverage[:32] == hashlib.sha256(paths_value).digest()):
        for start in range(32, len(coverage), row):
            bits = np.unpackbits(
                np.frombuffer(coverage[start + 32:start + row], dtype=np.uint8),
                count=len(digests))
            sets[coverage[start:start + 32]] = frozenset(
                digests[i] for i in np.flatnonzero(bits))
    unknown = frozenset()
    return {partial[i:i + 32]: sets.get(partial[i + 32:i + 64], unknown)
            for i in range(0, len(partial), 64)}


def _invalidate_embeddings(paths, should_stop=None):
    """Discard derived vectors, waiting cooperatively for SQLite locks."""
    stopped = should_stop or (lambda: False)
    if stopped():
        return False
    if not paths:
        return True
    try:
        os.stat(FAISS_EMBEDDINGS_DB_PATH)
    except FileNotFoundError:
        return True
    if stopped():
        return False
    deadline = time_module.monotonic() + 5.0
    parameters = [(path,) for path in paths]
    with closing(sqlite3.connect(FAISS_EMBEDDINGS_DB_PATH, timeout=0.1)) as conn:
        conn.set_progress_handler(lambda: int(stopped()), 1000)
        while not stopped():
            try:
                conn.execute("BEGIN IMMEDIATE")
                ensure_generation_table(conn)
                for start in range(0, len(parameters), 500):
                    if stopped():
                        conn.rollback()
                        return False
                    batch = parameters[start:start + 500]
                    conn.executemany(
                        "INSERT INTO embedding_generations(path, generation) VALUES (?, 1) "
                        "ON CONFLICT(path) DO UPDATE SET generation = generation + 1",
                        batch)
                    conn.executemany(
                        "DELETE FROM embeddings WHERE path = ?",
                        batch)
                    conn.executemany(
                        "DELETE FROM embedding_file_states WHERE path = ?",
                        batch)
                if stopped():
                    conn.rollback()
                    return False
                conn.commit()
                return True
            except sqlite3.OperationalError as exc:
                conn.rollback()
                code = getattr(exc, "sqlite_errorcode", None)
                if stopped() and code is not None and code & 0xff in (
                        sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED,
                        sqlite3.SQLITE_INTERRUPT):
                    return False
                if code is None or code & 0xff not in (
                        sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise
                if stopped():
                    return False
                if time_module.monotonic() >= deadline:
                    raise
                time_module.sleep(0.05)
    return False


def _realpath_map(paths, should_stop=None):
    """
    Returns ``{path: os.path.realpath(path)}`` for many paths.

    ``os.path.realpath`` lstat()s every component of every path, which is
    very slow for large collections. Images share few parent directories, so
    each directory is resolved once and only the final component is checked;
    symlinked or unusual entries fall back to ``os.path.realpath``.
    Directories are resolved the same way from their already resolved parent,
    so sibling directories do not lstat() their common ancestors again.
    """
    dir_cache = {}

    def resolve_dir(directory):
        real = dir_cache.get(directory)
        if real is not None:
            return real
        parent, name = os.path.split(directory)
        if not name:
            real = directory  # Filesystem root
        else:
            try:
                is_link = stat_module.S_ISLNK(os.lstat(directory).st_mode)
            except OSError:
                is_link = True
            if is_link or name in (".", ".."):
                real = os.path.realpath(directory)
            else:
                real = os.path.join(resolve_dir(parent), name)
        dir_cache[directory] = real
        return real

    result = {}
    for path in paths:
        if should_stop is not None and should_stop():
            return None
        if path in result:
            continue
        parent, name = os.path.split(path)
        try:
            is_link = stat_module.S_ISLNK(os.lstat(path).st_mode)
        except OSError:
            is_link = True
        if is_link or not name or name in (".", "..") or not os.path.isabs(path):
            result[path] = os.path.realpath(path)
            continue
        result[path] = os.path.join(resolve_dir(parent), name)
    return result


def _stat_scan_paths(paths, should_stop):
    """Read scan file identities without accessing a cache or Qt objects."""
    stats = {}
    for path in paths:
        if should_stop():
            return None
        try:
            stats[path] = os.stat(path)
        except OSError:
            continue
    return stats


_AI_NEIGHBORS_MAGIC = b"BGNB1\0"
# The same, followed by the fingerprint of the vector of each row.
_AI_NEIGHBORS_VECTORS_MAGIC = b"BGNB2\0"
_VECTOR_FINGERPRINT_SIZE = 8


def _encode_ai_neighbors(snapshot):
    """Serializes an AI neighbor snapshot into a compact binary blob.

    The JSON form repeats every neighbor path and grows to hundreds of MB for
    large collections; this stores each path once and neighbors as indexes.
    """
    rows = snapshot["neighbors"]
    index = {}
    for path, found in rows.items():
        index.setdefault(path, len(index))
        for item in found:
            index.setdefault(item[0], len(index))
    counts = np.fromiter((len(found) for found in rows.values()),
                         dtype=np.int32, count=len(rows))
    total = int(counts.sum())
    targets = np.fromiter((index[item[0]] for found in rows.values()
                           for item in found), dtype=np.int32, count=total)
    scores = np.fromiter((item[1] for found in rows.values() for item in found),
                         dtype=np.float64, count=total)
    row_ids = np.fromiter((index[path] for path in rows), dtype=np.int32,
                          count=len(rows))
    names = "\0".join(index).encode("utf-8", "surrogateescape")
    header = struct.pack("<qqqq", int(snapshot["top_k"]), len(index), len(rows),
                         len(names))
    vectors = snapshot.get("vectors")
    return b"".join((
        _AI_NEIGHBORS_MAGIC if vectors is None else _AI_NEIGHBORS_VECTORS_MAGIC,
        header, names, row_ids.tobytes(), counts.tobytes(), targets.tobytes(),
        scores.tobytes(),
        b"" if vectors is None else b"".join(vectors[path] for path in rows)))


def _decode_ai_neighbors(value):
    """Inverse of :func:`_encode_ai_neighbors`; raises ValueError if invalid."""
    view = memoryview(value)
    offset = len(_AI_NEIGHBORS_MAGIC)
    has_vectors = value[:offset] == _AI_NEIGHBORS_VECTORS_MAGIC
    try:
        top_k, n_paths, n_rows, names_len = struct.unpack_from("<qqqq", view, offset)
    except struct.error as exc:
        raise ValueError("Truncated AI neighbors header") from exc
    offset += 32
    names = bytes(view[offset:offset + names_len]).decode("utf-8", "surrogateescape")
    offset += names_len
    paths = names.split("\0") if n_paths else []
    if len(paths) != n_paths or n_rows < 0:
        raise ValueError("Invalid AI neighbors path table")

    def take(dtype, count):
        nonlocal offset
        size = np.dtype(dtype).itemsize * count
        if count < 0 or offset + size > len(view):
            raise ValueError("Truncated AI neighbors data")
        array = np.frombuffer(view, dtype=dtype, count=count, offset=offset)
        offset += size
        return array

    row_ids = take(np.int32, n_rows)
    counts = take(np.int32, n_rows)
    if (counts < 0).any():
        raise ValueError("Invalid AI neighbors counts")
    total = int(counts.sum())
    targets = take(np.int32, total)
    scores = take(np.float64, total).tolist()
    fingerprints = (take(np.uint8, n_rows * _VECTOR_FINGERPRINT_SIZE).tobytes()
                    if has_vectors else None)
    if offset != len(view) or (n_rows and (
            row_ids.min() < 0 or row_ids.max() >= n_paths)) or (total and (
            targets.min() < 0 or targets.max() >= n_paths)):
        raise ValueError("Invalid AI neighbors indexes")
    target_paths = [paths[i] for i in targets.tolist()]
    neighbors = {}
    pos = 0
    for row, count in zip(row_ids.tolist(), counts.tolist()):
        end = pos + count
        neighbors[paths[row]] = [[target_paths[i], scores[i]]
                                 for i in range(pos, end)]
        pos = end
    snapshot = {"top_k": top_k, "neighbors": neighbors}
    if has_vectors:
        size = _VECTOR_FINGERPRINT_SIZE
        snapshot["vectors"] = {
            paths[row]: fingerprints[i * size:(i + 1) * size]
            for i, row in enumerate(row_ids.tolist())}
    return snapshot


# Result structure for duplicate detection.
# ``similarity`` always holds the perceptual hash percentage, lowered by the
# pixel comparison of the images (see verified_hash_similarity). When a pair is
# found only by the FAISS/MediaPipe pipeline it is ``None`` and the cosine
# similarity is stored in ``ai_similarity``. ``method`` is one of "hash",
# "ai" or "both". The two last fields have defaults so that callers still
# constructing the record with six arguments keep working unchanged.
DuplicateResult = collections.namedtuple(
    'DuplicateResult',
    ['path1', 'path2', 'hash_value', 'is_exception', 'similarity', 'timestamp',
     'method', 'ai_similarity'],
    defaults=(DUPLICATE_METHOD_HASH, None))

# Ordering rank per detection method (higher values sort first).
_DUPLICATE_RANK = {DUPLICATE_METHOD_BOTH: 3, DUPLICATE_METHOD_HASH: 2,
                   DUPLICATE_METHOD_AI: 1}

# Color histogram verification for duplicate confirmation.
# A candidate pair that passes the perceptual hash threshold is additionally
# validated by comparing normalized RGB color histograms. This reduces false
# positives caused by images that share a similar gradient structure (dHash)
# but have clearly different color content.
COLOR_HIST_BINS = 8  # Bins per RGB channel (8x8x8 = 512-dimensional)
COLOR_HIST_THUMBNAIL_SIZE = (128, 128)
COLOR_HIST_MIN_CORRELATION = 0.90

# Pixel verification of a candidate pair. The 64-bit dHash only sees a 9x8
# grey thumbnail: photos of a burst or of the same session often have the
# same one, and were reported as 100 % equal. Both images are also compared
# as grey thumbnails of PIXEL_SIGNATURE_SIZE (see pixel_similarity); copies
# that were resized or recompressed stay within both tolerances.
PIXEL_SIGNATURE_SIZE = 64
PIXEL_MEAN_TOLERANCE = 1.0
PIXEL_PEAK_TOLERANCE = 8.0
PIXEL_PEAK_WEIGHT = 0.25
PIXEL_PEAK_MAX_PENALTY = 8.0

# What verifies a candidate pair (see compute_image_signature): its color
# histogram, its grey thumbnail and, when asked for, its dHash.
ImageSignature = collections.namedtuple(
    'ImageSignature', ['histogram', 'pixels', 'image_hash'])


def merge_duplicate_results(a, b):
    """
    Merges two DuplicateResult records describing the same image pair.

    Each result contributes one similarity score (perceptual hash or AI cosine
    similarity). The merged record keeps the maximum of the non-null scores
    and is marked with the combination of the detection methods, e.g. as
    "both" when the pair was found by the hash pipeline and by the FAISS
    pipeline.

    Args:
        a (DuplicateResult): First record for the pair.
        b (DuplicateResult): Second record for the same pair.

    Returns:
        DuplicateResult: The merged record.
    """
    sim_values = [r.similarity for r in (a, b) if r.similarity is not None]
    ai_values = [r.ai_similarity for r in (a, b)
                 if r.ai_similarity is not None]
    sim = max(sim_values) if sim_values else None
    ai_sim = max(ai_values) if ai_values else None

    if sim is not None and ai_sim is not None:
        method = DUPLICATE_METHOD_BOTH
    elif ai_sim is not None:
        method = DUPLICATE_METHOD_AI
    else:
        method = DUPLICATE_METHOD_HASH

    return DuplicateResult(
        path1=a.path1 or b.path1,
        path2=a.path2 or b.path2,
        hash_value=a.hash_value if a.hash_value is not None else b.hash_value,
        is_exception=a.is_exception or b.is_exception,
        similarity=sim,
        timestamp=max(a.timestamp or 0, b.timestamp or 0),
        method=method,
        ai_similarity=ai_sim,
    )


def duplicates_to_dict(results):
    """
    Builds a pair-keyed dictionary from a list of DuplicateResult records.

    The pair key is the frozenset of the two canonical file identities
    (``{dev}-{inode hex}``); when an identity cannot be resolved the
    normalized absolute paths are used instead. Records sharing the same pair
    are merged via :func:`merge_duplicate_results`, so the same pair is never
    reported twice even when several detection methods match it.

    Args:
        results (list): Iterable of DuplicateResult instances.

    Returns:
        dict: Mapping from the pair key to the merged DuplicateResult.
    """
    merged = {}
    for res in results:
        dev1, ino1 = DuplicateCache._get_inode_info(res.path1)
        dev2, ino2 = DuplicateCache._get_inode_info(res.path2)
        if ino1 and ino2:
            key = frozenset((f"{dev1}-{ino1.hex()}",
                             f"{dev2}-{ino2.hex()}"))
        else:
            key = frozenset((os.path.abspath(os.path.normpath(res.path1)),
                             os.path.abspath(os.path.normpath(res.path2))))
        if key in merged:
            merged[key] = merge_duplicate_results(merged[key], res)
        else:
            merged[key] = res
    return merged


def duplicate_sort_key(dup):
    """
    Numeric sort key that orders results by detection confidence.

    Pairs confirmed by both methods rank first, followed by hash-only pairs
    and finally AI-only pairs. Within a method the native similarity score is
    the tie breaker.

    Args:
        dup (DuplicateResult): The result to rank.

    Returns:
        int: ``rank * 1000 + score``, ready for numeric sorting.
    """
    rank = _DUPLICATE_RANK.get(getattr(dup, 'method', DUPLICATE_METHOD_HASH), 2)
    score = dup.similarity if dup.similarity is not None else (
        dup.ai_similarity if dup.ai_similarity is not None else 0)
    return rank * 1000 + int(score or 0)


class _IgnoredPairChange(NamedTuple):
    """A change that validating the ignored pairs found necessary.

    Attributes:
        key (bytes): The key of the pair.
        value (bytes): Its value when it was read.
        legacy_hashes (tuple): The hash entries read to find its files.
        new_key (bytes | None): The key it gets, which is another one when
            its files have a new identity or other files have theirs; None
            deletes the pair.
        new_value (bytes | None): The value it gets.
        invalidated_ids (set[bytes]): The files with other contents.
        changed_paths (set[str]): Their paths.
    """
    key: bytes
    value: bytes
    legacy_hashes: tuple
    new_key: bytes | None = None
    new_value: bytes | None = None
    invalidated_ids: set = frozenset()
    changed_paths: set = frozenset()


def _parse_pending_value(val_str):
    """
    Parses a serialized value stored in the LMDB pending database.

    The current format is ``"p1|p2|sim|ts|method|ai_sim"``. Values written by
    older versions only contain the first four fields and are interpreted as
    hash-only pairs.

    Args:
        val_str (str): Decoded value of a pending record.

    Returns:
        tuple: ``(p1, p2, similarity, timestamp, method, ai_similarity)``.

    Raises:
        ValueError: The record cannot be read.
    """
    parts = split_pair(val_str)
    if not parts:
        raise ValueError("The files of the pair are not known")
    p1, p2 = parts[:2]
    sim = int(parts[2]) if len(parts) > 2 and parts[2] else None
    ts = int(parts[3]) if len(parts) > 3 and parts[3] else 0
    method = DUPLICATE_METHOD_HASH
    if len(parts) > 4 and parts[4] in (
            DUPLICATE_METHOD_HASH, DUPLICATE_METHOD_AI,
            DUPLICATE_METHOD_BOTH):
        method = parts[4]
    ai_sim = int(parts[5]) if len(parts) > 5 and parts[5] else None
    return p1, p2, sim, ts, method, ai_sim


def _blur_histogram_axis(hist3, axis):
    """
    Applies a lightweight [0.25, 0.5, 0.25] box blur along one histogram axis.

    The blur makes the comparison tolerant to small color shifts that would
    otherwise move mass across adjacent bin boundaries.

    Args:
        hist3 (numpy.ndarray): 3D color histogram.
        axis (int): Axis (RGB channel) to blur along.

    Returns:
        numpy.ndarray: Blurred histogram with the same shape as ``hist3``.
    """
    pad_width = [(0, 0)] * hist3.ndim
    pad_width[axis] = (1, 1)
    padded = np.pad(hist3, pad_width, mode='edge')
    blurred = 0.0
    for offset, weight in zip((0, 1, 2), (0.25, 0.5, 0.25)):
        sl = [slice(None)] * hist3.ndim
        sl[axis] = slice(offset, offset + hist3.shape[axis])
        blurred += weight * padded[tuple(sl)]
    return blurred


def _color_histogram(rgb_img):
    """Return the normalized color histogram of an RGB image, or None.

    The image is reduced in place to COLOR_HIST_THUMBNAIL_SIZE.
    """
    rgb_img.thumbnail(COLOR_HIST_THUMBNAIL_SIZE, PIL.Image.Resampling.BILINEAR)
    data = np.asarray(rgb_img, dtype=np.uint8)
    hist, _ = np.histogramdd(
        data.reshape(-1, 3),
        bins=(COLOR_HIST_BINS,) * 3,
        range=((0, 256),) * 3,
        density=False
    )
    for axis in range(hist.ndim):
        hist = _blur_histogram_axis(hist, axis)
    hist = hist.ravel().astype(np.float64)
    norm = hist.sum()
    if norm <= 0:
        return None
    return hist / norm


def compute_color_histogram(path):
    """
    Computes a normalized 3D RGB color histogram for an image file.

    The image is downscaled to a small thumbnail before histogramming to keep
    the computation fast while remaining robust to resolution differences. A
    light box blur is applied so that colors close to a bin boundary still
    produce meaningful similarity with their neighbours.

    Args:
        path (str): Absolute path to the image file.

    Returns:
        numpy.ndarray | None: Flattened, L1-normalized color histogram of shape
            (COLOR_HIST_BINS ** 3,), or None if the image could not be read
            or processed.
    """
    try:
        with PIL.Image.open(path) as pil_img:
            return _color_histogram(pil_img.convert('RGB'))
    except Exception as exc:
        logger.warning(f"Color histogram failed for {path}: {exc}")
        return None


def compute_image_signature(path, with_hash=False):
    """
    Computes what verifies a candidate pair, reading the image once.

    Args:
        path (str): Absolute path to the image file.
        with_hash (bool): Also compute its perceptual hash (dHash).

    Returns:
        ImageSignature | None: The signature, or None if the image could not
            be read. Its histogram is None when it could not be computed.
    """
    try:
        with PIL.Image.open(path) as pil_img:
            image_hash = imagehash.dhash(pil_img) if with_hash else None
            rgb = pil_img.convert('RGB')
        pixels = np.asarray(
            rgb.convert('L').resize((PIXEL_SIGNATURE_SIZE,) * 2,
                                    PIL.Image.Resampling.BOX),
            dtype=np.uint8)
        return ImageSignature(_color_histogram(rgb), pixels, image_hash)
    except Exception as exc:
        logger.warning("Image signature failed for %s: %s", path, exc)
        return None


def pixel_similarity(pixels1, pixels2):
    """
    Compares two grey thumbnails made by compute_image_signature.

    Their mean brightness is removed first, so an image with other levels
    still matches. Then the mean absolute difference beyond
    PIXEL_MEAN_TOLERANCE lowers the score one point per grey level, and the
    largest difference beyond PIXEL_PEAK_TOLERANCE lowers it by
    PIXEL_PEAK_WEIGHT per level, up to PIXEL_PEAK_MAX_PENALTY: a small area
    that changed (e.g. a hand) is too little to move the mean, while a copy
    with a watermark is still a duplicate. The differences are averaged over
    3x3 pixels before taking the largest one, so the thin lines where sharp
    edges were resampled in another way do not count.

    Args:
        pixels1 (numpy.ndarray): First thumbnail.
        pixels2 (numpy.ndarray): Second thumbnail.

    Returns:
        int: Similarity percentage; 100 only for copies, resized or
            recompressed.
    """
    first = pixels1.astype(np.float32)
    second = pixels2.astype(np.float32)
    diff = np.abs((first - first.mean()) - (second - second.mean()))
    height, width = diff.shape
    padded = np.pad(diff, 1, mode='edge')
    local = sum(padded[row:row + height, column:column + width]
                for row in range(3) for column in range(3)) / 9.0
    score = (100.0
             - max(0.0, float(diff.mean()) - PIXEL_MEAN_TOLERANCE)
             - min(PIXEL_PEAK_MAX_PENALTY,
                   max(0.0, float(local.max()) - PIXEL_PEAK_TOLERANCE)
                   * PIXEL_PEAK_WEIGHT))
    return max(0, int(score))


def verified_hash_similarity(hash_similarity, signature1, signature2,
                             color_threshold=COLOR_HIST_MIN_CORRELATION):
    """
    Verifies the perceptual hash similarity of a pair with its images.

    Args:
        hash_similarity (int): Percentage given by the dHash distance.
        signature1 (ImageSignature | None): Signature of the first image.
        signature2 (ImageSignature | None): Signature of the second image.
        color_threshold (float): Minimum color histogram similarity.

    Returns:
        int | None: The lower of the hash and pixel similarities, or None
            when the colors are too different for a duplicate. The hash
            similarity is returned unchanged when an image could not be read.
    """
    if signature1 is None or signature2 is None:
        return hash_similarity
    if signature1.histogram is not None and signature2.histogram is not None \
            and compare_color_histograms(
                signature1.histogram, signature2.histogram) < color_threshold:
        return None
    return min(hash_similarity,
               pixel_similarity(signature1.pixels, signature2.pixels))


def hash_distance_similarity(distance):
    """Return the similarity percentage of a dHash distance."""
    return int((1.0 - (distance / MAX_DHASH_DISTANCE)) * 100)


def compare_color_histograms(hist1, hist2):
    """
    Computes the Bhattacharyya similarity between two color histograms.

    Args:
        hist1 (numpy.ndarray): First normalized color histogram.
        hist2 (numpy.ndarray): Second normalized color histogram.

    Returns:
        float: Similarity score in [0.0, 1.0], where 1.0 means identical
            color distributions.
    """
    return float(np.sqrt(hist1 * hist2).sum())


class HashWorker(QRunnable):
    """Worker to calculate image hash in a thread pool."""
    def __init__(self, path, detector, result_dict, mutex, semaphore, errors):
        super().__init__()
        self.path = path
        self.detector = detector
        self.result_dict = result_dict
        self.mutex = mutex
        self.semaphore = semaphore
        self.errors = errors

    def run(self):
        path = self.path

        def hash_image(_stopped, _progress):
            try:
                with PIL.Image.open(path) as pil_img:
                    return str(imagehash.dhash(pil_img))
            except Exception as e:
                logger.warning("HashWorker failed for %s: %s", path, e)
                return None

        try:
            completed, result = call_abandonable(
                hash_image, lambda: not self.detector._is_running,
                name="DuplicateHash", wait_for_slot=True)
            if completed and result is not None and self.detector._is_running:
                with QMutexLocker(self.mutex):
                    self.result_dict[path] = result
        except Exception as error:
            logger.exception("Could not start hash worker for %s", path)
            with QMutexLocker(self.mutex):
                self.errors.append(error)
        finally:
            self.semaphore.release()


class DuplicateCache(QObject):
    """
    Manages a persistent LMDB cache for perceptual hashes and duplicate relationships.
    Uses (device_id, inode) as primary keys for robustness against file renames/moves.
    """  # noqa: E501

    def __init__(self):
        super().__init__()
        self._path = DUPLICATE_CACHE_PATH
        self._lmdb_env = None
        self._hash_db = None
        self._exceptions_db = None
        self._pending_db = None
        self._bktree_db = None
        # In-memory copy of the BK-tree node hashes as uint64, for vectorized
        # Hamming queries; None means stale (rebuilt on the next query).
        self._bk_index = None
        self._hash_to_files_db = None
        self._db_lock = QMutex()  # Protects LMDB transactions
        # In-memory cache for hashes: (dev, inode) -> (hash_value, mtime, path)
        self._hash_cache = {}
        self._hash_cache_lock = QReadWriteLock()
        # Write transaction shared by the pairs marked inside
        # batched_writes(), and the thread that opened it.
        self._batch_txn = None
        self._batch_owner = None
        # (path, file stamp) -> content digest read by
        # prefetch_content_digests for the current batch.
        self._prefetched_digests = {}

        self.lmdb_open()

    def lmdb_open(self):
        cache_dir = Path(self._path)
        cache_dir.mkdir(parents=True, exist_ok=True)

        try:
            self._lmdb_env = lmdb.open(
                self._path,
                map_size=50 * 1024 * 1024 * 1024,  # 50GB default
                # Hashes, exceptions, pending, bktree, hash_to_files
                max_dbs=5,
                readonly=False,
                create=True
            )
            self._hash_db = self._lmdb_env.open_db(DUPLICATE_HASH_DB_NAME)
            self._exceptions_db = self._lmdb_env.open_db(DUPLICATE_EXCEPTIONS_DB_NAME)
            self._pending_db = self._lmdb_env.open_db(DUPLICATE_PENDING_DB_NAME)
            self._bktree_db = self._lmdb_env.open_db(DUPLICATE_BKTREE_DB_NAME)
            self._hash_to_files_db = self._lmdb_env.open_db(
                DUPLICATE_HASH_TO_FILES_DB_NAME,
                dupsort=True)
            with self._lmdb_env.begin(write=True) as txn:
                pending_version = txn.get(_PENDING_SCHEMA_KEY)
                if pending_version is None:
                    cursor = txn.cursor(db=self._pending_db)
                    keys = [key for key in cursor.iternext(values=False)
                            if not key.startswith(b"__")]
                    for key in keys:
                        txn.put(_LEGACY_PENDING_PREFIX + key, b"1",
                                db=self._pending_db)
                    for key in (b"__scan_completed_threshold__",
                                _SCAN_PATHS_KEY, _SCAN_STATES_KEY,
                                _SCAN_CONTENT_STATES_KEY,
                                _SCAN_AI_NEIGHBORS_KEY):
                        txn.delete(key, db=self._pending_db)
                    txn.put(_PENDING_SCHEMA_KEY, _PENDING_SCHEMA_VERSION)
                    logger.info("Preserved %d legacy pending pairs for reanalysis.",
                                len(keys))
                elif pending_version == b"1":
                    cursor = txn.cursor(db=self._pending_db)
                    keys = [key for key in cursor.iternext(values=False)
                            if not key.startswith(b"__")]
                    count = 0
                    for key in keys:
                        try:
                            ai_similarity = _parse_pending_value(
                                txn.get(key, db=self._pending_db).decode('utf-8'))[5]
                        except (ValueError, UnicodeDecodeError):
                            logger.warning("Cannot migrate pending pair %r", key)
                            continue
                        if ai_similarity is not None:
                            txn.put(_LEGACY_PENDING_PREFIX + key, b"ai",
                                    db=self._pending_db)
                            count += 1
                    txn.put(_PENDING_SCHEMA_KEY, _PENDING_SCHEMA_VERSION)
                    logger.info("Preserved %d AI scores for revalidation.", count)
                elif pending_version != _PENDING_SCHEMA_VERSION:
                    raise ValueError("Unsupported duplicate pending schema version")
            logger.info(f"Duplicate LMDB cache opened: {self._path}")
        except Exception as e:
            logger.error(f"Failed to open duplicate LMDB cache: {e}")
            self._lmdb_env = None

    def lmdb_close(self):
        if self._lmdb_env:
            self._lmdb_env.close()
            self._lmdb_env = None
            self._hash_db = None
            self._exceptions_db = None
            self._pending_db = None
            self._bktree_db = None
            self._bk_index = None
            self._hash_to_files_db = None

    def get_hash_stats(self):
        """Returns (count, size_bytes) for the hash database."""
        count = 0
        if not self._lmdb_env:
            return 0, 0

        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=False) as txn:
                count = txn.stat(db=self._hash_db)['entries']

        size = 0
        disk_path = os.path.join(self._path, "data.mdb")
        if os.path.exists(disk_path):
            size = os.path.getsize(disk_path)

        return count, size

    def clear_hashes(self):
        """Delete every hash and pending pair, but never the ignored pairs.

        The next detection calculates again what is deleted. The ignored
        pairs are decisions of the user, which nothing can calculate: only
        clear_exceptions deletes them all.

        Returns:
            bool: Whether the hashes were deleted. A database that cannot be
            opened is left as it is, since it may have ignored pairs.
        """
        if not self._lmdb_env:
            return False
        try:
            with QMutexLocker(self._db_lock):
                with self._lmdb_env.begin(write=True) as txn:
                    for db in (self._hash_db, self._hash_to_files_db,
                               self._bktree_db, self._pending_db):
                        txn.drop(db, delete=False)
                self._bk_index = None
                with QWriteLocker(self._hash_cache_lock):
                    self._hash_cache.clear()
                self._shrink_file()
        except lmdb.Error as e:
            logger.error(f"Error clearing duplicate LMDB: {e}")
            return False
        logger.info("Duplicate hash cache cleared.")
        return True

    def release_free_space(self):
        """Compact the file when most of it is free space.

        A big detection leaves it several times larger than its data, and
        LMDB never makes it smaller.

        Returns:
            bool: Whether the file was compacted.
        """
        if not self._lmdb_env:
            return False
        file_path = os.path.join(self._path, "data.mdb")
        try:
            with QMutexLocker(self._db_lock):
                with self._lmdb_env.begin(write=False) as txn:
                    stats = [txn.stat(db=db) for db in (
                        self._hash_db, self._exceptions_db, self._pending_db,
                        self._bktree_db, self._hash_to_files_db)]
                used = sum(stat["psize"] * (stat["branch_pages"]
                                            + stat["leaf_pages"]
                                            + stat["overflow_pages"])
                           for stat in stats)
                size = os.path.getsize(file_path)
                if size - used < max(_MIN_FREE_BYTES, size // 2):
                    return False
                self._shrink_file()
                new_size = os.path.getsize(file_path)
        except (OSError, lmdb.Error) as e:
            logger.warning(f"Could not compact the duplicate LMDB: {e}")
            return False
        if new_size >= size:
            return False
        logger.info("Duplicate LMDB compacted from %d to %d MiB.",
                    size >> 20, new_size >> 20)
        return True

    def _shrink_file(self):
        """Give the free space of the database back to the disk.

        LMDB only keeps it for later, so a copy without it takes the place of
        the file. An error leaves the file as it was, which works as well.
        The caller holds _db_lock.
        """
        self._lmdb_env.close()
        try:
            with open(os.path.join(self._path, "lock.mdb"), "ab") as lock_file:
                # Only granted when no other process has the database open:
                # it would go on writing in the old file (see
                # ThumbnailCache._delete_cache_file).
                fcntl.lockf(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, 0)
                env = lmdb.open(self._path, readonly=True, lock=False,
                                create=False)
                try:
                    with replace_file(os.path.join(self._path, "data.mdb"),
                                      binary=True) as file:
                        env.copyfd(file.fileno(), compact=True)
                        # The ignored pairs are only there from now on.
                        os.fsync(file.fileno())
                finally:
                    env.close()
        except (OSError, lmdb.Error) as e:
            logger.warning(f"The duplicate LMDB keeps its size on disk: {e}")
        finally:
            self.lmdb_open()

    def clear_exceptions(self):
        """Clears all entries from the exceptions database."""
        if not self._lmdb_env or self._exceptions_db is None:
            return False
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                # Clear the DB but keep the handle valid
                txn.drop(self._exceptions_db, delete=False)
        logger.info("Duplicate exceptions database cleared.")
        return True

    def clear_pending(self):
        """Clears all entries from the pending duplicates search database."""
        if not self._lmdb_env or self._pending_db is None:
            return False
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                # Clear the DB but keep the handle valid
                txn.drop(self._pending_db, delete=False)
        logger.info("Duplicate pending search cache cleared.")
        return True

    def clear_pending_scan_metadata(self):
        """Invalidate the completed-scan marker without removing pending pairs."""
        if not self._lmdb_env or self._pending_db is None:
            return False
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                txn.delete(b"__scan_completed_threshold__", db=self._pending_db)
                txn.delete(_SCAN_PATHS_KEY, db=self._pending_db)
                txn.delete(_SCAN_STATES_KEY, db=self._pending_db)
                txn.delete(_SCAN_CONTENT_STATES_KEY, db=self._pending_db)
                txn.delete(_SCAN_PARTIAL_KEY, db=self._pending_db)
                txn.delete(_SCAN_COVERAGE_KEY, db=self._pending_db)
        return True

    def remove_pending_for_file_ids(self, file_ids, scope_file_ids=None):
        """Remove pending pairs involving any changed file identity."""
        if not file_ids or not self._lmdb_env or self._pending_db is None:
            return 0
        identities = {self._get_lmdb_key(dev, inode) for dev, inode in file_ids}
        scope_identities = (None if scope_file_ids is None else {
            self._get_lmdb_key(dev, inode) for dev, inode in scope_file_ids})
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                return self._remove_pending_for_identities(
                    txn, identities, scope_identities)

    def _remove_pending_for_identities(self, txn, identities, scope_identities=None):
        cursor = txn.cursor(db=self._pending_db)
        keys_to_delete = []
        for key in cursor.iternext(values=False):
            if txn.get(_LEGACY_PENDING_PREFIX + key, db=self._pending_db):
                continue
            parts = key.split(b'-')
            if len(parts) == 4:
                first, second = b'-'.join(parts[:2]), b'-'.join(parts[2:])
                if ((first in identities or second in identities)
                        and (scope_identities is None or (
                            first in scope_identities and second in scope_identities))):
                    keys_to_delete.append(key)
        for key in keys_to_delete:
            txn.delete(key, db=self._pending_db)
            txn.delete(_LEGACY_PENDING_PREFIX + key, db=self._pending_db)
        return len(keys_to_delete)

    def set_pending_scan_metadata(self, threshold, ai_threshold=None,
                                  scan_scope=None, path_hashes=None,
                                  file_states=None, previous_marker=None,
                                  ai_neighbors=None, partial_paths=None,
                                  content_states=None):
        """
        Stores scan completion metadata for pending duplicates database.

        When the FAISS pipeline is enabled the AI threshold is stored too, so
        changing it invalidates previously completed scans.

        Args:
            threshold (int): Perceptual hash similarity threshold used.
            ai_threshold (int, optional): AI similarity threshold used, or
                None when the AI pipeline is disabled.
            scan_scope (str, optional): Digest of the paths in the scan.
            path_hashes (set, optional): SHA-256 digests of the completed paths.
            file_states (dict, optional): Path digests mapped to file-state digests.
            previous_marker (bytes, optional): Marker for a retained larger scope.
            partial_paths (dict, optional): Path digests mapped to the
                frozenset of path digests they were compared with, for the
                files not compared with the whole retained scan.
            content_states (dict, optional): Path digests mapped to the
                digest of the file state without ctime.
        """
        if not self._lmdb_env or self._pending_db is None:
            return False
        ai_str = str(ai_threshold) if ai_threshold is not None else ""
        meta_str = f"{threshold}|{ai_str}|{_SCAN_VERSION}|{scan_scope or ''}"
        marker = previous_marker or meta_str.encode('utf-8')
        paths_value = b''.join(sorted(path_hashes or ()))
        if partial_paths:
            partial_value, coverage_value = _encode_partial_paths(
                partial_paths, paths_value)
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                txn.put(b"__scan_completed_threshold__",
                        marker, db=self._pending_db)
                if path_hashes is None:
                    txn.delete(_SCAN_PATHS_KEY, db=self._pending_db)
                else:
                    txn.put(_SCAN_PATHS_KEY, paths_value, db=self._pending_db)
                if file_states is None:
                    txn.delete(_SCAN_STATES_KEY, db=self._pending_db)
                else:
                    txn.put(_SCAN_STATES_KEY, b''.join(
                        key + file_states[key] for key in sorted(file_states)),
                        db=self._pending_db)
                if content_states is None or file_states is None:
                    txn.delete(_SCAN_CONTENT_STATES_KEY, db=self._pending_db)
                else:
                    txn.put(_SCAN_CONTENT_STATES_KEY, b''.join(
                        key + content_states[key]
                        for key in sorted(content_states)),
                        db=self._pending_db)
                if partial_paths:
                    txn.put(_SCAN_PARTIAL_KEY, partial_value, db=self._pending_db)
                    txn.put(_SCAN_COVERAGE_KEY, coverage_value, db=self._pending_db)
                else:
                    txn.delete(_SCAN_PARTIAL_KEY, db=self._pending_db)
                    txn.delete(_SCAN_COVERAGE_KEY, db=self._pending_db)
                if ai_neighbors is _KEEP_AI_NEIGHBORS:
                    pass
                elif ai_neighbors is None:
                    txn.delete(_SCAN_AI_NEIGHBORS_KEY, db=self._pending_db)
                else:
                    txn.put(_SCAN_AI_NEIGHBORS_KEY,
                            _encode_ai_neighbors(ai_neighbors),
                            db=self._pending_db)
        logger.info(f"Duplicate scan metadata saved for threshold {threshold} "
                    f"(AI threshold {ai_threshold}).")
        return True

    def get_completed_content_states(self):
        """Returns the ``content_states`` stored with the completed scan.

        Empty for records written before content states existed; callers
        then treat every state change as a content change.
        """
        if not self._lmdb_env or self._pending_db is None:
            return {}
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin() as txn:
                value = txn.get(_SCAN_CONTENT_STATES_KEY, db=self._pending_db)
        if not value or len(value) % 64:
            return {}
        return {value[i:i + 32]: value[i + 32:i + 64]
                for i in range(0, len(value), 64)}

    def get_partial_scan_paths(self):
        """Returns the ``partial_paths`` stored with the completed scan."""
        if not self._lmdb_env or self._pending_db is None:
            return {}
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin() as txn:
                partial = txn.get(_SCAN_PARTIAL_KEY, db=self._pending_db)
                coverage = txn.get(_SCAN_COVERAGE_KEY, db=self._pending_db)
                paths_value = txn.get(_SCAN_PATHS_KEY, db=self._pending_db)
        return _decode_partial_paths(partial, coverage, paths_value or b"")

    def get_hash_failures(self):
        """
        Returns the files that previously could not be hashed.

        Returns:
            dict: SHA-256 path digests mapped to the SHA-256 digest of the file
                state (device, inode, mtime, ctime and size) that failed.
        """
        if not self._lmdb_env or self._pending_db is None:
            return {}
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin() as txn:
                value = txn.get(_HASH_FAILURES_KEY, db=self._pending_db)
        if not value:
            return {}
        if len(value) % 64:
            logger.warning("Invalid hash failure list; retrying those files.")
            return {}
        return {value[i:i + 32]: value[i + 32:i + 64]
                for i in range(0, len(value), 64)}

    def set_hash_failures(self, failures):
        """Stores the mapping returned by :meth:`get_hash_failures`."""
        if not self._lmdb_env or self._pending_db is None:
            return False
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                if failures:
                    txn.put(_HASH_FAILURES_KEY, b"".join(
                        key + failures[key] for key in sorted(failures)),
                        db=self._pending_db)
                else:
                    txn.delete(_HASH_FAILURES_KEY, db=self._pending_db)
        return True

    def get_ai_neighbors(self):
        if not self._lmdb_env or self._pending_db is None:
            return None
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin() as txn:
                value = txn.get(_SCAN_AI_NEIGHBORS_KEY, db=self._pending_db)
        if value is None:
            return None
        try:
            if value[:len(_AI_NEIGHBORS_MAGIC)] in (
                    _AI_NEIGHBORS_MAGIC, _AI_NEIGHBORS_VECTORS_MAGIC):
                return _decode_ai_neighbors(value)
            # Snapshots written by earlier versions were stored as JSON.
            return json.loads(value)
        except (ValueError, UnicodeDecodeError):
            logger.warning("Invalid cached AI neighbors; rebuilding them.")
            return None

    def is_pending_scan_completed(self, threshold, ai_threshold=None,
                                  scan_scope=None):
        """
        Checks if a pending scan was previously completed for the given
        thresholds.

        Args:
            threshold (int): Perceptual hash similarity threshold.
            ai_threshold (int, optional): AI similarity threshold that must
                also match; when None, a completed AI scan is compatible.
            scan_scope (str, optional): Digest of the paths in the scan.

        Returns:
            bool: True when a completed scan exists for the given thresholds.
        """
        if not self._lmdb_env or self._pending_db is None:
            return False
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=False) as txn:
                val = txn.get(b"__scan_completed_threshold__",
                              db=self._pending_db)
                return self._scan_metadata_matches(
                    val, threshold, ai_threshold, scan_scope)

    @staticmethod
    def _scan_metadata_matches(value, threshold, ai_threshold, scan_scope=None):
        if value is None:
            return False
        try:
            parts = value.decode('utf-8').split('|')
            saved_thresh = int(parts[0])
            saved_ai = int(parts[1]) if len(parts) > 1 and parts[1] else None
            if (saved_thresh != int(threshold) or len(parts) < 3
                    or parts[2] != _SCAN_VERSION):
                return False
            if scan_scope is not None and (len(parts) < 4 or parts[3] != scan_scope):
                return False
            return ai_threshold is None or saved_ai == int(ai_threshold)
        except (ValueError, UnicodeDecodeError):
            return False

    def get_completed_scan_snapshot(self, threshold, ai_threshold=None):
        """Return the last compatible scope and file states from one transaction."""
        if not self._lmdb_env or self._pending_db is None:
            return None, None, None
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=False) as txn:
                marker = txn.get(b"__scan_completed_threshold__", db=self._pending_db)
                if not self._scan_metadata_matches(marker, threshold, ai_threshold):
                    return None, None, None
                paths = txn.get(_SCAN_PATHS_KEY, db=self._pending_db)
                states = txn.get(_SCAN_STATES_KEY, db=self._pending_db)
        if paths is None:
            return None, None, marker
        if len(paths) % 32:
            logger.warning("Invalid completed duplicate scan path list.")
            return None, None, None
        if states is not None and len(states) % 64:
            logger.warning("Invalid completed duplicate scan file states.")
            return None, None, None
        path_hashes = {paths[i:i + 32] for i in range(0, len(paths), 32)}
        file_states = (None if states is None else {
            states[i:i + 32]: states[i + 32:i + 64]
            for i in range(0, len(states), 64)})
        return path_hashes, file_states, marker

    def __del__(self):
        self.lmdb_close()

    @staticmethod
    def _get_inode_info(path):
        try:
            if not path:
                return 0, None
            stat_info = os.stat(path)
            return stat_info.st_dev, struct.pack('Q', stat_info.st_ino)
        except OSError:
            return 0, None

    @staticmethod
    def _hash_str_to_bytes(hash_str):
        return struct.pack('>Q', int(hash_str, 16))

    @staticmethod
    def _hamming_distance(h1_bytes, h2_bytes):
        return bin(struct.unpack('>Q', h1_bytes)[0] ^
                   struct.unpack('>Q', h2_bytes)[0]).count('1')

    @staticmethod
    def _get_lmdb_key(dev_id, inode_key_bytes):
        return f"{dev_id}-{inode_key_bytes.hex()}".encode('utf-8')

    def get_hash_and_path(self, dev_id, inode_key_bytes):
        """Retrieves hash, mtime and path for a given (dev_id, inode_key_bytes)."""
        # Check in-memory cache first
        with QReadLocker(self._hash_cache_lock):
            cached_data = self._hash_cache.get((dev_id, inode_key_bytes))
            if cached_data:
                return cached_data  # (hash_value, mtime, path)

        # Check LMDB
        if not self._lmdb_env:
            return None, 0, None

        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=False) as txn:
                lmdb_key = self._get_lmdb_key(dev_id, inode_key_bytes)
                value_bytes = txn.get(lmdb_key, db=self._hash_db)
        entry = self._parse_hash_entry(value_bytes)
        if entry is None:
            return None, 0, None
        with QWriteLocker(self._hash_cache_lock):
            self._hash_cache[(dev_id, inode_key_bytes)] = entry
        return entry

    @staticmethod
    def _parse_hash_entry(value_bytes):
        """Parses a hash DB value into ``(hash, mtime, path)``, or None."""
        if not value_bytes:
            return None
        # Handle format "hash_value_str|mtime|path_str" or old "hash|path"
        parts = value_bytes.decode('utf-8').split('|', 2)
        if len(parts) == 3:
            return (parts[0], float(parts[1]),
                    os.path.abspath(os.path.normpath(parts[2])))
        if len(parts) == 2:
            # Old format without mtime: force a re-hash
            return parts[0], 0.0, os.path.abspath(os.path.normpath(parts[1]))
        return None

    def get_hash_infos_for_files(self, items):
        """Batch form of :meth:`get_hash_info_for_path`.

        ``items`` is a sequence of ``(mtime, dev_id, inode_key_bytes)``. All
        entries missing from the in-memory cache are read in a single LMDB
        transaction; opening one per file dominated the cost of checking
        large collections. Returns one ``(hash, mtime, path)`` tuple per item,
        ``(None, 0, None)`` when there is no hash or the mtime differs.
        """
        keys = [(dev_id, inode) for _mtime, dev_id, inode in items]
        with QReadLocker(self._hash_cache_lock):
            found = {key: self._hash_cache.get(key) for key in keys}
        missing = [key for key, entry in found.items() if not entry]
        if missing and self._lmdb_env:
            loaded = {}
            with QMutexLocker(self._db_lock):
                with self._lmdb_env.begin(write=False) as txn:
                    for key in missing:
                        entry = self._parse_hash_entry(txn.get(
                            self._get_lmdb_key(*key), db=self._hash_db))
                        if entry is not None:
                            loaded[key] = entry
            if loaded:
                with QWriteLocker(self._hash_cache_lock):
                    self._hash_cache.update(loaded)
                found.update(loaded)
        results = []
        for (mtime, dev_id, inode), key in zip(items, keys):
            entry = found.get(key) if inode else None
            # Return hash only if mtime matches (with small float tolerance)
            if entry and entry[0] and abs(entry[1] - mtime) < 0.001:
                results.append(entry)
            else:
                results.append((None, 0, None))
        return results

    def get_hash_info_for_path(self, path, current_mtime, dev_id=None,
                               inode_key_bytes=None):
        if dev_id is None or inode_key_bytes is None:
            dev_id, inode_key_bytes = self._get_inode_info(path)
        if not inode_key_bytes:
            return None, 0, None
        hash_value, cached_mtime, cached_path = self.get_hash_and_path(
            dev_id,
            inode_key_bytes)
        # Return hash only if mtime matches (with small float tolerance)
        if hash_value and abs(cached_mtime - current_mtime) < 0.001:
            return hash_value, cached_mtime, cached_path
        return None, 0, None

    def add_hash_for_path(self,
                          path, hash_value, mtime, dev_id=None, inode_key_bytes=None):
        if dev_id is None or inode_key_bytes is None:  # noqa: E501

            dev_id, inode_key_bytes = self._get_inode_info(path)
        if not inode_key_bytes or not self._lmdb_env:
            return False

        hash_bytes = self._hash_str_to_bytes(hash_value)
        file_id_bytes = f"{dev_id}-{inode_key_bytes.hex()}".encode('utf-8')

        path = os.path.abspath(os.path.normpath(path))
        value_str = f"{hash_value}|{mtime}|{path}"
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                lmdb_key = self._get_lmdb_key(dev_id, inode_key_bytes)

                # Check if the file already had a different hash (update)
                old_val = txn.get(lmdb_key, db=self._hash_db)
                if old_val:
                    old_parts = old_val.decode('utf-8').split('|')
                    if old_parts[0] != hash_value:  # noqa: E501
                        old_h_bytes = self._hash_str_to_bytes(old_parts[0])
                        txn.delete(old_h_bytes,
                                   file_id_bytes, db=self._hash_to_files_db)

                txn.put(lmdb_key, value_str.encode('utf-8'), db=self._hash_db)
                txn.put(hash_bytes, file_id_bytes, db=self._hash_to_files_db)

                # Incremental update of the persistent BK-Tree
                self._persistent_bktree_add(txn, hash_bytes)  # noqa: E501

        with QWriteLocker(self._hash_cache_lock):
            self._hash_cache[(dev_id, inode_key_bytes)] = (hash_value, mtime, path)
        return True

    def add_hashes_batch(self, items, progress_callback=None):
        """
        Batches multiple hash additions into a single LMDB transaction.
        items is a list of tuples: (path, hash_value, mtime, dev_id, inode_key_bytes)
        """
        if not items or not self._lmdb_env:
            return

        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                for idx, item in enumerate(items):
                    p, hash_value, mtime, dev_id, inode_key_bytes = item
                    if dev_id is None or inode_key_bytes is None:
                        dev_id, inode_key_bytes = self._get_inode_info(p)
                    if not inode_key_bytes:
                        continue

                    hash_bytes = self._hash_str_to_bytes(hash_value)
                    file_id_bytes = f"{dev_id}-{inode_key_bytes.hex()}".encode('utf-8')
                    norm_p = os.path.abspath(os.path.normpath(p))
                    value_str = f"{hash_value}|{mtime}|{norm_p}"

                    lmdb_key = self._get_lmdb_key(dev_id, inode_key_bytes)
                    old_val = txn.get(lmdb_key, db=self._hash_db)
                    if old_val:
                        old_parts = old_val.decode('utf-8').split('|')
                        if old_parts[0] != hash_value:
                            old_h_bytes = self._hash_str_to_bytes(old_parts[0])
                            txn.delete(old_h_bytes, file_id_bytes, db=self._hash_to_files_db)

                    txn.put(lmdb_key, value_str.encode('utf-8'), db=self._hash_db)
                    txn.put(hash_bytes, file_id_bytes, db=self._hash_to_files_db)
                    self._persistent_bktree_add(txn, hash_bytes)

                    if progress_callback:
                        progress_callback(idx + 1, len(items), norm_p)

        with QWriteLocker(self._hash_cache_lock):
            for item in items:
                p, hash_value, mtime, dev_id, inode_key_bytes = item
                if dev_id and inode_key_bytes:
                    norm_p = os.path.abspath(os.path.normpath(p))
                    self._hash_cache[(dev_id, inode_key_bytes)] = (hash_value, mtime, norm_p)

    def _persistent_bktree_add(self, txn, hash_bytes):
        self._bk_index = None
        root_hash = txn.get(b'__root__', db=self._bktree_db)
        if root_hash is None:
            txn.put(b'__root__', hash_bytes, db=self._bktree_db)
            return

        curr_hash = root_hash
        while True:
            if curr_hash == hash_bytes:
                return
            dist = self._hamming_distance(hash_bytes, curr_hash)
            children = self._decode_children(txn.get(curr_hash, db=self._bktree_db))

            if dist in children:
                curr_hash = children[dist]
            else:
                children[dist] = hash_bytes
                txn.put(curr_hash, self._encode_children(children), db=self._bktree_db)
                break

    def persistent_bktree_query(self, hash_str, max_dist):
        """Searches the tree's hashes for those within ``max_dist`` bits.

        Returns the same (hash_bytes, distance) pairs as walking the BK-tree,
        but compares against an in-memory uint64 copy of its nodes with
        vectorized XOR + popcount: one C pass instead of visiting a large
        share of the tree node by node (one LMDB read each) in Python.
        """
        hash_bytes = self._hash_str_to_bytes(hash_str)
        with QMutexLocker(self._db_lock):
            index = self._bk_index
            if index is None:
                index = self._bk_index = self._build_bk_index()
        if index is None:
            return self._persistent_bktree_walk(hash_bytes, max_dist)
        values, node_hashes = index
        if not node_hashes:
            return []
        query = np.uint64(struct.unpack('>Q', hash_bytes)[0])
        distances = np.bitwise_count(np.bitwise_xor(values, query))
        matches = np.flatnonzero(distances <= max_dist)
        return [(node_hashes[i], int(distances[i])) for i in matches]

    def _build_bk_index(self):
        """Loads every BK-tree node hash; caller holds ``_db_lock``."""
        if not hasattr(np, "bitwise_count") or not self._lmdb_env:
            return None  # numpy < 2.0: keep the tree walk
        nodes = []
        with self._lmdb_env.begin(write=False) as txn:
            root = txn.get(b'__root__', db=self._bktree_db)
            if root:
                nodes.append(bytes(root))
            cursor = txn.cursor(db=self._bktree_db)
            for key, value in cursor:
                if key == b'__root__':
                    continue
                nodes.extend(bytes(h) for h in
                             self._decode_children(value).values())
        nodes = list(dict.fromkeys(nodes))
        values = np.fromiter((struct.unpack('>Q', h)[0] for h in nodes),
                             dtype=np.uint64, count=len(nodes))
        return values, nodes

    def _persistent_bktree_walk(self, hash_bytes, max_dist):
        """Classic BK-tree search (fallback without numpy.bitwise_count)."""
        results = []
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=False) as txn:
                root = txn.get(b'__root__', db=self._bktree_db)
                if not root:
                    return []
                candidates = [root]
                while candidates:
                    curr = candidates.pop()
                    dist = self._hamming_distance(hash_bytes, curr)
                    if dist <= max_dist:
                        results.append((curr, dist))
                    children = self._decode_children(txn.get(curr, db=self._bktree_db))
                    for d, child_hash in children.items():
                        if abs(dist - d) <= max_dist:
                            candidates.append(child_hash)
        return results

    def _read_hashes(self, txn):
        """Return the ``(hash, file id)`` of every entry of the hashes."""
        entries = []
        for file_id_bytes, value_bytes in txn.cursor(db=self._hash_db):
            try:
                hash_bytes = self._hash_str_to_bytes(
                    value_bytes.split(b'|', 1)[0])
            except (ValueError, struct.error) as e:
                logger.error(f"Error re-indexing {file_id_bytes}: {e}")
                continue
            entries.append((hash_bytes, file_id_bytes))
        return entries

    @classmethod
    def _bktree_records(cls, hashes):
        """Build in memory the BK-tree of some hashes.

        It is the one that _persistent_bktree_add makes with them, one by
        one.

        Args:
            hashes (Iterable[bytes]): The hashes, in the order they are added.

        Returns:
            list[tuple[bytes, bytes]]: The records of the database, sorted.
        """
        values = iter(dict.fromkeys(map(int.from_bytes, hashes)))
        root = next(values, None)
        if root is None:
            return []
        nodes = {}  # Their children, by the distance.
        for value in values:
            node = root
            while True:  # The values are all different.
                distance = (node ^ value).bit_count()
                child = nodes.setdefault(node, {}).setdefault(distance, value)
                if child == value:
                    break
                node = child
        pack = struct.Struct('>Q').pack
        records = [
            (pack(node), cls._encode_children(
                {distance: pack(child) for distance, child in children.items()}))
            for node, children in nodes.items()]
        records.append((b'__root__', pack(root)))
        records.sort()
        return records

    def regenerate_bktree(self):
        """
        Regenerates the BK-Tree and reverse index from the hashes database.
        Useful if index corruption is suspected.

        They are built in memory without holding the lock, which the window
        needs to rename or delete an image, and written at once.
        """
        if not self._lmdb_env:
            return False

        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin() as txn:
                version = txn.id()
                entries = self._read_hashes(txn)
        records = self._bktree_records(hash_bytes for hash_bytes, _ in entries)

        with QMutexLocker(self._db_lock):
            if not self._lmdb_env:
                return False  # Closed meanwhile.
            with self._lmdb_env.begin(write=True) as txn:
                if txn.id() != version + 1:
                    # Something was written meanwhile, seldom the hashes.
                    previous, entries = entries, self._read_hashes(txn)
                    if entries != previous:
                        records = self._bktree_records(
                            hash_bytes for hash_bytes, _ in entries)
                self._bk_index = None
                for db, items in ((self._bktree_db, records),
                                  (self._hash_to_files_db, sorted(entries))):
                    # Clears the database and keeps its handle valid.
                    txn.drop(db, delete=False)
                    txn.cursor(db=db).putmulti(items)
        return True

    def get_hashed_paths(self):
        """Returns the paths stored in the hash cache."""
        paths = []
        if not self._lmdb_env or self._hash_db is None:
            return paths
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin() as txn:
                for value in txn.cursor(db=self._hash_db).iternext(keys=False):
                    parts = value.decode('utf-8', 'replace').split('|', 2)
                    if len(parts) == 3:
                        paths.append(os.path.abspath(os.path.normpath(parts[2])))
        return paths

    def remove_stale_hash_entries(self, file_ids):
        """
        Removes hash entries whose inode no longer belongs to their path.

        Args:
            file_ids (iterable): ``(dev, inode_bytes)`` identities to drop.
        """
        if not file_ids or not self._lmdb_env:
            return 0
        removed = 0
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                for dev, inode in file_ids:
                    key = self._get_lmdb_key(dev, inode)
                    value = txn.get(key, db=self._hash_db)
                    if not value:
                        continue
                    hash_str = value.decode('utf-8').split('|', 1)[0]
                    txn.delete(self._hash_str_to_bytes(hash_str), key,
                               db=self._hash_to_files_db)
                    txn.delete(key, db=self._hash_db)
                    removed += 1
        with QWriteLocker(self._hash_cache_lock):
            for file_id in file_ids:
                self._hash_cache.pop(file_id, None)
        if removed:
            logger.info("Removed %d stale hash entries of replaced files.", removed)
        return removed

    def get_files_for_hash(self, hash_bytes):
        """Returns all files that share a hash using the reverse index.
        """  # noqa: E501
        files = []
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=False) as txn:
                cursor = txn.cursor(db=self._hash_to_files_db)
                if cursor.set_key(hash_bytes):
                    for file_id_bytes in cursor.iternext_dup():
                        info = txn.get(file_id_bytes, db=self._hash_db)
                        if info:
                            parts = info.decode('utf-8').split('|', 2)
                            if len(parts) >= 3:
                                fid_str = file_id_bytes.decode('utf-8')
                                dev = int(fid_str.split('-')[0])
                                inode = bytes.fromhex(fid_str.split('-')[1])
                                files.append((parts[2], dev, inode))
        return files

    def check_reverse_index_integrity(self):
        """
        Performs a diagnostic of the reverse index.
        Returns a dictionary with the count of total and orphaned entries.
        """
        stats = {'total': 0, 'orphans': 0, 'mismatches': 0}
        if not self._lmdb_env:
            return stats

        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=False) as txn:
                cursor = txn.cursor(db=self._hash_to_files_db)
                for hash_bytes, file_id_bytes in cursor:
                    stats['total'] += 1
                    info = txn.get(file_id_bytes, db=self._hash_db)
                    if not info:
                        stats['orphans'] += 1
                        continue

                    try:
                        stored_hash_str = info.decode('utf-8').split('|')[0]
                        if self._hash_str_to_bytes(stored_hash_str) != hash_bytes:
                            stats['mismatches'] += 1
                    except Exception:
                        stats['orphans'] += 1
        return stats

    def prune_reverse_index_orphans(self):
        """Removes orphaned records from the reverse index surgically
        without rebuilding the entire tree.
        """
        removed = 0
        if not self._lmdb_env:
            return 0

        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                cursor = txn.cursor(db=self._hash_to_files_db)
                for hash_bytes, file_id_bytes in cursor:
                    info = txn.get(file_id_bytes, db=self._hash_db)
                    should_delete = False
                    if not info:
                        should_delete = True
                    else:
                        stored_hash_str = info.decode('utf-8').split('|')[0]
                        if self._hash_str_to_bytes(stored_hash_str) != hash_bytes:
                            should_delete = True

                    if should_delete:
                        cursor.delete()
                        removed += 1
        return removed

    @staticmethod
    def _decode_children(data):
        if not data:
            return {}
        res = {}
        for i in range(0, len(data), 9):
            res[data[i]] = data[i+1:i+9]
        return res

    @staticmethod
    def _encode_children(children_dict):
        res = bytearray()
        for d, h in children_dict.items():
            res.append(d)
            res.extend(h)
        return bytes(res)

    def remove_hash_for_path(self, path, clear_relationships=True):
        """
        Removes the hash entry for a path.

        Args:
            path: File path.
            clear_relationships: If True, also wipes all entries in pending and
                               exceptions DBs involving this file.
        """
        dev_id, inode_key_bytes = self._get_inode_info(path)
        if not inode_key_bytes or not self._lmdb_env:
            return False

        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                lmdb_key = self._get_lmdb_key(dev_id, inode_key_bytes)

                # Safeguard: Do not proceed if identity information is invalid
                if dev_id == 0 or not inode_key_bytes:
                    return False

                # Clear the reverse index before removing the main entry
                val_bytes = txn.get(lmdb_key, db=self._hash_db)
                if val_bytes:
                    try:
                        parts = val_bytes.decode('utf-8').split('|')
                        h_bytes = self._hash_str_to_bytes(parts[0])
                        txn.delete(h_bytes, lmdb_key, db=self._hash_to_files_db)
                    except Exception:
                        pass

                txn.delete(lmdb_key, db=self._hash_db)

        with QWriteLocker(self._hash_cache_lock):
            self._hash_cache.pop((dev_id, inode_key_bytes), None)

        # Also remove any exceptions involving this path
        if clear_relationships:
            path = os.path.abspath(os.path.normpath(path))
            with QMutexLocker(self._db_lock):
                with self._lmdb_env.begin(write=True) as txn:
                    self._forget_ignored_locked(txn, {path}, {lmdb_key})
            self._remove_pair_entries_for_path(
                dev_id, inode_key_bytes, self._pending_db)
        return True

    def _identities_by_path(self, paths):
        """Find the stored identities of paths that no longer exist.

        The in-memory cache is looked at first; the hash database is read
        once for the remaining paths.

        Args:
            paths (set[str]): Normalized absolute paths.

        Returns:
            dict[str, tuple[int, bytes]]: Path to ``(dev, inode bytes)``.
        """
        found = {}
        with QReadLocker(self._hash_cache_lock):
            for identity, entry in self._hash_cache.items():
                if entry and entry[2] in paths:
                    found[entry[2]] = identity
        missing = paths - set(found)
        if not missing or not self._lmdb_env or self._hash_db is None:
            return found
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=False) as txn:
                for key, value in txn.cursor(db=self._hash_db):
                    try:
                        path = self._hash_entry_path(value)
                        if path is None:
                            continue
                        path = os.path.abspath(os.path.normpath(path))
                        if path not in missing:
                            continue
                        dev, inode_hex = bytes(key).decode('ascii').rsplit('-', 1)
                        found[path] = (int(dev), bytes.fromhex(inode_hex))
                    except (ValueError, UnicodeDecodeError):
                        continue
                    missing.discard(path)
                    if not missing:
                        break
        return found

    def forget_files(self, files, keep_ignored=False):
        """Remove the entries of deleted files.

        It is called after the deletion, so the identity of a file cannot be
        read from it: the caller gives it when known (the thumbnail list keeps
        it), and it is looked up by path otherwise. The hash entries, their
        reverse index entries and the pending and ignored pairs of the files
        are removed in a single transaction. An entry whose stored path is not
        the deleted one (its inode was reused by another file) is kept, and so
        is an ignored pair of other files (see _forget_ignored_locked).

        Args:
            files (Mapping[str, tuple | None]): Deleted path to its
                ``(st_dev, st_ino)`` identity (the inode as an integer or as
                its packed bytes), or ``None`` when unknown.
            keep_ignored (bool): Keep the ignored pairs of the files. They
                are decisions of the user, still valid if a file that another
                program moved away comes back.

        Returns:
            int: Number of removed hash entries.
        """
        if not files or not self._lmdb_env or self._hash_db is None:
            return 0
        identities = {}
        unknown = set()
        for path, identity in files.items():
            path = os.path.abspath(os.path.normpath(path))
            if identity and identity[0] and identity[1] is not None:
                dev, inode = identity[0], identity[1]
                if isinstance(inode, int):
                    inode = struct.pack('Q', inode)
                identities[path] = (int(dev), bytes(inode))
            else:
                unknown.add(path)
        if unknown:
            identities.update(self._identities_by_path(unknown))
        if not identities and keep_ignored:
            return 0

        removed = []
        file_ids = set()
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                for path, (dev, inode) in identities.items():
                    key = self._get_lmdb_key(dev, inode)
                    value = txn.get(key, db=self._hash_db)
                    if value is None:
                        file_ids.add(key)  # Pairs may exist without a hash.
                        continue
                    try:
                        stored = self._hash_entry_path(value)
                        if stored is not None and \
                                os.path.abspath(os.path.normpath(stored)) != path:
                            continue  # The inode now belongs to another file.
                        hash_str = bytes(value).decode('utf-8').split('|', 1)[0]
                        txn.delete(self._hash_str_to_bytes(hash_str), key,
                                   db=self._hash_to_files_db)
                    except (ValueError, UnicodeDecodeError):
                        pass  # Corrupted entry: only the entry is removed.
                    txn.delete(key, db=self._hash_db)
                    file_ids.add(key)
                    removed.append((dev, inode))
                if self._pending_db is not None:
                    self._remove_pending_for_identities(txn, file_ids)
                if self._exceptions_db is not None and not keep_ignored:
                    # Also those of the files that have no hash.
                    self._forget_ignored_locked(
                        txn, unknown.union(identities), file_ids)
        if removed:
            with QWriteLocker(self._hash_cache_lock):
                for identity in removed:
                    self._hash_cache.pop(identity, None)
        return len(removed)

    def _forget_ignored_locked(self, txn, paths, file_ids):
        """Delete the ignored pairs of some deleted or replaced files.

        They are looked for by path. Their key is not enough: a file of a disk
        that is not connected may have had the numbers of a deleted one. The
        pairs of the first versions only have the key. The caller holds
        ``_db_lock`` and the write transaction ``txn``.

        Args:
            txn (lmdb.Transaction): Write transaction.
            paths (set[str]): Normalized absolute paths.
            file_ids (set[bytes]): The keys of their hash entries.
        """
        doomed = [key for key, _fields in self._pairs_of_files(
            txn, self._exceptions_db, paths, file_ids)]
        for key in doomed:
            txn.delete(key, db=self._exceptions_db)

    def get_ignored_records(self, path):
        """Return the ignored pairs of a file as they are stored.

        Args:
            path (str): The file, which must exist.

        Returns:
            dict[bytes, bytes]: Key to value, for restore_ignored_records.
        """
        if not self._lmdb_env or self._exceptions_db is None:
            return {}
        path = os.path.abspath(os.path.normpath(path))
        dev, inode = self._get_inode_info(path)
        file_ids = {self._get_lmdb_key(dev, inode)} if inode else set()
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=False) as txn:
                return {key: txn.get(key, db=self._exceptions_db)
                        for key, _fields in self._pairs_of_files(
                            txn, self._exceptions_db, {path}, file_ids)}

    def restore_ignored_records(self, records):
        """Store again the ignored pairs of a file that has come back.

        Those that are still there may have newer paths: they are not changed.

        Args:
            records (Mapping[bytes, bytes]): See get_ignored_records.
        """
        if not records or not self._lmdb_env or self._exceptions_db is None:
            return
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                for key, value in records.items():
                    if not self._is_about(
                            txn.get(key, db=self._exceptions_db),
                            split_pair(value.decode('utf-8', 'replace'))):
                        store_ignored_pair(
                            txn, self._exceptions_db, key, value)

    @staticmethod
    def _pairs_of_files(txn, db_handle, paths, file_ids=frozenset()):
        """Yield the pairs of some files, as their key and fields.

        Args:
            txn (lmdb.Transaction): The transaction.
            db_handle: The pending or exceptions database.
            paths (Collection[str]): Normalized absolute paths.
            file_ids (set[bytes]): The keys of their hash entries, to find
                the pairs without paths.
        """
        paths = set(paths)
        # Most pairs are discarded without reading their fields.
        common = os.path.commonprefix(list(paths)).encode('utf-8', 'replace')
        for key, value in txn.cursor(db=db_handle):
            if key.startswith(b"__"):
                break  # The keys are sorted: only control records are left.
            if common in value:
                fields = split_pair(value.decode('utf-8', 'replace'))
                if not paths.isdisjoint(fields[:2]):
                    yield key, fields
            elif file_ids and not value.startswith(b"/"):
                parts = key.split(b'-')
                if not file_ids.isdisjoint(
                        (b'-'.join(parts[:2]), b'-'.join(parts[2:]))):
                    yield key, []

    @staticmethod
    def _get_pair_lmdb_key_from_ids(dev1, inode1, dev2, inode2):
        # Ensure canonical order for exception keys
        key_parts = sorted([f"{dev1}-{inode1.hex()}", f"{dev2}-{inode2.hex()}"])
        return f"{key_parts[0]}-{key_parts[1]}".encode('utf-8')

    def _get_pair_lmdb_key(self, path1, path2):
        dev1, inode1 = self._get_inode_info(path1)
        dev2, inode2 = self._get_inode_info(path2)
        if not inode1 or not inode2:
            return None
        return self._get_pair_lmdb_key_from_ids(dev1, inode1, dev2, inode2)

    def _in_own_batch(self):
        """Return whether this thread opened the current batched_writes()."""
        return self._batch_txn is not None and \
            self._batch_owner == threading.get_ident()

    @contextmanager
    def _db_write_lock(self):
        """Hold the database lock, unless this thread's batch holds it."""
        if self._in_own_batch():
            yield
        else:
            with QMutexLocker(self._db_lock):
                yield

    @contextmanager
    def _write_txn(self):
        """Yield this thread's batch transaction, or a new one."""
        if self._in_own_batch():
            yield self._batch_txn
        else:
            with self._lmdb_env.begin(write=True) as txn:
                yield txn

    @contextmanager
    def batched_writes(self):
        """Store the pairs marked meanwhile in one transaction.

        Keeping a group, or every listed pair, marks many pairs: one
        transaction (and one disk sync) per call of mark_as_exception and
        mark_as_pending made it slow. Only those two methods join the batch,
        and only from the thread that opened it; other threads wait until it
        ends. The batch is stored even if an error interrupts it: each pair
        is complete on its own. The digests read by prefetch_content_digests
        are forgotten at the end.
        """
        if not self._lmdb_env or self._in_own_batch():
            yield
            return
        with QMutexLocker(self._db_lock):
            txn = self._lmdb_env.begin(write=True)
            self._batch_txn, self._batch_owner = txn, threading.get_ident()
            try:
                yield
            finally:
                self._batch_txn = self._batch_owner = None
                self._prefetched_digests = {}
                try:
                    txn.commit()
                except lmdb.Error:
                    logger.exception("Could not store the marked pairs")

    def prefetch_content_digests(self, paths, progress=None, workers=4):
        """Read the files of pairs that are about to be marked as ignored.

        mark_as_exception stores a digest of the contents of both files,
        which reads them completely. Before marking many pairs, the files
        are read here, several at a time (the caller runs this off the
        interface thread and shows the progress). The digests are used by
        the next batched_writes().

        Args:
            paths (Iterable[str]): The files.
            progress (Callable[[int, int], None] | None): Called with the
                files read so far and the total.
            workers (int): Files read at the same time.

        Returns:
            int: Number of digests read.
        """
        stats = []
        for path in dict.fromkeys(paths):
            try:
                stats.append((path, os.stat(path)))
            except OSError:
                continue

        def digest(entry):
            path, st = entry
            try:
                return ((path, self._exception_file_stamp(st)),
                        self._exception_content_digest(path, st))
            except OSError:
                return None

        found = {}
        with ThreadPoolExecutor(max_workers=max(1, workers),
                                thread_name_prefix="DigestRead") as pool:
            for done, result in enumerate(pool.map(digest, stats), start=1):
                if result is not None:
                    found[result[0]] = result[1]
                if progress is not None:
                    progress(done, len(stats))
        self._prefetched_digests.update(found)
        return len(found)

    def mark_as_exception(self,
                          path1, path2, is_exception=True, similarity=None,
                          timestamp=None):
        if not self._lmdb_env:
            return False

        try:
            stat1, stat2 = os.stat(path1), os.stat(path2)
        except OSError as exc:
            logger.warning("Cannot update ignored pair %s, %s: %s", path1, path2, exc)
            return False
        dev1, inode1 = stat1.st_dev, struct.pack('Q', stat1.st_ino)
        dev2, inode2 = stat2.st_dev, struct.pack('Q', stat2.st_ino)
        # If are the same file (hardlink/symlink), no need to mark as exception
        if inode1 == inode2 and dev1 == dev2:
            return True

        exception_key = self._get_pair_lmdb_key_from_ids(
            dev1, inode1, dev2, inode2)
        if not exception_key:
            return False

        # Store paths in value to make exception recovery independent of hash DB
        ts = timestamp if timestamp is not None else int(time_module.time())
        fields = [path1, path2, similarity if similarity is not None else "", ts,
                  self._exception_file_stamp(stat1),
                  self._exception_file_stamp(stat2)]
        if is_exception:
            try:
                fields += [
                    self._prefetched_digests.get(
                        (path, self._exception_file_stamp(st)))
                    or self._exception_content_digest(path, st)
                    for path, st in ((path1, stat1), (path2, stat2))]
            except OSError as exc:
                logger.warning("Cannot fingerprint ignored pair %s, %s: %s",
                               path1, path2, exc)
                return False
        value = join_pair(fields).encode('utf-8')

        with self._db_write_lock():
            with self._write_txn() as txn:
                if is_exception:
                    store_ignored_pair(
                        txn, self._exceptions_db, exception_key, value)
                elif self._is_about(txn.get(
                        exception_key, db=self._exceptions_db), fields):
                    txn.delete(exception_key, db=self._exceptions_db)
        return True

    @staticmethod
    def _is_about(value, fields):
        """Return whether a stored ignored pair is about some files.

        Args:
            value (bytes | None): What is stored with the key of the files.
            fields (list): Their paths, two other fields and their stamps.
        """
        if value is None:
            return False
        stored = split_pair(value.decode('utf-8', 'replace'))
        # The first versions did not store the paths: the key is all there is.
        return not stored or have_same_files(stored, fields)

    def is_exception(self, path1, path2):
        if not self._lmdb_env:
            return False

        self._refresh_exceptions((path1, path2))
        dev1, inode1 = self._get_inode_info(path1)
        dev2, inode2 = self._get_inode_info(path2)
        if not inode1 or not inode2:
            return False

        exception_key = self._get_pair_lmdb_key_from_ids(
            dev1, inode1, dev2, inode2)
        if not exception_key:
            return False

        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=False) as txn:
                return txn.get(exception_key, db=self._exceptions_db) is not None

    @staticmethod
    def _exception_file_stamp(stat_info):
        return (f"{stat_info.st_dev},{stat_info.st_ino},{stat_info.st_mtime_ns},"
                f"{stat_info.st_ctime_ns},{stat_info.st_size}")

    # (path, file stamp) -> content digest. The stamp includes mtime, ctime
    # and size, so an entry is only reused for an unchanged file; it saves
    # re-reading a file that appears in many ignored pairs (Keep All).
    _content_digest_cache = {}
    _content_digest_cache_max = 4096
    _content_digest_lock = threading.Lock()

    @classmethod
    def _exception_content_digest(cls, path, expected_stat):
        key = (path, cls._exception_file_stamp(expected_stat))
        with cls._content_digest_lock:
            cached = cls._content_digest_cache.get(key)
        if cached is not None:
            return cached
        result = cls._compute_content_digest(path, expected_stat)
        with cls._content_digest_lock:
            if len(cls._content_digest_cache) >= cls._content_digest_cache_max:
                cls._content_digest_cache.pop(next(iter(cls._content_digest_cache)))
            cls._content_digest_cache[key] = result
        return result

    @classmethod
    def _compute_content_digest(cls, path, expected_stat):
        digest = hashlib.sha256()
        with open(path, "rb") as file:
            for block in iter(lambda: file.read(1024 * 1024), b""):
                digest.update(block)
            actual_stat = os.fstat(file.fileno())
        if cls._exception_file_stamp(actual_stat) != cls._exception_file_stamp(expected_stat):
            raise OSError(f"File changed while computing its fingerprint: {path}")
        return digest.hexdigest()

    @staticmethod
    def _has_same_contents(old_stamp, new_stamp, digest, read_digest):
        """Return whether a file of an ignored pair has the same contents.

        Another device or inode does not mean other contents: a disk may get
        another number when it is mounted again, some file systems (exFAT,
        network folders) also number their files again, and a copy that
        replaces a file has another inode.

        Args:
            old_stamp (str): The stored stamp (see _exception_file_stamp).
            new_stamp (str): The current one.
            digest (str | None): The stored digest of its contents.
            read_digest (Callable[[], str]): Reads the file and returns the
                current digest.

        Returns:
            bool: Whether the pair is still valid for this file.
        """
        if old_stamp == new_stamp:
            return True
        _dev, _inode, *old = old_stamp.split(',')
        _dev, _inode, *new = new_stamp.split(',')
        if old == new:  # Its ctime too, which no copy keeps: the same file.
            return True
        if digest is None:
            # Restored from a backup: only its mtime and size are known.
            return old[::2] == new[::2]
        return read_digest() == digest

    @classmethod
    def _locate_ignored_files(cls, parts, scanned_file, fingerprint):
        """Find the files of an ignored pair.

        A file that is not in its path may have been moved with another
        program: then a scanned file has its numbers and its contents, and
        its path is stored in ``parts``.

        Args:
            parts (list[str]): The fields of the pair.
            scanned_file (Callable): Returns the path and the state of the
                scanned file with the numbers of a stamp, or None.
            fingerprint (Callable): See _check_ignored_pair.

        Returns:
            list[os.stat_result] | None: The state of both files; None when
            the numbers of a missing one belong to another file now.

        Raises:
            OSError: A file is missing or cannot be read.
        """
        stats = []
        for i in range(2):
            try:
                stats.append(os.stat(parts[i]))
                continue
            except OSError:
                found = scanned_file(parts[4 + i]) if len(parts) >= 6 else None
                if found is None:
                    raise
            path, st = found
            if st.st_size != int(parts[4 + i].rsplit(',', 1)[1]) or \
                    not cls._has_same_contents(
                        parts[4 + i], cls._exception_file_stamp(st),
                        parts[6 + i] if len(parts) == 8 else None,
                        lambda: fingerprint(path, st)):
                return None
            parts[i] = path
            stats.append(st)
        return stats

    @classmethod
    def _check_ignored_pair(cls, entry, parts, stats, fingerprint):
        """Compare the files of an ignored pair with what was stored.

        Args:
            entry (tuple): The key, the value and the legacy hashes of the
                pair (see _refresh_exceptions_once).
            parts (list[str]): Its fields, with the current paths.
            stats (list[os.stat_result]): The state of its two files.
            fingerprint (Callable): Returns the digest of the contents of a
                file, given its path and its state.

        Returns:
            _IgnoredPairChange | None: None when nothing changed.

        Raises:
            OSError: A file could not be read.
        """
        key, value, _legacy_hashes = entry
        identities = [(st.st_dev, struct.pack('Q', st.st_ino)) for st in stats]
        stamps = [cls._exception_file_stamp(st) for st in stats]
        old_stamps, digests = parts[4:6], parts[6:8]
        old_ids = set()
        if old_stamps:
            changed = [
                i for i in range(2) if not cls._has_same_contents(
                    old_stamps[i], stamps[i], digests[i] if digests else None,
                    lambda i=i: fingerprint(parts[i], stats[i]))]
            for i in changed:
                dev, inode = old_stamps[i].split(',', 2)[:2]
                old_ids.add(cls._get_lmdb_key(
                    int(dev), struct.pack('Q', int(inode))))
        else:
            # Earlier versions: only the key tells which files they were. The
            # number of their device may be another one now.
            key_parts = key.split(b'-')
            if len(key_parts) != 4:
                logger.warning("Cannot validate legacy ignored pair %r", key)
                return None
            changed = [i for i in range(2)
                       if identities[i][1].hex().encode() not in key_parts[1::2]]
            if changed:
                old_ids = {b'-'.join(key_parts[:2]), b'-'.join(key_parts[2:])}

        if changed:
            return _IgnoredPairChange(
                *entry,
                invalidated_ids=old_ids | {
                    cls._get_lmdb_key(*identities[i]) for i in changed},
                changed_paths={parts[i] for i in changed})
        if identities[0] == identities[1]:
            # Now they are links to the same file (see mark_as_exception).
            return _IgnoredPairChange(*entry)
        if not digests:
            digests = [fingerprint(parts[i], stats[i]) for i in range(2)]
        new_key = cls._get_pair_lmdb_key_from_ids(*identities[0], *identities[1])
        new_value = join_pair(parts[:4] + stamps + digests).encode('utf-8')
        if (new_key, new_value) == (key, value):
            return None
        return _IgnoredPairChange(*entry, new_key, new_value)

    @classmethod
    def _validate_exception_snapshot(cls, entries, scan_paths, stopped):
        """Check ignored pairs without holding or accessing a database."""
        scan_identities = None
        fingerprints = {}
        changes = []

        def fingerprint(path, stat):
            identity = (path, cls._exception_file_stamp(stat))
            if identity not in fingerprints:
                fingerprints[identity] = cls._exception_content_digest(path, stat)
            return fingerprints[identity]

        def scanned_file(stamp):
            nonlocal scan_identities
            if scan_identities is None:
                scan_identities = {}
                for path in scan_paths or ():
                    if stopped():
                        break
                    try:
                        st = os.stat(path)
                    except OSError:
                        continue
                    scan_identities[(st.st_dev, st.st_ino)] = (path, st)
            dev, inode = stamp.split(',', 2)[:2]
            return scan_identities.get((int(dev), int(inode)))

        for entry in entries:
            if stopped():
                return None
            key, value, legacy_hashes = entry
            try:
                parts = split_pair(value.decode('utf-8'))
            except UnicodeDecodeError:
                logger.warning("Cannot decode ignored pair %r", key)
                continue
            stored_paths = parts[:2]
            if not parts:
                if len(legacy_hashes) != 2:
                    logger.warning("Cannot validate legacy ignored pair %r", key)
                    continue
                for _file_id, stored_hash in legacy_hashes:
                    if not stored_hash:
                        break
                    try:
                        hash_parts = stored_hash.decode('utf-8').split('|', 2)
                    except UnicodeDecodeError:
                        break
                    if len(hash_parts) < 2:
                        break
                    parts.append(hash_parts[-1])
                if len(parts) != 2:
                    logger.warning("Cannot locate legacy ignored pair %r", key)
                    continue
            if len(parts) < 4:
                parts += ['', '0']
            try:
                stats = cls._locate_ignored_files(parts, scanned_file, fingerprint)
                if stats is None:
                    # With its key, the pair would hide one of the other file.
                    own_key = detached_key(stored_paths)
                    change = None if key == own_key else _IgnoredPairChange(
                        *entry, own_key, value)
                else:
                    change = cls._check_ignored_pair(entry, parts, stats, fingerprint)
            except (OSError, UnicodeError) as exc:
                # The pair is kept: its files may be there the next time.
                logger.warning("Cannot validate ignored pair %r: %s", key, exc)
                continue
            if change is not None:
                changes.append(change)
        return None if stopped() else changes

    def _refresh_exceptions(self, scan_paths=None, should_stop=None):
        """Delete the ignored pairs whose files have other contents.

        The pairs of the files that only have another identity (their disk
        got another number, or a copy replaced them) get their new one. A pair
        is kept while its files are missing, even if other files get their
        numbers (see pairrecords.detached_key). The files are read without
        holding the database lock.
        """
        if scan_paths is not None:
            scan_paths = tuple(scan_paths)
        for _ in range(3):
            result = self._refresh_exceptions_once(scan_paths, should_stop)
            if result is not None:
                return result
            if should_stop is not None and should_stop():
                return False
        raise RuntimeError(i18nc(
            "@info", "Ignored pairs changed while being checked; retry."))

    def _refresh_exceptions_once(self, scan_paths, should_stop):
        if not self._lmdb_env or self._exceptions_db is None:
            return True

        entries = []
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=False) as txn:
                snapshot_id = txn.id()
                for key, value in txn.cursor(db=self._exceptions_db):
                    if should_stop is not None and should_stop():
                        return False
                    legacy_hashes = []
                    if value.count(b'|') < 3:
                        key_parts = key.split(b'-')
                        if len(key_parts) == 4:
                            for file_id in (b'-'.join(key_parts[:2]),
                                            b'-'.join(key_parts[2:])):
                                legacy_hashes.append(
                                    (file_id, txn.get(file_id, db=self._hash_db)))
                    entries.append((key, value, tuple(legacy_hashes)))
        if not entries:
            return should_stop is None or not should_stop()
        if should_stop is None:
            changes = self._validate_exception_snapshot(entries, scan_paths, lambda: False)
        else:
            completed, changes = call_abandonable(
                lambda stopped, _progress: DuplicateCache._validate_exception_snapshot(
                    entries, scan_paths, stopped),
                should_stop, name="DuplicateExceptionValidation", wait_for_slot=True)
            if not completed or changes is None or should_stop():
                return False
        if not changes:
            return True

        invalidated_ids = set().union(*(
            change.invalidated_ids for change in changes))
        changed_paths = set().union(*(change.changed_paths for change in changes))
        with QMutexLocker(self._db_lock):
            if should_stop is not None and should_stop():
                return False
            with self._lmdb_env.begin(write=False) as txn:
                if txn.id() != snapshot_id:
                    return None

        # The vectors are a derived cache. Invalidating them first is safe
        # even if the LMDB snapshot changes or cancellation follows.
        if not _invalidate_embeddings(changed_paths, should_stop):
            return False

        with QMutexLocker(self._db_lock):
            if should_stop is not None and should_stop():
                return False
            with self._lmdb_env.begin(write=True) as txn:
                if txn.id() != snapshot_id + 1:
                    return None
                for change in changes:
                    if txn.get(change.key, db=self._exceptions_db) != change.value \
                            or any(txn.get(file_id, db=self._hash_db) != old_hash
                                   for file_id, old_hash in change.legacy_hashes):
                        return None
                # All the old keys go first: one of them may be the new key of
                # another pair, for instance when two disks swap their numbers.
                for change in changes:
                    txn.delete(change.key, db=self._exceptions_db)
                moved = deletions = 0
                for change in changes:
                    if change.new_key is None:
                        deletions += 1
                        continue
                    store_ignored_pair(txn, self._exceptions_db,
                                       change.new_key, change.new_value)
                    moved += change.new_key != change.key
                if invalidated_ids:
                    for file_id in invalidated_ids:
                        old_hash = txn.get(file_id, db=self._hash_db)
                        if old_hash:
                            hash_str = old_hash.decode('utf-8').split('|', 1)[0]
                            txn.delete(self._hash_str_to_bytes(hash_str), file_id,
                                       db=self._hash_to_files_db)
                            txn.delete(file_id, db=self._hash_db)
                    self._remove_pending_for_identities(txn, invalidated_ids)

            if invalidated_ids:
                with QWriteLocker(self._hash_cache_lock):
                    for dev, inode in list(self._hash_cache):
                        if self._get_lmdb_key(dev, inode) in invalidated_ids:
                            self._hash_cache.pop((dev, inode), None)
        if deletions:
            logger.info("Removed %d ignored pairs involving changed files.",
                        deletions)
        if moved:
            logger.info("Updated the keys of %d ignored pairs.", moved)
        return True

    def keep_rewritten_files(self, rewrites):
        """Keep what is known of the images whose metadata was written.

        Their contents are other ones, so their ignored pairs would be
        deleted, and they would be compared again with all the others. What
        was not valid before writing them stays so.

        Args:
            rewrites (Iterable[FileRewrite]): The images (see filerewrites).

        Raises:
            lmdb.Error: The database cannot be changed.
        """
        rewrites = list(rewrites)
        if not rewrites:
            return
        if not self._lmdb_env:
            raise lmdb.Error("The duplicate cache is not available")
        by_path = {rewrite.path: rewrite for rewrite in rewrites}
        by_file = {rewrite.before[:2]: rewrite for rewrite in rewrites}
        states = {_state_digest(rewrite.before): _state_digest(rewrite.after)
                  for rewrite in rewrites}
        content_states = {
            _content_state_digest(rewrite.before):
            _content_state_digest(rewrite.after) for rewrite in rewrites}
        content_stamps = {rewrite.before.content_stamp: rewrite.after.content_stamp
                          for rewrite in rewrites}

        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                updates = {}
                for key, value in txn.cursor(db=self._exceptions_db):
                    fields = split_pair(value.decode('utf-8', 'surrogateescape'))
                    if self._follow_rewrites(fields, by_path, by_file):
                        updates[key] = join_pair(fields).encode(
                            'utf-8', 'surrogateescape')
                for key, value in updates.items():
                    txn.put(key, value, db=self._exceptions_db)

                for key, digests in ((_SCAN_STATES_KEY, states),
                                     (_HASH_FAILURES_KEY, states),
                                     (_SCAN_CONTENT_STATES_KEY, content_states)):
                    value = txn.get(key, db=self._pending_db)
                    if not value or len(value) % 64:
                        continue
                    # Each file has the digests of its path and of its state.
                    new_value = b"".join(
                        value[i:i + 32] + digests.get(
                            value[i + 32:i + 64], value[i + 32:i + 64])
                        for i in range(0, len(value), 64))
                    if new_value != value:
                        txn.put(key, new_value, db=self._pending_db)

                value = txn.get(_PIXEL_VERIFIED_KEY, db=self._pending_db)
                try:
                    verified = [
                        [path1, path2, *(content_stamps.get(stamp, stamp)
                                         for stamp in stamps)]
                        for path1, path2, *stamps in json.loads(value or b"[]")]
                except (ValueError, TypeError):
                    verified = []  # Its reader makes it again.
                if verified:
                    txn.put(_PIXEL_VERIFIED_KEY, json.dumps(
                        verified, ensure_ascii=False).encode('utf-8'),
                        db=self._pending_db)

    @classmethod
    def _follow_rewrites(cls, fields, by_path, by_file):
        """Update the files of an ignored pair (see keep_rewritten_files).

        Args:
            fields (list[str]): The fields of the pair, which are changed.
            by_path (dict[str, FileRewrite]): The images by their path.
            by_file (dict[tuple, FileRewrite]): By their device and inode,
                for a path that leads to the same file.

        Returns:
            bool: Whether something changed.
        """
        changed = False
        for i in range(2 if len(fields) >= 6 else 0):
            stored = FileState.from_stamp(fields[4 + i])
            rewrite = by_path.get(fields[i]) or by_file.get(stored[:2])
            if rewrite is None or not cls._has_same_contents(
                    fields[4 + i], rewrite.before.stamp,
                    fields[6 + i] if len(fields) == 8 else None,
                    lambda: rewrite.old_digest):
                continue
            # With other numbers, the next check also has to change the key.
            fields[4 + i] = rewrite.after._replace(
                dev=stored.dev, inode=stored.inode).stamp
            if len(fields) == 8:
                fields[6 + i] = rewrite.new_digest
            changed = True
        return changed

    def _remove_pair_entries_for_path(self,
                                      target_dev, target_inode, db_handle, txn=None):
        """Removes all entries involving a specific (dev, inode) pair from a
        pair-based DB."""
        if not self._lmdb_env:
            return

        target_inode_hex = target_inode.hex()

        def do_remove(t):
            cursor = t.cursor(db=db_handle)
            keys_to_delete = []
            for key_bytes, _ in cursor:  # noqa: E501
                if key_bytes.startswith(b"__"):
                    continue
                key_str = key_bytes.decode('utf-8')
                parts = key_str.split('-')
                if len(parts) < 4:
                    continue
                dev1, inode1_hex, dev2, inode2_hex = int(
                    parts[0]), parts[1], int(parts[2]), parts[3]
                if (dev1 == target_dev and inode1_hex == target_inode_hex) or \
                   (dev2 == target_dev and inode2_hex == target_inode_hex):
                    keys_to_delete.append(key_bytes)
            for key in keys_to_delete:
                t.delete(key, db=db_handle)
                if db_handle == self._pending_db:
                    t.delete(_LEGACY_PENDING_PREFIX + key, db=db_handle)

        if txn:
            do_remove(txn)
        else:
            with QMutexLocker(self._db_lock):
                with self._lmdb_env.begin(write=True) as t:
                    do_remove(t)

    def mark_as_pending(self,
                        path1, path2, is_pending=True, similarity=None,
                        timestamp=None, method=None, ai_similarity=None):
        """
        Marks a pair as pending review.

        Records written before the FAISS integration store only
        ``path1|path2|similarity|timestamp``; new records also store the
        detection method and the AI cosine similarity. When a record already
        exists for the pair, the incoming scores are merged so the pair is
        never duplicated in the database.

        Args:
            path1 (str): Absolute path of the first image.
            path2 (str): Absolute path of the second image.
            is_pending (bool): True stores the pair, False removes it.
            similarity (int, optional): Perceptual hash similarity percentage.
            timestamp (int, optional): Unix timestamp of the detection.
            method (str, optional): Detection method ("hash", "ai", "both");
                defaults to the method implied by the supplied scores.
            ai_similarity (int, optional): FAISS cosine similarity percentage.

        Returns:
            bool: True on success, False when the pair cannot be stored.
        """
        if not self._lmdb_env or self._pending_db is None:
            return False

        key = self._get_pair_lmdb_key(path1, path2)
        if not key:
            return False

        ts = timestamp if timestamp is not None else int(time_module.time())

        with self._db_write_lock():
            with self._write_txn() as txn:
                if is_pending:
                    # Merge with any existing record for this same pair so a
                    # pair detected by both pipelines is stored only once.
                    existing_val = txn.get(key, db=self._pending_db)
                    if txn.delete(_LEGACY_PENDING_PREFIX + key, db=self._pending_db):
                        existing_val = None
                    sim = similarity
                    ai_sim = ai_similarity
                    mth = method if method is not None else (
                        DUPLICATE_METHOD_AI if ai_sim is not None
                        else DUPLICATE_METHOD_HASH)
                    if existing_val:
                        _, _, e_sim, e_ts, e_mth, e_ai = _parse_pending_value(
                            existing_val.decode('utf-8'))
                        sim = max(sim or 0, e_sim or 0) if (sim or e_sim) \
                            else (sim or e_sim)
                        ai_sim = max(ai_sim or 0, e_ai or 0) \
                            if (ai_sim or e_ai) else (ai_sim or e_ai)
                        ts = max(ts, e_ts)
                        if sim is not None and ai_sim is not None:
                            mth = DUPLICATE_METHOD_BOTH
                        elif ai_sim is not None:
                            mth = DUPLICATE_METHOD_AI
                        elif sim is not None:
                            mth = DUPLICATE_METHOD_HASH
                        else:
                            mth = e_mth
                    sim_str = str(sim) if sim is not None else ""
                    ai_str = str(ai_sim) if ai_sim is not None else ""
                    val_str = join_pair(
                        (path1, path2, sim_str, ts, mth, ai_str))
                    txn.put(key, val_str.encode('utf-8'), db=self._pending_db)
                else:
                    # Check if it exists before deleting to avoid errors
                    if txn.get(key, db=self._pending_db):
                        txn.delete(key, db=self._pending_db)
                    txn.delete(_LEGACY_PENDING_PREFIX + key, db=self._pending_db)
        return True

    def mark_as_pending_batch(self, pairs_data):
        """
        Marks multiple pairs as pending review in a single transaction.

        Args:
            pairs_data (list): Iterable of tuples. Legacy 4-tuples
                ``(path1, path2, similarity, timestamp)`` are still accepted;
                new 6-tuples ``(path1, path2, similarity, timestamp, method,
                ai_similarity)`` also store the detection metadata. Existing
                records for the same pair are merged, never duplicated.
        """
        if not self._lmdb_env or self._pending_db is None or not pairs_data:
            return False

        with QMutexLocker(self._db_lock):  # noqa: E501

            with self._lmdb_env.begin(write=True) as txn:
                for entry in pairs_data:
                    if len(entry) == 4:
                        p1, p2, similarity, timestamp = entry
                        method = DUPLICATE_METHOD_HASH
                        ai_similarity = None
                    else:
                        (p1, p2, similarity, timestamp,
                         method, ai_similarity) = entry

                    key = self._get_pair_lmdb_key(p1, p2)
                    if not key:
                        continue

                    ts = timestamp if timestamp is not None \
                        else int(time_module.time())
                    sim = similarity
                    ai_sim = ai_similarity
                    mth = method if method is not None else (
                        DUPLICATE_METHOD_AI if ai_sim is not None
                        else DUPLICATE_METHOD_HASH)
                    existing_val = txn.get(key, db=self._pending_db)
                    legacy = txn.get(_LEGACY_PENDING_PREFIX + key, db=self._pending_db)
                    if legacy:
                        if ai_sim is not None:
                            if legacy == b"ai" and existing_val:
                                old = _parse_pending_value(existing_val.decode('utf-8'))
                                old_sim = str(old[2]) if old[2] is not None else ""
                                existing_val = join_pair(
                                    (*old[:2], old_sim, old[3], "hash", "")).encode()
                            else:
                                existing_val = None
                            txn.delete(_LEGACY_PENDING_PREFIX + key, db=self._pending_db)
                        elif existing_val:
                            old = _parse_pending_value(existing_val.decode('utf-8'))
                            if old[5] is not None:
                                ai_sim = old[5]
                                mth = DUPLICATE_METHOD_BOTH
                                txn.put(_LEGACY_PENDING_PREFIX + key, b"ai",
                                        db=self._pending_db)
                            else:
                                txn.delete(_LEGACY_PENDING_PREFIX + key,
                                           db=self._pending_db)
                            existing_val = None if legacy != b"ai" else existing_val
                    if existing_val is not None:
                        _, _, e_sim, e_ts, e_mth, e_ai = _parse_pending_value(
                            existing_val.decode('utf-8'))
                        sim = max(sim or 0, e_sim or 0) if (sim or e_sim) \
                            else (sim or e_sim)
                        ai_sim = max(ai_sim or 0, e_ai or 0) \
                            if (ai_sim or e_ai) else (ai_sim or e_ai)
                        ts = max(ts, e_ts)
                        if sim is not None and ai_sim is not None:
                            mth = DUPLICATE_METHOD_BOTH
                        elif ai_sim is not None:
                            mth = DUPLICATE_METHOD_AI
                        elif sim is not None:
                            mth = DUPLICATE_METHOD_HASH
                        else:
                            mth = e_mth

                    sim_str = str(sim) if sim is not None else ""
                    ai_str = str(ai_sim) if ai_sim is not None else ""
                    val_str = join_pair((p1, p2, sim_str, ts, mth, ai_str))
                    value = val_str.encode('utf-8')
                    txn.put(key, value, db=self._pending_db)
        return True

    def get_all_exceptions_set(self, scan_paths=None, should_stop=None):
        """Returns a set of canonical pairs (frozenset of inode-IDs) marked as
        exceptions."""
        exceptions = set()
        if not self._lmdb_env or self._exceptions_db is None:
            return exceptions
        if not self._refresh_exceptions(scan_paths, should_stop):
            return None
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=False) as txn:
                cursor = txn.cursor(db=self._exceptions_db)
                for key_bytes, _ in cursor:
                    if should_stop is not None and should_stop():
                        return None
                    # Format is dev1-ino1-dev2-ino2. Since ino hex is 16 chars,
                    # we parse from parts knowing that IDs always end with hex.
                    parts = key_bytes.decode('utf-8').split('-')
                    # Handle potential negative dev_ids or other hyphenated parts
                    # Each ID is [device_part] + "-" + [16 hex chars inode]
                    if len(parts) >= 4:
                        id2 = f"{parts[-2]}-{parts[-1]}"
                        id1 = "-".join(parts[:-2])
                        exceptions.add(frozenset((id1, id2)))
        return exceptions

    @staticmethod
    def _scanned_paths(key, paths, scanned_files):
        """Return the paths with which a scan has the files of a pair.

        They are looked for by their identity: a pair is stored with one name
        of each file, and a file with several names (links) may be scanned
        with another one, for instance when the first one was deleted.

        Args:
            key (bytes): The key of the pair.
            paths (tuple[str, str]): The paths stored in it.
            scanned_files (Mapping[tuple[int, int], str]): The device and
                inode of the scanned files, to their path.

        Returns:
            Sequence[str]: The paths, in the order of ``paths``; those same
            ones when the scan does not have both files.
        """
        key_parts = key.split(b'-')
        if len(key_parts) != 4:
            return paths
        found = [scanned_files.get(
            (int(dev), *struct.unpack('Q', bytes.fromhex(inode.decode('ascii')))))
            for dev, inode in (key_parts[:2], key_parts[2:])]
        if None in found:
            return paths
        # The key has its files sorted, not in the order of the paths.
        if found[0] == paths[1] or found[1] == paths[0]:
            found.reverse()
        return found

    @classmethod
    def _validate_pending_snapshot(cls, entries, scan_paths, canonical_paths, stopped,
                                   scanned_files=None):
        if canonical_paths is None and scan_paths is not None:
            realpaths = _realpath_map(scan_paths, stopped)
            if realpaths is None:
                return None
            canonical_paths = set(realpaths.values())
        results, deletions = [], []
        for key, value_bytes, legacy, is_exception in entries:
            if stopped():
                return None
            try:
                raw1, raw2, sim, ts, method, ai_sim = _parse_pending_value(
                    value_bytes.decode('utf-8'))
                if legacy == b"ai":
                    if sim is None:
                        continue
                    method, ai_sim = DUPLICATE_METHOD_HASH, None
                if scanned_files:
                    raw1, raw2 = cls._scanned_paths(key, (raw1, raw2), scanned_files)
                p1, p2 = Path(raw1).resolve(), Path(raw2).resolve()
                if canonical_paths is not None and (
                        str(p1) not in canonical_paths or str(p2) not in canonical_paths):
                    continue
                try:
                    if p1.samefile(p2):
                        deletions.append(key)
                        continue
                except OSError:
                    if scan_paths is not None:
                        continue
                    deletions.append(key)
                if os.path.exists(p1) and os.path.exists(p2):
                    dev1, ino1 = cls._get_inode_info(p1)
                    dev2, ino2 = cls._get_inode_info(p2)
                    if ino1 and ino2:
                        ex_key = cls._get_pair_lmdb_key_from_ids(dev1, ino1, dev2, ino2)
                        if ex_key != key or is_exception:
                            deletions.append(key)
                            continue
                    results.append(DuplicateResult(
                        p1, p2, None, False, sim, ts, method, ai_sim))
                elif scan_paths is None:
                    deletions.append(key)
            except (UnicodeDecodeError, ValueError, TypeError, IndexError, OSError,
                    RuntimeError, struct.error) as exc:
                logger.warning("Cannot read pending pair %r: %s", key, exc)
                deletions.append(key)
        return results, deletions

    def get_all_pending_duplicates(self, scan_paths=None, include_legacy=True,
                                   canonical_scan_paths=None,
                                   refresh_exceptions=True, should_stop=None,
                                   scanned_files=None):
        """Retrieves all pending duplicate pairs from the database.

        Args:
            scan_paths (iterable, optional): Restricts results to this scope.
            include_legacy (bool): Include unreconfirmed legacy pairs.
            canonical_scan_paths (set, optional): Precomputed real paths of
                ``scan_paths``; avoids resolving large scopes again.
            refresh_exceptions (bool): Revalidate ignored pairs first. Callers
                that just refreshed them may skip this.
            should_stop (Callable | None): Return None when cancellation is requested.
            scanned_files (Mapping[tuple[int, int], str] | None): The device
                and inode of the files of ``scan_paths``, to their path. With
                it, a pair is found whatever the name it was stored with (see
                _scanned_paths).
        """
        if not self._lmdb_env or self._pending_db is None:
            return []
        if scan_paths is not None:
            scan_paths = tuple(scan_paths)
        for _ in range(3):
            if refresh_exceptions and not self._refresh_exceptions(
                    should_stop=should_stop):
                return None
            entries = []
            with QMutexLocker(self._db_lock):
                with self._lmdb_env.begin(write=False) as txn:
                    snapshot_id = txn.id()
                    for key, value in txn.cursor(db=self._pending_db):
                        if should_stop is not None and should_stop():
                            return None
                        if key.startswith(b"__"):
                            continue
                        legacy = txn.get(_LEGACY_PENDING_PREFIX + key, db=self._pending_db)
                        if not include_legacy and legacy and legacy != b"ai":
                            continue
                        entries.append((key, value,
                                        legacy if not include_legacy else None,
                                        bool(txn.get(key, db=self._exceptions_db))))
            if should_stop is None:
                checked = self._validate_pending_snapshot(
                    entries, scan_paths, canonical_scan_paths, lambda: False,
                    scanned_files)
            else:
                completed, checked = call_abandonable(
                    lambda stopped, _progress: DuplicateCache._validate_pending_snapshot(
                        entries, scan_paths, canonical_scan_paths, stopped,
                        scanned_files),
                    should_stop, name="DuplicatePendingValidation", wait_for_slot=True)
                if not completed or checked is None or should_stop():
                    return None
            results, keys_to_delete = checked
            with QMutexLocker(self._db_lock):
                if should_stop is not None and should_stop():
                    return None
                if keys_to_delete:
                    with self._lmdb_env.begin(write=True) as txn:
                        if txn.id() != snapshot_id + 1:
                            continue
                        for k in keys_to_delete:
                            txn.delete(k, db=self._pending_db)
                            txn.delete(_LEGACY_PENDING_PREFIX + k, db=self._pending_db)
                    logger.info(f"Cleaned up {len(keys_to_delete)} invalid "
                                "pending duplicates (files deleted externally)")
                else:
                    with self._lmdb_env.begin(write=False) as txn:
                        if txn.id() != snapshot_id:
                            continue
                return results
        raise RuntimeError(i18nc(
            "@info", "Duplicate pairs changed while being checked; retry."))

    def _legacy_pending_keys(self, txn):
        cursor = txn.cursor(db=self._pending_db)
        keys = []
        if cursor.set_range(_LEGACY_PENDING_PREFIX):
            for key in cursor.iternext(values=False):
                if not key.startswith(_LEGACY_PENDING_PREFIX):
                    break
                keys.append(key)
        return keys

    @staticmethod
    def _canonical_scope(paths, realpaths=None):
        if realpaths is None:
            return set(_realpath_map(paths).values())
        return {realpaths.get(path) or os.path.realpath(path) for path in paths}

    def remove_legacy_pending_for_scope(self, scan_paths, ai_checked_paths=(),
                                        realpaths=None):
        """Discard unreconfirmed legacy scores only after a completed scan.

        ``realpaths`` optionally maps paths to their precomputed real paths.
        """
        if not self._lmdb_env or self._pending_db is None:
            return
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                legacy_keys = self._legacy_pending_keys(txn)
                if not legacy_keys:
                    return
                scope = self._canonical_scope(scan_paths, realpaths)
                ai_scope = self._canonical_scope(ai_checked_paths, realpaths)
                for legacy_key in legacy_keys:
                    key = legacy_key[len(_LEGACY_PENDING_PREFIX):]
                    value = txn.get(key, db=self._pending_db)
                    if value is None:
                        txn.delete(legacy_key, db=self._pending_db)
                        continue
                    try:
                        p1, p2, sim, ts, _method, ai_sim = _parse_pending_value(
                            value.decode('utf-8'))
                    except (ValueError, UnicodeDecodeError):
                        logger.warning("Cannot validate legacy pending pair %r", key)
                        continue
                    if os.path.realpath(p1) in scope and os.path.realpath(p2) in scope:
                        legacy = txn.get(legacy_key, db=self._pending_db)
                        ai_checked = (os.path.realpath(p1) in ai_scope and
                                      os.path.realpath(p2) in ai_scope)
                        if ai_sim is not None and not ai_checked:
                            if legacy != b"ai":
                                txn.put(key, join_pair(
                                    (p1, p2, "", ts, "ai", ai_sim)).encode(),
                                    db=self._pending_db)
                            txn.put(legacy_key, b"ai", db=self._pending_db)
                        elif legacy == b"ai" and sim is not None:
                            txn.put(key, join_pair(
                                (p1, p2, sim, ts, "hash", "")).encode(),
                                db=self._pending_db)
                            txn.delete(legacy_key, db=self._pending_db)
                        else:
                            txn.delete(key, db=self._pending_db)
                            txn.delete(legacy_key, db=self._pending_db)

    def has_unchecked_legacy_ai(self, scan_paths, realpaths=None):
        if not self._lmdb_env or self._pending_db is None:
            return False
        scope = None
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin() as txn:
                for legacy_key in self._legacy_pending_keys(txn):
                    key = legacy_key[len(_LEGACY_PENDING_PREFIX):]
                    value = txn.get(key, db=self._pending_db)
                    if value is None:
                        continue
                    try:
                        p1, p2, _, _, _, ai_sim = _parse_pending_value(
                            value.decode('utf-8'))
                    except (ValueError, UnicodeDecodeError):
                        logger.warning("Cannot validate legacy pending pair %r", key)
                        continue
                    if ai_sim is None:
                        continue
                    if scope is None:
                        scope = self._canonical_scope(scan_paths, realpaths)
                    if os.path.realpath(p1) in scope and os.path.realpath(p2) in scope:
                        return True
        return False

    def get_stored_pair(self, path1, path2):
        """
        Returns what is stored about a pair of files, without revalidating it.

        Args:
            path1 (str): Path of the first file.
            path2 (str): Path of the second file.

        Returns:
            tuple: The pending and the ignored DuplicateResult of the pair,
            each one None when the pair is not stored as such.
        """
        if not self._lmdb_env or self._pending_db is None \
                or self._exceptions_db is None:
            return None, None
        key = self._get_pair_lmdb_key(path1, path2)
        if not key:
            return None, None
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=False) as txn:
                pending = txn.get(key, db=self._pending_db)
                ignored = txn.get(key, db=self._exceptions_db)
        try:
            stamps = [self._exception_file_stamp(os.stat(path))
                      for path in (path1, path2)]
        except OSError:
            return None, None
        if not self._is_about(ignored, [path1, path2, "", "", *stamps]):
            ignored = None
        # A stored value that cannot be read still tells that the pair is
        # there, without its scores.
        if pending is not None:
            try:
                scores = _parse_pending_value(pending.decode('utf-8'))[2:]
            except ValueError:
                scores = (None, None)
            pending = DuplicateResult(path1, path2, None, False, *scores)
        if ignored is not None:
            # Legacy entries may lack the similarity and the date.
            parts = split_pair(ignored.decode('utf-8', 'replace'))
            try:
                scores = (int(parts[2]) if len(parts) > 2 and parts[2] else None,
                          int(parts[3]) if len(parts) > 3 and parts[3] else None)
            except ValueError:
                scores = (None, None)
            ignored = DuplicateResult(path1, path2, None, True, *scores)
        return pending, ignored

    def get_exception_scores(self, paths):
        """
        Returns the ignored pairs whose two files are both in ``paths``.

        The exceptions are read as stored, without revalidating them: the
        duplicate detector already refreshed them during the scan that
        produced ``paths``. Legacy entries without paths in their value are
        skipped.

        Args:
            paths (iterable): File paths of interest.

        Returns:
            dict: ``frozenset((abs_path1, abs_path2)) -> similarity`` where
            similarity is a number or None when it was not stored.
        """
        scores = {}
        if not self._lmdb_env or self._exceptions_db is None:
            return scores
        wanted = {os.path.abspath(os.path.normpath(p)) for p in paths}
        if len(wanted) < 2:
            return scores
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=False) as txn:
                cursor = txn.cursor(db=self._exceptions_db)
                for _key, value_bytes in cursor:
                    try:
                        parts = split_pair(value_bytes.decode('utf-8'))
                    except UnicodeDecodeError:
                        continue
                    if not parts:
                        continue
                    p1 = os.path.abspath(os.path.normpath(parts[0]))
                    p2 = os.path.abspath(os.path.normpath(parts[1]))
                    if p1 == p2 or p1 not in wanted or p2 not in wanted:
                        continue
                    similarity = None
                    if len(parts) > 2 and parts[2]:
                        try:
                            similarity = float(parts[2])
                        except ValueError:
                            pass
                    scores[frozenset((p1, p2))] = similarity
        return scores

    @staticmethod
    def _existing_exceptions(entries, stopped):
        results = []
        for p1, p2, sim, ts in entries:
            if stopped():
                return None
            try:
                if ts is None:
                    ts = int(os.path.getmtime(p1)) if os.path.exists(p1) else 0
                if os.path.exists(p1) and os.path.exists(p2):
                    results.append(DuplicateResult(p1, p2, None, True, sim, ts))
            except OSError as exc:
                logger.warning("Cannot check ignored pair %s, %s: %s", p1, p2, exc)
        return results

    def get_all_exceptions(self, should_stop=None):
        """Retrieves all duplicate pairs marked as exceptions from the database.

        Every pair is validated first (see _refresh_exceptions), which checks
        each file and reads the changed ones: call it from a worker thread
        (see IgnoredPairsLoader).

        Args:
            should_stop (Callable[[], bool] | None): Polled while the pairs
                are validated and listed.

        Returns:
            list[DuplicateResult] | None: The pairs, or ``None`` when stopped.
        """
        if not self._lmdb_env or self._exceptions_db is None:
            return []
        for _ in range(3):
            if not self._refresh_exceptions(should_stop=should_stop):
                return None
            entries = []
            with QMutexLocker(self._db_lock):
                with self._lmdb_env.begin(write=False) as txn:
                    snapshot_id = txn.id()
                    for key_bytes, value_bytes in txn.cursor(db=self._exceptions_db):
                        if should_stop is not None and should_stop():
                            return None
                        try:
                            p1, p2 = None, None
                            sim, ts = None, 0
                            parts = split_pair(value_bytes.decode('utf-8'))
                            if parts:
                                p1, p2 = parts[:2]
                                if len(parts) > 2 and parts[2]:
                                    sim = int(parts[2])
                                ts = int(parts[3]) if len(parts) > 3 else None
                            if not p1 or not p2:
                                kp = key_bytes.decode('utf-8').split('-')
                                if len(kp) == 4:
                                    k1 = f"{kp[0]}-{kp[1]}".encode()
                                    k2 = f"{kp[2]}-{kp[3]}".encode()
                                    v1, v2 = txn.get(k1, db=self._hash_db), \
                                        txn.get(k2, db=self._hash_db)
                                    if v1 and v2:
                                        p1 = v1.decode('utf-8').split('|', 2)[2]
                                        p2 = v2.decode('utf-8').split('|', 2)[2]
                            if p1 and p2:
                                entries.append((p1, p2, sim, ts))
                        except (UnicodeDecodeError, ValueError, IndexError):
                            logger.warning("Cannot read ignored pair %r", key_bytes)
            if should_stop is None:
                results = self._existing_exceptions(entries, lambda: False)
            else:
                completed, results = call_abandonable(
                    lambda stopped, _progress: DuplicateCache._existing_exceptions(
                        entries, stopped),
                    should_stop, name="DuplicateExceptionListing", wait_for_slot=True)
                if not completed or results is None or should_stop():
                    return None
            with QMutexLocker(self._db_lock):
                with self._lmdb_env.begin(write=False) as txn:
                    if txn.id() == snapshot_id:
                        return results
            if should_stop is not None and should_stop():
                return None
        raise RuntimeError(i18nc(
            "@info", "Ignored pairs changed while being checked; retry."))

    @staticmethod
    def _hash_entry_path(value_bytes):
        """Return the path of a raw hash entry, or ``None`` when it has none.

        Raises:
            Exception: When the entry is corrupted.
        """
        # value_bytes is "hash|mtime|path", and the path may have a "|".
        parts = value_bytes.split(b'|', 2)
        if len(parts) < 3:
            return None
        if b'\0' in parts[2]:
            raise ValueError("Path with a null byte")
        return os.fsdecode(parts[2])

    def stale_hash_candidates(self):
        """Read the hash entries whose file the maintenance has to check.

        Only the database is read, so the lock is held briefly; the files are
        checked afterwards without it (see remove_stale_hashes).

        Returns:
            tuple[dict[bytes, str], list[bytes]]: Entry key to file path, and
            the keys of the corrupted entries.
        """
        entries = {}
        corrupted = []
        if not self._lmdb_env or self._hash_db is None:
            return entries, corrupted
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=False) as txn:
                for key, value_bytes in txn.cursor(db=self._hash_db):
                    try:
                        path = self._hash_entry_path(value_bytes)
                    except Exception:
                        corrupted.append(bytes(key))
                        continue
                    if path:
                        entries[bytes(key)] = path
        return entries, corrupted

    def remove_stale_hashes(self, entries, corrupted, checked):
        """Delete the hash entries whose file is gone, and the corrupted ones.

        Files in folders that are not available (see utils.check_paths) are
        kept, so they are not hashed again when the drive comes back. An
        entry that now holds another path (the file was hashed again while
        it was checked) is kept too.

        Args:
            entries (dict[bytes, str]): As returned by stale_hash_candidates.
            corrupted (list[bytes]): As returned by stale_hash_candidates.
            checked (PathCheck): The check of the paths of ``entries``.

        Returns:
            int: Number of removed entries.
        """
        doomed = [key for key, path in entries.items() if checked.is_gone(path)]
        unavailable = sum(1 for path in entries.values()
                          if path in checked.unavailable)
        removed_keys = []
        if (doomed or corrupted) and self._lmdb_env and \
                self._hash_db is not None:
            with QMutexLocker(self._db_lock):
                with self._lmdb_env.begin(write=True) as txn:
                    for key in corrupted:
                        if txn.delete(key, db=self._hash_db):
                            removed_keys.append(key)
                    for key in doomed:
                        value_bytes = txn.get(key, db=self._hash_db)
                        try:
                            same = value_bytes is not None and \
                                self._hash_entry_path(value_bytes) == entries[key]
                        except Exception:
                            same = True  # Corrupted since it was read
                        if not same:
                            continue
                        try:
                            # Keep the reverse index free of orphans.
                            hash_str = bytes(value_bytes).decode(
                                'utf-8').split('|', 1)[0]
                            txn.delete(self._hash_str_to_bytes(hash_str), key,
                                       db=self._hash_to_files_db)
                        except (TypeError, ValueError, UnicodeDecodeError):
                            pass
                        if txn.delete(key, db=self._hash_db):
                            removed_keys.append(key)
        removed = len(removed_keys)
        # The memory copy would still return the removed hashes.
        self._forget_cached_keys(removed_keys)
        if removed:
            logger.info(f"Cleaned up {removed} stale hash entries "
                        "(files deleted externally)")
        if unavailable:
            logger.info("Kept %d hash entries of files in folders that are "
                        "not available (e.g. an unmounted drive)", unavailable)
        return removed

    def stored_pairs(self):
        """Read the pending and ignored pairs the maintenance has to check.

        Returns:
            tuple[dict, dict]: The pending and the ignored pairs, as key to
            ``(value, sides)``. ``sides`` holds, for each of the two files,
            the paths where it may be: the one stored with the pair and the
            one of its hash, which is newer when the file was moved.
        """
        pending, ignored = {}, {}
        if not self._lmdb_env:
            return pending, ignored
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=False) as txn:
                for db, pairs in ((self._pending_db, pending),
                                  (self._exceptions_db, ignored)):
                    if db is None:
                        continue
                    for key, value in txn.cursor(db=db):
                        if key.startswith(b"__"):
                            continue
                        sides = self._pair_sides(txn, key, value)
                        if sides is not None:
                            pairs[bytes(key)] = (bytes(value), sides)
        return pending, ignored

    def _pair_sides(self, txn, key, value):
        """Return the paths of both files of a pair (see stored_pairs).

        Returns:
            tuple[set[str], set[str]] | None: The paths, or ``None`` when one
            of the files is not known.
        """
        key_parts = bytes(key).split(b'-')
        try:
            text = bytes(value).decode('utf-8')
        except UnicodeDecodeError:
            return None
        if len(key_parts) != 4:
            return None
        parts = split_pair(text)
        if not parts and text.count("|") >= 3:
            return None  # It has its paths, but they cannot be told apart.
        sides = []
        # The key has its files sorted, not in the order of the paths: the
        # hash of each file tells its path only when it is the stored one.
        hashed = []
        for file_id in (b'-'.join(key_parts[:2]), b'-'.join(key_parts[2:])):
            entry = txn.get(file_id, db=self._hash_db)
            try:
                hashed.append(self._hash_entry_path(entry) if entry else None)
            except ValueError:
                hashed.append(None)
        stored = parts[:2] or hashed  # The first versions had no paths.
        for path in stored:
            if not path or not os.path.isabs(path):
                return None
            sides.append({path})
        # A hash with another path: the file was moved. Which of the two it
        # is may only be known by the hash of the other; else it counts for
        # both, and the pair is kept while that path exists.
        for path, other in zip(hashed, reversed(hashed)):
            if path and path not in stored:
                for side, stored_path in zip(sides, stored):
                    if stored_path != other:
                        side.add(path)
        return tuple(sides)

    def remove_pairs(self, pairs, ignored=False):
        """Delete some pairs, unless they changed since they were read.

        Args:
            pairs (Mapping[bytes, tuple]): As returned by stored_pairs.
            ignored (bool): They are ignored pairs instead of pending ones.

        Returns:
            int: Number of removed pairs.
        """
        db = self._exceptions_db if ignored else self._pending_db
        if not pairs or not self._lmdb_env or db is None:
            return 0
        removed = 0
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                for key, (value, _sides) in pairs.items():
                    if txn.get(key, db=db) != value:
                        continue
                    removed += bool(txn.delete(key, db=db))
                    if not ignored:
                        txn.delete(_LEGACY_PENDING_PREFIX + key, db=db)
        return removed

    def pixel_verified_pairs(self):
        """Return the pairs whose pixels were found to be the same.

        Returns:
            dict[tuple[str, str], tuple[str, str]]: The paths of each pair
            to the content stamps its files had (see HashesMaintenance).
        """
        if not self._lmdb_env or self._pending_db is None:
            return {}
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=False) as txn:
                value = txn.get(_PIXEL_VERIFIED_KEY, db=self._pending_db)
        if not value:
            return {}
        try:
            return {(path1, path2): (stamp1, stamp2)
                    for path1, path2, stamp1, stamp2 in json.loads(value)}
        except (ValueError, TypeError):
            logger.warning("Invalid list of pixel verified pairs")
            return {}

    def set_pixel_verified_pairs(self, pairs):
        """Replace the pairs whose pixels were found to be the same.

        Args:
            pairs (Mapping[tuple[str, str], tuple[str, str]]): As returned by
                pixel_verified_pairs.
        """
        if not self._lmdb_env or self._pending_db is None:
            return
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                if pairs:
                    txn.put(_PIXEL_VERIFIED_KEY, json.dumps(
                        sorted([*paths, *stamps]
                               for paths, stamps in pairs.items()),
                        ensure_ascii=False).encode('utf-8'),
                        db=self._pending_db)
                else:
                    txn.delete(_PIXEL_VERIFIED_KEY, db=self._pending_db)

    def update_pairs(self, updates, ignored=False):
        """Replace the values of some pairs, unless they changed since read.

        Args:
            updates (Mapping[bytes, tuple[bytes, bytes]]): Key to the value
                read and the new one.
            ignored (bool): They are ignored pairs instead of pending ones.

        Returns:
            int: Number of updated pairs.
        """
        db = self._exceptions_db if ignored else self._pending_db
        if not updates or not self._lmdb_env or db is None:
            return 0
        updated = 0
        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                for key, (old_value, new_value) in updates.items():
                    if txn.get(key, db=db) != old_value:
                        continue
                    txn.put(key, new_value, db=db)
                    updated += 1
        return updated

    def _forget_cached_keys(self, keys):
        """Drop the in-memory copies of some ``"<dev>-<inode hex>"`` entries."""
        identities = set()
        for key in keys:
            try:
                dev, inode_hex = bytes(key).decode('ascii').rsplit('-', 1)
                identities.add((int(dev), bytes.fromhex(inode_hex)))
            except (ValueError, UnicodeDecodeError):
                continue
        if identities:
            with QWriteLocker(self._hash_cache_lock):
                for identity in identities:
                    self._hash_cache.pop(identity, None)

    def clean_stale_hashes(self, should_stop=None):
        """
        Removes hash entries from the database for files that no longer exist on disk.

        A missing file is only taken as deleted when its folder is available
        (see utils.check_paths): the entries of an unmounted drive or network
        share are kept, so they are not recalculated when it comes back. The
        files are checked without holding the database lock.

        Args:
            should_stop (Callable[[], bool] | None): Polled while the files
                are checked; nothing is removed when it returns True.

        Returns:
            int: Number of removed entries.
        """
        entries, corrupted = self.stale_hash_candidates()
        # lstat: a symbolic link counts while the link itself exists.
        checked = check_paths(entries.values(), should_stop,
                              follow_symlinks=False)
        if checked is None:
            return 0
        return self.remove_stale_hashes(entries, corrupted, checked)

    def get_all_hashes_with_paths(self):
        """Retrieves all hashes from the database along with their associated paths and
        inode info."""
        # hash_value -> [(path, dev_id, inode_key_bytes)]
        all_hashes = collections.defaultdict(list)
        if not self._lmdb_env:
            return all_hashes

        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=False) as txn:
                cursor = txn.cursor(db=self._hash_db)
                for key_bytes, value_bytes in cursor:
                    # key_bytes is like "dev_id-inode_hex"
                    key_str = key_bytes.decode('utf-8')
                    parts = key_str.split('-')
                    dev_id = int(parts[0])
                    inode_key_bytes = bytes.fromhex(parts[1])

                    # value_bytes is "hash|mtime|path"
                    parts_val = value_bytes.decode('utf-8').split('|', 2)
                    if len(parts_val) >= 3:
                        hash_value = parts_val[0]
                        path = parts_val[2]
                    else:
                        continue

                    all_hashes[hash_value].append((path, dev_id, inode_key_bytes))
        return all_hashes

    def rename_entry(self, old_path, new_path):
        """Follow a file that the application renamed or moved.

        See rename_entries.

        Args:
            old_path (str): The path before the move (it no longer exists).
            new_path (str): The current path.

        Returns:
            bool: True when the entry now has the new path.
        """
        return self.rename_entries({old_path: new_path}) == 1

    def rename_entries(self, moves):
        """Follow files that the application renamed or moved.

        It is called after the moves, when only the new paths exist. The
        paths stored in the pending and ignored pairs are updated. A move
        within a file system keeps the inode, so the hash entry of the new
        identity is the one of the old path, and gets the new one too. After
        a move to another file system the file is a new one: the next
        detection hashes it and gives its ignored pairs their new identity
        (see _refresh_exceptions), and the hashes maintenance removes the
        entry of the old path. Every file is updated in a single transaction.

        Args:
            moves (Mapping[str, str]): Old path to new path.

        Returns:
            int: Number of entries that now have their new path.
        """
        if not moves or not self._lmdb_env or self._hash_db is None:
            return 0
        moved = {}
        # file id -> (dev, inode, hash, mtime, new path)
        renamed = {}
        for old_path, new_path in moves.items():
            old_path = os.path.abspath(os.path.normpath(old_path))
            new_path = os.path.abspath(os.path.normpath(new_path))
            if old_path == new_path:
                continue
            dev, inode = self._get_inode_info(new_path)
            if not inode:
                continue
            moved[old_path] = new_path
            hash_value, mtime, stored_path = self.get_hash_and_path(dev, inode)
            if hash_value and stored_path == old_path:
                renamed[self._get_lmdb_key(dev, inode)] = (
                    dev, inode, hash_value, mtime, new_path)
        if not moved:
            return 0

        with QMutexLocker(self._db_lock):
            with self._lmdb_env.begin(write=True) as txn:
                for file_id, entry in renamed.items():
                    hash_value, mtime, new_path = entry[2:]
                    # Same hash: the reverse index and BK-tree stay valid.
                    txn.put(file_id,
                            f"{hash_value}|{mtime}|{new_path}".encode('utf-8'),
                            db=self._hash_db)
                for db_handle in (self._pending_db, self._exceptions_db):
                    if db_handle is not None:
                        self._rename_pair_paths_locked(txn, db_handle, moved)
        with QWriteLocker(self._hash_cache_lock):
            for dev, inode, hash_value, mtime, new_path in renamed.values():
                self._hash_cache[(dev, inode)] = (hash_value, mtime, new_path)
        return len(renamed)

    @staticmethod
    def _rename_pair_paths_locked(txn, db_handle, moves):
        """Replace the paths stored in the pairs of some moved files.

        They are looked for by path: the hash of a file may not be there, for
        instance after clear_hashes. The caller holds ``_db_lock`` and the
        write transaction ``txn``.

        Args:
            txn (lmdb.Transaction): Write transaction.
            db_handle: The pending or exceptions database.
            moves (dict[str, str]): Old path to new path.
        """
        updates = {}
        for key, fields in DuplicateCache._pairs_of_files(txn, db_handle, moves):
            fields[:2] = [moves.get(path, path) for path in fields[:2]]
            try:
                updates[key] = join_pair(fields).encode('utf-8')
            except UnicodeError:
                continue  # A name that cannot be stored.
        for key, value in updates.items():
            txn.put(key, value, db=db_handle)


def _content_stamp(path):
    """Return the stamp of the contents of a file, or None if not found.

    It holds its device, inode, modification time and size, but not ctime,
    which changes with its tags or rating too.
    """
    try:
        stat_info = os.stat(path)
    except OSError:
        return None
    return (f"{stat_info.st_dev},{stat_info.st_ino},"
            f"{stat_info.st_mtime_ns},{stat_info.st_size}")


class HashesMaintenance(QThread):
    """Background thread removing the duplicate data of deleted files.

    It removes their hashes, pending and ignored pairs and similarity
    vectors, and then rebuilds the duplicate index (BK-Tree) and gives the
    free space of the database back to the disk. The ignored
    pairs of moved files get their new paths. The files are checked by
    an abandonable daemon thread without holding the database lock (see
    utils.call_abandonable), so neither the window nor stop() wait for a
    slow or disconnected mount.

    It also calculates again the similarity of the pairs stored as 100 %
    before the pixel comparison (see verified_hash_similarity), which may
    have been two photos of a burst. The pairs whose pixels are the same are
    remembered, and read again only when one of their files changes. A pending pair that would no longer be
    detected is removed; an ignored one is reported, unless the AI search
    could find it (see _rescore_ignored).

    Signals:
        progress (int, int): Files checked so far and total.
        rescoring_progress (int, int): Images of the pairs read so far and
            total.
        rebuilding_index: The index is being rebuilt.
        maintenance_finished (int, int): Number of removed entries and of
            pairs whose similarity changed. Not emitted when stopped.
        ignored_cleanup_found (object): The ignored pairs that would no
            longer be detected, to be given to DuplicateCache.remove_pairs.
            Emitted after maintenance_finished, only when there are some.
        maintenance_failed (str): Error message.
    """
    progress = Signal(int, int)
    rescoring_progress = Signal(int, int)
    rebuilding_index = Signal()
    maintenance_finished = Signal(int, int)
    ignored_cleanup_found = Signal(object)
    maintenance_failed = Signal(str)

    def __init__(self, cache, threshold=None, ai_threshold=None, parent=None):
        """Initialize the thread.

        Args:
            cache (DuplicateCache): The duplicate cache to clean.
            threshold (int | None): Similarity percentage of the duplicate
                detection. None keeps every pair whose similarity changes.
            ai_threshold (int | None): Similarity percentage of its AI
                search, or None when that search is disabled.
            parent (QObject | None): Parent object.
        """
        super().__init__(parent)
        self.setObjectName("HashesMaintenanceThread")
        self._cache = cache
        self._threshold = threshold
        self._ai_threshold = ai_threshold
        self._stop_event = threading.Event()

    def request_stop(self):
        """Ask the thread to stop, without waiting for it."""
        self._stop_event.set()

    def stop(self):
        """Stop the thread and wait for it, for a bounded time."""
        stop_thread(self)

    def run(self):
        """Remove the data of deleted files and rebuild the index."""
        stopped = self._stop_event.is_set
        try:
            entries, corrupted = self._cache.stale_hash_candidates()
            pending, ignored = self._cache.stored_pairs()
            vectors = self._stored_vectors()
            devices = self._devices(entries, pending, ignored, vectors)
            done, checked = call_abandonable(
                lambda stop, progress: check_paths(
                    devices, stop, progress, follow_symlinks=False,
                    devices=devices),
                stopped, self.progress.emit, name="HashesCheck")
            if not done or checked is None or stopped():
                return
            done, moved = call_abandonable(
                lambda stop, _progress: self._check_moved(ignored, checked,
                                                          stop),
                stopped, name="MovedPairsCheck")
            if not done or moved is None or stopped():
                return
            removed = self._cache.remove_stale_hashes(entries, corrupted,
                                                      checked)
            stale_pending = self._stale_pairs(pending, checked)
            removed += self._cache.remove_pairs(stale_pending)
            removed += self._remove_vectors(
                {path for path in vectors if checked.is_gone(path)})
            stale_ignored = self._stale_ignored(ignored, checked, moved)
            removed += self._cache.remove_pairs(stale_ignored, ignored=True)
            self._follow_moved(ignored, stale_ignored, checked, moved)
            rescored = self._rescore_pairs(
                {key: pair for key, pair in pending.items()
                 if key not in stale_pending},
                {key: pair for key, pair in ignored.items()
                 if key not in stale_ignored},
                checked)
            if rescored is None or stopped():
                return
            rescored_count, removed_pending, unneeded_ignored = rescored
            removed += removed_pending
            self.rebuilding_index.emit()
            self._cache.regenerate_bktree()
            if not stopped():
                self._cache.release_free_space()
        except Exception as exc:  # noqa: BLE001 - reported to the user
            logger.exception("Hashes maintenance failed")
            self.maintenance_failed.emit(str(exc))
            return
        if not stopped():
            self.maintenance_finished.emit(removed, rescored_count)
            if unneeded_ignored:
                self.ignored_cleanup_found.emit(unneeded_ignored)

    def _rescore_pairs(self, pending, ignored, checked):
        """Calculate again the similarity of the pairs stored as 100 %.

        Args:
            pending (dict): The pending pairs (see DuplicateCache.stored_pairs)
                whose files were not deleted.
            ignored (dict): The ignored pairs whose files were not deleted.
            checked (utils.PathCheck): The state of their files.

        Returns:
            tuple | None: The number of pairs whose similarity changed, the
            number of pending pairs removed and the ignored pairs that would
            no longer be detected, with their new values; None when stopped.
        """
        jobs = []
        for is_ignored, pairs in ((False, pending), (True, ignored)):
            for key, (value, sides) in pairs.items():
                job = self._rescore_job(key, value, sides, checked, is_ignored)
                if job is not None:
                    jobs.append(job)
        known = self._cache.pixel_verified_pairs()
        if not jobs:
            if known:
                self._cache.set_pixel_verified_pairs({})
            return 0, 0, {}
        pairs = [job[4] for job in jobs]
        done, result = call_abandonable(
            lambda stop, progress: self._read_signatures(pairs, known, stop,
                                                         progress),
            self._stop_event.is_set, self.rescoring_progress.emit,
            name="PairsRescore")
        if not done or result is None or self._stop_event.is_set():
            return None
        signatures, stamps = result

        scored = []
        # The pairs to remember as verified: their pixels are the same.
        verified_pairs = {}
        for is_ignored, key, value, sides, (path1, path2), parts in jobs:
            pair_stamps = (stamps.get(path1), stamps.get(path2))
            if None not in pair_stamps \
                    and known.get((path1, path2)) == pair_stamps:
                verified_pairs[path1, path2] = pair_stamps
                continue  # Not changed since its pixels were the same.
            signature1, signature2 = signatures.get(path1), signatures.get(path2)
            if signature1 is None or signature2 is None:
                continue  # An image that cannot be read keeps its pair.
            hash_similarity = hash_distance_similarity(
                signature1.image_hash - signature2.image_hash)
            verified = verified_hash_similarity(hash_similarity, signature1,
                                                signature2)
            if verified is not None and verified >= 100 \
                    and None not in pair_stamps:
                verified_pairs[path1, path2] = pair_stamps
            detected = verified is not None and (
                self._threshold is None or verified >= self._threshold)
            scored.append((is_ignored, key, value, sides, (path1, path2),
                           parts, verified, detected))

        ai_scores = {}
        if self._ai_threshold is not None and self._threshold is not None:
            wanted = [paths for is_ignored, _key, _value, _sides, paths,
                      _parts, _verified, detected in scored
                      if is_ignored and not detected]
            if wanted:
                try:
                    ai_scores = stored_pair_similarities(wanted)
                except sqlite3.Error:
                    logger.exception("Could not read the similarity vectors")

        updates = {False: {}, True: {}}
        removed_pending = {}
        unneeded = {}
        for (is_ignored, key, value, sides, paths, parts, verified,
             detected) in scored:
            if is_ignored:
                score, needed = self._rescore_ignored(
                    verified, detected, ai_scores.get(paths))
            else:
                score, needed = self._rescore_pending(parts, verified,
                                                      detected)
            new_parts = list(parts)
            if score is not None:
                new_parts[2] = str(score)
            if not is_ignored and score is None and needed:
                # Only the AI search finds it now.
                new_parts[2] = ""
                new_parts[4] = DUPLICATE_METHOD_AI
            new_value = join_pair(new_parts).encode('utf-8')
            if new_value != value:
                updates[is_ignored][key] = (value, new_value)
            if not needed:
                if is_ignored:
                    unneeded[key] = (new_value, sides)
                else:
                    removed_pending[key] = (value, sides)
        # The pending pairs that are removed are not updated first.
        for key in removed_pending:
            updates[False].pop(key, None)
        rescored = (self._cache.update_pairs(updates[False])
                    + self._cache.update_pairs(updates[True], ignored=True))
        if verified_pairs != known:
            self._cache.set_pixel_verified_pairs(verified_pairs)
        return (rescored, self._cache.remove_pairs(removed_pending),
                unneeded)

    @staticmethod
    def _rescore_job(key, value, sides, checked, is_ignored):
        """Return what calculating again the similarity of a pair needs.

        Returns:
            tuple | None: ``(is_ignored, key, value, sides, paths, parts)``,
            or None when the pair keeps its similarity: it is not 100 %, it
            was only found by the AI search, both files have the same
            contents, or one of them was not found.
        """
        parts = split_pair(value.decode('utf-8'))
        if len(parts) < 4:
            return None
        try:
            if float(parts[2]) < 100:
                return None
        except ValueError:
            return None
        if is_ignored:
            # The digests of the contents of both files (see
            # DuplicateCache.mark_as_exception): equal ones are copies.
            if len(parts) >= 8 and parts[6] == parts[7]:
                return None
        elif len(parts) > 4 and parts[4] == DUPLICATE_METHOD_AI:
            return None
        paths = []
        for stored, side in zip(parts[:2], sides):
            found = [stored] if checked.exists(stored) else sorted(
                path for path in side if checked.exists(path))
            if not found:
                return None
            paths.append(found[0])
        if len(parts) < 6 and not is_ignored:
            parts += [DUPLICATE_METHOD_HASH, ""][len(parts) - 4:]
        return is_ignored, key, value, sides, tuple(paths), parts

    @staticmethod
    def _read_signatures(pairs, known, stopped, progress):
        """Read the images of some pairs (runs in a daemon thread).

        Args:
            pairs (list[tuple[str, str]]): The paths of the pairs.
            known (dict): The pairs whose pixels were found to be the same
                (see DuplicateCache.pixel_verified_pairs); their images are
                not read again while their content stamps do not change.
            stopped (Callable[[], bool]): Whether to stop.
            progress (Callable[[int, int], None]): Images read and total.

        Returns:
            tuple[dict, dict] | None: The signatures of the images read and
            the content stamps of the files found, by path; None when
            stopped.
        """
        stamps = {}
        for path in {path for pair in pairs for path in pair}:
            if stopped():
                return None
            stamp = _content_stamp(path)
            if stamp is not None:
                stamps[path] = stamp
        paths = sorted({
            path for pair in pairs
            if known.get(pair) != (stamps.get(pair[0]), stamps.get(pair[1]))
            for path in pair})
        signatures = {}
        for done, path in enumerate(paths, start=1):
            if stopped():
                return None
            signature = compute_image_signature(path, with_hash=True)
            if signature is not None and signature.image_hash is not None:
                signatures[path] = signature
            progress(done, len(paths))
        return signatures, stamps

    def _rescore_ignored(self, verified, detected, ai_similarity):
        """Return the new similarity of an ignored pair and if it is needed.

        The stored similarity of an ignored pair is the one of the hash, or
        the AI one when only the AI search found it (see primary_score).

        Args:
            verified (int | None): Its verified hash similarity.
            detected (bool): The hash search would still find it.
            ai_similarity (int | None): Its AI similarity, when the hash
                search would not find it and the AI search is enabled; None
                when unknown.

        Returns:
            tuple[int | None, bool]: The similarity to store (None keeps the
            stored one) and whether the pair is still needed.
        """
        if detected or self._threshold is None:
            return verified, True
        if self._ai_threshold is None:
            return verified, False
        if ai_similarity is None:
            # Without its vectors, the AI search may still find it.
            return verified, True
        if ai_similarity >= self._ai_threshold:
            return ai_similarity, True
        return verified, False

    def _rescore_pending(self, parts, verified, detected):
        """Return the new similarity of a pending pair and if it is needed.

        Args:
            parts (list[str]): Its stored fields, ``p1|p2|sim|ts|method|ai``.
            verified (int | None): Its verified hash similarity.
            detected (bool): The hash search would still find it.

        Returns:
            tuple[int | None, bool]: The hash similarity to store (None when
            only the AI search finds it) and whether the pair is still
            needed.
        """
        if detected:
            return verified, True
        if parts[4] == DUPLICATE_METHOD_BOTH and parts[5]:
            return None, True
        if self._threshold is None:
            # Unknown threshold: the detection filters it when listing.
            return verified if verified is not None else 0, True
        return verified, False

    @staticmethod
    def _devices(entries, pending, ignored, vectors):
        """Return every path to check with the devices its file was in.

        Args:
            entries (dict[bytes, str]): The hashes.
            pending (dict): The pending pairs (see DuplicateCache.stored_pairs).
            ignored (dict): The ignored pairs.
            vectors (dict[str, set[int]]): The files with vectors.

        Returns:
            dict[str, set[int]]: Path to devices; empty when unknown.
        """
        result = {path: set(devices) for path, devices in vectors.items()}

        def add(path, device):
            devices = result.setdefault(path, set())
            if device is not None and device.isdigit():
                devices.add(int(device))

        for key, path in entries.items():
            add(path, key.split(b'-', 1)[0])
        for pairs in (pending, ignored):
            for key, (value, sides) in pairs.items():
                for path in set().union(*sides):
                    add(path, None)
                # The key does not tell which file is each one, so it only
                # helps when both were in the same device.
                key_parts = key.split(b'-')
                if key_parts[0] == key_parts[2]:
                    for path in set().union(*sides):
                        add(path, key_parts[0])
                elif pairs is ignored:
                    # "path1|path2|similarity|time|stamp1|stamp2|..."
                    parts = split_pair(value.decode('utf-8'))
                    if len(parts) >= 6:
                        for path, stamp in zip(parts[:2], parts[4:6]):
                            add(path, stamp.split(',', 1)[0])
        return result

    @staticmethod
    def _stale_pairs(pairs, checked):
        """Return the pairs with a file that is nowhere it could be."""
        return {key: pair for key, pair in pairs.items()
                if any(all(checked.is_gone(path) for path in side)
                       for side in pair[1])}

    @staticmethod
    def _is_same_file(path, parts):
        """Return whether a file is one of those of an ignored pair.

        The hash of a deleted file may now be the one of another file: the
        file system gives its inode number to a new one.

        Args:
            path (str): Where the hash of one of the files says it is.
            parts (list[str]): The stored fields of the pair.

        Returns:
            bool | None: None when it is not known.
        """
        try:
            stat_info = os.stat(path)
            if len(parts) < 6:
                # Earlier versions only stored when the pair was ignored.
                born = birth_time(path)
                if len(parts) < 4 or born is None or int(parts[3]) <= 0:
                    return None
                return born <= int(parts[3]) + 1
            for index in (0, 1):
                dev, inode, mtime, _ctime, size = parts[4 + index].split(',')
                if (int(dev), int(inode)) != (stat_info.st_dev,
                                              stat_info.st_ino):
                    continue
                if (int(mtime), int(size)) == (stat_info.st_mtime_ns,
                                               stat_info.st_size):
                    return True
                if len(parts) < 8:
                    return False
                return DuplicateCache._exception_content_digest(
                    path, stat_info) == parts[6 + index]
        except (OSError, ValueError):
            pass
        return None

    @classmethod
    def _check_moved(cls, ignored, checked, stopped):
        """Look for the files of the ignored pairs that seem to be moved.

        It runs in a daemon thread: it may read the files.

        Args:
            ignored (dict): The ignored pairs (see DuplicateCache.stored_pairs).
            checked (utils.PathCheck): The state of their files.
            stopped (Callable[[], bool]): Whether to stop.

        Returns:
            dict[bytes, dict[str, bool | None]] | None: For the pairs with a
            stored path that is gone, the other paths their files may have
            and whether they are the same files; None when stopped.
        """
        moved = {}
        for key, (value, sides) in ignored.items():
            if stopped():
                return None
            parts = split_pair(value.decode('utf-8'))
            if len(parts) not in (4, 6, 8) or not any(
                    checked.is_gone(path) for path in parts[:2]):
                continue
            moved[key] = {
                path: cls._is_same_file(path, parts)
                for path in set().union(*sides) - set(parts[:2])
                if checked.exists(path)}
        return moved

    @classmethod
    def _stale_ignored(cls, ignored, checked, moved):
        """Return the ignored pairs with a deleted file.

        Args:
            ignored (dict): The ignored pairs (see DuplicateCache.stored_pairs).
            checked (utils.PathCheck): The state of their files.
            moved (dict): As returned by _check_moved.

        Returns:
            dict: The pairs, as in ``ignored``.
        """
        stale = cls._stale_pairs(ignored, checked)
        for key, found in moved.items():
            value, sides = ignored[key]
            stored = split_pair(value.decode('utf-8'))[:2]
            # It may not be known which file is in each path, but there must
            # be one for each stored path that is gone.
            candidates = [
                path for path in set().union(*sides) - set(stored)
                if not checked.is_gone(path) and found.get(path) is not False]
            if len(candidates) < sum(map(checked.is_gone, stored)):
                stale[key] = ignored[key]
        return stale

    def _follow_moved(self, ignored, stale, checked, moved):
        """Store the new paths of the ignored pairs whose files were moved.

        Args:
            ignored (dict): The ignored pairs; the changed ones are replaced.
            stale (dict): Those already removed.
            checked (utils.PathCheck): The state of their files.
            moved (dict): As returned by _check_moved.
        """
        updates = {}
        for key, found in moved.items():
            value, sides = ignored[key]
            parts = split_pair(value.decode('utf-8'))
            gone = [index for index in (0, 1) if checked.is_gone(parts[index])]
            paths = sorted(path for path, same in found.items() if same)
            if key in stale or len(paths) != len(gone):
                continue
            if len(gone) == 2 and len(parts) >= 6:
                # The stamps are in the order of the paths.
                identity = checked.identity(paths[0])
                if identity is None or not parts[4].startswith(
                        "%d,%d," % identity):
                    paths.reverse()
            for index, path in zip(gone, paths):
                parts[index] = path
            new_value = join_pair(parts).encode('utf-8')
            updates[key] = (value, new_value)
            ignored[key] = (new_value, tuple({path} for path in parts[:2]))
        if self._cache.update_pairs(updates, ignored=True):
            logger.info("Updated the paths of %d ignored pairs", len(updates))

    @staticmethod
    def _stored_vectors():
        """Return the files with vectors; none when they cannot be read."""
        try:
            return stored_embedding_paths()
        except sqlite3.Error:
            logger.exception("Could not read the similarity vectors")
            return {}

    def _remove_vectors(self, paths):
        """Delete the vectors of some files and return how many files."""
        try:
            if forget_embeddings(paths, self._stop_event.is_set):
                return len(paths)
        except sqlite3.Error:
            logger.exception("Could not remove the similarity vectors")
        return 0


class IgnoredPairsLoader(QThread):
    """Background thread reading the ignored pairs to review them.

    Listing them validates every pair first (see
    DuplicateCache._refresh_exceptions): each file is checked and the changed
    ones are read completely, which must not block the interface.

    Signals:
        loaded (list): The ignored pairs. Not emitted when stopped.
        failed (str): Error message.
    """
    loaded = Signal(list)
    failed = Signal(str)

    def __init__(self, cache, parent=None):
        """Initialize the thread.

        Args:
            cache (DuplicateCache): The duplicate cache.
            parent (QObject | None): Parent object.
        """
        super().__init__(parent)
        self.setObjectName("IgnoredPairsLoaderThread")
        self._cache = cache
        self._stop_event = threading.Event()

    def request_stop(self):
        """Ask the thread to stop, without waiting for it."""
        self._stop_event.set()

    def stop(self):
        """Stop the thread and wait for it, for a bounded time."""
        stop_thread(self)

    def run(self):
        """Validate and read the ignored pairs."""
        try:
            pairs = self._cache.get_all_exceptions(
                should_stop=self._stop_event.is_set)
        except Exception as exc:  # noqa: BLE001 - reported to the user
            logger.exception("Could not read the ignored pairs")
            self.failed.emit(str(exc))
            return
        if pairs is not None and not self._stop_event.is_set():
            self.loaded.emit(pairs)


class DuplicateDetector(QThread):
    """
    Worker thread for detecting duplicate images using perceptual hashing.

    Candidate pairs that pass the perceptual hash threshold are additionally
    verified by comparing their RGB color histograms (Bhattacharyya
    similarity) and their pixels, which lower their similarity, before being
    reported as duplicates (see verified_hash_similarity). This extra check
    can be disabled with the ``color_check`` constructor argument.
    """
    progress_update = Signal(int, int, str)  # current, total, message
    duplicates_found = Signal(list)  # List of DuplicateResult
    detection_failed = Signal(str)
    detection_finished = Signal()

    def __init__(self,
                 paths_to_scan, duplicate_cache, pool_manager,
                 method="histogram_hashing", threshold=90, force_full=False,
                 color_check=True,
                 color_threshold=COLOR_HIST_MIN_CORRELATION,
                 ai_enabled=False, ai_threshold=DUPLICATE_AI_THRESHOLD_DEFAULT,
                 library=None):
        """Initialize the detector (call start() to run it).

        Args:
            library (tuple | None): Library settings (see
                imagelibrary.library_settings). When given, the thread lists
                the library images itself and uses them in place of
                ``paths_to_scan``: walking the library folders can take
                minutes on slow mounts.
        """
        super().__init__()
        self.paths_to_scan = paths_to_scan
        self.library = library
        self.duplicate_cache = duplicate_cache
        self.pool_manager = pool_manager
        self.method = method
        self.threshold = threshold  # Similarity percentage (50-100)
        self.force_full = force_full
        self.color_check = color_check
        self.color_threshold = color_threshold
        self.ai_enabled = ai_enabled  # FAISS/MediaPipe similarity phase
        self.ai_threshold = ai_threshold  # AI similarity percentage (0-100)
        self.ai_available = HAVE_FAISS_LIBS  # libraries present at runtime
        self._progress_total = 0  # Set by run(); default for direct callers
        self._signature_cache = {}  # path -> ImageSignature or None
        self._is_running = True

    def request_stop(self):
        """Ask the detection to stop, without waiting for it."""
        self._is_running = False

    def stop(self, timeout_ms=None):
        """Stop the detection and wait for it, for a bounded time.

        A detection still running afterwards discards its unsafe scan record
        once it ends (see _discard_unsafe_scan_record).
        """
        finished = (stop_thread(self) if timeout_ms is None
                    else stop_thread(self, timeout_ms=timeout_ms))
        if finished:
            self._discard_unsafe_scan_record()
        else:
            self.finished.connect(self._discard_unsafe_scan_record,
                                  Qt.QueuedConnection)

    def _discard_unsafe_scan_record(self):
        """
        Drops the completed-scan record after an aborted run when it cannot
        detect what that run changed.

        Records with file states are kept: files touched by the aborted run
        have a different state or are not in the record, so the next run
        processes them again. Discarding the record instead made the next run
        treat every file as new.
        """
        if not getattr(self, "_keep_scan_record", False):
            self.duplicate_cache.clear_pending_scan_metadata()

    def _record_has_existing_files(self, digests):
        """Check retained paths, or return None if the scan was stopped."""
        if len(digests) > 2000:
            return True
        paths = self.duplicate_cache.get_hashed_paths()

        def check(stopped, _progress):
            for path in paths:
                if stopped():
                    return False
                if (hashlib.sha256(os.fsencode(path)).digest() in digests
                        and os.path.exists(path)):
                    return True
            return False

        completed, found = call_abandonable(
            check, lambda: not self._is_running, name="DuplicateRetainedPaths",
            wait_for_slot=True)
        return found if completed else None

    def _get_signature(self, path):
        """
        Returns the cached verification signature of an image path.

        Args:
            path (str): Absolute path to the image file.

        Returns:
            ImageSignature | None: The signature, or None when the image could
                not be read (also cached to avoid retries).
        """
        if path not in self._signature_cache:
            completed, signature = call_abandonable(
                lambda _stopped, _progress: compute_image_signature(path),
                lambda: not self._is_running,
                name="DuplicateSignature", wait_for_slot=True)
            if not completed:
                return None
            self._signature_cache[path] = signature
        return self._signature_cache[path]

    def _verify_candidate(self, path1, path2, similarity):
        """
        Verifies a candidate pair of the perceptual hash with its images.

        Their color histograms must be close, and the similarity is lowered
        by the comparison of their pixels (see verified_hash_similarity).

        Args:
            path1 (str): Absolute path of the first image.
            path2 (str): Absolute path of the second image.
            similarity (int): Percentage given by the dHash distance.

        Returns:
            int | None: The verified similarity, or None when the pair is not
                a duplicate (or the detection was stopped). The hash
                similarity is kept when the check is disabled or an image
                cannot be read.
        """
        if not self.color_check:
            return similarity

        signature1 = self._get_signature(path1)
        if not self._is_running:
            return None
        signature2 = self._get_signature(path2)
        if not self._is_running:
            return None

        verified = verified_hash_similarity(
            similarity, signature1, signature2, self.color_threshold)
        if verified is None or verified < self.threshold:
            return None
        return verified

    def _pending_passes_thresholds(self, pending):
        """
        Checks whether a pending duplicate record satisfies the active
        thresholds.

        The perceptual hash and the AI similarity percentages live on
        different scales, so each record is evaluated against the threshold of
        the method it was detected with. AI-only records are rejected when the
        AI pipeline is disabled.

        Args:
            pending (DuplicateResult): Record loaded from the pending DB.

        Returns:
            bool: True when the record must be shown in the results.
        """
        sim = pending.similarity
        ai_sim = pending.ai_similarity
        method = getattr(pending, 'method', DUPLICATE_METHOD_HASH)
        if method == DUPLICATE_METHOD_AI:
            return self.ai_enabled and ai_sim is not None \
                and ai_sim >= self.ai_threshold
        if method == DUPLICATE_METHOD_BOTH:
            hash_ok = sim is not None and sim >= self.threshold
            ai_ok = self.ai_enabled and ai_sim is not None \
                and ai_sim >= self.ai_threshold
            return hash_ok or ai_ok
        return sim is not None and sim >= self.threshold

    def _run_ai_phase(self, merged_results, results_to_save_ai):
        """
        Runs the FAISS/MediaPipe all-pairs similarity phase.

        Uses :class:`FaissPairSearcher` (from ``faiss_worker``) against every
        file of the current scan and merges the pairs it finds into
        ``merged_results``. Pairs already reported by the perceptual hash
        pipeline are upgraded to "both" instead of being added twice; pairs
        only detected here get the "ai" method.

        Args:
            merged_results (dict): Pair-keyed dictionary being built by the
                current run; mutated in place.
            results_to_save_ai (list): List that accumulates the new AI pairs
                as 6-tuples so they can be flushed to the pending DB.
        """
        if not self.ai_available:
            logger.info("AI similarity disabled: faiss/mediapipe not available.")
            return

        try:
            from .faiss_worker import FaissPairSearcher
        except Exception as exc:  # pragma: no cover - optional dependency
            logger.warning(f"AI similarity disabled: {exc}")
            return

        total = len(self.paths_to_scan)

        def embedding_progress_cb(current, total_saved, _msg):
            progress = 2 * total + (current * total // (2 * total_saved)
                                    if total_saved else 0)
            self.progress_update.emit(
                min(progress, self._progress_total), self._progress_total,
                i18nc("@info:status", "Generating AI vectors %1/%2", current, total_saved))

        def download_cb():
            self.progress_update.emit(
                min(2 * total, self._progress_total), self._progress_total,
                i18nc("@info:status", "Downloading the AI model..."))

        def search_progress_cb(current, total_saved):
            progress = 2 * total + total // 2 + (
                current * (total - total // 2) // total_saved
                if total_saved else 0)
            self.progress_update.emit(
                min(progress, self._progress_total), self._progress_total,
                i18nc("@info:status", "Searching similar images..."))

        self.progress_update.emit(
            2 * total, self._progress_total,
            i18nc("@info:status", "Generating AI vectors %1/%2", 0, total))

        retained = self.duplicate_cache.get_ai_neighbors()
        searcher = FaissPairSearcher(
            self.paths_to_scan, self.ai_threshold,
            top_k=DUPLICATE_AI_TOPK_DEFAULT,
            progress_callback=embedding_progress_cb,
            is_running_callback=lambda: self._is_running,
            search_progress_callback=search_progress_cb,
            neighbor_snapshot=None if self.force_full else retained,
            download_callback=download_cb)
        pairs = searcher.run()
        self._ai_neighbors = searcher.neighbor_snapshot
        # The stored neighbors stay valid whatever is scanned later, because
        # they are checked against the vectors. Those of a much smaller scan
        # do not replace them: the next large one would start from scratch.
        self._store_ai_neighbors = isinstance(self._ai_neighbors, dict) and (
            not isinstance(retained, dict) or "vectors" not in retained
            or 2 * len(self._ai_neighbors["neighbors"])
            >= len(retained["neighbors"]))

        if not self._is_running:
            return

        self.progress_update.emit(
            self._progress_total, self._progress_total,
            i18nc("@info:status", "Searching similar images..."))

        ts = int(time_module.time())
        for p1, p2, ai_sim in pairs:
            if not self._is_running:
                break
            if p1 not in self.scan_paths_set or p2 not in self.scan_paths_set:
                continue

            h1_tuple = self.path_to_hash.get(p1)
            dev1, ino1 = (h1_tuple[1], h1_tuple[2]) if h1_tuple \
                else self.duplicate_cache._get_inode_info(p1)
            h2_tuple = self.path_to_hash.get(p2)
            dev2, ino2 = (h2_tuple[1], h2_tuple[2]) if h2_tuple \
                else self.duplicate_cache._get_inode_info(p2)

            if not ino1 or not ino2:
                continue
            if (dev1, ino1) == (dev2, ino2):
                self.duplicate_cache.mark_as_exception(
                    p1, p2, True, similarity=100)
                continue

            id1, id2 = f"{dev1}-{ino1.hex()}", f"{dev2}-{ino2.hex()}"
            pair_key = frozenset((id1, id2))
            if pair_key in self.exceptions_set:
                continue

            if pair_key in merged_results:
                existing = merged_results[pair_key]
                res = merge_duplicate_results(
                    existing, DuplicateResult(
                        p1, p2, existing.hash_value, False, None, ts,
                        DUPLICATE_METHOD_AI, ai_sim))
                merged_results[pair_key] = res
                if res.method == DUPLICATE_METHOD_BOTH:
                    if existing.similarity is not None:
                        # Pair was already saved to the pending DB with its
                        # hash similarity; upgrade the stored record.
                        results_to_save_ai.append(
                            (res.path1, res.path2, res.similarity,
                             res.timestamp, DUPLICATE_METHOD_BOTH,
                             res.ai_similarity))
            else:
                res = DuplicateResult(
                    p1, p2, None, False, None, ts,
                    DUPLICATE_METHOD_AI, ai_sim)
                merged_results[pair_key] = res
                results_to_save_ai.append(
                    (p1, p2, None, ts, DUPLICATE_METHOD_AI, ai_sim))

    def run(self):
        try:
            self._run_detection()
        except Exception as exc:  # noqa: BLE001 - always report to the GUI
            logger.exception("Duplicate detection failed")
            self.detection_failed.emit(str(exc))
            self.detection_finished.emit()

    def _store_hash_failures(self, stored, failed_paths, path_hashes,
                             current_states):
        """Updates the persisted hash failures after a completed hashing pass."""
        failures = {digest: state for digest, state in stored.items()
                    if digest in current_states or
                    digest not in self._scanned_path_digests}
        for path in self.path_to_hash:
            failures.pop(path_hashes[path], None)
        for path in failed_paths:
            digest = path_hashes[path]
            failures[digest] = current_states[digest]
        if failures != stored:
            if failed_paths:
                logger.info("%d images could not be hashed; they will be skipped "
                            "until they change.", len(failed_paths))
            self.duplicate_cache.set_hash_failures(failures)

    def _list_library(self):
        """List the library images into ``paths_to_scan`` (library mode).

        Returns:
            bool: Whether the detection goes on. False when it was cancelled
            or the library has no image; both cases are already reported.
        """
        # Nothing has been processed yet, so a cancelled listing leaves the
        # completed-scan record valid (see _discard_unsafe_scan_record).
        self._keep_scan_record = True
        self.progress_update.emit(
            0, 0, i18nc("@info:status", "Listing the library images..."))
        paths = list(dict.fromkeys(iter_library_images_background(
            self.library, lambda: not self._is_running)))
        if not self._is_running:
            self.detection_finished.emit()
            return False
        if not paths:
            self.duplicates_found.emit([])
            self.detection_finished.emit()
            return False
        self.paths_to_scan = paths
        return True

    def _run_detection(self):
        if self.library is not None and not self._list_library():
            return
        # Ensure all paths are absolute and normalized at the start
        paths = [os.path.abspath(os.path.normpath(p))
                 for p in self.paths_to_scan]
        self.paths_to_scan = [path for path in paths if is_encodable(path)]
        if len(self.paths_to_scan) < len(paths):
            logger.warning(
                "%d images are left out, as their names are not UTF-8: %r...",
                len(paths) - len(self.paths_to_scan),
                next(path for path in paths if not is_encodable(path)))

        self.scan_paths_set = set(self.paths_to_scan)
        # Resolve every path once; several later steps need the real paths and
        # resolving 100k+ paths repeatedly took tens of seconds.
        self._keep_scan_record = True
        paths = self.paths_to_scan
        completed, realpaths = call_abandonable(
            lambda stopped, _progress: _realpath_map(paths, stopped),
            lambda: not self._is_running, name="DuplicateRealpaths",
            wait_for_slot=True)
        if not completed or realpaths is None or not self._is_running:
            self.detection_finished.emit()
            return
        self._realpaths = realpaths
        scope_hasher = hashlib.sha256()
        path_hashes = {}
        for path in sorted(self.scan_paths_set):
            path_bytes = os.fsencode(path)
            scope_hasher.update(len(path_bytes).to_bytes(8, "big"))
            scope_hasher.update(path_bytes)
            path_hashes[path] = hashlib.sha256(path_bytes).digest()
        scan_scope = scope_hasher.hexdigest()
        self._scanned_path_digests = set(path_hashes.values())
        ai_cache_threshold = self.ai_threshold if self.ai_enabled else None
        retained_paths, retained_states, retained_marker = \
            self.duplicate_cache.get_completed_scan_snapshot(
                self.threshold, ai_cache_threshold)
        self._ai_neighbors = None
        self._store_ai_neighbors = False
        completed_paths = None
        completed_states = None
        # Files compared only with a part of the retained scan. They are
        # compared again only when this scan has other files of that record.
        partial_paths = (self.duplicate_cache.get_partial_scan_paths()
                         if retained_paths is not None else {})
        retained_content_states = (
            self.duplicate_cache.get_completed_content_states()
            if retained_states is not None else {})
        if not self.force_full:
            completed_paths, completed_states = retained_paths, retained_states
            if completed_paths is None and self.duplicate_cache.is_pending_scan_completed(
                    self.threshold, ai_cache_threshold, scan_scope):
                completed_paths = set(path_hashes.values())

        # A record with file states stays valid if this run is interrupted
        # (see _discard_unsafe_scan_record); older records without states
        # cannot detect partial updates and are invalidated now.
        self._keep_scan_record = retained_states is not None
        self._discard_unsafe_scan_record()
        self.exceptions_set = self.duplicate_cache.get_all_exceptions_set(
            self.paths_to_scan, should_stop=lambda: not self._is_running)
        if self.exceptions_set is None or not self._is_running:
            self._discard_unsafe_scan_record()
            self.detection_finished.emit()
            return

        total_files = len(self.paths_to_scan)
        # merged_results maps a pair key (frozenset of inode identities) to the
        # merged DuplicateResult, so a pair detected by the hash pipeline and by
        # the FAISS pipeline is reported only once.
        merged_results = {}
        # To store frozenset((path1, path2)) identities physically equal.
        physical_identity_pairs = set()
        last_ui_update_time = 0

        # Total progress units: 2x when only the hash pipeline runs, 3x when
        # the AI similarity phase is also enabled.
        self._progress_total = total_files * (3 if self.ai_enabled else 2)

        pool = self.pool_manager.get_pool()

        # 0. Deduplicate input paths by physical identity (device and inode),
        # which covers symlinks and hardlinks to the same file. Such paths are
        # never reported as duplicates of each other. The hash cache stores a
        # single path per inode, so scanning several links of one file made
        # each of them look "moved" and be reanalyzed on every run. The
        # representative is the smallest path, so it does not depend on the
        # order of the view.
        canonical_paths = {}  # (dev, inode) -> representative path
        completed, input_stats = call_abandonable(
            lambda stopped, _progress: _stat_scan_paths(paths, stopped),
            lambda: not self._is_running, name="DuplicateFileStats",
            wait_for_slot=True)
        if not completed or input_stats is None or not self._is_running:
            self._discard_unsafe_scan_record()
            self.detection_finished.emit()
            return
        unavailable_inputs = set(paths) - input_stats.keys()
        for p in self.paths_to_scan:
            st = input_stats.get(p)
            if st is None:
                continue
            identity = (st.st_dev, st.st_ino)
            current = canonical_paths.get(identity)
            if current is None or p < current:
                canonical_paths[identity] = p
        representatives = set(canonical_paths.values())
        unique_paths_to_scan = list(dict.fromkeys(
            p for p in self.paths_to_scan
            if p in representatives or p in unavailable_inputs))

        total_unique = len(unique_paths_to_scan)
        processed_initial = 0
        has_pending_cache = completed_paths is not None
        new_paths = ({path for path in unique_paths_to_scan
                      if path_hashes[path] not in completed_paths or (
                          completed_states is not None
                          and path_hashes[path] not in completed_states)}
                     if has_pending_cache else set())
        # New files are compared with the whole scan, so they do not require
        # comparing the partial ones again. Doing it whenever the list of
        # files changed analyzed most of the library after adding one file.
        recheck_paths = set()
        if has_pending_cache and partial_paths:
            known = {path_hashes[path] for path in unique_paths_to_scan
                     if path not in new_paths}
            complete = {covered: known <= covered
                        for covered in set(partial_paths.values())}
            recheck_paths = {
                path for path in unique_paths_to_scan if path not in new_paths
                and not complete.get(partial_paths.get(path_hashes[path]), True)}

        # Convert similarity threshold (percentage) to Hamming distance
        distance_threshold = int(MAX_DHASH_DISTANCE * (100 - self.threshold) / 100)
        logger.info(
            f"Duplicate detection: Method={self.method}, "
            f"Similarity Threshold={self.threshold}%, Hamming "
            f"Distance Threshold={distance_threshold}")

        # 2. Phase 1: Hash Collection (Parallelized)
        self.path_to_hash = {}
        dirty_paths = set()
        dirty_file_ids = set()
        paths_to_hash_parallel = []
        current_states = {}
        current_content_states = {}
        changed_state_paths = set()
        unavailable_paths = set()
        new_file_ids = set()
        scope_file_ids = set()
        # Unreadable or corrupt images are remembered with their file state so
        # they are not hashed again (and do not count as changed) until they
        # are modified. A forced full scan retries them.
        stored_failures = self.duplicate_cache.get_hash_failures()
        known_failures = {} if self.force_full else stored_failures
        known_failed_paths = set()

        # Files are checked in chunks so the hash cache is read with one LMDB
        # transaction per chunk instead of one per file; the chunks keep the
        # DB lock short and the scan responsive to cancellation.
        lookup_chunk = 1000
        for chunk_start in range(0, total_unique, lookup_chunk):
            if not self._is_running:
                break
            lookups = []  # (index, path, mtime, dev, inode, content_changed)
            for i in range(chunk_start,
                           min(chunk_start + lookup_chunk, total_unique)):
                path = unique_paths_to_scan[i]
                stat_info = input_stats.get(path)
                if stat_info is None:
                    unavailable_paths.add(path)
                    continue
                mtime = stat_info.st_mtime
                dev, inode = stat_info.st_dev, struct.pack('Q', stat_info.st_ino)
                if new_paths:
                    scope_file_ids.add((dev, inode))
                    if path in new_paths:
                        new_file_ids.add((dev, inode))
                path_digest = path_hashes[path]
                state = FileState.of(stat_info)
                current_states[path_digest] = _state_digest(state)
                current_content_states[path_digest] = _content_state_digest(state)
                if known_failures.get(path_digest) == current_states[path_digest]:
                    known_failed_paths.add(path)
                    unavailable_paths.add(path)
                    continue
                state_changed = (retained_states is not None
                                 and path_digest in retained_states
                                 and retained_states[path_digest]
                                 != current_states[path_digest])
                # Only ctime changed (tags, rating, chmod...): the pixels did
                # not, so the cached hash and embedding stay valid; the file
                # is still marked dirty so its pairs are compared again.
                content_changed = state_changed and (
                    retained_content_states.get(path_digest)
                    != current_content_states[path_digest])
                if state_changed:
                    dirty_paths.add(path)
                    dirty_file_ids.add((dev, inode))
                if content_changed:
                    changed_state_paths.add(path)
                lookups.append((i, path, mtime, dev, inode, content_changed))

            if not lookups:
                continue
            cached_infos = self.duplicate_cache.get_hash_infos_for_files(
                [(mtime, dev, inode)
                 for _i, _path, mtime, dev, inode, _changed in lookups])

            for (i, path, mtime, dev, inode, content_changed), (
                    cached_h, _, cached_path) in zip(lookups, cached_infos):
                # Update UI during initial cache check (Phase 1 part A)
                processed_initial += 1
                if content_changed:
                    cached_h = None

                if cached_h:
                    if cached_path == path:
                        self.path_to_hash[path] = (cached_h, dev, inode)
                    else:
                        # File moved or renamed: update cache and mark as dirty
                        self.duplicate_cache.add_hash_for_path(
                            path, cached_h, mtime, dev, inode)
                        dirty_paths.add(path)
                        self.path_to_hash[path] = (cached_h, dev, inode)
                else:
                    dirty_paths.add(path)
                    dirty_file_ids.add((dev, inode))
                    paths_to_hash_parallel.append((path, mtime, dev, inode))

                current_time = time_module.perf_counter()
                if (current_time - last_ui_update_time > 0.03 or
                        i == 0 or i == total_unique - 1):
                    # Scale Part A to initial 0-10% range of the status bar (0 to 0.2 * total_files)
                    progress = int((processed_initial / total_unique) * (0.2 * total_files))
                    fname = os.path.basename(path)
                    self.progress_update.emit(
                        progress, self._progress_total,
                        i18nc("@info:status", "Checking %1", fname))
                    last_ui_update_time = current_time

        # Files that cannot be read (deleted or moved after the view was
        # loaded) are neither new nor scanned; counting them as new would
        # disable the early exit on every following run.
        new_paths -= unavailable_paths
        # The pending pairs of the rechecked files are still valid, so only
        # those of the new files are removed below.
        new_paths |= recheck_paths - unavailable_paths

        if not _invalidate_embeddings(changed_state_paths,
                                      lambda: not self._is_running):
            self._discard_unsafe_scan_record()
            self.detection_finished.emit()
            return
        self.duplicate_cache.remove_pending_for_file_ids(dirty_file_ids)
        if new_file_ids:
            self.duplicate_cache.remove_pending_for_file_ids(
                new_file_ids, scope_file_ids)

        if paths_to_hash_parallel and self._is_running:
            batch_size = pool.maxThreadCount() * 2
            results_mutex = QMutex()
            new_hashes = {}
            hash_errors = []
            sem = QSemaphore(0)

            # Phase 1 part B: Parallel hashing for new/changed files.
            num_to_hash = len(paths_to_hash_parallel)
            base_progress = int(0.2 * total_files)
            remaining_progress_span = int(0.8 * total_files) - base_progress
            processed_hashing = 0

            for i in range(0, num_to_hash, batch_size):
                if not self._is_running:
                    break
                current_batch = paths_to_hash_parallel[i: i + batch_size]
                for p_data in current_batch:
                    pool.start(HashWorker(
                        p_data[0], self, new_hashes, results_mutex, sem,
                        hash_errors))

                for j in range(len(current_batch)):
                    while not sem.tryAcquire(1, 100):
                        if not self._is_running:
                            break
                    if not self._is_running:
                        break
                    processed_hashing += 1
                    current_time = time_module.perf_counter()
                    if (current_time - last_ui_update_time > 0.03 or
                            processed_hashing == num_to_hash):
                        progress = base_progress + int(
                            (processed_hashing / num_to_hash) * remaining_progress_span)
                        fname = os.path.basename(current_batch[j][0])
                        self.progress_update.emit(
                            progress, self._progress_total,
                            i18nc("@info:status", "Hashing %1", fname))
                        last_ui_update_time = current_time
                if self._is_running and hash_errors:
                    raise RuntimeError(
                        f"Could not run duplicate hashing: {hash_errors[0]}") from hash_errors[0]

            if not self._is_running:
                self._discard_unsafe_scan_record()
                self.detection_finished.emit()
                return

            hashes_to_batch = []
            failed_paths = []
            for p, mtime, dev, inode in paths_to_hash_parallel:
                h = new_hashes.get(p)
                if h:
                    self.path_to_hash[p] = (h, dev, inode)
                    hashes_to_batch.append((p, h, mtime, dev, inode))
                elif self._is_running:
                    failed_paths.append(p)
            if self._is_running:
                self._store_hash_failures(stored_failures, failed_paths,
                                          path_hashes, current_states)
                unavailable_paths.update(failed_paths)
                new_paths.difference_update(failed_paths)

            if hashes_to_batch:
                # total_batch = len(hashes_to_batch)
                base_batch_progress = int(0.8 * total_files)
                span_batch_progress = total_files - base_batch_progress

                def batch_progress_cb(current, total, current_path):
                    nonlocal last_ui_update_time
                    current_time = time_module.perf_counter()
                    if (current_time - last_ui_update_time > 0.03 or
                            current == 1 or current == total):
                        prog = base_batch_progress + int((current / total) * span_batch_progress)
                        fname = os.path.basename(current_path)
                        self.progress_update.emit(
                            prog, self._progress_total,
                            i18nc("@info:status", "Hashing %1", fname))
                        last_ui_update_time = current_time

                self.duplicate_cache.add_hashes_batch(hashes_to_batch, progress_callback=batch_progress_cb)
        elif self._is_running:
            self._store_hash_failures(stored_failures, (), path_hashes,
                                      current_states)
            # All files were cached in Phase 1 Part A, advance progress to 50%
            fname = os.path.basename(unique_paths_to_scan[-1]) if unique_paths_to_scan else "..."
            self.progress_update.emit(
                total_files, self._progress_total,
                i18nc("@info:status", "Checking %1", fname))
            last_ui_update_time = time_module.perf_counter()

        if not self._is_running:
            self._discard_unsafe_scan_record()
            self.detection_finished.emit()
            return

        # Load existing pending duplicates (unless force_full)
        if not self.force_full:
            # Exceptions were already revalidated at the start of this run.
            pending = self.duplicate_cache.get_all_pending_duplicates(
                self.scan_paths_set, include_legacy=False,
                canonical_scan_paths=set(self._realpaths.values()),
                refresh_exceptions=False, should_stop=lambda: not self._is_running,
                scanned_files=canonical_paths)
            if pending is None or not self._is_running:
                self._discard_unsafe_scan_record()
                self.detection_finished.emit()
                return
            scan_paths_by_realpath = {
                self._realpaths[path]: path for path in self.paths_to_scan}
            total_pending = len(pending)
            for idx, p in enumerate(pending):
                if not self._is_running:
                    break

                # Progress update during pending duplicate loading.
                current_time = time_module.perf_counter()
                if (current_time - last_ui_update_time > 0.03 or
                        idx == 0 or idx == total_pending - 1):
                    progress = total_files + int((idx / total_pending) * (0.2 * total_files)) \
                        if total_pending > 0 else total_files
                    fname = os.path.basename(p.path1)
                    self.progress_update.emit(
                        progress, self._progress_total,
                        i18nc("@info:status", "Loading pending duplicates: %1", fname))
                    last_ui_update_time = current_time

                # Normalize database paths to ensure match with scan set
                np1, np2 = (scan_paths_by_realpath.get(os.fspath(p.path1)),
                            scan_paths_by_realpath.get(os.fspath(p.path2)))

                if np1 in self.scan_paths_set and np2 in self.scan_paths_set:
                    # If any of the files changed (is in dirty_paths), the pending
                    # result is invalid and must be ignored for recalculation.
                    if np1 in dirty_paths or np2 in dirty_paths:
                        continue

                    # Fast inode lookup from in-memory path_to_hash when possible
                    h1_tuple = self.path_to_hash.get(np1)
                    dev1, ino1 = (h1_tuple[1], h1_tuple[2]) if h1_tuple else self.duplicate_cache._get_inode_info(np1)
                    h2_tuple = self.path_to_hash.get(np2)
                    dev2, ino2 = (h2_tuple[1], h2_tuple[2]) if h2_tuple else self.duplicate_cache._get_inode_info(np2)

                    # Skip physical identities (links)
                    if dev1 and dev2 and (dev1, ino1) == (dev2, ino2):
                        self.duplicate_cache.mark_as_exception(
                            np1, np2, True, similarity=100)
                        self.duplicate_cache.mark_as_pending(np1, np2, False)
                        continue

                    # Check if already marked as exception
                    if ino1 and ino2:
                        id1, id2 = f"{dev1}-{ino1.hex()}", f"{dev2}-{ino2.hex()}"
                        if frozenset((id1, id2)) in self.exceptions_set:
                            # If already an exception, ensure it's not in pending
                            self.duplicate_cache.mark_as_pending(np1, np2, False)
                            continue

                    if self._pending_passes_thresholds(p):
                        # Use normalized paths in the result
                        res = p._replace(path1=np1, path2=np2)
                        if ino1 and ino2:
                            pairwise_key = frozenset((id1, id2))
                            if pairwise_key in merged_results:
                                merged_results[pairwise_key] = \
                                    merge_duplicate_results(
                                        merged_results[pairwise_key], res)
                            else:
                                merged_results[pairwise_key] = res

        if not self._is_running:
            self._discard_unsafe_scan_record()
            self.detection_finished.emit()
            return

        unavailable_digests = {path_hashes[path] for path in unavailable_paths}
        uncovered = (set() if retained_paths is None or retained_states is None
                     else retained_paths - set(path_hashes.values()))
        has_existing = self._record_has_existing_files(uncovered) if uncovered else False
        if has_existing is None or not self._is_running:
            self._discard_unsafe_scan_record()
            self.detection_finished.emit()
            return
        if has_existing:
            # This scan does not cover every file analyzed before, so it is
            # merged into the record instead of replacing it (replacing it
            # made the next larger scan reanalyze everything). Files changed
            # or added here were only checked against this scan, so they are
            # recorded as partial, with the files they were compared with, and
            # rechecked when a scan has others. Their current state is stored
            # so that repeating this same scan does not reprocess them.
            saved_paths = (retained_paths - unavailable_digests) | (
                set(current_states) - unavailable_digests)
            saved_states = retained_states.copy()
            saved_states.update(current_states)
            saved_content_states = dict(retained_content_states)
            saved_content_states.update(current_content_states)
            for digest in unavailable_digests:
                saved_states.pop(digest, None)
                saved_content_states.pop(digest, None)
            saved_content_states = {
                digest: value for digest, value in saved_content_states.items()
                if digest in saved_states}
            scanned = frozenset(set(current_states) - unavailable_digests)
            # Every partial file of this scan is now compared with all of it,
            # besides those it was compared with before.
            extended = {covered: covered | scanned
                        for covered in set(partial_paths.values())}
            saved_partial = {
                digest: extended[covered] if digest in scanned else covered
                for digest, covered in partial_paths.items()
                if digest in saved_states}
            for path in dirty_paths | (new_paths - recheck_paths):
                digest = path_hashes[path]
                if digest in saved_states:
                    saved_partial[digest] = scanned
            saved_marker = retained_marker
        else:
            saved_paths = {digest for path, digest in path_hashes.items()
                           if path not in unavailable_paths}
            saved_states = current_states
            saved_content_states = current_content_states
            saved_partial = None
            saved_marker = None
        completed_metadata = {
            "ai_threshold": ai_cache_threshold,
            "scan_scope": scan_scope,
            "path_hashes": saved_paths,
            "file_states": saved_states,
            "content_states": saved_content_states,
            "previous_marker": saved_marker,
            "partial_paths": saved_partial,
            "ai_neighbors": _KEEP_AI_NEIGHBORS,
        }

        # Determine if we can rely on existing pending cache for this threshold
        # --- KEY OPTIMIZATION: EARLY EXIT ---
        # If there are no new or modified files AND we have a valid completed
        # pending scan for this threshold, return the results already present
        # in the pending database (they include any AI-detected pairs).
        needs_ai_revalidation = (self.ai_enabled and self.ai_available and
                                 self.duplicate_cache.has_unchecked_legacy_ai(
                                     self.paths_to_scan, self._realpaths))
        if (not dirty_paths and not new_paths and has_pending_cache
                and not needs_ai_revalidation):
            self.duplicate_cache.set_pending_scan_metadata(
                self.threshold, **completed_metadata)
            self.progress_update.emit(
                self._progress_total, self._progress_total,
                i18nc("@label", "Duplicate detection finished."))
            self.duplicates_found.emit(
                sorted(merged_results.values(), key=duplicate_sort_key,
                       reverse=True))
            self.detection_finished.emit()
            return

        # 3. Phase 2: Incremental Comparison using Persistent BK-Tree
        paths_to_query = ([p for p in unique_paths_to_scan
                           if p in dirty_paths or p in new_paths]
                          if has_pending_cache else unique_paths_to_scan)

        total_queries = len(paths_to_query)
        results_to_save = []
        # Hash entries left behind when a file was replaced (same path, new
        # inode). Using them produced the same pair several times.
        scanned_ids = {(dev, inode) for _, dev, inode in self.path_to_hash.values()}
        stale_hash_ids = set()
        results_to_save_ai = []
        start_p2_progress = total_files + int(0.2 * total_files)
        span_p2_progress = max(0, 2 * total_files - start_p2_progress)

        if total_queries > 0 and self._is_running:
            last_ui_update_time = 0  # Force immediate UI update on start of Phase 2
            step_interval = max(1, total_queries // 100)

            for i, p1 in enumerate(paths_to_query):
                if not self._is_running:
                    break

                current_time = time_module.perf_counter()
                if (current_time - last_ui_update_time > 0.03 or
                        i == 0 or
                        i == total_queries - 1 or
                        i % step_interval == 0):
                    progress = start_p2_progress + int(((i + 1) / total_queries) * span_p2_progress)
                    fname = os.path.basename(p1)
                    self.progress_update.emit(
                        progress, self._progress_total,
                        i18nc("@info:status", "Analyzing %1", fname))
                    last_ui_update_time = current_time

                h1_data = self.path_to_hash.get(p1)
                if not h1_data:
                    continue
                h1_str, dev1, ino1 = h1_data

                # Query the persistent tree for similar hashes (direct from disk)
                similar_hashes = self.duplicate_cache.persistent_bktree_query(
                    h1_str, distance_threshold)

                for h2_bytes, distance in similar_hashes:
                    # Find all files sharing this similar hash (reverse index)
                    matches = self.duplicate_cache.get_files_for_hash(h2_bytes)

                    for p2, dev2, ino2 in matches:
                        if not self._is_running:
                            break

                        # Keep progress responsive inside inner matching loop as well
                        current_time = time_module.perf_counter()
                        if current_time - last_ui_update_time > 0.03:
                            progress = start_p2_progress + int(((i + 1) / total_queries) * span_p2_progress)
                            fname = os.path.basename(p1)
                            self.progress_update.emit(
                                progress, self._progress_total,
                                i18nc("@info:status", "Analyzing %1", fname))
                            last_ui_update_time = current_time

                        # Check if p2 is within the current scan scope to avoid
                        # results outside the folders the user is currently browsing.
                        if p2 not in self.scan_paths_set:
                            continue

                        # 1. Check if it's exactly the same path (already normalized)
                        if p1 == p2:
                            continue

                        # Use the current identity of p2; an index entry with
                        # another inode is a stale copy of a replaced file.
                        h2_current = self.path_to_hash.get(p2)
                        if h2_current is None:
                            continue
                        if (dev2, ino2) != (h2_current[1], h2_current[2]):
                            if (dev2, ino2) not in scanned_ids:
                                stale_hash_ids.add((dev2, ino2))
                            continue

                        # 2. Check memory caches for physical identity (Inodes)
                        id1, id2 = f"{dev1}-{ino1.hex()}", f"{dev2}-{ino2.hex()}"
                        inode_pair = frozenset((id1, id2))

                        if (inode_pair in merged_results
                                or inode_pair in self.exceptions_set
                                or inode_pair in physical_identity_pairs):
                            continue

                        # 3. Absolute physical identity (pointers to the same object)
                        try:
                            # dev/ino come from os.stat (follows symlinks), so this is
                            # already what os.path.samefile would check.
                            if (dev1, ino1) == (dev2, ino2):
                                # Silent identity (symlinks): mark and skip
                                self.duplicate_cache.mark_as_exception(
                                    p1, p2, True, similarity=100)
                                self.exceptions_set.add(inode_pair)
                                physical_identity_pairs.add(inode_pair)
                                continue
                        except OSError:
                            pass

                        # 4. Avoid duplicating pairs already processed in this session
                        if inode_pair in physical_identity_pairs:
                            continue

                        # 5. Calculate actual similarity
                        sim = hash_distance_similarity(distance)
                        if sim < self.threshold:
                            continue

                        # 6. Verify the candidate with its images: the color
                        # histograms discard pairs with other colors, and the
                        # pixels lower the similarity of images that only
                        # share the dHash (e.g. two photos of a burst).
                        sim = self._verify_candidate(p1, p2, sim)
                        if not self._is_running:
                            break
                        if sim is None:
                            physical_identity_pairs.add(inode_pair)
                            continue

                        ts = int(time_module.time())
                        res = DuplicateResult(p1, p2, h1_str, False, sim, ts)
                        merged_results[inode_pair] = res
                        results_to_save.append((p1, p2, sim, ts))

                # Periodically flush pending updates to DB
                if len(results_to_save) >= 50:
                    self.duplicate_cache.mark_as_pending_batch(results_to_save)
                    results_to_save = []

        # Final flush of remaining updates
        if results_to_save:
            self.duplicate_cache.mark_as_pending_batch(results_to_save)
        if stale_hash_ids and self._is_running:
            self.duplicate_cache.remove_stale_hash_entries(stale_hash_ids)

        # 4. Phase 3 (AI similarity): optional FAISS/MediaPipe all-pairs phase.
        # Runs in this same thread; pairs found here are merged with the hash
        # results so a pair detected by both pipelines is reported only once.
        if self.ai_enabled and self._is_running:
            self._run_ai_phase(merged_results, results_to_save_ai)

        if results_to_save_ai:
            self.duplicate_cache.mark_as_pending_batch(results_to_save_ai)

        if not self._is_running:
            self._discard_unsafe_scan_record()
            self.detection_finished.emit()
            return

        ai_checked_paths = (self._ai_neighbors.get("neighbors", {})
                            if isinstance(self._ai_neighbors, dict) else ())
        self.duplicate_cache.remove_legacy_pending_for_scope(
            self.path_to_hash, ai_checked_paths, realpaths=self._realpaths)
        if self._store_ai_neighbors:
            completed_metadata["ai_neighbors"] = self._ai_neighbors

        # Emit 100% analyzing status update before finishing
        fname = os.path.basename(paths_to_query[-1]) if paths_to_query else "..."
        self.progress_update.emit(
            self._progress_total, self._progress_total,
            i18nc("@info:status", "Analyzing %1", fname))

        # Mark scan as completed for this threshold
        self.duplicate_cache.set_pending_scan_metadata(
            self.threshold, **completed_metadata)

        self.progress_update.emit(
            self._progress_total, self._progress_total,
            i18nc("@label", "Duplicate detection finished."))
        self.duplicates_found.emit(
            sorted(merged_results.values(), key=duplicate_sort_key,
                   reverse=True))
        self.detection_finished.emit()
